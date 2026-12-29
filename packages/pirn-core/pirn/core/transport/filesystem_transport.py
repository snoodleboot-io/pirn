"""``FilesystemTransport`` — local-disk transport with run-scoped cleanup.

Each execution run gets an isolated directory under *base_dir*:

    {base_dir}/pirn-{run_id}/
        {knot_id}-{content_hash}.bin
        pirn-manifest.json
        pirn-lock               ← advisory lock held for the run's lifetime

On normal completion (success or failure with clean shutdown) the
executor calls :meth:`end_run` which deletes the directory. On
abnormal termination (SIGKILL, OOM) the directory is left behind and
cleaned up by :meth:`sweep_abandoned` which:

1. Ignores directories whose ``pirn-lock`` file is held by a live process,
   and any directory whose lock it cannot read an answer from — see
   :class:`~pirn.core.transport.advisory_file_lock.AdvisoryFileLock`, which
   answers "held" for every case it cannot decide, because this check gates a
   ``shutil.rmtree``.
2. Deletes directories whose lock file is stale and whose manifest
   timestamp is older than *max_age_hours*.

Startup sweep
-------------
If *sweep_on_startup* is True (the default), :meth:`sweep_abandoned` is
called once during :meth:`begin_run` of the first run. This clears
debris left by a previously crashed process without requiring a separate
maintenance job.

Disk-space guard
----------------
If *min_free_gb* is set, :meth:`begin_run` raises ``TransportError``
immediately if the available space on the *base_dir* volume falls below
the threshold. Fail fast rather than fail mid-run.

Signing and the private default
-------------------------------
Every file is a :class:`~pirn.core.transport.transport_envelope.TransportEnvelope`
frame: the value's type name, the serialiser that wrote it and the file's own
path, followed by the body, all covered by an HMAC when a ``signer`` is set.
:meth:`read` verifies before it deserialises, so a file someone else replaced
never reaches ``pickle.loads``.

Who else can write the files decides whether a signer is needed:

* ``FilesystemTransport()`` — no ``base_dir`` — keeps its runs in a private
  directory it creates itself with :func:`tempfile.mkdtemp`: mode ``0700``,
  owned by this process's user, removed when the transport is garbage
  collected or the interpreter exits.  No other user can create, replace or
  read a file in it, and anyone who *can* (this user, root) can already run
  code in this process, so it needs no signer.  The transport re-checks the
  owner and mode at every :meth:`begin_run` and refuses a directory that is
  no longer private.  (On Windows ``mkdtemp`` restricts the directory to the
  creating user through its ACL, and the mode check is skipped.)
* ``FilesystemTransport(base_dir=...)`` — a directory the caller chose, which
  may be shared — requires ``signer=``, or ``allow_unsigned=True`` with
  ``PIRN_ALLOW_UNSIGNED=1`` in the environment, which logs a warning
  (:class:`~pirn.backends.signing_requirement.SigningRequirement`).

Off the event loop
------------------
Serialising, hashing and file IO of a value run in a worker thread
(``asyncio.to_thread``), as do run-directory removal and the disk-space
check: a 32 MiB array costs ~100 ms of that work, and on the loop it stalled
every other knot of the run — and of any concurrent run — for as long
(PIR-904).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import shutil
import stat
import sys
import tempfile
import time
import weakref
from pathlib import Path
from typing import IO, Any, ClassVar
from uuid import uuid4

from pirn.backends.signer import Signer
from pirn.backends.signing_requirement import SigningRequirement
from pirn.core.transport.advisory_file_lock import AdvisoryFileLock
from pirn.core.transport.data_transport import DataTransport
from pirn.core.transport.serializers.serializer_registry import SerializerRegistry
from pirn.core.transport.transport_envelope import TransportEnvelope
from pirn.core.transport.transport_error import TransportError
from pirn.core.transport.transport_handle import TransportHandle
from pirn.core.transport.transport_integrity_error import TransportIntegrityError


class FilesystemTransport(DataTransport):
    """Store knot outputs as files under a local directory.

    Parameters
    ----------
    base_dir:
        Root directory under which per-run subdirectories are created.
        The directory is created if it does not exist.  ``None`` (the
        default) uses a private ``0700`` directory this transport creates on
        its first run and removes when it is collected; see the module
        docstring.
    signer:
        Signs every file on write and verifies it before deserialising on
        read.  Required with an explicit ``base_dir`` unless
        ``allow_unsigned=True``; optional for the private default.
    allow_unsigned:
        Run without a signer on an explicit ``base_dir``.  Requires
        ``PIRN_ALLOW_UNSIGNED=1`` and logs a warning: anyone who can write
        to ``base_dir`` can then run code in this process.
    max_age_hours:
        Abandoned run directories older than this are deleted by
        :meth:`sweep_abandoned`. Defaults to 48 hours.
    min_free_gb:
        If set, :meth:`begin_run` raises :class:`TransportError` when
        the available disk space on the *base_dir* volume is below this
        threshold.
    sweep_on_startup:
        If True (default), sweep abandoned directories before the first
        run begins.
    serializer_registry:
        Registry of type→serialiser mappings. Defaults to
        :meth:`~pirn.core.transport.serializers.serializer_registry.SerializerRegistry.default`.
    """

    _log: ClassVar[logging.Logger] = logging.getLogger(__name__)

    _manifest_name = "pirn-manifest.json"
    _lock_name = "pirn-lock"

    def __init__(
        self,
        *,
        base_dir: str | os.PathLike[str] | None = None,
        signer: Signer | None = None,
        allow_unsigned: bool = False,
        max_age_hours: int = 48,
        min_free_gb: float | None = None,
        sweep_on_startup: bool = True,
        serializer_registry: SerializerRegistry | None = None,
    ) -> None:
        self._private = base_dir is None
        if self._private:
            if signer is not None and not isinstance(signer, Signer):
                raise TypeError(
                    f"FilesystemTransport: signer must be a Signer, got {type(signer).__name__}"
                )
            if not isinstance(allow_unsigned, bool):
                raise TypeError(
                    "FilesystemTransport: allow_unsigned must be a bool, "
                    f"got {type(allow_unsigned).__name__}"
                )
        else:
            SigningRequirement.enforce(
                "FilesystemTransport",
                signer=signer,
                allow_unsigned=allow_unsigned,
                sink="pickle.loads",
            )
        self._base_dir: Path | None = None if base_dir is None else Path(base_dir)
        self._transport_id = (
            f"filesystem:private-{uuid4().hex[:12]}"
            if base_dir is None
            else f"filesystem:{self._base_dir}"
        )
        self._max_age_hours = max_age_hours
        self._min_free_gb = min_free_gb
        self._sweep_on_startup = sweep_on_startup
        self._envelope = TransportEnvelope(
            "FilesystemTransport",
            registry=serializer_registry or SerializerRegistry.default(),
            signer=signer,
        )
        self._startup_swept = False
        self._lock = AdvisoryFileLock()
        self._lock_handles: dict[str, IO[str]] = {}

    @property
    def transport_id(self) -> str:
        return self._transport_id

    @property
    def base_dir(self) -> Path | None:
        """The directory runs are kept under; ``None`` until a private one is created."""
        return self._base_dir

    async def begin_run(self, run_id: str) -> None:
        base_dir = self._ensure_base_dir()
        if self._min_free_gb is not None:
            await asyncio.to_thread(self._check_disk_space)
        if self._sweep_on_startup and not self._startup_swept:
            self._startup_swept = True
            await asyncio.get_event_loop().run_in_executor(None, self.sweep_abandoned)
        run_dir = self._run_dir(base_dir, run_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        self._write_manifest(run_dir, run_id)
        self._acquire_lock(run_id, run_dir)

    def _ensure_base_dir(self) -> Path:
        """Create the base directory if needed and, when private, check it still is."""
        if self._base_dir is None:
            # mkdtemp creates the directory 0700 and owned by this user, under
            # a random name nobody else can have pre-created.
            created = Path(tempfile.mkdtemp(prefix="pirn-transport-"))
            weakref.finalize(self, shutil.rmtree, created, ignore_errors=True)
            self._base_dir = created
        elif not self._private:
            self._base_dir.mkdir(parents=True, exist_ok=True)
        if self._private:
            self._check_private(self._base_dir)
        return self._base_dir

    @staticmethod
    def _check_private(base_dir: Path) -> None:
        """Refuse a private directory another user could now write into.

        The private default runs unsigned because nobody else can write to
        its directory; that holds only while the directory is a real
        directory, owned by this user, with no group or other permissions.

        Raises:
            TransportIntegrityError: If any of those no longer holds.
        """
        if sys.platform == "win32":
            # mkdtemp restricts the directory to its creator through the ACL;
            # POSIX mode bits say nothing there.
            return
        info = os.lstat(base_dir)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise TransportIntegrityError(
                f"FilesystemTransport: private directory {base_dir} is no longer private "
                f"(mode {stat.filemode(info.st_mode)}, owner uid {info.st_uid}); another "
                "user could plant files in it, so it is not used unsigned. Restore it to "
                "0700 owned by this user, or pass base_dir= and signer="
            )

    @staticmethod
    def _write_atomic(path: Path, payload: bytes) -> None:
        """Write ``payload`` to ``path`` so a reader never sees a partial file.

        A bare ``write_bytes`` creates the file and then fills it, leaving a
        window in which a concurrent reader observes a truncated object
        (PIR-805). Same shape as
        :class:`~pirn.backends.local_disk_data_store.DiskBackend`'s writer (PIR-804): a temp
        file in the *destination directory*, then ``os.replace`` — atomic on
        POSIX and on Windows for same-volume moves, and sharing the directory
        keeps the rename off a filesystem boundary.

        Racing writers are writing identical bytes, because these filenames
        embed a content hash; but a torn read would fail the envelope's
        signature or frame check and surface as a tampering alert, so the write
        must be atomic.

        ``os.open(..., 0o666)`` rather than :func:`tempfile.mkstemp`, which
        forces ``0o600`` and would silently tighten permissions on every output
        file; ``0o666`` is masked by the process umask exactly as
        ``open(path, "wb")`` was.

        Args:
            path: Destination file, whose parent directory must already exist.
            payload: Bytes to write.
        """
        tmp = path.parent / f".{path.name}.{uuid4().hex}.tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
            # os.replace swaps in a new inode, so carry any existing
            # destination's mode across rather than resetting it on rewrite.
            try:
                os.chmod(tmp, os.stat(path).st_mode & 0o7777)
            except FileNotFoundError:
                pass
            os.replace(tmp, path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    async def write(self, run_id: str, knot_id: str, value: Any) -> TransportHandle:
        return await asyncio.to_thread(self._write_blocking, run_id, knot_id, value)

    def _write_blocking(self, run_id: str, knot_id: str, value: Any) -> TransportHandle:
        """Serialise, hash, seal and write *value*; runs on a worker thread."""
        if self._base_dir is None:
            raise TransportError("FilesystemTransport: begin_run() must be called before write()")
        run_dir = self._run_dir(self._base_dir, run_id)
        try:
            serialised = self._envelope.serialise(value)
        except Exception as exc:
            raise TransportError(
                f"FilesystemTransport: failed to serialise output of knot {knot_id!r}: {exc}"
            ) from exc
        content_hash = hashlib.sha256(serialised.body).hexdigest()[:16]
        safe_knot_id = knot_id.replace("/", "_").replace(":", "_")
        file_path = run_dir / f"{safe_knot_id}-{content_hash}.bin"
        try:
            self._write_atomic(file_path, self._envelope.seal(serialised, key=str(file_path)))
        except OSError as exc:
            raise TransportError(
                f"FilesystemTransport: failed to write output of knot {knot_id!r} "
                f"to {file_path}: {exc}"
            ) from exc
        return TransportHandle(
            transport_id=self.transport_id,
            key=str(file_path),
            type_name=serialised.type_name,
            size_bytes=len(serialised.body),
            checksum=content_hash,
        )

    async def read(self, handle: TransportHandle) -> Any:
        return await asyncio.to_thread(self._read_blocking, handle)

    def _read_blocking(self, handle: TransportHandle) -> Any:
        """Read, verify and deserialise the value behind *handle*; runs on a worker thread."""
        file_path = Path(handle.key)
        if not file_path.exists():
            raise TransportError(
                f"FilesystemTransport: value for handle key {handle.key!r} not found. "
                "The file may have been swept or the run directory deleted."
            )
        try:
            raw = file_path.read_bytes()
        except OSError as exc:
            raise TransportError(f"FilesystemTransport: cannot read {handle.key!r}: {exc}") from exc
        return self._envelope.open(raw, key=handle.key, type_name=handle.type_name)

    async def exists(self, handle: TransportHandle) -> bool:
        return Path(handle.key).exists()

    async def end_run(self, run_id: str, *, success: bool) -> None:
        self._release_lock(run_id)
        if self._base_dir is not None:
            await asyncio.to_thread(self._remove_run_dir, self._run_dir(self._base_dir, run_id))

    @staticmethod
    def _remove_run_dir(run_dir: Path) -> None:
        """Delete a finished run's directory; runs on a worker thread."""
        if run_dir.exists():
            try:
                shutil.rmtree(run_dir)
            except OSError as exc:
                raise TransportError(
                    f"FilesystemTransport: failed to clean up run directory {run_dir}: {exc}"
                ) from exc

    def sweep_abandoned(self, max_age_hours: int | None = None) -> int:
        """Delete abandoned run directories and return the count removed.

        A directory is considered abandoned when its lock file is not
        held by any live process and its manifest timestamp is older
        than *max_age_hours* (falls back to the instance default).
        """
        age_limit = max_age_hours if max_age_hours is not None else self._max_age_hours
        cutoff = time.time() - age_limit * 3600
        removed = 0
        if self._base_dir is None or not self._base_dir.exists():
            return 0
        for entry in self._base_dir.iterdir():
            if not entry.is_dir() or not entry.name.startswith("pirn-"):
                continue
            manifest_path = entry / self._manifest_name
            if not manifest_path.exists():
                continue
            try:
                manifest = json.loads(manifest_path.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            created_at = manifest.get("created_at", 0.0)
            if created_at > cutoff:
                continue
            if self._is_lock_held(entry / self._lock_name):
                continue
            try:
                shutil.rmtree(entry)
                removed += 1
                FilesystemTransport._log.info(
                    "FilesystemTransport: swept abandoned run directory %s", entry
                )
            except OSError as exc:
                FilesystemTransport._log.warning(
                    "FilesystemTransport: could not sweep %s: %s", entry, exc
                )
        return removed

    @staticmethod
    def _run_dir(base_dir: Path, run_id: str) -> Path:
        safe = run_id.replace("/", "_").replace(":", "_")
        return base_dir / f"pirn-{safe}"

    def _write_manifest(self, run_dir: Path, run_id: str) -> None:
        manifest = {"run_id": run_id, "created_at": time.time()}
        (run_dir / self._manifest_name).write_text(json.dumps(manifest))

    def _check_disk_space(self) -> None:
        assert self._min_free_gb is not None
        assert self._base_dir is not None
        usage = shutil.disk_usage(self._base_dir)
        free_gb = usage.free / (1024**3)
        if free_gb < self._min_free_gb:
            raise TransportError(
                f"FilesystemTransport: insufficient disk space on {self._base_dir}: "
                f"{free_gb:.1f} GB free, {self._min_free_gb} GB required."
            )

    def _acquire_lock(self, run_id: str, run_dir: Path) -> None:
        """Mark the run live by holding an advisory lock for its whole lifetime.

        A lock that cannot be taken is logged, not raised: failing to *mark* a
        run costs a directory that the sweeper will decline to delete anyway
        (:meth:`AdvisoryFileLock.is_held` answers "held" whenever it cannot
        prove otherwise), so the run itself is unaffected.
        """
        handle = self._lock.acquire(run_dir / self._lock_name)
        if handle is None:
            FilesystemTransport._log.warning(
                "FilesystemTransport: run %s is not advisory-locked; its directory will "
                "not be swept while this process lives, but a crash may leave it behind",
                run_id,
            )
            return
        self._lock_handles[run_id] = handle

    def _release_lock(self, run_id: str) -> None:
        handle = self._lock_handles.pop(run_id, None)
        if handle is not None:
            self._lock.release(handle)

    def _is_lock_held(self, lock_path: Path) -> bool:
        """Whether a live process still holds *lock_path* — ``True`` when unknown.

        This is the gate in front of ``shutil.rmtree``, so "cannot tell" must
        read as "held". It used to return ``False`` when ``fcntl`` was
        unimportable (every Windows run) and when opening the lock file raised
        ``OSError``, which had :meth:`sweep_abandoned` delete the run directory
        of a process that was still writing into it (PIR-873).
        """
        return self._lock.is_held(lock_path)
