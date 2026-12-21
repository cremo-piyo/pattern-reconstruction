import json, glob, os
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

def load_pattern(json_paths):
    panels, order = {}, []
    for jp in json_paths:
        j = json.load(open(jp, encoding='utf-8'))
        pat = j.get('pattern', j)
        for name, p in pat.get('panels', {}).items():
            key = name
            k = 1
            while key in panels:  # combos may reuse panel names across sub-patterns
                k += 1
                key = f'{name}__{k}'
            panels[key] = p
            order.append(key)
        # keep file order: panel_order if present else insertion order
        po = pat.get('panel_order')
        if po:
            pass
    return panels, order

def layout_panels(panels, order):
    """Reproduce VisPattern SVG placement: panels side by side, y flipped, packed
    by bbox width with a gap proportional to the panel name length."""
    widths = [np.ptp(np.asarray(panels[n]['vertices'], dtype=float)[:, 0]) for n in order]
    avg_w = sum(widths) / max(len(widths), 1)
    scale = 300.0 if avg_w < 2 else (3.0 if avg_w < 200 else 1.0)
    cursor = 0.0
    out = {}
    for name in order:
        v = np.asarray(panels[name]['vertices'], dtype=float).copy()
        v[:, 1] *= -1
        v = v - v.min(axis=0)
        v *= scale
        v[:, 0] += cursor
        out[name] = v
        cx = v[:, 0].mean()
        cursor = max(v[:, 0].max(), cx + 10.0 * len(name))
    return out

def bezier_poly(v, p, n_curve=10):
    pts = []
    for e in p.get('edges', []):
        i, j = e['endpoints']
        s, t = v[i], v[j]
        if 'curvature' in e:
            c = e['curvature']
            edge = t - s
            perp = np.array([-edge[1], edge[0]])
            ctrl = s + c[0] * edge + c[1] * perp
            ts = np.linspace(0, 1, n_curve)[:, None]
            pts.append((1-ts)**2 * s + 2*(1-ts)*ts*ctrl + ts**2 * t)
        else:
            pts.append(np.array([s, t]))
    return np.vstack(pts) if pts else v

def draw_layout(ax, panels, order, face='none', title=None, edge='#000000', lw=0.65):
    lay = layout_panels(panels, order)
    allpts = []
    for name in order:
        poly = bezier_poly(lay[name], panels[name])
        ax.fill(poly[:, 0], poly[:, 1], facecolor=face, edgecolor=edge, linewidth=lw, alpha=1.0, joinstyle='round')
        allpts.append(poly)
    P = np.vstack(allpts)
    ax.set_xlim(P[:,0].min()-10, P[:,0].max()+10)
    ax.set_ylim(P[:,1].min()-10, P[:,1].max()+10)
    ax.invert_yaxis()
    ax.set_aspect('equal')
    ax.set_xticks([]); ax.set_yticks([])
    for s in ax.spines.values(): s.set_visible(False)
    if title: ax.set_title(title, fontsize=9)

if __name__ == '__main__':
    m = json.load(open(r'C:/Users/Administrator/Desktop/sw/sewformer/Sewformer/outputs/qual/manifest.json'))
    rec = m[0]
    gt, gto = load_pattern([rec['gt_spec']])
    pr, pro = load_pattern([rec['pred_spec']])
    print('gt order', gto, '\npred order', pro)
    fig, axes = plt.subplots(1, 2, figsize=(8, 4))
    draw_layout(axes[0], gt, gto, '#ececec', 'GT')
    draw_layout(axes[1], pr, pro, '#cfe3f7', 'Sewformer prediction')
    fig.savefig('fig/proto_layout.png', dpi=130, bbox_inches='tight')
    print('saved')
