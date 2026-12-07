# blender-optics-fig

<p align="center">
  <b>English</b> | <a href="README_zh.md">简体中文</a>
</p>

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](pyproject.toml)
[![Blender 5.1](https://img.shields.io/badge/Blender-5.1%2B-F5792A.svg)](https://www.blender.org/)

A declarative, physically verified 3D scientific optical figure pipeline powered by **Blender + Python**:
**Topology / Figure YAML → 3D Optical Layout Solver → Procedural Blender Scene & Rendering → Zero-Overlap Vector PDF Annotation → Physics & Visual Quality Gates**.

---

## Showcase

| 3D THz-TDS Optical Path (`120 mm`) | Multilayer Photonic Crystal Device (`85 mm`) | 32-Component Procedural Library |
| :---: | :---: | :---: |
| ![THz-TDS Showcase](docs/assets/thz_tds_showcase.png) | ![Fig.1 Device Showcase](docs/assets/fig1_device_showcase.png) | ![Contact Sheet Showcase](docs/assets/contact_sheet_showcase.png) |

---

## Key Capabilities

- **Single-Source Optical Component Vocabulary (`references/components_spec.json`, v1.3.0)**: 32 parametric optical elements (lenses, achromatic/aspheric doublets, mirrors, OAPs, cubes, waveplates, bandpass/notch filters, Faraday isolators, fiber collimators, 3D Bezier/spool fiber patches, delay stages, multilayer stacks, detectors) backed by 30 canonical optical materials (`references/materials_spec.json`) with dual LOD (`schematic` ≤ 2k tris / `hero` ≤ 50k tris).
- **3D Physics Layout Solver (`optics_kb.core.layout_solver`)**: Solves abstract optical topologies into physically valid 3D coordinates & orientations (port axis error < 0.01°, AABB clearance ≥ 5 mm) with structured failure codes.
- **Gaussian Beam Optics (`optics_kb.core.optics_math`)**: Analytical $w(z)$, Rayleigh range $z_R$, ABCD propagation, NA half-angle, and Fresnel reflectivity driving 3D beam envelopes.
- **Declarative Figure DSL (`optics_kb.pipeline.figure`)**: Single command `build | render | annotate | all --check` with single-parameter `--set` overrides and deterministic provenance (`optics_kb.pipeline.provenance`).
- **Content-Aware Vector Annotation (`optics_kb.pipeline.annotate`)**: Zero-overlap (`IoU = 0`) callout/direct labels exported as editable true-text PDF (`pdf.fonttype = 42`) and SVG.
- **Dual Quality Gates (`optics_kb.checks`)**: Automated physics checks (port alignment, connectivity, energy conservation, focus, opaque collision) + visual checks (label overlap, minimum font size, whitespace ratio, CIELAB $\Delta E$, SSIM).
- **2D-to-3D Reconstruction (`optics_kb.reconstruct`)**: Semi-automatic extraction of components and beams from 2D optical schematics into physically solved 3D scenes.

---

## Repository Structure

```text
blender-optics-fig/
├── SKILL.md                       # Cross-platform Agent Skill entrypoint (Claude Code / Codex / Antigravity / Cursor)
├── README.md / README_zh.md       # Human-facing bilingual documentation
├── build_all.py                   # Backward-compatible root shim for scripts/build_all.py
├── pyproject.toml                 # Package config & CLI script entrypoints
├── requirements.txt               # Host Python >= 3.12 dependencies
├── scripts/                       # Self-bootstrapping, CWD-independent CLI entrypoints
├── references/                    # Authoritative component vocabulary, topology templates, JSON Schemas & style guide
├── optics_kb/                     # Core Python package (core, blender, pipeline, checks, reconstruct)
├── specs/                         # Self-contained YAML figure specs & export manifest template
├── corpus/                        # Top-journal OA visual corpus metadata, scripts & statistics
├── eval/                          # Regression benchmark runner & baseline metrics
├── docs/                          # Showcase assets, third-party references & reconstruction report
└── tests/                         # Unit, integration, and Blender headless verification suite
```

---

## Installation

### 1. Host Python Environment (Python 3.12+)

```bash
git clone https://github.com/EnzoAsquith/blender-optics-fig.git
cd blender-optics-fig

# Standard wheel install (bundles references/ automatically; works from any directory):
pip install .

# Or editable dev install (exposes `optics-*` CLI commands directly from the repo):
pip install -e .
```

> **Versioning note**: Package / pipeline release is `v2.0.0` (`pyproject.toml`); the optical asset vocabulary tracks its own schema version (`components_spec.json` `v1.3.0`, 32 components; `materials_spec.json` `v1.0.0`, 30 canonical materials + 7 aliases).

### 2. Blender 5.0+ (Tested on Blender 5.1.0)

Install [Blender](https://www.blender.org/download/) and ensure the executable is discoverable via either:
- Adding Blender to your system `PATH` (`blender --version`), **or**
- Setting the `BLENDER_EXE` environment variable:
  ```bash
  # Windows (PowerShell)
  $env:BLENDER_EXE = "C:\Program Files\Blender Foundation\Blender 5.1\blender.exe"

  # macOS
  export BLENDER_EXE="/Applications/Blender.app/Contents/MacOS/Blender"

  # Linux
  export BLENDER_EXE="/usr/bin/blender"
  ```

---

## Quick Start

All commands below are **100% self-contained** and run immediately after cloning:

```bash
# 1. Validate optical component specs and all 5 topology templates
python -m optics_kb.core.validate
python -m optics_kb.core.layout_solver --all --out out/
python -m optics_kb.checks.physics --layout out/

# 2. Generate publication-ready 3D figures + physics/visual gates (requires Blender)
python -m optics_kb.pipeline.figure all specs/pump_probe_demo.yaml --check
python -m optics_kb.pipeline.figure all specs/fig1_device.yaml --check
python -m optics_kb.pipeline.figure all specs/thz_tds.yaml --check

# 3. Single-parameter override (switch 800 nm pump/probe beam to 532 nm green)
python -m optics_kb.pipeline.figure all specs/thz_tds.yaml --out out/thz_532nm --set beams.0.wavelength_nm=532

# 4. Record full provenance & verify bit-exact reproducibility
python -m optics_kb.pipeline.provenance record specs/fig1_device.yaml --out out/prov_demo
python -m optics_kb.pipeline.provenance --reproduce out/prov_demo/provenance.json

# 5. Render 32-component LOD contact sheets in Blender headless mode
blender -b --python-exit-code 1 -P build_all.py -- --lod both --res 3200 2000 --out out/
```

If installed via `pip install -e .`, you can also invoke short CLI commands directly (`optics-figure`, `optics-layout`, `optics-validate`, `optics-provenance`, `optics-export`).

---

## Use as a Cross-Platform Agent Skill

This repository conforms to the open [`SKILL.md`](SKILL.md) specification and works out of the box across **Claude Code**, **Codex**, **Antigravity**, and **Cursor** — no `pip install -e .` required, and safe to invoke from any external working directory via `scripts/*.py --output-dir <dir>`:

```bash
# Example: install globally for Claude Code (or use ~/.codex/skills/, ~/.gemini/antigravity/skills/, ~/.cursor/skills/)
git clone https://github.com/EnzoAsquith/blender-optics-fig.git ~/.claude/skills/blender-optics-fig
```

---

## Using with Your Own Thesis / Private Projects

This repository keeps engine code cleanly decoupled from private project assets:

1. **Path Expansion**: All YAML path fields automatically expand `~` and environment variables (`${VAR}` / `$VAR`), and resolve relative to the YAML file's own directory.
2. **Private Configs**: Keep thesis-specific specs or custom `.blend` references either inside your own project folder or inside `local/` (pre-configured in `.gitignore`):
   ```bash
   optics-figure all /path/to/your_paper/specs/my_setup.yaml --check
   ```
3. **Paper Figure Export**: Copy [`specs/paper_figures.example.yaml`](specs/paper_figures.example.yaml) to your project and set destination via `--target` or `THESIS_EXPORT_DIR`:
   ```bash
   optics-export --config local/specs/paper_figures.yaml --target /path/to/thesis/figures
   ```
4. **Custom Regression Manifest**: Run private golden benchmarks without modifying tracked files:
   ```bash
   python eval/run_all.py --manifest local/golden_manifest.json --baseline local/baseline.json
   ```

---

## Testing & Corpus Reproduction

```bash
# Asset ingestion QA & SKILL.md routing index sync
python scripts/sync_skill_index.py --check
python scripts/validate_assets.py --blender auto
python eval/run_all.py --assets-only
python corpus/verify_structured_corpus.py --offline

# Pure-Python & pytest test suite (no Blender required; Blender tests auto-skip if absent)
pytest tests/test_materials.py tests/test_wave1_components.py tests/test_asset_pipeline.py -v
python tests/test_optics_math.py
python tests/test_layout.py
python tests/test_annotate.py
python tests/test_label_semantics.py
python tests/test_export.py
python tests/test_reconstruct.py
python -m optics_kb.pipeline.check_claims
python -m optics_kb.checks.physics --selftest
python -m optics_kb.checks.visual --selftest

# Blender headless tests (always pass --python-exit-code 1)
blender -b --python-exit-code 1 -P tests/test_builders.py
blender -b --python-exit-code 1 -P tests/test_lod.py
blender -b --python-exit-code 1 -P tests/test_stacks.py

# End-to-end figure, provenance & regression tests (require Blender >= 5.0)
python tests/test_figure.py
python tests/test_provenance.py
python tests/test_eval.py
```

### Reproducing the Open-Access Visual Corpus (`corpus/`)

Raw journal PNGs are excluded from Git (both for repository size and because 15 of the 64 source figures carry `CC-BY-NC-ND` licenses). Metadata (`corpus/corpus.csv`) and aggregated statistics (`corpus/corpus_stats.json`, `corpus/corpus_stats.md`) are included. To download and verify all 64 open-access figures locally:

```bash
python corpus/fetch_corpus.py
python corpus/verify_corpus.py
python corpus/corpus_stats.py --verify-determinism
```

---

## Core Engineering Conventions

- **Coordinate System & Scale**: Right-handed, `+Z` up, primary optical axis `+X`, `1 BU = 1 mm`; camera clipping `clip_start = 10`, `clip_end >= 30000`; area-light power scaled by $(\text{span}/400)^2 \times 7\times10^5\text{ W}$.
- **Vector PDF Fidelity**: Always keep `pdf.fonttype = 42` without text path-effect outlines so labels remain selectable and editable in Illustrator/Inkscape.
- **Visual Style Benchmark**: Quantitative guidelines in [`references/style_guide.md`](references/style_guide.md) are backed by the 64-figure top-journal OA corpus and audited by `optics_kb.pipeline.check_claims`.

## License

Released under the [MIT License](LICENSE).
