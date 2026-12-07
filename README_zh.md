# blender-optics-fig

<p align="center">
  <a href="README.md">English</a> | <b>简体中文</b>
</p>

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](pyproject.toml)
[![Blender 5.1](https://img.shields.io/badge/Blender-5.1%2B-F5792A.svg)](https://www.blender.org/)

基于 **Blender + Python** 的声明式、经过物理校验的科研级 3D 光学插图自动化流水线：
**光路拓扑 / 图规格 YAML → 3D 光学布局求解器 → Blender 程序化建模与渲染 → 零重叠矢量 PDF 标注 → 物理与视觉双质量门禁**。

---

## 效果展示

| 3D THz-TDS 光路图（`120 mm`） | 多层光子晶体器件图（`85 mm` 单栏图） | 32 个程序化光学元件库 |
| :---: | :---: | :---: |
| ![THz-TDS 效果展示](docs/assets/thz_tds_showcase.png) | ![Fig.1 器件效果展示](docs/assets/fig1_device_showcase.png) | ![元件接触表效果展示](docs/assets/contact_sheet_showcase.png) |

---

## 核心能力

- **单一事实源光学元件词表（`references/components_spec.json`, v1.3.0）**：内置 32 类参数化光学元件（透镜、消色差/非球面双胶合透镜、反射镜、离轴抛物面镜 OAP、立方分束器、波片、带通/陷波滤光片、法拉第光隔离器、光纤准直器、3D Bezier/盘绕卷单模光纤跳线、光学延迟线、多层膜叠层、探测器等），依托 30 种标准光学材料（`references/materials_spec.json`），支持双档细节等级 LOD（`schematic` 示意档 ≤ 2,000 面 / `hero` 精细档 ≤ 50,000 面）。
- **3D 物理布局求解器（`optics_kb.core.layout_solver`）**：将抽象光路拓扑求解为物理成立的 3D 坐标与姿态（端口轴线夹角误差 < 0.01°，元件包围盒间距 ≥ 5 mm），不可解时输出结构化冲突错误码。
- **高斯光束物理计算（`optics_kb.core.optics_math`）**：内置解析光斑半径 $w(z)$、瑞利长度 $z_R$、ABCD 矩阵传播、数值孔径 NA 半角与菲涅耳反射率计算，直接驱动 3D 光束包络建模。
- **声明式图规格 DSL（`optics_kb.pipeline.figure`）**：单条命令完成 `build | render | annotate | all --check`，支持 `--set` 单参数覆盖与全链路哈希溯源复现（`optics_kb.pipeline.provenance`）。
- **内容感知矢量标注（`optics_kb.pipeline.annotate`）**：零重叠（`IoU = 0`）编号引线与直接标注，导出可编辑真文字 PDF（`pdf.fonttype = 42`）与 SVG。
- **物理与视觉双门禁（`optics_kb.checks`）**：自动化物理检查（端口对齐、连通性、分束能量守恒、焦距、实体穿模）+ 视觉质量检查（标签重叠、最小字号、留白比例、CIELAB $\Delta E$ 色差、SSIM）。
- **2D 示意图反推 3D 场景（`optics_kb.reconstruct`）**：从 2D 光学示意图半自动提取元件与光束特征，结合物理约束重建为可求解的 3D 光路场景。

---

## 目录结构

```text
blender-optics-fig/
├── SKILL.md                       # 跨平台 Agent Skill 入口（兼容 Claude Code / Codex / Antigravity / Cursor）
├── README.md / README_zh.md       # 面向人类开发者的中英双语首页
├── build_all.py                   # 根目录兼容入口（转发至 scripts/build_all.py）
├── pyproject.toml                 # 包元数据与 CLI 命令行入口
├── requirements.txt               # 宿主 Python >= 3.12 依赖
├── scripts/                       # 跨工作目录自举的可执行 CLI 脚本（无需 pip install 可直跑）
├── references/                    # 元件词表、拓扑模板、JSON Schema 与视觉风格规范（单一事实源）
├── optics_kb/                     # 核心 Python 包（core、blender、pipeline、checks、reconstruct）
├── specs/                         # 仓内自包含的图规格 YAML 与论文导出模板
├── corpus/                        # 顶刊开放获取视觉语料元数据、脚本与定量统计
├── eval/                          # 回归基准评测脚本与基线指标
├── docs/                          # 展示图、外部参考清单与 2D 反推报告
└── tests/                         # 单元测试、集成测试与 Blender 无头验证套件
```

---

## 安装指南

### 1. 宿主 Python 环境（Python 3.12+）

```bash
git clone https://github.com/EnzoAsquith/blender-optics-fig.git
cd blender-optics-fig

# 标准非可编辑安装（wheel 自动随包附带 references/ 资产，可在任意目录直接调用）：
pip install .

# 或可编辑开发安装（在任意本地项目中直接调用 `optics-*` CLI 命令）：
pip install -e .
```

> **版本号说明**：包与流水线引擎版本为 `v2.0.0`（`pyproject.toml`）；光学资产词表独立演进（`components_spec.json` 为 `v1.3.0` / 32 个元件，`materials_spec.json` 为 `v1.0.0` / 30 种标准材质 + 7 别名）。

### 2. Blender 5.0+（已在 Blender 5.1.0 验证）

安装 [Blender](https://www.blender.org/download/)，并任选以下方式之一使其可被自动发现：
- 将 Blender 加入系统 `PATH`（确保终端可直接运行 `blender --version`），**或者**
- 配置 `BLENDER_EXE` 环境变量：
  ```bash
  # Windows (PowerShell)
  $env:BLENDER_EXE = "C:\Program Files\Blender Foundation\Blender 5.1\blender.exe"

  # macOS
  export BLENDER_EXE="/Applications/Blender.app/Contents/MacOS/Blender"

  # Linux
  export BLENDER_EXE="/usr/bin/blender"
  ```

---

## 快速开始

以下命令均 **100% 仓内自包含**，克隆仓库后可直接运行：

```bash
# 1. 校验光学元件词表并求解全部 5 套拓扑模板
python -m optics_kb.core.validate
python -m optics_kb.core.layout_solver --all --out out/
python -m optics_kb.checks.physics --layout out/

# 2. 生成出版级 3D 插图 + 物理/视觉双门禁（需要 Blender）
python -m optics_kb.pipeline.figure all specs/pump_probe_demo.yaml --check
python -m optics_kb.pipeline.figure all specs/fig1_device.yaml --check
python -m optics_kb.pipeline.figure all specs/thz_tds.yaml --check

# 3. 单参数覆盖（将 800 nm 泵浦/探测光束切换为 532 nm 绿光）
python -m optics_kb.pipeline.figure all specs/thz_tds.yaml --out out/thz_532nm --set beams.0.wavelength_nm=532

# 4. 记录全链路溯源清单并验证逐字节确定性复现
python -m optics_kb.pipeline.provenance record specs/fig1_device.yaml --out out/prov_demo
python -m optics_kb.pipeline.provenance --reproduce out/prov_demo/provenance.json

# 5. 在 Blender 无头模式下渲染 32 元件双档 LOD 接触表
blender -b --python-exit-code 1 -P build_all.py -- --lod both --res 3200 2000 --out out/
```

执行 `pip install -e .` 后，还可直接使用简短命令：`optics-figure`、`optics-layout`、`optics-validate`、`optics-provenance`、`optics-export`。

---

## 作为跨平台 Agent Skill 使用

本仓库完整遵循开放 [`SKILL.md`](SKILL.md) 规范，可直接作为通用 Skill 接入 **Claude Code**、**Codex**、**Antigravity**、**Cursor** 等智能体，无需 `pip install -e .`，在任意外部项目目录通过 `scripts/*.py --output-dir <目录>` 即可安全调用：

```bash
# 示例：克隆至 Claude Code 全局技能目录（或 ~/.codex/skills/、~/.gemini/antigravity/skills/、~/.cursor/skills/）
git clone https://github.com/EnzoAsquith/blender-optics-fig.git ~/.claude/skills/blender-optics-fig
```

---

## 应用到自己的论文 / 私人项目

本仓库将通用绘图引擎与私人项目配置完全解耦：

1. **路径与环境变量展开**：YAML 中所有路径字段自动展开 `~` 与 `${ENV_VAR}`，并优先相对 YAML 文件自身所在目录解析。
2. **私人配置存放**：将个人论文专用的 YAML 或自定义 `.blend` 配置存放在你的论文目录中，或存放在本仓已被 `.gitignore` 忽略的 `local/` 目录下：
   ```bash
   optics-figure all /path/to/your_paper/specs/my_setup.yaml --check
   ```
3. **论文插图同步导出**：复制 [`specs/paper_figures.example.yaml`](specs/paper_figures.example.yaml) 到你的项目目录，通过 `--target` 或环境变量 `THESIS_EXPORT_DIR` 指定同步目标：
   ```bash
   optics-export --config local/specs/paper_figures.yaml --target /path/to/thesis/figures
   ```
4. **自定义金标回归评测**：无需修改仓库追踪文件，直接指定私人评测清单即可运行：
   ```bash
   python eval/run_all.py --manifest local/golden_manifest.json --baseline local/baseline.json
   ```

---

## 测试与顶刊语料复现

```bash
# 素材增量入库质检与 SKILL.md 路由索引同步校验
python scripts/sync_skill_index.py --check
python scripts/validate_assets.py --blender auto
python eval/run_all.py --assets-only
python corpus/verify_structured_corpus.py --offline

# 纯 Python 与 pytest 测试套件（无需 Blender；未安装 Blender 时自动优雅跳过渲染子测试）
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

# Blender 无头测试（务必带 --python-exit-code 1 防止异常静默返回 0）
blender -b --python-exit-code 1 -P tests/test_builders.py
blender -b --python-exit-code 1 -P tests/test_lod.py
blender -b --python-exit-code 1 -P tests/test_stacks.py

# 端到端出图、溯源与基线回归测试（需要 Blender >= 5.0）
python tests/test_figure.py
python tests/test_provenance.py
python tests/test_eval.py
```

### 复现开放获取顶刊视觉语料库（`corpus/`）

原始顶刊 PNG 图片不纳入 Git（既为控制仓库体积，也因 64 张原图中有 15 张属于 `CC-BY-NC-ND` 许可）。仓库保留了完整元数据（`corpus/corpus.csv`）与聚合统计结果（`corpus/corpus_stats.json`、`corpus/corpus_stats.md`）。如需在本地拉取并复现全部 64 张原图的统计分析：

```bash
python corpus/fetch_corpus.py
python corpus/verify_corpus.py
python corpus/corpus_stats.py --verify-determinism
```

---

## 核心工程约定

- **坐标系与尺度**：右手系、`+Z` 向上、主光轴 `+X`、`1 BU = 1 mm`；相机裁剪 `clip_start = 10`、`clip_end >= 30000`；面积光功率按 $(\text{span}/400)^2 \times 7\times10^5\text{ W}$ 缩放。
- **PDF 矢量保真**：始终保持 `pdf.fonttype = 42` 且禁用文字描边转路径，确保导出 PDF 在 Illustrator / Inkscape 中可自由选中与编辑文字。
- **视觉风格基准**：[`references/style_guide.md`](references/style_guide.md) 中的全部定量视觉参数均由 64 张顶刊 OA 图语料统计支撑，并通过 `optics_kb.pipeline.check_claims` 自动审计。

## 开源协议

基于 [MIT License](LICENSE) 发布。
