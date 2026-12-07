---
name: blender-optics-fig
version: "2.0.0"
license: MIT
compatibility: Python >= 3.12 (numpy, pillow, matplotlib, PyMuPDF, PyYAML, jsonschema); Blender >= 5.0 (optional for pure-Python solving/checks)
description: >-
  Generate publication-ready, physically verified 3D/2.5D scientific optical figures,
  experimental setup schematics, and multilayer photonic device diagrams using Blender
  and Python. Use this skill whenever the user asks to draw, model, render, or annotate
  an optical path, laser setup, THz-TDS system, pump-probe spectroscopy, confocal or
  angle-resolved microscopy, interferometer, nonlinear optics bench, or multilayer thin-film /
  photonic-crystal stack, or to reconstruct a 3D optical scene from a 2D schematic, or to
  export editable true-text vector PDF/SVG figures with automated physics and visual quality
  checks. Do not use for 2D data plots (e.g., spectra/curves), circuit diagrams, or general
  non-optical 3D modeling.
---

# Blender Optics Figure Pipeline (`blender-optics-fig`)

Build physically valid 3D optical setups and multilayer photonic device schematics from
declarative JSON/YAML specs, render them headlessly in Blender, apply zero-overlap
editable vector PDF/SVG annotations, and pass automated physics + visual quality gates.

> **Path convention**: `<SKILL_DIR>` denotes the directory containing this `SKILL.md`.
> Always invoke scripts via `python "<SKILL_DIR>/scripts/<script>.py"` from the user's
> working directory, and always pass `--output-dir <target>` so outputs land in the
> user's project instead of `<SKILL_DIR>`.

---

## Prerequisites Check (Run Once Before Rendering)

Verify host Python (`>= 3.12`) dependencies (`numpy`, `pillow`, `matplotlib`, `PyMuPDF`, `PyYAML`, `jsonschema`)
and Blender (`>= 5.0`, tested on `5.1.0`):

```bash
python -c "import numpy, PIL, matplotlib, pymupdf, yaml, jsonschema; print('python deps ok')"
blender --version   # or set BLENDER_EXE=/path/to/blender
```

If Blender is not on `PATH`, set `BLENDER_EXE` before running render commands. If Blender
is unavailable, you can still run topology validation, 3D layout solving, physics checks,
vector annotation, and 2D stack cross-sections.

---

## Progressive Disclosure — Read References Only When Needed

Do **not** guess component IDs, port names, YAML fields, or visual thresholds. Read only
the specific reference file required for the current step:

| When you need... | Read this file |
|---|---|
| Available 32 optical component IDs (v1.3.0), default dimensions, port names/directions, and `handedness` | `references/components_spec.json` |
| Dual-layer optical material registry (30 canonical materials + 7 aliases: physical $n(\lambda)$ + Blender 5.1+ PBR) | `references/materials_spec.json` |
| Ready-made 3D optical topology examples (THz-TDS, pump-probe, confocal, angle-resolved, PhC reflection) | `references/topology_templates.json` |
| Exact JSON structure for writing a new topology or validating a solved layout | `references/schemas/topology.schema.json` and `references/schemas/layout.schema.json` |
| Exact YAML structure for a figure spec (`source`, `scene`, `camera`, `beams`, `annotation`, `checks`) | `references/schemas/figure.schema.json` |
| Camera presets, lighting scale, wavelength false-color rules, and publication style benchmarks | `references/style_guide.md` |
| Working self-contained YAML examples (topology mode, stack mode, label YAML) | `specs/pump_probe_demo.yaml`, `specs/fig1_device.yaml`, `specs/thz_tds.yaml` |

---

<!-- BEGIN:AUTO_ASSET_INDEX -->
## Supported Asset Routing Index (`v1.3.0` — 32 Components | 30 Materials | 5 Templates)

> Auto-synced from `references/components_spec.json`, `references/materials_spec.json`, `references/topology_templates.json`, and `corpus/structured/*.yaml` via `python scripts/sync_skill_index.py`. Do **not** invent component, material, or template IDs outside this index.

### Component Vocabulary (32 Components, Dual LOD: `schematic <= 2k tris`, `hero <= 50k tris`)

| Category | Count | Canonical Component IDs |
|---|---:|---|
| **Sources** | 2 | `laser_source`, `thz_emitter_pca` |
| **Detectors** | 3 | `camera_ccd`, `detector_photodiode`, `spectrometer` |
| **Lenses & Refractive Optics** | 6 | `aspheric_achromatic_lens`, `lens_biconvex`, `lens_cylindrical`, `lens_plano_convex`, `thz_filter`, `thz_lens` |
| **Microscopy & Imaging** | 1 | `objective_lens` |
| **Mirrors & Reflective Optics** | 3 | `mirror_flat_45`, `oap_mirror`, `prism_retroreflector` |
| **Beam Splitters & Dichroics** | 3 | `bs_cube`, `bs_plate`, `dichroic_mirror` |
| **Polarization & Faraday Isolation** | 5 | `optical_isolator` *(unidirectional)*, `polarizer`, `waveplate_half`, `waveplate_quarter`, `wire_grid_polarizer` |
| **Spectral Filters** | 1 | `optical_filter_bandpass_notch` |
| **Fiber Optics & Coupling** | 2 | `fiber_collimator`, `single_mode_fiber_patch` *(mode: patch|spool)* |
| **Nonlinear & Electro-Optic Crystals** | 1 | `znte_crystal` |
| **Stages, Samples, Apertures & Dumps** | 5 | `beam_dump`, `delay_line`, `multilayer_sample`, `pinhole`, `sample_stage` |

- **Fiber Routing (`single_mode_fiber_patch`)**: supports `mode: "patch"` (straight inline or curved 3D C1 Bezier fiber routing with `route_bezier: true`, automatic obstacle avoidance `>= 5 mm`, and `< 0.01°` port tangent match without disturbing free-space straight-line solving) and `mode: "spool"` (standalone coiled fiber spool).
- **Unidirectional Isolation (`optical_isolator`)**: modeled with a raised directional arrow relief along `+X` and enforced in `layout_solver` & `physics_check` (`E_ISOLATOR_REVERSE` rejects beams entering `out`, exiting `in`, or opposing the forward port polarity).

### Optical Material Presets (30 Canonical Materials + 7 Compatibility Aliases)

| Material Class | Count | Canonical Material IDs (`references/materials_spec.json`) |
|---|---:|---|
| **Optical Glasses & Substrates** | 4 | `glass_NBK7`, `glass_caf2_znse_kbr`, `glass_fused_silica`, `glass_ule_zerodur` |
| **Nonlinear / EO / AO / Magneto-Optic Crystals** | 8 | `crystal_bbo_lbo`, `crystal_calcite_yvo4`, `crystal_gap_gaas_eo`, `crystal_ktp_ppktp`, `crystal_linbo3_single`, `crystal_teo2_ao`, `crystal_tgg_yig`, `crystal_znte` |
| **Dielectric Thin Films & Waveguides** | 5 | `dielectric_si3n4`, `dielectric_ta2o5`, `dielectric_tio2`, `film_poly_linbo3`, `glass_SiO2` |
| **Optical Coatings** | 1 | `coating_ito_dichroic` |
| **Metals & Mounts** | 4 | `metal_aluminum`, `metal_anodized_black`, `metal_gold`, `metal_protected_silver` |
| **Semiconductors & IR/THz Detectors** | 4 | `glass_Si`, `semiconductor_gaas`, `semiconductor_ingaas_mct`, `semiconductor_si_hr` |
| **Optical Polymers** | 1 | `polymer_tpx` |
| **Immersion Liquids** | 1 | `oil_immersion_index` |
| **Generic / Helper Presets** | 2 | `sample_material`, `window_red` |

- **Registered Aliases**: `SiO2` -> `glass_SiO2`, `Ta2O5` -> `dielectric_ta2o5`, `dichroic_coating` -> `coating_ito_dichroic`, `ito` -> `coating_ito_dichroic`, `phc_sio2` -> `glass_SiO2`, `phc_ta2o5` -> `dielectric_ta2o5`, `silicon` -> `glass_Si`.

### Built-in Optical Topology Templates (5 Ready-to-Solve Templates)

| Template ID (`references/topology_templates.json`) | Description | Nodes / Beams |
|---|---|---:|
| `thz_tds` | 太赫兹时域光谱 | 13 / 13 |
| `angle_resolved_micro_spectroscopy` | 角分辨微区光谱（后焦面成像） | 6 / 7 |
| `confocal_collection` | 共聚焦 / 显微收集光路 | 8 / 9 |
| `reflective_pump_probe` | 反射式泵浦-探测光路 | 9 / 10 |
| `metal_photonic_crystal_reflection` | 金属 / 光子晶体角分辨反射测量 | 6 / 5 |

- **Structured Reference Corpus (`corpus/structured/*.yaml`)**: 18 verified OA/vendor setups across 6 categories (`ultrafast_nonlinear`, `terahertz_spectroscopy`, `microscopy_imaging`, `interferometry_quantum`, `fiber_integrated_photonics`, `multilayer_nanophotonics`).
<!-- END:AUTO_ASSET_INDEX -->

---

## Standard Operating Procedure (SOP)

### Step 1 — Parse Requirements & Select Mode

Identify which of the four workflows matches the user's request:
1. **3D Optical Bench / Setup (`source.mode: topology`)** — free-space optical paths,
   lasers, beam splitters, lenses, OAPs, delay stages, detectors.
2. **Multilayer Film / Photonic Device (`source.mode: stack`)** — substrate + metal +
   active film + periodic 1D photonic crystal / Bragg stack, with optional exploded view
   or orthogonal cross-section.
3. **Custom Blender Scene Re-rendering & Annotation (`source.mode: golden_blend`)** —
   user already provides a `.blend` scene and only wants wavelength overrides, rendering,
   or vector labeling.
4. **2D Schematic to 3D Reconstruction** — user provides an existing 2D optical setup
   PDF + PNG to extract, solve, and rebuild in 3D.

Clarify missing essentials before authoring: beam wavelengths/bands, key optical elements
in order, target print width (`85 mm` single-column / `120 mm` / `174 mm` double-column),
and output directory.

### Step 2 — Author Topology / Spec Using References

- **For `topology` mode**:
  1. Check `references/topology_templates.json` first; reuse or adapt the closest template.
  2. Look up exact `component` IDs and valid `from_port` / `to_port` names in
     `references/components_spec.json` (for unsupported specialized parts, pick the closest
     geometric prototype and specify semantic function in `role`).
  3. Follow `references/schemas/topology.schema.json` to write `<work_dir>/topology.json`.
  4. Write `<work_dir>/labels.yaml` (`mode: callout` with numbered anchors + bottom legend,
     or `mode: direct` for concise side labels) and `<work_dir>/figure.yaml` following
     `references/schemas/figure.schema.json` (set `source.topology: "topology.json"`).
- **For `stack` mode**:
  - Define `source.layers` with both `real_thickness_nm` (true physical thickness for
    captions) and `display_thickness` (mm, schematic visibility); consult
    `references/style_guide.md` for layer material styling.
- **Color & scale conventions** (details in `references/style_guide.md`):
  - Right-handed coordinates, `+Z` up, primary optical axis `+X`, `1 BU = 1 mm`.
  - Non-visible bands (`THZ`, `MIR`, `NIR`, `UV`) must use distinct pseudo-colors declared
    in the legend/caption; set `wavelength_nm: null` for `THZ`/`MIR` in topology JSON.

### Step 3 — Validate Topology & Solve 3D Physics Layout

Always validate and solve **before** launching Blender:

```bash
# 1. Validate component IDs, port names, and beam bands
python "<SKILL_DIR>/scripts/validate.py" --topology "<work_dir>/topology.json"

# 2. Solve physically valid 3D positions & rotations (exit 0 = feasible, exit 2 = conflict)
python "<SKILL_DIR>/scripts/layout_solver.py" \
  --topology "<work_dir>/topology.json" \
  --output-dir "<work_dir>/solved"

# 3. Verify solved layout geometry & optical physics
python "<SKILL_DIR>/scripts/validate.py" --layout "<work_dir>/solved"
python "<SKILL_DIR>/scripts/physics_check.py" --layout "<work_dir>/solved"
```

If `layout_solver.py` exits with code `2` or `physics_check.py` reports hard errors
(`E_PORT_DIR`, `E_GAP`, `E_OVERLAP`, `E_ENERGY`, `E_SOLID`, `E_ISOLATOR_REVERSE`), inspect the structured JSON
conflict codes, fix the topology/ports/handedness, and re-run until feasible with 0 hard errors.

### Step 4 — Build, Render & Annotate End-to-End

Run the single-command figure pipeline with automated dual quality gates (`--check`):

```bash
python "<SKILL_DIR>/scripts/figure.py" all "<work_dir>/figure.yaml" \
  --output-dir "<output_dir>" \
  --check
```

Useful variants:
- **Fast parameter sweep (no YAML editing)**: append `--set beams.0.wavelength_nm=532`
  or `--set scene.samples=32`.
- **Standalone annotation on an existing render**:
  ```bash
  python "<SKILL_DIR>/scripts/annotate.py" \
    --image render.png --anchors anchors.json --labels labels.yaml \
    --out "<output_dir>/fig_out" --width 174 --font 6.2 --dpi 300
  ```
- **2D schematic reconstruction**:
  ```bash
  python "<SKILL_DIR>/scripts/reconstruct.py" \
    --pdf input.pdf --png input.png --output-dir "<output_dir>"
  ```
- **Deterministic provenance & reproducibility verification** (use `engine: CYCLES`,
  fixed `seed`, `denoise: false`):
  ```bash
  python "<SKILL_DIR>/scripts/provenance.py" record "<work_dir>/figure.yaml" --output-dir "<output_dir>"
  python "<SKILL_DIR>/scripts/provenance.py" --reproduce "<output_dir>/provenance.json"
  ```
- **Component library contact sheet & isolated QA thumbnails** (Blender headless):
  ```bash
  # Full 8x4 dual-LOD showcase matrix (add --update-showcase to refresh docs/assets/contact_sheet_showcase.png)
  blender -b --python-exit-code 1 -P "<SKILL_DIR>/scripts/build_all.py" -- \
    --lod both --res 3200 2000 --output-dir "<output_dir>"

  # Batch isolated thumbnails with component ID, 3D port arrows, and 3D AABB wireframe
  blender -b --python-exit-code 1 -P "<SKILL_DIR>/scripts/build_all.py" -- \
    --new-only --thumbnails --show-ports --show-bbox --lod hero --output-dir "<output_dir>"
  ```
- **Incremental asset ingestion QA & `SKILL.md` routing index sync**:
  ```bash
  python "<SKILL_DIR>/scripts/sync_skill_index.py"
  python "<SKILL_DIR>/scripts/validate_assets.py" --blender auto
  ```

### Step 5 — Quality Gate Verification & Delivery

Inspect `<output_dir>/check_report.json` and `<output_dir>/annotate_report.json` before
delivering files to the user:
- **Physics gate (`ok: true`)**: port axis error `< 0.01°`, component AABB clearance `>= 5 mm`,
  energy conservation, no opaque collisions.
- **Visual gate (`ok: true`)**: zero label overlap (`max_label_iou <= 0.01`), `out_of_bounds == 0`,
  editable true-text PDF (`min_font_pt >= 5.0`), whitespace ratio within `[0.15, 0.90]`.
- Visually inspect the generated PNG when image reading is available to verify framing,
  label readability, and beam clarity. If framing or label placement needs refinement,
  adjust `camera` (`azimuth_deg`, `elevation_deg`, `margin`) or `labels.yaml` and re-run
  `scripts/figure.py all ... --check`.

Deliver the final artifacts to the user: `<stem>.pdf` (editable vector text), `<stem>.svg`,
`<stem>.png`, `scene.blend`, `layout.json`, and `check_report.json`.

---

## Failure Recovery Matrix (Self-Healing Guide)

| Code / Gate | Root Cause | Deterministic Fix |
|---|---|---|
| `E_PORT_DIR` | Beam direction mismatches port axis (`> 0.01°`) or impossible 180° fold | Check `from_port`/`to_port` names in `components_spec.json`; flip OAP `handedness` (`rh`/`lh`) or insert a `mirror_flat_45` |
| `E_OVERLAP` | Two component AABBs closer than `5 mm` | Increase illustrative spacing between the two `nodes` in `topology.json` (or enable `route_bezier: true` on `single_mode_fiber_patch`) |
| `E_GAP` | Disconnected node or missing beam segment | Verify every node appears in at least one beam and the graph is connected |
| `E_ENERGY` | Splitter arm `power` values do not sum to `1.0 ± 0.01` | Set explicit `power` weights (e.g., `0.5` / `0.5`) on all outgoing arms of `bs_cube`/`bs_plate`/`dichroic_mirror` |
| `E_FOCUS` / `E_NA` | Focal leg deviates from component EFL or beam cone disagrees with `NA` | Adjust distance to `focus` port near nominal EFL (or let `layout_solver.py` solve from `topology.json`) |
| `E_SOLID` | Stray beam intersects an opaque body (`mirror`, `detector`, `optical_isolator`) | Reroute beam via mirror or offset vertical/lateral leg height in `topology.json` |
| `E_ISOLATOR_REVERSE` | Beam enters `optical_isolator.out`, exits `in`, or opposes `+dir` | Wire forward (`to_port: "in"`, `from_port: "out"`) and align isolator orientation with beam propagation |
| `W_LABEL_OVERLAP` / `W_OOB` | Callout/direct labels overlap (`IoU > 0.01`) or exit canvas | Switch `labels.yaml` to `mode: callout`, reduce `font_pt` (keep `>= 5.0`), or increase `camera.margin` |
| `W_MIN_FONT` | Smallest PDF text `< 5.0 pt` | Raise `annotation.font_pt` to `5.8–6.5` (or widen `annotation.width_mm` from `85` to `120`/`174`) |
| `W_WHITESPACE` | Background whitespace outside `[0.15, 0.90]` | Adjust `camera.margin` (target `~0.08`) or camera `elevation_deg`/`azimuth_deg` |

---

## Minimal End-to-End Golden Example

**User request**: *"Draw a 1550 nm laser passing through a Faraday optical isolator into a photodiode detector (single-column 85 mm figure)."*

1. Write `<work_dir>/topology.json`:
   ```json
   {
     "id": "iso_demo",
     "nodes": [
       {"id": "L1", "component": "laser_source", "position": [0, 0, 0]},
       {"id": "ISO", "component": "optical_isolator", "position": [110, 0, 0]},
       {"id": "PD", "component": "detector_photodiode", "position": [220, 0, 0]}
     ],
     "beams": [
       {"id": "b1", "from": "L1", "from_port": "out", "to": "ISO", "to_port": "in", "band": "NIR", "wavelength_nm": 1550},
       {"id": "b2", "from": "ISO", "from_port": "out", "to": "PD", "to_port": "in", "band": "NIR", "wavelength_nm": 1550}
     ]
   }
   ```
2. Write `<work_dir>/figure.yaml`:
   ```yaml
   id: iso_demo
   source: {mode: topology, topology: topology.json}
   scene: {engine: BLENDER_EEVEE, resolution: [1600, 1000], samples: 32}
   camera: {azimuth_deg: -28, elevation_deg: 28, margin: 0.08}
   output: {dir: ./out_iso_demo, stem: iso_demo}
   checks: {physics: true, visual: true}
   ```
3. Validate, solve, render, and verify:
   ```bash
   python "<SKILL_DIR>/scripts/validate.py" --topology "<work_dir>/topology.json"
   python "<SKILL_DIR>/scripts/figure.py" all "<work_dir>/figure.yaml" --output-dir "<work_dir>/out_iso_demo" --check
   ```
4. **Acceptance criteria**: exit code `0`, `check_report.json` has `ok: true`, and `iso_demo.{png,pdf,svg}` + `layout.json` are written strictly inside `<work_dir>/out_iso_demo`.

---

## Hard Engineering Rules

1. **Always pass `--python-exit-code 1`** to every direct `blender -b -P ...` invocation so
   Python tracebacks never exit silently with code `0`.
2. **Never call `bpy.ops.wm.read_factory_settings()`** in custom Blender snippets (breaks
   installed add-ons/bridges); clear objects and orphan datablocks explicitly via
   `optics_kb.core.utils.clear_blender_scene()`.
3. **Never outline PDF text with `path_effects`**; keep `pdf.fonttype = 42` so journal
   typesetters and authors can edit labels in Illustrator/Inkscape.
4. **Never write user outputs into `<SKILL_DIR>`**; always pass `--output-dir`.
