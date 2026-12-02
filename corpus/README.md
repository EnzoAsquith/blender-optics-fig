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
