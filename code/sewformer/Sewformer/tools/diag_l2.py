"""Diagnose why panel_shape_l2 / translation_l2 look orders of magnitude off.

Runs the model on a few batches and reports, for the SAME predictions:
  * panel shape MSE exactly as the official metric computes it (index-by-index)
  * panel shape MSE after the best panel permutation
  * translation MSE / L2
  * predicted vs GT pattern bounding box (detects global scale or offset problems)
Read-only: nothing is written.
"""
import argparse
import itertools
import json
import os
import sys

import numpy as np
import torch
import torch.nn as nn
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(os.path.dirname(ROOT), "SewFactory", "packages"))
os.chdir(ROOT)


def panel_mse(p, g, n):
    n = min(n, p.shape[0], g.shape[0])
    return float(((p[:n] - g[:n]) ** 2).mean())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-c', '--config', default='configs/test.yaml')
    ap.add_argument('-s', '--split', default='data_configs/eval_split_smoke.json')
    ap.add_argument('-b', '--batches', type=int, default=3)
    args = ap.parse_args()

    import customconfig
    import data
    import models

    cfg = yaml.safe_load(open(args.config, encoding='utf-8'))
    sysinfo = customconfig.Properties('./system.json')

    data_class = getattr(data, cfg['dataset']['class'])
    ds = data_class(sysinfo['datasets_path'], sysinfo['sim_root'], cfg['dataset'],
                    gt_caching=False, feature_caching=False)
    wrapper = data.RealisticDatasetDetrWrapper(ds, batch_size=2)
    wrapper.load_split({'filename': args.split})
    loader = wrapper.get_loader(data_section='test')

    model, criterion = models.build_model(cfg)
    device = 'cuda:0' if torch.cuda.is_available() else 'cpu'
    model = nn.DataParallel(model, device_ids=[device])
    state = torch.load(cfg['NN']['pre-trained'], map_location=device, weights_only=False)
    model.load_state_dict(state['model_state_dict'])
    model.eval()

    std = cfg['dataset']['standardize']
    o_scale = torch.tensor(std['gt_scale']['outlines'], dtype=torch.float32, device=device)
    t_scale = torch.tensor(std['gt_scale']['translations'], dtype=torch.float32, device=device)
    t_shift = torch.tensor(std['gt_shift']['translations'], dtype=torch.float32, device=device)

    res = dict(shape_direct=[], shape_perm=[], transl_mse=[], transl_l2=[], rot_mse=[],
               pred_bbox=[], gt_bbox=[], pred_tr=[], gt_tr=[])

    it = iter(loader)
    for bi in range(args.batches):
        batch = next(it)
        img = batch['image'].to(device)
        gt = {k: (v.to(device) if torch.is_tensor(v) else v) for k, v in batch['ground_truth'].items()}
        with torch.no_grad():
            out = model(img)

        for s in range(img.shape[0]):
            p_out = (out['outlines'][s] * o_scale).cpu().numpy()
            g_out = (gt['outlines'][s] * o_scale).cpu().numpy()
            p_tr = (out['translations'][s] * t_scale + t_shift).cpu().numpy()
            g_tr = (gt['translations'][s] * t_scale + t_shift).cpu().numpy()
            p_rt = (out['rotations'][s] * torch.tensor(std['gt_scale']['rotations'], device=device)
                    + torch.tensor(std['gt_shift']['rotations'], device=device)).cpu().numpy()
            g_rt = (gt['rotations'][s] * torch.tensor(std['gt_scale']['rotations'], device=device)
                    + torch.tensor(std['gt_shift']['rotations'], device=device)).cpu().numpy()
            ne = gt['num_edges'][s].cpu().numpy().astype(int)

            # outlines may come back as (P, V, D) or flattened (P*V, D)
            def as_panels(a, n_panels):
                if a.ndim == 2:
                    return a.reshape(n_panels, -1, a.shape[-1])
                return a

            p_out = as_panels(p_out, len(ne))
            g_out = as_panels(g_out, len(ne))
            valid = [j for j in range(len(ne)) if ne[j] >= 3]
            if not valid:
                continue

            res['shape_direct'].append(np.mean([panel_mse(p_out[j], g_out[j], ne[j]) for j in valid]))
            # best permutation (only for small panel counts)
            if 1 < len(valid) <= 5:
                best = min(np.mean([panel_mse(p_out[perm[k]], g_out[valid[k]], ne[valid[k]])
                                    for k in range(len(valid))])
                           for perm in itertools.permutations(valid))
                res['shape_perm'].append(best)
            d = (p_tr[valid] - g_tr[valid]) ** 2
            res['transl_mse'].append(float(d.mean()))
            res['transl_l2'].append(float(np.mean(np.sqrt(d.sum(1)))))
            res['rot_mse'].append(float(((p_rt[valid] - g_rt[valid]) ** 2).mean()))

            pts_p = np.concatenate([p_out[j][:ne[j]][:, :2] for j in valid])
            pts_g = np.concatenate([g_out[j][:ne[j]][:, :2] for j in valid])
            res['pred_bbox'].append(np.r_[pts_p.min(0), pts_p.max(0)])
            res['gt_bbox'].append(np.r_[pts_g.min(0), pts_g.max(0)])
            res['pred_tr'].append(p_tr[valid].mean(0))
            res['gt_tr'].append(g_tr[valid].mean(0))

    def m(k):
        return float(np.mean(res[k])) if res[k] else None

    print('\n' + '=' * 60)
    print('samples checked:', len(res['shape_direct']))
    print('==' * 30)
    print('shape MSE  (index-by-index, official) :', round(m('shape_direct'), 3), ' -> L2 =',
          round(float(np.sqrt(m('shape_direct'))), 3))
    if res['shape_perm']:
        print('shape MSE  (best permutation)         :', round(m('shape_perm'), 3), ' -> L2 =',
              round(float(np.sqrt(m('shape_perm'))), 3), f'({len(res["shape_perm"])} samples)')
    print('transl MSE                            :', round(m('transl_mse'), 3), ' -> L2 =',
          round(float(np.sqrt(m('transl_mse'))), 3))
    print('transl L2 (per-sample mean, cm)       :', round(m('transl_l2'), 3))
    print('rotation MSE (un-standardised)        :', round(m('rot_mse'), 5))
    print()
    print('mean GT   bbox [xmin,ymin,xmax,ymax]  :', np.round(np.mean(res['gt_bbox'], 0), 2))
    print('mean PRED bbox [xmin,ymin,xmax,ymax]  :', np.round(np.mean(res['pred_bbox'], 0), 2))
    print('mean GT   translation (cm)            :', np.round(np.mean(res['gt_tr'], 0), 2))
    print('mean PRED translation (cm)            :', np.round(np.mean(res['pred_tr'], 0), 2))


if __name__ == '__main__':
    main()
