"""Build a fixed data_split.json for evaluation-only runs.

Why: the official pipeline downloads data_split.json from wandb. Offline (and with no
run_id) the split falls back to `int(time.time())` as the random seed, so every run
evaluates a different subset -> numbers are not reproducible and not comparable across
the three methods.

This script walks the local SewFactory root, and writes every datapoint to "test"
(train/validation left empty). Use it when the downloaded subset IS the evaluation set.

Usage:
    python tools/make_eval_split.py --config configs/test.yaml --out data_configs/eval_split.json
"""
import argparse
import json
import os
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(os.path.dirname(ROOT), "SewFactory", "packages"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', '-c', default='configs/test.yaml')
    parser.add_argument('--out', default='data_configs/eval_split.json')
    parser.add_argument('--train-per-type', type=int, default=0,
                        help='optional: move N garments into train so they are excluded from test')
    parser.add_argument('--limit-per-type', type=int, default=0,
                        help='optional: keep at most N garments per garment type (smoke-test subset)')
    args = parser.parse_args()

    import customconfig
    import data

    config = yaml.safe_load(open(args.config))
    system_info = customconfig.Properties('./system.json')

    data_class = getattr(data, config['dataset']['class'])
    dataset = data_class(system_info['datasets_path'], system_info['sim_root'],
                         config['dataset'], gt_caching=False, feature_caching=False)
    print('GarmentDetrDataset::total datapoints =', len(dataset))

    test_names = list(dataset.datapoints_names)

    if args.limit_per_type:
        kept_folders, per_type = set(), {}
        for name in test_names:
            folder = os.path.dirname(name[-1])
            gtype = os.path.basename(folder).split('_')[0]
            if folder not in kept_folders:
                if per_type.get(gtype, 0) >= args.limit_per_type:
                    continue
                per_type[gtype] = per_type.get(gtype, 0) + 1
                kept_folders.add(folder)
        test_names = [n for n in test_names if os.path.dirname(n[-1]) in kept_folders]
        print('per-type cap applied ->', dict(sorted(per_type.items())))

    train_names = []
    if args.train_per_type:
        seen, keep_train = {}, set()
        for name in test_names:
            folder = os.path.dirname(name[-1])
            seen.setdefault(folder, 0)
            if seen[folder] < args.train_per_type:
                seen[folder] += 1
                keep_train.add(name)
        train_names = [n for n in test_names if n in keep_train]
        test_names = [n for n in test_names if n not in keep_train]

    split = {
        "train": [list(n) for n in train_names],
        "validation": [],
        "test": [list(n) for n in test_names],
    }

    os.makedirs(os.path.dirname(args.out) or '.', exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(split, f, indent=2)

    folders = {os.path.dirname(n[-1]) for n in test_names}
    print(f'split written -> {args.out}')
    print(f'  garments: {len(folders)} | train datapoints: {len(train_names)} | test datapoints: {len(test_names)}')


if __name__ == '__main__':
    main()
