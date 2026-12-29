"""``RootFormat`` — CERN ROOT batch decoder (read-only).

ROOT is the de-facto data format in high-energy particle physics,
storing TTrees (n-tuples) and histograms. The reference Python binding
is ``uproot``.

Records are emitted as ONE record per TTree or RNTuple found in the file::

    {
        "tree_name": str,
        "n_entries": int,
        "branches":  list[str],
        "data":      dict[str, bytes],  # branch name → numpy array bytes
        "dtypes":    dict[str, str | list],  # np.dtype() argument per branch
        "shapes":    dict[str, list[int]],   # (entries, *dimensions) per branch
        "skipped_objects": list[str],        # "name (class)" of non-tree objects
    }

Histograms, strings and other non-tree objects are outside the record shape and
are named in ``skipped_objects``. Variable-length (jagged) and string branches
have no flat byte form, so they raise
:exc:`~pirn.exceptions.data_loss_error.DataLossError`, as do a branch that cannot
be read and a file with no tree at all. Only the latest cycle of each key is
read; earlier cycles are ROOT's backups of the same object.

Write is not supported because producing valid ROOT files requires the
``uproot`` write API combined with ``awkward-array``, which adds
substantial complexity outside the scope of this connector.

Install: ``pip install "pirn-core[root]"``.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterable, Mapping
from typing import Any

from pirn.connectors.file_formats.batch_file_format import (
    BatchFileFormat,
)
from pirn.core.optional_dependency import OptionalDependency
from pirn.exceptions.data_loss_error import DataLossError


class RootFormat(BatchFileFormat):
    """Whole-file CERN ROOT decoder backed by ``uproot``.

    Decode emits one record per TTree or RNTuple. Encode is not supported.
    """

    @property
    def name(self) -> str:
        return "root"

    async def _decode_full(self, payload: bytes) -> Iterable[Mapping[str, Any]]:
        uproot = OptionalDependency.require("uproot", extra="root")
        tmp_path = self._write_temp(payload, ".root")
        trees: list[tuple[str, Any]] = []
        skipped: list[str] = []
        try:
            with uproot.open(tmp_path) as f:
                for key in f.keys(cycle=False):
                    classname = str(f.classname_of(key))
                    # A directory's contents are listed as keys of their own.
                    if classname.startswith("TDirectory"):
                        continue
                    obj = f[key]
                    if hasattr(obj, "num_entries") and hasattr(obj, "keys"):
                        trees.append((str(key), obj))
                    else:
                        skipped.append(f"{key} ({classname})")
                if not trees:
                    raise DataLossError(
                        f"RootFormat: no TTree or RNTuple to return; objects present: {skipped}"
                    )
                return [self._read_tree(name, tree, skipped) for name, tree in trees]
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    @staticmethod
    def _read_tree(tree_name: str, tree: Any, skipped: list[str]) -> dict[str, Any]:
        data: dict[str, bytes] = {}
        dtypes: dict[str, str | list[Any]] = {}
        shapes: dict[str, list[int]] = {}
        for branch_name in tree.keys():
            branch = tree[branch_name]
            # A split branch with sub-branches only groups them; its leaves,
            # listed separately, hold the data.
            is_group = bool(getattr(branch, "branches", None))
            try:
                array = branch.array(library="np")
            except Exception as exc:  # uproot raises many unrelated types here
                if is_group:
                    continue
                raise DataLossError(
                    f"RootFormat: cannot read branch {branch_name!r} of {tree_name!r}: {exc}"
                ) from exc
            if array.dtype.hasobject:
                if is_group:
                    continue
                raise DataLossError(
                    f"RootFormat: branch {branch_name!r} of {tree_name!r} is variable-length "
                    "or non-numeric and has no flat byte representation"
                )
            data[branch_name] = array.tobytes()
            dtypes[branch_name] = array.dtype.descr if array.dtype.names else array.dtype.str
            shapes[branch_name] = list(array.shape)
        return {
            "tree_name": tree_name,
            "n_entries": int(tree.num_entries),
            "branches": list(data),
            "data": data,
            "dtypes": dtypes,
            "shapes": shapes,
            "skipped_objects": skipped,
        }

    async def _encode_full(self, records: Iterable[Mapping[str, Any]]) -> bytes:
        raise NotImplementedError(
            "RootFormat: write is not supported — ROOT files require uproot4 + awkward"
        )

    @staticmethod
    def _write_temp(payload: bytes, suffix: str) -> str:
        # mkstemp creates the file atomically with 0600 perms (no mktemp race).
        fd, tmp_path = tempfile.mkstemp(suffix=suffix)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(payload)
        except BaseException:
            os.remove(tmp_path)
            raise
        return tmp_path
