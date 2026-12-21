# Sewing Pattern Reconstruction: A Unified Comparison of NeuralTailor, Panelformer and Sewformer

**Stage 2 (experiments) — code, results and reports for review**
Xiaoyao Xu · December 2026

This repository packages all code written or modified in Stage 2 of the graduation project, together with the result files, the mid-term report and the experiment ledger.

---

## 1. What the project asks

Three representative sewing-pattern reconstruction methods are compared on **SewFactory** under a shared metric family:

| Method | Input | Role in the comparison |
|---|---|---|
| **Sewformer** | single RGB image | reproduced in full (in-distribution upper bound) |
| **NeuralTailor** | 3D point cloud | zero-shot cross-dataset evaluation (cross-domain) |
| **Panelformer** | single 2D garment image | literature reference only (no official code or weights released) |

Evaluation follows a two-track design: **Track A** verifies each reproduction on its original benchmark, **Track B** compares methods on a fixed SewFactory subset with shared metrics and records the remaining protocol differences.

## 2. Key results (mid-term)

**Sewformer reproduction** — 1,707 garments / 81,936 rendered samples (48 views each), full subset:

| Metric | Paper | Reproduced | Rel. deviation |
|---|---|---|---|
| Panel count acc. (%) | 88.7 | 90.61 | +2.15% |
| Edge count acc. (%) | 97.5 | 97.93 | +0.44% |
| Stitch F1 (%) | 95.7 | 96.12 | +0.44% |
| Shape L2 (cm) | 3.57 | 3.63 | +1.57% |
| Rotation L2 | 0.0205 | 0.0217 | +5.73% |
| Translation L2 (cm) | 0.693 | 0.909 | +31.18% |

The single outlier (translation L2) was localised by a family-stratified evaluation over 9 garment families:

- **3 sleeveless-T-shirt combinations** (tee_sl + skirt / pants / wb_pants, 400 garments / 19,200 samples = 23.4%) reach 1.42 / 1.52 / 2.20 cm, with panel accuracy dropping to 81.7 / 83.5 / 71.5%.
- **Removing them, the remaining 76.6% of samples give 0.699 cm (+0.88% vs. paper)**, panel 93.81%, edges 98.31%, stitch F1 97.05%, shape 3.51 cm.
- Single garments (1,004 garments / 48,192 samples) average **0.619 cm, below the paper**.
- Family-level translation L2 correlates with panel accuracy at **r = −0.97**, and with the ground-truth translation magnitude at **r = −0.49** — i.e. the gap comes from topology/panel-matching errors, not from larger patterns.

**NeuralTailor zero-shot** — all 2,410 single-garment meshes (10 types), aligned by canonical frame (yaw 270°, xz centroid, y−100 cm):

- panels 23.45%, edges 57.80%, shape L2 15.10, rotation L2 0.2053, translation L2 7.13 cm.
- A balanced 200-mesh subset gives 29.58% / 60.80% (cross-check of the order of magnitude).
- An oracle-alignment diagnostic scores **worse** (13.8% / 56.2%), which locates the gap in the pose domain (T-pose training data vs. dynamic SewFactory renders), not in the alignment.

**Efficiency** (fp32, eval, forward only, CUDA events, RTX 5060 Ti 16 GB):

| Model | Params | Checkpoint | Latency bs 1 | Latency bs 8 | Peak GPU mem (bs 8) |
|---|---|---|---|---|---|
| Sewformer | 45.96 M | 525.1 MB | 28.9 ms/sample | 10.9 ms/sample | 1,050 MB |
| NeuralTailor | 1.84 M | 21.2 MB | 25.0 ms/sample | 6.2 ms/sample | 404 MB |

Parameters differ by 25× but latency is close; the practical difference is the cost of acquiring the input (rendered image vs. 3D point cloud).

**Panelformer** — the official repository contains only a licence and a README (no code, no weights); its paper numbers are recorded as a literature reference in Table 6 of the report and in the ledger.

## 3. Repository layout

```
docs/
  report/Midterm_Report_Stage2.pdf     mid-term report (15 pages)
  report/Midterm_Report_Stage2.tex     LaTeX source
  report/fig/                          qualitative comparison figures
  ledger/Experiment_Ledger.xlsx        11-sheet experiment ledger
  ledger/build_ledger.py               script that rebuilds the ledger from the result JSONs
  proposal/                            Stage-1 proposal draft + text
code/
  sewformer/Sewformer/                 Sewformer repo with our modifications and new tools
    tools/eval_sewfactory.py           single-method evaluation on a split
    tools/eval_sewfactory_byfamily.py  family-stratified evaluation + qualitative export (--resume supported)
    tools/make_eval_split.py           builds the fixed evaluation split JSON
    tools/bench_sewformer.py           efficiency benchmark
    tools/diag_l2.py                   diagnostic for the standardize_data issue
    data_configs/                      our additions (eval_split_full.json = 81,936 samples)
  sewformer/SewFactory/                SewFactory pattern toolkit (modified wrapper)
  neuraltailor/                        NeuralTailor repo with our modifications and new tools
    tools/build_nt_view.py             builds the mesh view from the SewFactory subset (hard links)
    tools/eval_nt_sewfactory.py        zero-shot evaluation on SweFactory meshes
    tools/qual_nt.py                   qualitative export
    tools/bench_nt.py                  efficiency benchmark
    tools/sweep_align.py               alignment sweep (yaw / y-origin)
  analysis/                            post-processing used for the report
    summarize_results.py               family table rows, correlation, efficiency summary, consistency check
    make_qual_figs.py                  draws GT / prediction pattern layouts side by side
    proto_layout.py                    VisPattern-like layout helpers
results/
  sewformer/eval_full_v2.json          full reproduction metrics (Sewformer)
  sewformer/eval_full_v2_byfamily.json per-family metrics, counts and qualitative manifest references
  sewformer/bench_sewformer.json       efficiency benchmark
  sewformer/qual_manifest.json         qualitative cases used in Figure 5
  sewformer/byfamily_full.log          evaluation log
  neuraltailor/nt_eval_full_y270.json  full zero-shot metrics (2,410 samples, 10 types)
  neuraltailor/nt_eval_200_y270.json   balanced 200-mesh subset cross-check
  neuraltailor/bench_nt.json           efficiency benchmark
  neuraltailor/qual_nt_manifest.json   qualitative cases used in Figure 6
  neuraltailor/nt_eval_full.log        evaluation log
  family_gt_stats.json                 ground-truth translation magnitude per family (25 garments each)
```

`code/sewformer/Sewformer/outputs/` and `code/neuraltailor/outputs/` also keep the original result files at their run locations.

## 4. What is NOT in this repository

- **Dataset**: SewFactory is publicly distributed but ~290 GB; we used a 22 GB subset: 1,707 garments (9 families, covering the 10 single-garment types), 48 views each = 81,936 rendered samples. The mesh view for NeuralTailor (2,410 single-garment meshes) is built by `build_nt_view.py` from the same subset via hard links. `eval_split_full.json` (16 MB) lists the 81,936 samples.
- **Model weights**: Sewformer checkpoint (526 MB, `assets/ckpts/*.pth`) and NeuralTailor checkpoints (`models/att/*.pth`, `models/baseline/*.pth`, 56 MB) are omitted because of size; download them from the upstream repositories following their READMEs.
- **Raw logs of every batch / temporary split files** (`outputs/_tmp_splits`) and the qualitative SVG directory with very long Windows paths (its manifest is in `results/sewformer/qual_manifest.json`; the rendered comparison figures are in `docs/report/fig/`).

## 5. Environment

- Windows 11, single **RTX 5060 Ti 16 GB** (sm_120), CUDA 12.8, driver ≥ 570
- Python 3.13.5, `torch 2.11.0+cu128`, PyTorch Geometric, PyTorch3D (for NeuralTailor), numpy, matplotlib
- Data root used in scripts: `D:/sewfactory` (SewFactory subset), `D:/nt_view` (hard-linked mesh view).
  **Scripts contain absolute paths from the original working directory at the top (e.g. `D:/nt_view`, `outputs/...`); edit them to your local paths before running.**

## 6. How the key results were produced

From `code/sewformer/Sewformer/`:

```bash
# split file used: data_configs/eval_split_full.json (16 MB; generated by make_eval_split.py, see its arguments)

# full reproduction (Table 2, Figure 3)
python tools/eval_sewfactory.py --split data_configs/eval_split_full.json --batch-size 8 --out outputs/eval_full_v2.json

# family-stratified evaluation + qualitative export (Table 3, Figures 5)
python tools/eval_sewfactory_byfamily.py --split data_configs/eval_split_full.json \
    --out outputs/eval_full_v2_byfamily.json --qual-out outputs/qual --qual-per-family 3 --batch-size 8

# efficiency benchmark
python tools/bench_sewformer.py --out outputs/bench_sewformer.json
```

From `code/neuraltailor/`:

```bash
python tools/build_nt_view.py --src D:/sewfactory/data --dst D:/nt_view --limit-per-type 0
python tools/eval_nt_sewfactory.py --view D:/nt_view --per-type 1000 --yaw 270 --y0 100.0 \
    --out outputs/nt_eval_full_y270.json
python tools/qual_nt.py --view D:/nt_view --per-type 8 --out-dir outputs/qual_nt
python tools/bench_nt.py --out outputs/bench_nt.json
```

Report scripts (run from the folder containing `fig/` and `family_gt_stats.json`):

```bash
python code/analysis/summarize_results.py     # prints LaTeX rows, correlation, efficiency summary, consistency check
python code/analysis/make_qual_figs.py        # regenerates fig/qual_sewformer.pdf and fig/qual_neuraltailor.pdf
```

Rebuild the ledger (paths at the top of the script):

```bash
python docs/ledger/build_ledger.py
```

## 7. Modifications made to the upstream repositories

**Sewformer / SewFactory** (`sail-sg/sewformer`): `SewFactory/packages/pattern/wrappers.py` (GT handling for specification files), `Sewformer/data/dataset.py`, `Sewformer/data/wrapper.py` (render-input loading and the `standardize_data()` call), `Sewformer/configs/test.yaml`, `Sewformer/experiment.py`, `Sewformer/system.json`; plus new `Sewformer/tools/` and `Sewformer/data_configs/`.

**NeuralTailor** (`maria-korosteleva/Garment-Pattern-Estimation`): `nn/data/datasets.py` (SewFactory mesh view support), `nn/data/pattern_converter.py`, `nn/data/transforms.py`; plus new `tools/`.

## 8. Known limitations

1. The fixed subset is self-built (not the official SewFactory test split) and uses rendered images instead of the official `simimages`; Sewformer was trained on SewFactory, so its numbers are an in-distribution upper bound.
2. The translation L2 deviation (+31.18%) is explained by family stratification but its mechanism (per-sub-pattern error vs. panel matching in the three sleeveless-T combinations) is still under investigation.
3. NeuralTailor numbers are zero-shot: the pose domain gap dominates; the paper's retrained-on-SewFactory numbers (83.6% / 97.8%) are quoted for reference only.
4. Panelformer could not be reproduced because no code or weights are released.
5. One count-metric definition differs slightly between the Sewformer and NeuralTailor evaluation code; it is documented in the ledger.

## 9. Contact

Xiaoyao Xu · shiaoruao@gmail.com
