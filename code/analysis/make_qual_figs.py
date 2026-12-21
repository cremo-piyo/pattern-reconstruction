"""Build the qualitative comparison figures (PDF + PNG) for the mid-term report.

Reads the manifests produced by
  sewformer/Sewformer/tools/eval_sewfactory_byfamily.py   -> outputs/qual/manifest.json
  neuraltailor/tools/qual_nt.py                            -> outputs/qual_nt/manifest.json
and prints the two-column layout comparisons.

Usage: python make_qual_figs.py [--sewformer 3] [--nt 2]
"""
import argparse, json, os
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from PIL import Image

import proto_layout as P

plt.rcParams.update({'font.family': 'sans-serif',
                     'font.sans-serif': ['Arial', 'Helvetica', 'DejaVu Sans'],
                     'pdf.fonttype': 42, 'ps.fonttype': 42, 'font.size': 9})

SW = r'C:/Users/Administrator/Desktop/sw'
SF_MAN = os.path.join(SW, 'sewformer/Sewformer/outputs/qual/manifest.json')
NT_MAN = os.path.join(SW, 'neuraltailor/outputs/qual_nt/manifest.json')
OUT = os.path.join(SW, 'output/midterm_en/fig')

GT_FACE = 'none'
SF_FACE = 'none'
NT_FACE = 'none'


def load_render(path):
    img = Image.open(path).convert('RGB')
    a = np.asarray(img)
    mask = (a < 245).any(axis=2)
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return a
    pad = 12
    x0, x1 = max(xs.min() - pad, 0), min(xs.max() + pad, a.shape[1])
    y0, y1 = max(ys.min() - pad, 0), min(ys.max() + pad, a.shape[0])
    return a[y0:y1, x0:x1]


def row_render(ax, path, title=None, fontsize=9):
    ax.imshow(load_render(path))
    ax.axis('off')
    if title:
        ax.set_title(title, fontsize=fontsize)


def gt_specs(rec):
    """GT specification files of a record. Combo garments store one spec per
    sub-pattern in the same folder, so collect all of them (tee first)."""
    spec = rec['gt_spec']
    if not isinstance(spec, str):
        return spec
    if '+' not in rec.get('family', ''):
        return [spec]
    import glob
    d = os.path.dirname(spec)
    stems = [os.path.basename(f)[:-len('_specification.json')]
             for f in glob.glob(os.path.join(d, '*_specification.json'))]
    g = rec['garment']
    stems = [s for s in stems if s in g]
    stems.sort(key=lambda s: g.find(s))
    return [os.path.join(d, s + '_specification.json') for s in stems]


def make_figure(records, model_tag, face, out_path, titles=None):
    n = len(records)
    fig, axes = plt.subplots(n, 3, figsize=(7.4, 2.05 * n), gridspec_kw={'wspace': 0.06, 'hspace': 0.28})
    if n == 1:
        axes = axes[None, :]
    for i, rec in enumerate(records):
        if rec.get('render_dir') and rec.get('renders'):
            img_path = os.path.join(rec['render_dir'], rec['renders'][0])
        else:
            img_path = rec['img_fn']
        row_render(axes[i, 0], img_path, 'Input render' if i == 0 else None)
        gts = gt_specs(rec)
        gt, gto = P.load_pattern(gts)
        if len(gto) > 1 and '+' in rec.get('family', ''):
            gto = gto  # already prefixed uniquely by load_pattern
        pr, pro = P.load_pattern([rec['pred_spec']])
        P.draw_layout(axes[i, 1], gt, gto, GT_FACE,
                      f"Ground truth ({len(gto)} panels)" if i == 0 else f"{len(gto)} panels")
        P.draw_layout(axes[i, 2], pr, pro, face,
                      f"{model_tag} ({len(pro)} panels)" if i == 0 else f"{len(pro)} panels")
        if titles:
            axes[i, 0].text(-0.12, 0.5, titles[i], transform=axes[i, 0].transAxes,
                            fontsize=9.5, fontweight='bold', color='black', va='center', ha='right')
    fig.subplots_adjust(left=0.08, right=0.995, top=0.93, bottom=0.02)
    os.makedirs(OUT, exist_ok=True)
    fig.savefig(out_path, dpi=220, bbox_inches='tight', pad_inches=0.03)
    fig.savefig(out_path.replace('.pdf', '.png'), dpi=160, bbox_inches='tight', pad_inches=0.03)
    plt.close(fig)
    print('wrote', out_path)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--sewformer', type=int, default=3)
    ap.add_argument('--nt', type=int, default=2)
    args = ap.parse_args()

    sf = json.load(open(SF_MAN))
    nt = json.load(open(NT_MAN))

    # ---- Sewformer: pick success / typical / failure by shape proxy within distinct families
    sf_sorted = sorted(sf, key=lambda r: r['shape_proxy'])
    def pick(cands, used):
        for r in cands:
            if r['garment'] not in used:
                return r
        return cands[0]
    used = set()
    good = pick([r for r in sf_sorted if r['n_panels_pred'] == r['n_panels_gt']], used)
    used.add(good['garment'])
    mid = pick(sorted(sf_sorted, key=lambda r: abs(r['shape_proxy'] - sf_sorted[len(sf_sorted)//2]['shape_proxy'])), used)
    used.add(mid['garment'])
    bad = pick(list(reversed(sf_sorted)), used)
    sf_sel = [good, mid, bad]
    print('Sewformer selection:')
    for r in sf_sel:
        print('  ', r['family'], r['garment'], 'proxy', round(r['shape_proxy'], 2), 'panels', r['n_panels_pred'], '/', r['n_panels_gt'],
              'stitches', r['n_stitches_pred'], '/', r['n_stitches_gt'])
    uniq = [dict(t) for t in {tuple(sorted(r.items())) for r in sf_sel}]
    if len(uniq) >= 3:
        make_figure(sf_sel[:3], 'Sewformer', SF_FACE, os.path.join(OUT, 'qual_sewformer.pdf'),
                    titles=['(a)', '(b)', '(c)'])
    else:
        print('not enough Sewformer examples yet:', len(uniq))

    # ---- NeuralTailor zero-shot: fixed examples (dress and jumpsuit)
    want = ['dress_sleeveless_09TBE1ATRH', 'jumpsuit_sleeveless_AJ02TBK5LJ']
    nt_sel = []
    for w in want:
        for r in nt:
            if r['garment'] == w:
                nt_sel.append(r)
                break
    print('NeuralTailor selection:')
    for r in nt_sel:
        print('  ', r['type'], r['garment'], 'pred panels', r['n_panels_pred'])
    if nt_sel:
        make_figure(nt_sel, 'NeuralTailor', NT_FACE, os.path.join(OUT, 'qual_neuraltailor.pdf'),
                    titles=[f'({chr(97+i)})' for i in range(len(nt_sel))])
