---
name: blender-optics-fig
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

Verify host Python (`>= 3.12`) dependencies (`numpy`, `pillow`, `matplotlib`, `PyMuPDF`, `PyYAML`)
and Blender (`>= 5.0`, tested on `5.1.0`):

```bash
python -c "import numpy, PIL, matplotlib, pymupdf, yaml; print('python deps ok')"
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
| Available 27 optical component IDs, default dimensions, port names/directions, and `handedness` | `references/components_spec.json` |
| Ready-made 3D optical topology examples (THz-TDS, pump-probe, confocal, angle-resolved, PhC reflection) | `references/topology_templates.json` |
| Exact JSON structure for writing a new topology or validating a solved layout | `references/schemas/topology.schema.json` and `references/schemas/layout.schema.json` |
| Exact YAML structure for a figure spec (`source`, `scene`, `camera`, `beams`, `annotation`, `checks`) | `references/schemas/figure.schema.json` |
| Camera presets, lighting scale, wavelength false-color rules, and publication style benchmarks | `references/style_guide.md` |
| Working self-contained YAML examples (topology mode, stack mode, label YAML) | `specs/pump_probe_demo.yaml`, `specs/fig1_device.yaml`, `specs/thz_tds.yaml` |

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
(`E_PORT_DIR`, `E_GAP`, `E_OVERLAP`, `E_ENERGY`, `E_SOLID`), inspect the structured JSON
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
- **Component library contact sheet** (Blender headless):
  ```bash
  blender -b --python-exit-code 1 -P "<SKILL_DIR>/scripts/build_all.py" -- \
    --lod schematic --res 1600 1200 --output-dir "<output_dir>"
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

## Hard Engineering Rules

1. **Always pass `--python-exit-code 1`** to every direct `blender -b -P ...` invocation so
   Python tracebacks never exit silently with code `0`.
2. **Never call `bpy.ops.wm.read_factory_settings()`** in custom Blender snippets (breaks
   installed add-ons/bridges); clear objects and orphan datablocks explicitly via
   `optics_kb.core.utils.clear_blender_scene()`.
3. **Never outline PDF text with `path_effects`**; keep `pdf.fonttype = 42` so journal
   typesetters and authors can edit labels in Illustrator/Inkscape.
4. **Never write user outputs into `<SKILL_DIR>`**; always pass `--output-dir`.
