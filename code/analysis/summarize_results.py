"""Summarise the stratified Sewformer run, the efficiency benchmark and the qualitative manifest
into LaTeX-ready rows and consistency checks for the mid-term report."""
import json, math, os

SW = r'C:/Users/Administrator/Desktop/sw'
BF = SW + '/sewformer/Sewformer/outputs/eval_full_v2_byfamily.json'
FULL = SW + '/sewformer/Sewformer/outputs/eval_full_v2.json'
GTS = SW + '/output/midterm_en/family_gt_stats.json'
BENCH_SF = SW + '/sewformer/Sewformer/outputs/bench_sewformer.json'
BENCH_NT = SW + '/neuraltailor/outputs/bench_nt.json'
QUAL_SF = SW + '/sewformer/Sewformer/outputs/qual/manifest.json'
QUAL_NT = SW + '/neuraltailor/outputs/qual_nt/manifest.json'

KEYS = ['num_panels_accuracy', 'num_edges_accuracy', 'st_f1s', 'panel_shape_l2', 'rotation_l2', 'translation_l2']
ABBR = {
    'dress_sleeveless': 'dress',
    'jumpsuit_sleeveless': 'jumpsuit',
    'wb_dress_sleeveless': 'wb\\_dress',
    'tee + pants_straight_sides': 'tee + pants',
    'tee + skirt': 'tee + skirt',
    'tee + wb_pants_straight': 'tee + wb\\_pants',
    'tee_sleeveless + pants_straight_sides': 'tee\\_sl + pants',
    'tee_sleeveless + skirt': 'tee\\_sl + skirt',
    'tee_sleeveless + wb_pants_straight': 'tee\\_sl + wb\\_pants',
}


def main():
    bf = json.load(open(BF))
    full = json.load(open(FULL))['metrics']
    gts = json.load(open(GTS))
    fams = bf['families']
    print('done families:', len(fams), sorted(fams))
    # consistency check
    print('\n== consistency: reconstructed global vs eval_full_v2.json ==')
    for k in KEYS:
        num = sum(r['sums'].get(k, 0.0) for r in fams.values())
        den = sum(r['counts'].get(k, 0) for r in fams.values())
        rec = num / den if den else float('nan')
        print(f'{k:24s} reconstructed={rec:.6f}  full={float(full[k]):.6f}  diff={abs(rec-float(full[k])):.2e}')

    print('\n== LaTeX table rows (sorted by n desc) ==')
    rows = sorted(fams.items(), key=lambda kv: -kv[1]['n_datapoints'])
    for name, r in rows:
        m = r['metrics']
        print(f"{ABBR.get(name, name):22s} & {r['n_garments']:3d} & {r['n_datapoints']:5d} & "
              f"{m['num_panels_accuracy']*100:.2f} & {m['num_edges_accuracy']*100:.2f} & {m['st_f1s']*100:.2f} & "
              f"{m['panel_shape_l2']:.2f} & {m['rotation_l2']:.4f} & {m['translation_l2']:.2f} & {m['translation_l2']/0.693:.2f} \\\\")

    # correlation
    print('\n== family-level correlation: translation L2 vs GT translation magnitude ==')
    pairs = [(r['metrics']['translation_l2'], gts[name]['mean_trans_mag'], name) for name, r in rows if name in gts]
    xs = [p[0] for p in pairs]; ys = [p[1] for p in pairs]
    mx, my = sum(xs)/len(xs), sum(ys)/len(ys)
    r_corr = sum((a-mx)*(b-my) for a, b, _ in pairs) / math.sqrt(sum((a-mx)**2 for a in xs)*sum((b-my)**2 for b in ys))
    for a, b, n in pairs:
        print(f'  {n:38s} transl={a:.3f}  |t|={b:.1f}')
    print('  pearson r =', round(r_corr, 3))
    print('  min/max transl family:', min(xs), max(xs), 'range', round(max(xs)-min(xs), 3))
    print('  families with transl < 0.693:', sum(1 for x in xs if x < 0.693), '/', len(xs))

    print('\n== efficiency ==')
    for f in (BENCH_SF, BENCH_NT):
        if os.path.exists(f):
            d = json.load(open(f))
            print(f"{d['model']}: params {d['params_million']:.2f} M, ckpt {d['checkpoint_file_MB']:.1f} MB, "
                  f"b1 {d['batch1']['ms_per_sample_gpu_median']:.2f} ms, b8 {d['batch8']['ms_per_sample_gpu_median']:.2f} ms, "
                  f"peak {d['peak_gpu_mem_MB_batch8']:.0f} MB | {d['input']}")
        else:
            print('missing', f)

    print('\n== Sewformer qualitative manifest ==')
    q = json.load(open(QUAL_SF))
    for r in sorted(q, key=lambda r: r['shape_proxy']):
        print(f"  {r['family']:38s} {r['garment'][:46]:46s} proxy={r['shape_proxy']:6.2f} panels {r['n_panels_pred']}/{r['n_panels_gt']} stitches {r['n_stitches_pred']}/{r['n_stitches_gt']}")


if __name__ == '__main__':
    main()
