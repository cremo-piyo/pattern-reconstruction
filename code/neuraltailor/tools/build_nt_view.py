"""Build a NeuralTailor-compatible dataset view from the SewFactory extraction.

NeuralTailor expects, per datapoint folder:
    <root>/<data_folder>/<garment>/<garment>_sim.obj
    <root>/<data_folder>/<garment>/<garment>_specification.json
    <root>/<data_folder>/<garment>/<garment>_sim_segmentation.txt

SewFactory stores the same content as:
    <src>/<folder>/objects/<garment>_<garment>_{0,-50}.obj
    <src>/<folder>/static/<garment>_specification.json
    <src>/<folder>/static/<garment>_<garment>_segmentation.txt

Garments are created with hard links, so the view costs no extra disk space.
Combination folders (tee + pants) contribute one datapoint per garment, because
SewFactory keeps a separate specification per garment.

Usage:
    python tools/build_nt_view.py --src D:/sewfactory/data --dst D:/nt_view
    python tools/build_nt_view.py --limit-per-type 20      # quick smoke build
"""
import argparse
import json
import os
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path

ID_RE = re.compile(r"_[A-Z0-9]{10}$")


def garment_family(name: str) -> str:
    return ID_RE.sub("", name)


def link(src: Path, dst: Path):
    if dst.exists():
        return "exists"
    try:
        os.link(src, dst)
        return "link"
    except OSError:
        shutil.copy2(src, dst)
        return "copy"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="D:/sewfactory/data")
    ap.add_argument("--dst", default="D:/nt_view")
    ap.add_argument("--variant", default="_0", help="which drape variant to use (_0 or _-50)")
    ap.add_argument("--limit-per-type", type=int, default=0, help="0 = all")
    args = ap.parse_args()

    src = Path(args.src)
    dst = Path(args.dst)
    dst.mkdir(parents=True, exist_ok=True)

    # collect (garment, folder) from every specification file
    items = []
    for folder in sorted(p for p in src.iterdir() if p.is_dir()):
        static = folder / "static"
        if not static.is_dir():
            continue
        for spec in static.glob("*_specification.json"):
            garment = spec.name[: -len("_specification.json")]
            items.append((garment_family(garment), garment, folder))

    print(f"found {len(items)} garment datapoints in {src}")

    by_type = defaultdict(list)
    for fam, garment, folder in items:
        by_type[fam].append((garment, folder))

    stats = Counter()
    types_done = {}
    for fam in sorted(by_type):
        entries = sorted(by_type[fam])
        if args.limit_per_type:
            entries = entries[: args.limit_per_type]
        types_done[fam] = len(entries)

        for garment, folder in entries:
            out = dst / fam / garment
            out.mkdir(parents=True, exist_ok=True)

            obj = folder / "objects" / f"{garment}_{garment}{args.variant}.obj"
            if not obj.exists():
                alt = folder / "objects" / f"{garment}_{garment}_-50.obj"
                obj = alt if alt.exists() else None
            spec = folder / "static" / f"{garment}_specification.json"
            seg = folder / "static" / f"{garment}_{garment}_segmentation.txt"

            if not obj or not obj.exists() or not spec.exists():
                stats["missing"] += 1
                continue

            stats[link(obj, out / f"{garment}_sim.obj")] += 1
            stats[link(spec, out / f"{garment}_specification.json")] += 1
            if seg.exists():
                stats[link(seg, out / f"{garment}_sim_segmentation.txt")] += 1
            else:
                stats["no_segmentation"] += 1

    print("link stats:", dict(stats))
    print("types:")
    for fam, n in types_done.items():
        print(f"  {fam:32s} {n}")

    meta = {
        "source": str(src),
        "variant": args.variant,
        "types": types_done,
        "total_datapoints": sum(types_done.values()),
    }
    (dst / "view_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print("view meta ->", dst / "view_meta.json")
    print("TOTAL datapoints:", meta["total_datapoints"])


if __name__ == "__main__":
    main()
