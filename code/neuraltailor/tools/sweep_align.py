"""Sweep cross-dataset alignment transforms for NeuralTailor on SewFactory data.

For each candidate (yaw about height axis, centroid alignment) we evaluate the official
NeuralTailor quality metrics on a small stratified subset and report panel-count accuracy.

Usage:
    python tools/sweep_align.py
"""
import json
import sys
from pathlib import Path

import torch
import torch.nn as nn
import yaml

sys.path.insert(0, "nn")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sewformer" / "SewFactory" / "packages"))

import nets  # noqa: E402
from data.datasets import Garment3DPatternFullDataset  # noqa: E402
from data.wrapper import DatasetWrapper  # noqa: E402
from metrics.eval_utils import eval_metrics  # noqa: E402

VIEW = "D:/nt_view_smoke"
KEYS = ["num_panels_accuracy", "num_edges_accuracy", "panel_shape_l2",
        "rotation_l2", "translation_l2", "corr_panel_shape_l2"]

CANDIDATES = []
for yaw in (0, 90, 180, 270):
    for xz in ("centroid", "bbox"):
        CANDIDATES.append({"yaw_deg": yaw, "align_shift": False, "center_points": False,
                           "canonical_align": True, "canonical_xz": xz})


def build_cfg(full, meta, cand):
    cfg = dict(full["dataset"])
    cfg["data_folders"] = sorted(meta["types"])
    cfg["unseen_data_folders"] = []
    cfg["max_datapoints_per_type"] = 4
    cfg["obj_filetag"] = "sim"
    cfg["center_points"] = True
    cfg.update(cand)
    return cfg


def main():
    full = yaml.safe_load(open("models/att/att.yaml", encoding="utf-8"))
    meta = json.load(open(f"{VIEW}/view_meta.json"))

    # build a template dataset to obtain shape stats for the model
    ds0 = Garment3DPatternFullDataset(Path(VIEW), build_cfg(full, meta, CANDIDATES[0]), gt_caching=False)
    model = getattr(nets, full["NN"]["model"])(ds0.config, full["NN"], full["NN"]["loss"])
    model = nn.DataParallel(model, device_ids=["cuda:0"])
    sd = torch.load(full["NN"]["pre-trained"], map_location="cuda:0", weights_only=False)["model_state_dict"]
    model.load_state_dict(sd)
    model.eval()

    rows = []
    for cand in CANDIDATES:
        cfg = build_cfg(full, meta, cand)
        ds = Garment3DPatternFullDataset(Path(VIEW), cfg, gt_caching=False)
        m = eval_metrics(model, DatasetWrapper(ds, batch_size=8), "full")
        row = {k: (float(m[k]) if m.get(k) is not None else None) for k in KEYS}
        row.update(cand)
        row["n"] = len(ds)
        rows.append(row)
        print(f"yaw={cand['yaw_deg']:3d} align={str(cand['align_shift']):5s} center={cand.get('center_points', True)!s:5s} "
              f"| panels={row['num_panels_accuracy']:.3f} edges={row['num_edges_accuracy']:.3f} "
              f"shape={row['panel_shape_l2']:.3f} rot={row['rotation_l2']:.3f} trans={row['translation_l2']:.3f}")
        sys.stdout.flush()

    out = Path("outputs_nt_sweep.json")
    out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print("saved ->", out)


if __name__ == "__main__":
    main()
