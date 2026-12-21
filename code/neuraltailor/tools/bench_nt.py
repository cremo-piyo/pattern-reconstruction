"""Efficiency benchmark for NeuralTailor (parameters, checkpoint size, inference latency).

Only the network forward pass of the official model (`models/att/att.yaml`) is timed on
the local GPU (RTX 5060 Ti 16 GB, fp32), in eval mode, with CUDA events.  Input samples
come from a small SewFactory view (same preprocessing as the zero-shot evaluation).

Usage:
    python tools/bench_nt.py --view D:/nt_view_smoke --per-type 8 --out outputs/bench_nt.json
"""
import argparse
import json
import sys
import time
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


def bench_forward(model, features, n_warmup=5, n_iters=50):
    device = features.device
    with torch.no_grad():
        for _ in range(n_warmup):
            model(features)
        torch.cuda.synchronize()
        gpu_times, wall_times = [], []
        for _ in range(n_iters):
            ev0, ev1 = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
            t0 = time.perf_counter()
            ev0.record()
            model(features)
            ev1.record()
            torch.cuda.synchronize()
            wall_times.append(time.perf_counter() - t0)
            gpu_times.append(ev0.elapsed_time(ev1) / 1000.0)
    gpu_times = np.array(gpu_times) * 1000.0
    wall_times = np.array(wall_times) * 1000.0
    b = features.shape[0]
    return {
        'batch_size': int(b),
        'ms_per_batch_gpu_median': float(np.median(gpu_times)),
        'ms_per_batch_gpu_mean': float(gpu_times.mean()),
        'ms_per_sample_gpu_median': float(np.median(gpu_times) / b),
        'ms_per_batch_wall_median': float(np.median(wall_times)),
        'ms_per_sample_wall_median': float(np.median(wall_times) / b),
        'n_iters': n_iters,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--view", default="D:/nt_view_smoke")
    ap.add_argument("--per-type", type=int, default=8)
    ap.add_argument("--out", default="outputs/bench_nt.json")
    args = ap.parse_args()

    full = yaml.safe_load(open("models/att/att.yaml", encoding="utf-8"))
    meta = json.load(open(f"{args.view}/view_meta.json"))
    types = sorted(meta["types"])
    cfg = dict(full["dataset"])
    cfg["data_folders"] = types
    cfg["unseen_data_folders"] = []
    cfg["max_datapoints_per_type"] = args.per_type
    cfg["obj_filetag"] = "sim"
    cfg["center_points"] = False
    cfg["canonical_align"] = True
    cfg["canonical_xz"] = "centroid"
    cfg["yaw_deg"] = 270
    cfg["canonical_y"] = 100.0

    ds = Garment3DPatternFullDataset(Path(args.view), cfg, gt_caching=False)
    model = getattr(nets, full["NN"]["model"])(ds.config, full["NN"], full["NN"]["loss"])
    model = nn.DataParallel(model, device_ids=["cuda:0"])
    ckpt = full["NN"]["pre-trained"]
    sd = torch.load(ckpt, map_location="cuda:0", weights_only=False)["model_state_dict"]
    model.load_state_dict(sd)
    model.eval()
    net = model.module
    n_params = sum(p.numel() for p in net.parameters())
    n_trainable = sum(p.numel() for p in net.parameters() if p.requires_grad)
    import os
    ckpt_bytes = os.path.getsize(ckpt)

    loader = DatasetWrapper(ds, batch_size=8).get_loader("full")
    batch = next(iter(loader))
    features = batch["features"].to("cuda:0")
    print("features tensor:", tuple(features.shape), features.dtype)
    n_pts = features.shape[1]

    res1 = bench_forward(model, features[:1], n_iters=50)
    torch.cuda.reset_peak_memory_stats()
    res8 = bench_forward(model, features[:8], n_iters=50)
    peak8 = torch.cuda.max_memory_allocated() / 1024 ** 2

    out = {
        "model": "NeuralTailor (GarmentSegmentPattern3D, att)",
        "params_total": n_params,
        "params_trainable": n_trainable,
        "params_million": n_params / 1e6,
        "checkpoint_file_MB": ckpt_bytes / 1024 ** 2,
        "input": f"{n_pts}-point 3D point cloud sampled from the garment mesh",
        "dtype": "fp32",
        "device": torch.cuda.get_device_name(0),
        "torch": torch.__version__,
        "batch1": res1,
        "batch8": res8,
        "peak_gpu_mem_MB_batch8": peak8,
    }
    json.dump(out, open(args.out, "w"), indent=2)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
