"""Serialise a few NeuralTailor zero-shot predictions on SewFactory for the qualitative figure.

For selected datapoints the predicted pattern is converted back to a pattern specification
(2D panel outlines in cm) and stored next to a manifest that points to the ground-truth
specification and to the original SewFactory render.

Usage:
    python tools/qual_nt.py --view D:/nt_view_smoke --per-type 8 --out-dir outputs/qual_nt
"""
import argparse
import json
import os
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

SELECT = {
    # type -> datapoint indices inside the (sorted) per-type subset
    "pants_straight_sides": [0, 3],
    "dress_sleeveless": [0, 2],
    "tee": [0, 2],
    "jumpsuit_sleeveless": [0, 2],
    "skirt_4_panels": [0],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--view", default="D:/nt_view_smoke")
    ap.add_argument("--per-type", type=int, default=8)
    ap.add_argument("--out-dir", default="outputs/qual_nt")
    args = ap.parse_args()

    full = yaml.safe_load(open("models/att/att.yaml", encoding="utf-8"))
    meta = json.load(open(f"{args.view}/view_meta.json"))
    types = sorted(meta["types"])
    src = meta["source"]

    base = dict(full["dataset"])
    base.update(data_folders=types, unseen_data_folders=[], max_datapoints_per_type=args.per_type,
                obj_filetag="sim", center_points=False, canonical_align=True, canonical_xz="centroid",
                yaw_deg=270, canonical_y=100.0)

    ds0 = Garment3DPatternFullDataset(Path(args.view), base, gt_caching=False)
    model = getattr(nets, full["NN"]["model"])(ds0.config, full["NN"], full["NN"]["loss"])
    model = nn.DataParallel(model, device_ids=["cuda:0"])
    sd = torch.load(full["NN"]["pre-trained"], map_location="cuda:0", weights_only=False)["model_state_dict"]
    model.load_state_dict(sd)
    model.eval()

    os.makedirs(args.out_dir, exist_ok=True)
    manifest = []
    for t, idxs in SELECT.items():
        cfg = dict(base)
        cfg["data_folders"] = [t]
        ds = Garment3DPatternFullDataset(Path(args.view), cfg, gt_caching=False)
        wrapper = DatasetWrapper(ds, batch_size=2)
        loader = wrapper.get_loader("full")
        names = ds.datapoints_names
        for bi, batch in enumerate(loader):
            feats = batch["features"].to("cuda:0")
            with torch.no_grad():
                out = model(feats)
            b = feats.shape[0]
            for i in range(b):
                gi = bi * 2 + i
                if gi >= len(names) or gi not in idxs:
                    continue
                dname = names[gi]  # '<garment>/<garment>'
                garment = dname.split("/")[0]
                pred = {k: v[i] for k, v in out.items() if isinstance(v, torch.Tensor) and v.shape[0] == b}
                # unstandardise locally (mirrors dataset._pred_to_pattern without relying on stitch tags)
                shifts = ds.config["standardize"]["gt_shift"]
                scales = ds.config["standardize"]["gt_scale"]
                raw = {}
                for k in shifts:
                    if k == "stitch_tags":
                        continue
                    raw[k] = pred[k].cpu().numpy() * scales[k] + shifts[k]
                from data.pattern_converter import NNSewingPattern
                pattern = NNSewingPattern(view_ids=False)
                pattern.name = garment
                try:
                    pattern.pattern_from_tensors(raw["outlines"], panel_rotations=raw["rotations"],
                                                 panel_translations=raw["translations"], stitches=None, padded=True)
                except Exception as exc:  # noqa: BLE001
                    print("pattern_from_tensors failed:", garment, exc)
                    continue
                sub = os.path.join(args.out_dir, t, garment)
                os.makedirs(sub, exist_ok=True)
                final_dir = pattern.serialize(sub, to_subfolder=True, tag="_pred")
                pred_json = None
                for fn in os.listdir(final_dir):
                    if fn.endswith("specification.json"):
                        pred_json = os.path.join(final_dir, fn).replace("\\", "/")
                gt_specs = [f for f in os.listdir(os.path.join(args.view, dname)) if f.endswith("specification.json")]
                gt_json = os.path.join(args.view, dname, gt_specs[0]).replace("\\", "/") if gt_specs else None
                gt_folder = os.path.join(src, garment)
                renders = []
                rdir = os.path.join(gt_folder, "renders")
                if os.path.isdir(rdir):
                    renders = sorted(f for f in os.listdir(rdir) if f.endswith(".png"))
                rec = {
                    "type": t, "garment": garment, "datapoint": dname,
                    "gt_spec": gt_json, "pred_spec": pred_json,
                    "n_panels_pred": len(pattern.pattern.get("panels", {})),
                    "render_dir": rdir if renders else None,
                    "renders": renders[:3],
                }
                manifest.append(rec)
                json.dump(manifest, open(os.path.join(args.out_dir, "manifest.json"), "w"), indent=2)
                print("saved", t, garment, rec["n_panels_pred"])
    print("done", len(manifest))


if __name__ == "__main__":
    main()
