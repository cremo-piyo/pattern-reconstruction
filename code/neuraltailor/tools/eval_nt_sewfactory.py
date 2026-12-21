"""Cross-dataset evaluation of NeuralTailor on SewFactory meshes (per garment type).

Usage:
    python tools/eval_nt_sewfactory.py --view D:/nt_view_smoke --out outputs/nt_smoke.json
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import yaml

sys.path.insert(0, "nn")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sewformer" / "SewFactory" / "packages"))

import nets  # noqa: E402
from data.datasets import Garment3DPatternFullDataset  # noqa: E402
from data.wrapper import DatasetWrapper  # noqa: E402
from metrics.eval_utils import eval_metrics  # noqa: E402

KEYS = ["num_panels_accuracy", "num_edges_accuracy", "panel_shape_l2",
        "rotation_l2", "translation_l2", "corr_num_edges_accuracy",
        "corr_panel_shape_l2"]


def base_cfg(full, types, per_type, align):
    cfg = dict(full["dataset"])
    cfg["data_folders"] = types
    cfg["unseen_data_folders"] = []
    cfg["max_datapoints_per_type"] = per_type
    cfg["obj_filetag"] = "sim"
    cfg["center_points"] = False
    cfg["canonical_align"] = True
    cfg["canonical_xz"] = align.get("canonical_xz", "centroid")
    cfg["yaw_deg"] = align.get("yaw_deg", 270)
    cfg["canonical_y"] = align.get("canonical_y", 100.0)
    return cfg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--view", default="D:/nt_view_smoke")
    ap.add_argument("--per-type", type=int, default=8)
    ap.add_argument("--yaw", type=int, default=270)
    ap.add_argument("--y0", type=float, default=100.0)
    ap.add_argument("--out", default="outputs/nt_eval.json")
    args = ap.parse_args()

    full = yaml.safe_load(open("models/att/att.yaml", encoding="utf-8"))
    meta = json.load(open(f"{args.view}/view_meta.json"))
    types = sorted(meta["types"])
    align = {"yaw_deg": args.yaw, "canonical_y": args.y0}

    ds0 = Garment3DPatternFullDataset(Path(args.view), base_cfg(full, types, 1, align), gt_caching=False)
    model = getattr(nets, full["NN"]["model"])(ds0.config, full["NN"], full["NN"]["loss"])
    model = nn.DataParallel(model, device_ids=["cuda:0"])
    sd = torch.load(full["NN"]["pre-trained"], map_location="cuda:0", weights_only=False)["model_state_dict"]
    model.load_state_dict(sd)
    model.eval()

    per_type, all_rows = {}, []
    for t in types:
        cfg = base_cfg(full, [t], args.per_type, align)
        ds = Garment3DPatternFullDataset(Path(args.view), cfg, gt_caching=False)
        m = eval_metrics(model, DatasetWrapper(ds, batch_size=8), "full")
        row = {k: (float(m[k]) if m.get(k) is not None else None) for k in KEYS}
        row["n"] = len(ds)
        per_type[t] = row
        all_rows.append(row)
        print(f"{t:24s} n={len(ds):3d} | panels={row['num_panels_accuracy']:.3f} edges={row['num_edges_accuracy']:.3f} "
              f"shape={row['panel_shape_l2']:.2f} rot={row['rotation_l2']:.3f} trans={row['translation_l2']:.2f}")
        sys.stdout.flush()

    # sample-weighted mean (same as evaluating all datapoints together, weights by n)
    total = sum(r["n"] for r in all_rows)
    overall = {k: float(sum(r[k] * r["n"] for r in all_rows) / total) for k in KEYS}
    print("\nOVERALL (sample-weighted):")
    for k in KEYS:
        print(f"  {k:26s} {overall[k]:.4f}")

    out = {"view": args.view, "yaw": args.yaw, "y0": args.y0, "n_total": total,
           "per_type": per_type, "overall": overall}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("saved ->", args.out)


if __name__ == "__main__":
    main()
