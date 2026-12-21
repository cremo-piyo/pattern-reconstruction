"""Standalone evaluation entry for Sewformer on the SewFactory dataset.

Why this exists
---------------
The official entry (`train.py -t`) depends on:
  * `dist.init_process_group(backend='nccl')`  -> nccl is not available on Windows
  * a leftover `pdb.set_trace()` on line 50     -> blocks execution
  * wandb run artifacts                          -> requires an online run

None of that touches the actual metric computation. This script reuses the *official*
pieces verbatim -- `data.GarmentDetrDataset`, `models.build_model` and
`metrics.eval_detr_metrics` -- so the resulting numbers are directly comparable to the
paper / to a reproduction on a machine where train.py does work.

Usage:
    python tools/eval_sewfactory.py -c configs/test.yaml -s data_configs/eval_split.json --batch-size 4
"""
import argparse
import json
import os
import sys

import numpy as np
import torch
import torch.nn as nn
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SEWFORMER_ROOT = os.path.dirname(HERE)
sys.path.insert(0, SEWFORMER_ROOT)
sys.path.insert(0, os.path.join(os.path.dirname(SEWFORMER_ROOT), "SewFactory", "packages"))


def to_jsonable(value):
    if isinstance(value, torch.Tensor):
        value = value.detach().cpu().numpy()
    if isinstance(value, np.ndarray):
        return value.tolist() if value.ndim else float(value)
    if isinstance(value, (np.floating, np.integer)):
        return float(value)
    if isinstance(value, list):
        return [to_jsonable(v) for v in value]
    return value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', '-c', default='configs/test.yaml')
    parser.add_argument('--split', '-s', default='data_configs/eval_split.json',
                        help='fixed split file; keeps the evaluation set identical across runs')
    parser.add_argument('--batch-size', type=int, default=4)
    parser.add_argument('--section', default='test')
    parser.add_argument('--out', default=None, help='optional json path for the metrics')
    args = parser.parse_args()

    os.chdir(SEWFORMER_ROOT)

    import customconfig
    import data
    import models
    from metrics.eval_detr_metrics import eval_detr_metrics

    config = yaml.safe_load(open(args.config))
    system_info = customconfig.Properties('./system.json')

    print('=' * 70)
    print('datasets_path :', system_info['datasets_path'])
    print('sim_root      :', system_info['sim_root'])
    print('pre-trained   :', config['NN']['pre-trained'])
    print('=' * 70)

    data_class = getattr(data, config['dataset']['class'])
    dataset = data_class(system_info['datasets_path'], system_info['sim_root'],
                         config['dataset'], gt_caching=True, feature_caching=False)
    print('GarmentDetrDataset::total datapoints =', len(dataset))
    if len(dataset) == 0:
        raise RuntimeError('dataset is empty -- check datasets_path / sim_root / renders layout')

    wrapper = data.RealisticDatasetDetrWrapper(dataset, batch_size=args.batch_size)
    split_info = {'filename': args.split} if args.split and os.path.exists(args.split) else {}
    if not split_info:
        print(f'WARNING: split file {args.split} not found, falling back to generated split (non-reproducible)')
    wrapper.load_split(split_info)

    # The official Trainer calls standardize_data() before evaluation; without it the
    # ground truth stays in raw units while the predictions are un-standardised by the
    # metric, which inflates every L2 value by orders of magnitude.
    wrapper.standardize_data()

    n_eval = len(wrapper.test) if wrapper.test is not None else 0
    print(f'GarmentDetrWrapper::evaluating {n_eval} datapoints on section "{args.section}"')
    if n_eval == 0:
        raise RuntimeError('nothing to evaluate -- the split produced an empty test set')

    model, criterion = models.build_model(config)
    device = 'cuda:0' if torch.cuda.is_available() else 'cpu'
    model = nn.DataParallel(model, device_ids=[device])
    state = torch.load(config['NN']['pre-trained'], map_location=device, weights_only=False)
    model.load_state_dict(state['model_state_dict'])
    print('loaded checkpoint:', config['NN']['pre-trained'])

    result = eval_detr_metrics(model, criterion, wrapper, 0, args.section)
    if isinstance(result, tuple):
        metrics, score_dict, best_score_dict = (list(result) + [{}, {}, {}])[:3]
    else:
        metrics, score_dict, best_score_dict = result, {}, {}

    metrics = {k: to_jsonable(v) for k, v in metrics.items()}
    print('\n' + '=' * 70)
    print('EVALUATION RESULT')
    print('=' * 70)
    for key in sorted(metrics):
        print(f'  {key:32s} {metrics[key]}')
    if score_dict:
        print('  score_dict:', to_jsonable(score_dict))
    if best_score_dict:
        print('  best_score_dict:', to_jsonable(best_score_dict))

    if args.out:
        os.makedirs(os.path.dirname(args.out) or '.', exist_ok=True)
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump({'n_datapoints': n_eval,
                       'metrics': metrics,
                       'score_dict': to_jsonable(score_dict),
                       'best_score_dict': to_jsonable(best_score_dict)}, f, indent=2)
        print('saved ->', args.out)


if __name__ == '__main__':
    main()
