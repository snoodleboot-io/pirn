"""``ArrayDigester`` — a deterministic, parallel digest of an array's bytes.

:class:`~pirn.core.content_hasher.ContentHasher` identifies a numeric array by its
dtype, its shape and the digest this class computes over its raw bytes. The digest
is defined over the array's **C-order byte stream**, so the same values hash alike
whatever the memory layout: a Fortran-ordered array, a strided view and a
contiguous copy of it all produce the same digest.

The stream is split into fixed-size leaves (:attr:`ArrayDigester._leaf_bytes`).
Each leaf is hashed with SHA-256 and the digest is the SHA-256 of the
concatenated leaf digests. The leaf size is part of the canonical form, so it
never depends on the machine: the thread count only changes how fast the leaves
are hashed, never what they hash to. ``hashlib`` releases the GIL while it
hashes a large buffer, so the leaves of a contiguous array are hashed on a
small shared thread pool; that is what keeps a gigabyte array to a fraction of a
second rather than the single-core SHA-256 rate.

Nothing here imports numpy. The array is reached only through the methods every
numpy array has (``flags``, ``reshape``, ``view``, ``tobytes``), and only a
value that already is an array is ever passed in, so the module adds no
dependency to ``pirn-core``.
"""

from __future__ import annotations

import atexit
import hashlib
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any, ClassVar


class ArrayDigester:
    """Stateless SHA-256 tree digest of an array's C-order bytes."""

    #: Leaf size of the tree digest, in bytes. Part of the canonical form:
    #: changing it changes every array hash, so treat it as a format version.
    _leaf_bytes: ClassVar[int] = 8 << 20

    #: Upper bound on hashing threads. SHA-256 with hardware support runs near
    #: 1 GB/s per core; past a handful of threads a single array is memory-bound.
    _max_workers: ClassVar[int] = 8

    _pool: ClassVar[ThreadPoolExecutor | None] = None
    _pool_pid: ClassVar[int] = 0
    _pool_lock: ClassVar[threading.Lock] = threading.Lock()

    @staticmethod
    def digest(array: Any) -> str:
        """Return the hex SHA-256 tree digest of ``array``'s C-order bytes.

        Args:
            array: A numpy array whose dtype holds no Python object references
                (the caller routes ``object`` and variable-width string arrays,
                whose buffers hold pointers, to element-wise canonicalisation).

        Returns:
            A 64-character lowercase hex digest.
        """
        if array.flags.c_contiguous:
            leaves = ArrayDigester._contiguous_leaves(array.reshape(-1).view("u1"))
        else:
            leaves = ArrayDigester._strided_leaves(array)
        return hashlib.sha256(b"".join(leaves)).hexdigest()

    @staticmethod
    def _contiguous_leaves(flat: Any) -> list[bytes]:
        """Leaf digests of a flat ``uint8`` view; no copy is made."""
        leaf = ArrayDigester._leaf_bytes
        total = int(flat.size)
        if total <= leaf:
            return [hashlib.sha256(flat).digest()]
        starts = range(0, total, leaf)
        leaf_of = partial(ArrayDigester._leaf, flat)
        try:
            return list(ArrayDigester._executor().map(leaf_of, starts))
        except RuntimeError:
            # The pool refuses new work once the interpreter is shutting down
            # (or after ``_shutdown``); the digest does not depend on threads,
            # so hash the leaves here instead.
            return [leaf_of(start) for start in starts]

    @staticmethod
    def _leaf(flat: Any, start: int) -> bytes:
        """Digest of the leaf that begins at byte ``start`` of ``flat``."""
        return hashlib.sha256(flat[start : start + ArrayDigester._leaf_bytes]).digest()

    @staticmethod
    def _strided_leaves(array: Any) -> list[bytes]:
        """Leaf digests of a non-contiguous array, streamed in row blocks.

        Each block of whole rows is copied out in C order (``tobytes``), so the
        stream matches the contiguous path byte for byte while holding at most
        about one leaf of copied data at a time.
        """
        leaf = ArrayDigester._leaf_bytes
        leaves: list[bytes] = []
        current = hashlib.sha256()
        filled = 0
        rows = int(array.shape[0])
        row_bytes = max(1, int(array.nbytes) // max(1, rows))
        step = max(1, leaf // row_bytes)
        for start in range(0, rows, step):
            block = memoryview(array[start : start + step].tobytes())
            offset = 0
            while offset < len(block):
                take = min(leaf - filled, len(block) - offset)
                current.update(block[offset : offset + take])
                filled += take
                offset += take
                if filled == leaf:
                    leaves.append(current.digest())
                    current = hashlib.sha256()
                    filled = 0
        if filled or not leaves:
            leaves.append(current.digest())
        return leaves

    @staticmethod
    def _executor() -> ThreadPoolExecutor:
        """The shared hashing pool, rebuilt after a ``fork``.

        A pool inherited across ``fork`` has no live threads in the child and
        would block forever, so the pool records the pid that built it.
        """
        pid = os.getpid()
        pool = ArrayDigester._pool
        if pool is not None and ArrayDigester._pool_pid == pid:
            return pool
        with ArrayDigester._pool_lock:
            if ArrayDigester._pool is None or ArrayDigester._pool_pid != pid:
                workers = max(1, min(ArrayDigester._max_workers, os.cpu_count() or 1))
                pool = ThreadPoolExecutor(
                    max_workers=workers, thread_name_prefix="pirn-array-digest"
                )
                ArrayDigester._pool = pool
                ArrayDigester._pool_pid = pid
                # Release the workers at exit without waiting on queued leaves.
                atexit.register(ArrayDigester._shutdown, pool)
            return ArrayDigester._pool

    @staticmethod
    def _shutdown(pool: ThreadPoolExecutor) -> None:
        """Stop ``pool``'s workers; a later digest falls back to serial hashing."""
        pool.shutdown(wait=False, cancel_futures=True)
