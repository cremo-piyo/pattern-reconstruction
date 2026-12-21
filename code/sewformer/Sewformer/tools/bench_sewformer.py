"""Efficiency benchmark for Sewformer (parameters, checkpoint size, inference latency).

Measures only the network forward pass of the official test configuration on the
local GPU (RTX 5060 Ti 16 GB, fp32), in eval mode, with CUDA events.

Usage:
    python tools/bench_sewformer.py --out outputs/bench_sewformer.json
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import torch
import torch.nn as nn
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SEWFORMER_ROOT = os.path.dirname(HERE)
sys.path.insert(0, SEWFORMER_ROOT)
sys.path.insert(0, os.path.join(os.path.dirname(SEWFORMER_ROOT), "SewFactory", "packages"))


def bench_forward(model, images, n_warmup=5, n_iters=30):
    device = images.device
    with torch.no_grad():
        for _ in range(n_warmup):
            model(images)
        torch.cuda.synchronize()
        gpu_times, wall_times = [], []
        for _ in range(n_iters):
            ev0, ev1 = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
            t0 = time.perf_counter()
            ev0.record()
            model(images)
            ev1.record()
            torch.cuda.synchronize()
            wall_times.append(time.perf_counter() - t0)
            gpu_times.append(ev0.elapsed_time(ev1) / 1000.0)
    gpu_times = np.array(gpu_times) * 1000.0
    wall_times = np.array(wall_times) * 1000.0
    return {
        'batch_size': int(images.shape[0]),
        'ms_per_batch_gpu_median': float(np.median(gpu_times)),
        'ms_per_batch_gpu_mean': float(gpu_times.mean()),
        'ms_per_sample_gpu_median': float(np.median(gpu_times) / images.shape[0]),
        'ms_per_batch_wall_median': float(np.median(wall_times)),
        'ms_per_sample_wall_median': float(np.median(wall_times) / images.shape[0]),
        'n_iters': n_iters,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', '-c', default='configs/test.yaml')
    parser.add_argument('--split', '-s', default='data_configs/eval_split_smoke.json')
    parser.add_argument('--out', default='outputs/bench_sewformer.json')
    args = parser.parse_args()
    os.chdir(SEWFORMER_ROOT)

    import customconfig
    import data
    import models

    config = yaml.safe_load(open(args.config))
    system_info = customconfig.Properties('./system.json')
    device = 'cuda:0'

    data_class = getattr(data, config['dataset']['class'])
    dataset = data_class(system_info['datasets_path'], system_info['sim_root'],
                         config['dataset'], gt_caching=False, feature_caching=False)
    wrapper = data.RealisticDatasetDetrWrapper(dataset, batch_size=8)
    wrapper.load_split({'filename': args.split})
    wrapper.standardize_data()

    model, criterion = models.build_model(config)
    model = nn.DataParallel(model, device_ids=[device])
    state = torch.load(config['NN']['pre-trained'], map_location=device, weights_only=False)
    model.load_state_dict(state['model_state_dict'])
    model.eval()
    net = model.module
    n_params = sum(p.numel() for p in net.parameters())
    n_trainable = sum(p.numel() for p in net.parameters() if p.requires_grad)
    ckpt_bytes = os.path.getsize(config['NN']['pre-trained'])

    loader = wrapper.get_loader('test')
    batch = next(iter(loader))
    images = batch['image'].to(device)
    print('input tensor:', tuple(images.shape), images.dtype, 'image size:', config['dataset'].get('img_size'))

    torch.cuda.reset_peak_memory_stats()
    res1 = bench_forward(model, images[:1], n_iters=30)
    torch.cuda.reset_peak_memory_stats()
    res8 = bench_forward(model, images[:8], n_iters=30)
    peak8 = torch.cuda.max_memory_allocated() / 1024 ** 2

    out = {
        'model': 'Sewformer (DETR-style 2D)',
        'params_total': n_params,
        'params_trainable': n_trainable,
        'params_million': n_params / 1e6,
        'checkpoint_file_MB': ckpt_bytes / 1024 ** 2,
        'input': f"single RGB render {config['dataset'].get('img_size')}x{config['dataset'].get('img_size')} (resized per config)",
        'dtype': 'fp32',
        'device': torch.cuda.get_device_name(0),
        'torch': torch.__version__,
        'batch1': res1,
        'batch8': res8,
        'peak_gpu_mem_MB_batch8': peak8,
    }
    json.dump(out, open(args.out, 'w'), indent=2)
    print(json.dumps(out, indent=2))


if __name__ == '__main__':
    main()
