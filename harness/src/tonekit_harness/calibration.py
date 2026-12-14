"""Which calibration a command grades with, and how a report says what it used.

The tonalkit CLI reads `--calib`, else the `<pack stem>.calib.json` beside the pack if that file
exists (`load_pack` in crates/tonalkit-cli/src/main.rs), and only without either falls back to the
compiled-in default. The harness does the same, through `load`, so `tkh eval` grades what
`tonalkit assess` grades.
"""

from __future__ import annotations

import hashlib
import math
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PackFiles:
    """The pack and calibration a run graded with: what was read, where from, and sha256 of the
    bytes on disk."""

    pack_path: Path
    pack_toml: str
    pack_sha256: str
    calib_path: Path | None  # None: tonalkit's compiled-in default
    calib_json: str | None
    calib_sha256: str | None
    calib_origin: str  # "--calib" or "beside the pack"; empty for the default

    def context(self) -> dict[str, str]:
        """The "pack" and "calibration" entries of a report's run context."""
        if self.calib_path is None:
            calibration = (
                "tonalkit's compiled-in default (no --calib, and "
                f"{sibling(self.pack_path)} does not exist)"
            )
        else:
            calibration = (
                f"{self.calib_path} ({self.calib_origin}; sha256 {self.calib_sha256})"
            )
        return {
            "pack": f"{self.pack_path} (sha256 {self.pack_sha256})",
            "calibration": calibration,
        }


def sibling(pack: Path) -> Path:
    """`packs/cmn/cmn.toml` -> `packs/cmn/cmn.calib.json`, as the CLI's `with_extension` makes it."""
    return pack.with_suffix(".calib.json")


def _read(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    return data.decode("utf-8"), hashlib.sha256(data).hexdigest()


def load(pack: str | Path, calib: str | Path | None) -> PackFiles:
    """Read the pack TOML and its calibration: `calib` if given, else the file beside the pack if
    there is one, else none (the compiled-in default). Raises `OSError` for a file that cannot be
    read, and `UnicodeDecodeError` for one that is not UTF-8."""
    pack = Path(pack)
    pack_toml, pack_sha = _read(pack)
    if calib is not None:
        calib_path, origin = Path(calib), "--calib"
    elif sibling(pack).is_file():
        calib_path, origin = sibling(pack), "beside the pack"
    else:
        return PackFiles(pack, pack_toml, pack_sha, None, None, None, "")
    calib_json, calib_sha = _read(calib_path)
    return PackFiles(pack, pack_toml, pack_sha, calib_path, calib_json, calib_sha, origin)


_PACK_TABLE = re.compile(r"^\[pack\][ \t]*$(.*?)(?=^\[|\Z)", re.M | re.S)
_HEARD_THRESHOLD = re.compile(r"^heard_threshold[ \t]*=[^\n]*$", re.M)


def heard_threshold(pack_toml: str) -> float:
    """The `[pack]` table's heard_threshold."""
    return float(tomllib.loads(pack_toml)["pack"]["heard_threshold"])


def with_heard_threshold(pack_toml: str, p: float) -> str:
    """`pack_toml` with the `[pack]` table's heard_threshold line replaced by `p` (ruling R134), every
    other byte kept. 0 hears every measured syllable as its most likely tone. Raises `ValueError` for
    a `p` outside [0, 1] (or not a number) and for a pack whose `[pack]` table has no such line."""
    if not (isinstance(p, (int, float)) and math.isfinite(p) and 0.0 <= p <= 1.0):
        raise ValueError(f"heard threshold must be in [0, 1], got {p}")
    table = _PACK_TABLE.search(pack_toml)
    line = _HEARD_THRESHOLD.search(pack_toml, table.start(1), table.end(1)) if table else None
    if line is None:
        raise ValueError("no heard_threshold line in the pack's [pack] table")
    return f"{pack_toml[: line.start()]}heard_threshold = {float(p)!r}{pack_toml[line.end() :]}"
