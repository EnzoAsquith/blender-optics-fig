# 光学顶刊图例语料库（C1）

- **抓取日期**：2026-12-01
- **样本总量**：64 张（每类目标 16 张）
- **数据源**：OpenAlex REST API + Springer Nature OA CDN 原图 + Crossref REST API 100% DOI 解析校验

## 1. 检索式（OpenAlex，限定 ISSN 2047-7538 / 2041-1723 / 2399-3650 / 2045-2322，OA 且 2022 年起）

- **`device_structure`**（实收 16 张）：`photonic crystal metasurface multilayer heterostructure optical device schematic`
- **`free_space_optics`**（实收 16 张）：`terahertz time-domain spectroscopy pump-probe optical setup interferometer laser`
- **`microscopy`**（实收 16 张）：`confocal fluorescence super-resolution optical microscopy objective imaging`
- **`chip_photonics`**（实收 16 张）：`silicon photonics lithium niobate photonic integrated circuit waveguide microring`

## 2. 纳入与排除标准

- **纳入**：
  1. 开放获取光学/物理顶刊（*Light: Science & Applications*、*Nature Communications*、*Communications Physics*、*Scientific Reports*）；
  2. Crossref API `https://api.crossref.org/works/<doi>` 返回 HTTP 200 且 DOI 严格一致；
  3. 含明确开放许可（CC-BY-4.0 等），许可字段非空；
  4. 原图宽度 ≥ 800 px（PNG），统一取论文首图 `Fig. 1`（顶刊中多为总体架构/原理/实验光路图）。
- **排除**：
  1. DOI 无法解析或无开放许可字段；
  2. 像素宽度 < 800 px 或原图无法下载；
  3. `(DOI, 图号)` 重复项。

## 3. 期刊分布

- Nature Communications: 37
- Light Science & Applications: 15
- Scientific Reports: 10
- Communications Physics: 2

## 4. 许可说明与本地复现

本仓库仅纳入元数据（`corpus.csv`）、抓取/校验/统计脚本及聚合统计产物（`corpus_stats.{json,md}`、`corpus_stats_plots.png`）。原始论文图（`corpus/img/`，64 张中含 49 张 `CC-BY-4.0` 与 15 张 `CC-BY-NC-ND`）不随 Git 仓库分发；如需本地复现统计，请按需运行：

```bash
python corpus/fetch_corpus.py
python corpus/verify_corpus.py
python corpus/corpus_stats.py --verify-determinism
```

---

## 5. 结构化光路参考语料库（C4：`corpus/structured/`）

在 C1 图像统计语料基础上，新增 `corpus/structured/` 结构化光路/器件参考语料库，按 6 大实验场景各收录 3 套（共 **18 套**）真实开放获取顶刊（*Optica*、*Optics Express*、*Light: Science & Applications*、*Nature Photonics*）、arXiv `physics.optics` 及 Thorlabs 官方应用笔记案例：

- `corpus/structured/01_ultrafast_nonlinear.yaml` — 超快与非线性光学（泵浦-探测、Z-scan、OPCPA/光栅压缩器）
- `corpus/structured/02_terahertz_spectroscopy.yaml` — 太赫兹与光谱测量（THz-TDS/EOS、FTIR/上转换红外、光纤共聚焦拉曼）
- `corpus/structured/03_microscopy_imaging.yaml` — 显微与微区成像（共聚焦 SPAD、倒置转盘荧光、k-space BFP 傅里叶显微）
- `corpus/structured/04_interferometry_quantum.yaml` — 干涉与量子/精密测量（PDH 稳频光学腔、单光子 MZI、偏振 Sagnac）
- `corpus/structured/05_fiber_integrated_photonics.yaml` — 光纤与集成光子耦合（SMF 自由空间耦合、2D 光栅耦合 SOI、可见光 Si3N4 端面耦合）
- `corpus/structured/06_multilayer_nanophotonics.yaml` — 多层膜与微纳光子器件剖面（TFLN 电光调制器、TiO2 超表面、μFP DBR 腔与 Si3N4 PIC）
- `corpus/structured/schema.json` — 结构化语料 JSON Schema（Draft 2020-12）

本部分严格**不复制任何受版权限制的论文或厂商原图**，仅保存结构化光路拓扑、波长/光束样式、视角构图建议及与 `references/components_spec.json`（v1.2.0 基线 27 元件 + 13 材质 → 当前 v1.3.0 已扩展至 **32 元件 + 30 材质**）的覆盖/缺口映射。缺口统计分析与 Wave 2–3 优先入库清单见 `docs/collection_gap_report.md`。

本地校验与统计导出命令：

```bash
python corpus/verify_structured_corpus.py
python corpus/verify_structured_corpus.py --offline --dump-stats
```
