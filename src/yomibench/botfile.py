"""A bot file: one .npz holding a bot's nets, the one file an Arena entry is.

    python -m yomibench.botfile pack --value value.npz --policy policy.npz --out my-bot-1.npz
    python -m yomibench.botfile split my-bot-1.npz --into DIR      # back to DIR/value.npz and DIR/policy.npz

Every array of the value net is stored as `value.NAME` (its metadata as `value.meta`), every array of the policy net as
`policy.NAME`, and `meta` says what the file holds: {"format": "yomibench-bot", "version": 1, "nets": ["value",
"policy"]}. Packing and splitting copy the arrays' bytes as they are (zip entries, never loaded), so a split gives back
the same nets, array for array. Arrays only: it loads with `allow_pickle=False` like any net.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

FORMAT = "yomibench-bot"
VERSION = 1
NETS = ("value", "policy")


def header() -> dict:
    return {"format": FORMAT, "version": VERSION, "nets": list(NETS)}


def _meta_entry(text: str) -> bytes:
    import io

    import numpy as np

    buf = io.BytesIO()
    np.save(buf, np.array(text), allow_pickle=False)
    return buf.getvalue()


def _zip_info(name: str) -> zipfile.ZipInfo:
    """Deterministic zip entry header (fixed timestamp, OS, mode, uncompressed) so pack/split hashes are reproducible
    across operating systems."""
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_STORED
    info.create_system = 3
    info.external_attr = 0o600 << 16
    return info


def pack(value: Path, policy: Path, out: Path) -> Path:
    """One bot file from a value net and a policy net."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.writestr(_zip_info("meta.npy"), _meta_entry(json.dumps(header())))
        for kind, path in (("value", value), ("policy", policy)):
            with zipfile.ZipFile(path) as src:
                for info in src.infolist():
                    if not info.filename.endswith(".npy") or "/" in info.filename:
                        raise ValueError(f"{path}: {info.filename!r} isn't a top-level .npy array")
                    z.writestr(_zip_info(f"{kind}.{info.filename}"), src.read(info))
    return out


def read_header(path: Path) -> dict | None:
    """The bot file's `meta`, or None when it isn't a bot file."""
    import numpy as np

    try:
        with np.load(path, allow_pickle=False) as z:
            if "meta" not in z.files:
                return None
            meta = json.loads(str(z["meta"]))
    except Exception:
        return None
    return meta if isinstance(meta, dict) and meta.get("format") == FORMAT else None


def split(path: Path, into: Path) -> dict[str, Path]:
    """The bot file's nets as separate .npz files in `into`: {"value": .../value.npz, "policy": .../policy.npz}."""
    meta = read_header(path)
    if meta is None:
        raise ValueError("not a bot file: its meta isn't {\"format\": \"yomibench-bot\", ...}")
    if meta.get("version") != VERSION or meta.get("nets") != list(NETS):
        raise ValueError(f"bot file version {meta.get('version')!r} with nets {meta.get('nets')!r}; this code reads "
                         f"version {VERSION} with {list(NETS)}")
    into.mkdir(parents=True, exist_ok=True)
    outs = {k: into / f"{k}.npz" for k in NETS}
    with zipfile.ZipFile(path) as z:
        names = [i.filename for i in z.infolist()]
        extra = [n for n in names if n != "meta.npy" and not any(n.startswith(f"{k}.") for k in NETS)]
        if extra:
            raise ValueError(f"unexpected arrays in the bot file: {', '.join(repr(n) for n in extra[:3])}")
        for k, out in outs.items():
            mine = [i for i in z.infolist() if i.filename.startswith(f"{k}.")]
            if not any(i.filename == f"{k}.meta.npy" for i in mine):
                raise ValueError(f"the bot file has no {k} net (no {k}.meta)")
            with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as dst:
                for i in mine:
                    dst.writestr(_zip_info(i.filename[len(k) + 1:]), z.read(i))
    return outs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="yomibench.botfile", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack", help="one bot file from a value net and a policy net")
    p.add_argument("--value", type=Path, required=True)
    p.add_argument("--policy", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("split", help="a bot file's nets as separate files")
    s.add_argument("bot", type=Path)
    s.add_argument("--into", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "pack":
        print(pack(a.value, a.policy, a.out))
    else:
        for k, v in split(a.bot, a.into).items():
            print(k, v)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
