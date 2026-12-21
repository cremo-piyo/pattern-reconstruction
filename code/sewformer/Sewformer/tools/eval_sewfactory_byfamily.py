"""Per-garment-family evaluation of Sewformer on the fixed evaluation split.

Why
---
The full evaluation (`eval_sewfactory.py`) only reports global averages. To explain
the single outlier of the reproduction (translation L2) and to characterise where
the model is weak, the same official loop is run family by family on the *same*
fixed split, and predictions for a few selected renders are serialised for the
qualitative figure.

Implementation notes
--------------------
* Metric aggregation is a verbatim copy of
  `metrics.eval_detr_metrics._eval_detr_metrics_per_loader`: scalar values are
  appended once per batch, list values are extended.  Per family we keep
  sum & count for every key, so the global mean can be reconstructed exactly
  as sum_family(sum) / sum_family(count) (checked against eval_full_v2.json).
* Families are evaluated one at a time (the loader only sees that family's
  datapoints). Because 48 renders per garment and batch size 8 keep batches
  aligned inside one garment, batches never mix families.
* Progress is checkpointed after every family.

Usage
-----
    python tools/eval_sewfactory_byfamily.py \
        --split data_configs/eval_split_full.json \
        --out outputs/eval_full_v2_byfamily.json \
        --qual-out outputs/qual --qual-per-family 3
"""
import argparse
import json
import os
import re
import shutil
import sys
import time
from collections import defaultdict

import numpy as np
import torch
import torch.nn as nn
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SEWFORMER_ROOT = os.path.dirname(HERE)
sys.path.insert(0, SEWFORMER_ROOT)
sys.path.insert(0, os.path.join(os.path.dirname(SEWFORMER_ROOT), "SewFactory", "packages"))

CODE = r"[A-Z0-9]{10}"


def family_of_folder(folder):
    """Map a dataset folder name to a garment family label."""
    m = re.match(r"^(tee(?:_sleeveless)?)_" + CODE + r"_(.+?)_" + CODE + r"$", folder)
    if m:
        bottom = re.sub(r"^skirt_\d+_panels$", "skirt", m.group(2))
        return m.group(1) + " + " + bottom
    m = re.match(r"^(.+?)_" + CODE + r"$", folder)
    return m.group(1) if m else folder


def folder_of_path(path):
    p = path.replace("\\", "/")
    if "/renders/" in p:
        return p.split("/renders/")[0].rstrip("/").split("/")[-1]
    return os.path.basename(os.path.dirname(os.path.dirname(p)))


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
    parser.add_argument('--split', '-s', default='data_configs/eval_split_full.json')
    parser.add_argument('--batch-size', type=int, default=8)
    parser.add_argument('--out', default='outputs/eval_full_v2_byfamily.json')
    parser.add_argument('--qual-out', default='outputs/qual')
    parser.add_argument('--qual-per-family', type=int, default=3,
                        help='garments per family whose prediction is serialised (0 disables)')
    parser.add_argument('--limit-garments-per-family', type=int, default=0,
                        help='debug option: only the first N garments per family')
    parser.add_argument('--only', nargs='*', default=None, help='debug option: subset of families')
    parser.add_argument('--resume', action='store_true',
                        help='reuse families already present in --out')
    args = parser.parse_args()

    os.chdir(SEWFORMER_ROOT)

    import customconfig
    import data
    import models
    from metrics.eval_detr_metrics import InvalidPatternDefError

    config = yaml.safe_load(open(args.config))
    system_info = customconfig.Properties('./system.json')
    device = 'cuda:0' if torch.cuda.is_available() else 'cpu'

    data_class = getattr(data, config['dataset']['class'])
    dataset = data_class(system_info['datasets_path'], system_info['sim_root'],
                         config['dataset'], gt_caching=True, feature_caching=False)
    wrapper = data.RealisticDatasetDetrWrapper(dataset, batch_size=args.batch_size)

    split = json.load(open(args.split))
    by_family = defaultdict(list)
    for entry in split['test']:
        by_family[family_of_folder(folder_of_path(entry[0]))].append(entry)

    families = sorted(by_family)
    if args.only:
        families = [f for f in families if f in args.only]
    if args.limit_garments_per_family:
        trimmed = {}
        for f in families:
            kept, seen = [], set()
            for e in by_family[f]:
                g = folder_of_path(e[0])
                if g not in seen and len(seen) >= args.limit_garments_per_family:
                    break
                seen.add(g)
                kept.append(e)
            trimmed[f] = kept
        by_family = trimmed

    model, criterion = models.build_model(config)
    model = nn.DataParallel(model, device_ids=[device])
    state = torch.load(config['NN']['pre-trained'], map_location=device, weights_only=False)
    model.load_state_dict(state['model_state_dict'])
    model.eval()
    criterion.to(device).eval()
    criterion.with_quality_eval()
    dataset.set_training(False)

    # one-time normalisation: wrapper.transform list is extended once (duplicates removed internally)
    wrapper.load_split({'filename': args.split})
    wrapper.standardize_data()

    # ----- qualitative selection -----
    sel = {}  # normalised image path -> info
    if args.qual_per_family > 0:
        for f in families:
            garments = []
            for e in by_family[f]:
                g = folder_of_path(e[0])
                if g not in garments:
                    garments.append(g)
            n = len(garments)
            idxs = sorted(set([0, n // 2, n - 1]))[:args.qual_per_family] if n <= 3 else \
                sorted(set(np.linspace(0, n - 1, args.qual_per_family).round().astype(int).tolist()))
            for gi in idxs:
                g = garments[gi]
                first = next(e for e in by_family[f] if folder_of_path(e[0]) == g)
                sel[os.path.normcase(os.path.abspath(first[0]))] = {
                    'family': f, 'garment': g, 'img_fn': first[0],
                    'static_dir': first[2],
                }
        print(f'qualitative targets: {len(sel)} garments')

    results = {}
    if args.resume and os.path.exists(args.out):
        results = json.load(open(args.out)).get('families', {})
        print('resuming, already done:', list(results))

    tmp_dir = os.path.join(SEWFORMER_ROOT, 'outputs', '_tmp_splits')
    os.makedirs(tmp_dir, exist_ok=True)
    qual_dir = os.path.join(SEWFORMER_ROOT, args.qual_out)
    if args.qual_per_family > 0:
        os.makedirs(qual_dir, exist_ok=True)
    manifest = []
    manifest_path = os.path.join(qual_dir, 'manifest.json')
    if os.path.exists(manifest_path):
        manifest = json.load(open(manifest_path))

    for fam in families:
        if args.resume and fam in results:
            print(f'[skip] {fam} (already in {args.out})')
            continue
        entries = by_family[fam]
        if not entries:
            continue
        garments = {folder_of_path(e[0]) for e in entries}
        n_dp = len(entries)
        tmp_split = os.path.join(tmp_dir, re.sub(r'[^A-Za-z0-9]+', '_', fam) + '.json')
        json.dump({'train': [], 'validation': [], 'test': entries}, open(tmp_split, 'w'))

        t0 = time.time()
        wrapper.load_split({'filename': tmp_split})
        wrapper.standardize_data()
        loader = wrapper.get_loader('test')
        print(f'=== family {fam}: {len(garments)} garments, {n_dp} datapoints, {len(loader)} batches ===')
        sys.stdout.flush()

        sums, cnts = defaultdict(float), defaultdict(int)
        n_batches = 0
        t_eval = time.time()
        with torch.no_grad():
            it = iter(loader)
            while True:
                try:
                    batch = next(it)
                except StopIteration:
                    break
                except InvalidPatternDefError as e:
                    print(e)
                    continue
                images = batch['image'].to(device)
                gt = batch['ground_truth']
                img_fn = batch['img_fn']
                b = images.shape[0]
                outputs = model(images)
                full_loss, loss_dict = criterion(outputs, gt, epoch=-1)
                for key, value in loss_dict.items():
                    if value is None:
                        continue
                    v = value.detach().cpu().numpy() if isinstance(value, torch.Tensor) else value
                    if isinstance(v, list):
                        for x in v:
                            sums[key] += float(np.asarray(x).mean()) if np.ndim(x) else float(x)
                            cnts[key] += 1
                    else:
                        arr = np.asarray(v)
                        sums[key] += float(arr.mean())
                        cnts[key] += 1
                n_batches += 1
                if n_batches % 20 == 0:
                    print(f'  [{fam}] batch {n_batches}/{len(loader)}  {time.time()-t_eval:.0f}s')
                    sys.stdout.flush()

                # ---- qualitative serialisation ----
                if sel:
                    gt_std = gt
                    for i in range(b):
                        key = os.path.normcase(os.path.abspath(img_fn[i]))
                        if key not in sel:
                            continue
                        info = sel[key]
                        pred_i = {}
                        for k, v in outputs.items():
                            if isinstance(v, torch.Tensor) and v.shape[0] == b:
                                pred_i[k] = v[i]
                        pname = info['garment'] + '_' + os.path.splitext(os.path.basename(img_fn[i]))[0]
                        gt_out = gt_std['outlines'][i]
                        if isinstance(gt_out, torch.Tensor):
                            gt_out = gt_out.detach().cpu().numpy()
                        # note: _pred_to_pattern mutates pred_i (standardised tensors -> raw numpy)
                        shape_err = float(np.linalg.norm(
                            pred_i['outlines'].detach().cpu().numpy().reshape(-1) - np.asarray(gt_out).reshape(-1)))
                        try:
                            pattern = dataset._pred_to_pattern(pred_i, pname)
                            sub = os.path.join(qual_dir, info['garment'], os.path.splitext(os.path.basename(img_fn[i]))[0])
                            os.makedirs(sub, exist_ok=True)
                            final_dir = pattern.serialize(sub, to_subfolder=True, tag='_pred')
                            pred_json = None
                            for fn in os.listdir(final_dir):
                                if fn.endswith('specification.json'):
                                    pred_json = os.path.join(final_dir, fn).replace('\\', '/')
                            gt_specs = [f for f in os.listdir(info['static_dir']) if f.endswith('_specification.json')]
                            gt_json = os.path.join(info['static_dir'], gt_specs[0]).replace('\\', '/') if gt_specs else None
                            n_panels_gt = n_stitches_gt = None
                            try:
                                n_panels_gt = int(gt_std['num_panels'][i])
                            except Exception:
                                n_panels_gt = None
                            try:
                                n_stitches_gt = int(gt_std['num_stitches'][i])
                            except Exception:
                                n_stitches_gt = None
                            rec = dict(info)
                            rec.update(pred_spec=pred_json, gt_spec=gt_json, subdir=sub.replace('\\', '/'),
                                       shape_proxy=shape_err,
                                       n_panels_pred=len(pattern.pattern.get('panels', {})),
                                       n_panels_gt=n_panels_gt,
                                       n_stitches_pred=len(pattern.pattern.get('stitches', []) or []),
                                       n_stitches_gt=n_stitches_gt)
                            manifest.append(rec)
                            json.dump(manifest, open(manifest_path, 'w'), indent=2)
                            print(f'  saved qualitative: {info["garment"]} ({fam}) shape_proxy={shape_err:.2f}')
                        except Exception as exc:  # noqa: BLE001
                            print(f'  WARNING qualitative failed for {info["garment"]}: {exc}')
                        sel.pop(key, None)

        elapsed = time.time() - t_eval
        fam_metrics = {k: (sums[k] / cnts[k] if cnts[k] else None) for k in sorted(sums)}
        results[fam] = {
            'n_garments': len(garments), 'n_datapoints': n_dp, 'n_batches': n_batches,
            'sums': dict(sums), 'counts': dict(cnts), 'metrics': fam_metrics,
            'eval_seconds': elapsed,
        }
        print(f'--- {fam}: {fam_metrics.get("num_panels_accuracy")} panels, {fam_metrics.get("num_edges_accuracy")} edges, '
              f'shape {fam_metrics.get("panel_shape_l2")}, trans {fam_metrics.get("translation_l2")}  [{elapsed:.0f}s]')
        sys.stdout.flush()

        # checkpoint
        global_metrics = {}
        keys = set()
        for r in results.values():
            keys.update(r['sums'].keys())
        for k in sorted(keys):
            s = sum(r['sums'].get(k, 0.0) for r in results.values())
            c = sum(r['counts'].get(k, 0) for r in results.values())
            global_metrics[k] = s / c if c else None
        out = {
            'split': args.split, 'batch_size': args.batch_size,
            'done_families': sorted(results),
            'all_families': sorted(by_family),
            'families': results,
            'global_reconstructed': global_metrics,
        }
        os.makedirs(os.path.dirname(args.out) or '.', exist_ok=True)
        json.dump(out, open(args.out, 'w'), indent=2)
        print(f'checkpoint -> {args.out}')

    print('ALL DONE')


if __name__ == '__main__':
    main()
