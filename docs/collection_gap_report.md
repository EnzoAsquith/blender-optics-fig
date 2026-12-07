# 光学参考语料库扩充与元件/材质缺口统计报告

> **v1.3.0 入库进展摘要（截至 2026-12）**：
> - **光学材质缺口**：已全部清零（**15/15** 缺口材质正式入库至单一数据源 `references/materials_spec.json`，当前共 **30 种标准材质 + 7 兼容别名**，并已修复 `dichroic_coating` 与 `Ta2O5` 历史脱节）。
> - **光学元件缺口（Wave 1 已落地）**：Top 15 中的 **Wave 1（5/26 种）** 已正式入库至 `references/components_spec.json`（v1.3.0，元件库由 27 扩展至 **32 个**），18 套语料中的缺口节点实例由 **108 降至 59（消减 49 个实例 / 45.4%）**。
> - **后续规划（Wave 2–3）**：剩余 10 个待实现核心元件规格草案保留于 `specs/component_expansion_batch.json`，供后续批次按需迭代。
>
> **原始基线版本**：`references/components_spec.json`（v1.2.0，初始 **27 个核心光学元件** + **13 种基础光学材质**）  
> **语料规模**：`corpus/structured/*.yaml` 共 **18 套**真实发表级光路/器件示意案例（6 大实验场景 × 3 套/类），全部经 `corpus/verify_structured_corpus.py` 完成 JSON Schema 校验、与 27 元件/13 材质库互斥校验及在线 DOI / arXiv / 厂商 URL 可达性验证。  
> **版权与来源合规声明**：本语料库严格遵循“严禁编造、不复制受版权限制图片”原则，所有条目均附带可验证 DOI / arXiv ID / 官方应用笔记 URL 及开放许可或出处说明，仓库内仅保存结构化光路拓扑抽象、元件/材质清单、波段与视觉构图参数。

---

## 1. 新增结构化语料总览（18 套 / 6 大实验场景）

### 1.1 出版物与来源分布

| 来源类型 / 期刊与厂商 | 数量 | 占比 | 许可 / 校验方式 |
|---|---:|---:|---|
| *Optics Express*（含 1 篇 arXiv 双索引） | 7 | 38.9% | Optica Open Access Publishing Agreement v1/v2（Crossref 100% 验证） |
| *Light: Science & Applications* | 5 | 27.8% | CC-BY-4.0（Crossref + Europe PMC 全文核验） |
| *Optica* | 3 | 16.7% | Optica Open Access Publishing Agreement v1/v2（Crossref 100% 验证） |
| *Nature Photonics*（OA） | 1 | 5.6% | CC-BY-NC-ND-4.0（Crossref 100% 验证） |
| arXiv `physics.optics` 预印本 | 1 | 5.6% | arXiv non-exclusive（arXiv API + HTML 图注核验） |
| Thorlabs 官方技术应用笔记 | 1 | 5.6% | 官方技术文档（HTTP 200 核验；仅提取拓扑抽象） |
| **合计** | **18** | **100.0%** | **18/18 在线来源验证通过（0 失败）** |

### 1.2 18 套真实光路/器件案例索引

| # | `source_id` | 场景类别 | 子类型 | 来源（DOI / arXiv / URL） | 年份 | 许可 |
|---:|---|---|---|---|---:|---|
| 1 | `uf_01_pump_probe_tomography` | 超快与非线性光学 | 泵浦-探测 + SHG 零差层析 | `10.1038/s41377-025-01789-y` (*Light Sci. Appl.*) | 2025 | CC-BY-4.0 |
| 2 | `uf_02_zscan_biocl` | 超快与非线性光学 | 开孔/闭孔 Z-scan (1.34 µm) | `10.1364/OE.483978` (*Opt. Express*) | 2023 | Optica OA v2 |
| 3 | `uf_03_opcpa_grating_compressor` | 超快与非线性光学 | 级联晶体 OPCPA + 光栅压缩器 | `10.1364/OE.517431` (*Opt. Express*) | 2024 | Optica OA v2 |
| 4 | `thz_01_eos_tds_optica` | 太赫兹与光谱测量 | 透射式 THz-TDS + 电光采样 | `10.1364/OPTICA.544333` (*Optica*) | 2025 | Optica OA v2 |
| 5 | `thz_02_ftir_upconversion` | 太赫兹与光谱测量 | MIR FTIR 迈克尔逊 + 上转换时域拉伸 | `10.1038/s41377-023-01096-4` (*Light Sci. Appl.*) | 2023 | CC-BY-4.0 |
| 6 | `thz_03_confocal_raman_mmf` | 太赫兹与光谱测量 | 多模光纤共聚焦拉曼光谱成像 | `10.1364/OE.537094` (*Opt. Express*) | 2024 | Optica OA v2 |
| 7 | `mic_01_confocal_spad` | 显微与微区成像 | 激光扫描共聚焦 + SPAD 阵列 | `10.1038/s41377-021-00475-z` (*Light Sci. Appl.*) | 2021 | CC-BY-4.0 |
| 8 | `mic_02_inverted_spinning_disk` | 显微与微区成像 | 倒置转盘共聚焦超分辨荧光 | `10.1038/s41377-025-01930-x` (*Light Sci. Appl.*) | 2025 | CC-BY-4.0 |
| 9 | `mic_03_bfp_kspace_fourier` | 显微与微区成像 | 角分辨 k-space 后焦面傅里叶显微 | `10.1364/OE.439941` (*Opt. Express*) | 2021 | Optica OA v1 |
| 10 | `int_01_pdh_cavity_lock` | 干涉与量子/精密测量 | PDH 高精细度光学参考腔稳频 | `10.1364/OPTICA.507655` (*Optica*) | 2024 | Optica OA v2 |
| 11 | `int_02_mzi_single_photon` | 干涉与量子/精密测量 | 双波长锁相单光子马赫-曾德尔干涉仪 | `10.1364/OE.480569` (*Opt. Express*) | 2023 | Optica OA v2 |
| 12 | `int_03_sagnac_entangled` | 干涉与量子/精密测量 | 偏振 Sagnac 干涉仪 1550 nm 纠缠源 | `10.1364/OE.23.028792` / `arXiv:1510.08191` | 2015 | Optica OA v1 / arXiv |
| 13 | `fib_01_thorlabs_smf_freespace` | 光纤与集成光子耦合 | 自由空间-单模光纤准直耦合平台 | [Thorlabs MFD App Note](https://www.thorlabs.com/mode-field-diameter-mfd-matters-when-coupling-into-single-mode-fibers) | 2024 | Vendor Tech Note |
| 14 | `fib_02_grating_coupler_2d_soi` | 光纤与集成光子耦合 | 垂直 2D 光栅耦合器-SOI 硅光芯片 | `arXiv:2407.14432v2` (`10.48550/arXiv.2407.14432`) | 2024 | arXiv non-exclusive |
| 15 | `fib_03_edge_coupler_sin_visible` | 光纤与集成光子耦合 | 可见光双层 Si3N4 端面耦合芯片平台 | `10.1364/OE.435669` (*Opt. Express*) | 2021 | Optica OA v1 |
| 16 | `nano_01_tfln_mzm_cross_section` | 多层膜与微纳光子器件 | TFLN 微结构行波电极电光调制器剖面 | `10.1364/OPTICA.416155` (*Optica*) | 2021 | Optica OA v1 |
| 17 | `nano_02_dielectric_metasurface` | 多层膜与微纳光子器件 | 全介质 TiO2 纳米柱超表面阵列与表征 | `10.1038/s41377-021-00552-3` (*Light Sci. Appl.*) | 2021 | CC-BY-4.0 |
| 18 | `nano_03_micro_fp_dbr_pic` | 多层膜与微纳光子器件 | 片上 μFP Ta2O5/SiO2 DBR 腔与 Si3N4 PIC | `10.1038/s41566-025-01701-5` (*Nat. Photonics*) | 2025 | CC-BY-NC-ND-4.0 |

---

## 2. 现有 27 元件库与 13 材质库覆盖评估

- **现有 27 元件命中率**：18 套语料共直接命中现有库中 **23/27 个元件**，高频复用前五为 `laser_source`（17/18）、`dichroic_mirror`（9/18）、`mirror_flat_45`（6/18）、`objective_lens`（6/18）、`waveplate_half`（6/18）；但所有 18 套真实光路中**无一套可仅靠现有 27 元件完整无损表达**，平均每套存在 **4.8 个缺口元件**。
- **结构性盲区**：
  1. **光纤与片上集成光子完全空白**：现有 27 元件完全没有光纤（单模/多模/保偏）、光纤准直器、光纤偏振控制器、片上脊形/条形波导及光栅/端面耦合器。
  2. **通用偏振分束、滤光、隔离与非线性晶体缺失**：现有库仅有 `bs_cube`（非偏振）、`thz_filter`（高阻硅片）与 `znte_crystal`（THz 专用），缺乏跨场景通用的 **PBS**、**UV/VIS/NIR 干涉带通/陷波滤光片**、**法拉第光隔离器**和 **BBO/LBO/PPLN/PPKTP 非线性晶体**。
  3. **材质字典脱节**：`components_spec.json` 的 `dichroic_mirror` 已引用 `dichroic_coating`、`specs/fig1_device.yaml` 已使用 `Ta2O5`，但二者均未正式收录进 `meta.material_hints`，导致构建器依赖硬编码兜底。

---

## 3. 元件缺口统计表（按语料出现频次降序，共 26 项）

> 排序规则：按**出现案例数（`case_count` / 18）降序**，同频次按**拓扑节点出现总次数（`node_instances`）降序**，再按 `id` 字母序排列。所有数据由 `python corpus/verify_structured_corpus.py --offline --dump-stats` 确定性生成。

| 排名 | 建议元件 ID | 中文名称 | 英文名称 | 出现案例数 | 占比 | 节点总数 | 跨场景数 (/6) | 当前临时替代 (`fallback`) | 涉及案例 (`source_id`) |
|---:|---|---|---|---:|---:|---:|---:|---|---|
| **1** | `single_mode_fiber_patch` | 单模/多模/保偏光纤跳线与探针 | Optical Fiber Patch / Probe / Spool | **11** | 61.1% | 12 | 5 | 无 (`null`) | `fib_01`, `fib_02`, `fib_03`, `int_01`, `int_02`, `int_03`, `mic_01`, `mic_02`, `nano_03`, `thz_02`, `thz_03` |
| **2** | `optical_filter_bandpass_notch` | 带通 / 截止 / 陷波光学滤光片 | Bandpass / Edge / Notch Spectral Filter | **9** | 50.0% | 9 | 5 | `thz_filter` | `int_02`, `int_03`, `mic_01`, `mic_02`, `mic_03`, `nano_02`, `thz_02`, `thz_03`, `uf_01` |
| **3** | `fiber_collimator` | 光纤准直器 / FiberPort 耦合座 | Fiber Collimator / FiberPort Coupler | **7** | 38.9% | 9 | 4 | `lens_plano_convex` | `fib_01`, `int_01`, `int_02`, `int_03`, `mic_01`, `mic_02`, `thz_02` |
| **4** | `aspheric_achromatic_lens` | 消色差双胶合 / 模压非球面透镜 | Achromatic Doublet / Molded Aspheric Lens | **6** | 33.3% | 13 | 4 | `lens_biconvex` | `fib_01`, `mic_01`, `mic_02`, `mic_03`, `thz_03`, `uf_01` |
| **5** | `optical_isolator` | 法拉第光隔离器 | Faraday Optical Isolator | **6** | 33.3% | 6 | 4 | `polarizer` | `fib_01`, `int_01`, `int_02`, `int_03`, `nano_03`, `uf_03` |
| **6** | `polarizing_bs_cube` | 偏振分束立方 (PBS / DPBS) | Polarizing Beamsplitter Cube (PBS) | **5** | 27.8% | 5 | 3 | `bs_cube` | `fib_01`, `int_01`, `int_03`, `uf_01`, `uf_02` |
| **7** | `fiber_chip_coupler` | 片上光栅 / 端面逆锥耦合器 | On-Chip Grating / Inverse-Taper Edge Coupler | **4** | 22.2% | 6 | 2 | `multilayer_sample` | `fib_02`, `fib_03`, `nano_01`, `nano_03` |
| **8** | `nonlinear_crystal` | 非线性光学晶体（含温控炉/角调架） | Nonlinear Optical Crystal (BBO/LBO/PPLN/PPKTP) | **4** | 22.2% | 6 | 3 | `znte_crystal` | `int_03`, `thz_02`, `uf_01`, `uf_03` |
| **9** | `photonic_waveguide_chip` | 集成光子波导芯片（脊形/条形波导） | Photonic Integrated Waveguide Chip (SOI/SiN/TFLN) | **4** | 22.2% | 4 | 2 | `multilayer_sample` | `fib_02`, `fib_03`, `nano_01`, `nano_03` |
| **10** | `piezo_mirror_stage` | 压电微动反射镜 / 电动一维平移台 | Piezo Mirror Actuator / Motorized Linear Stage | **4** | 22.2% | 4 | 3 | `mirror_flat_45` | `int_02`, `thz_02`, `uf_01`, `uf_02` |
| **11** | `curved_cavity_mirror` | 凹面球面镜 / 高精细度法布里-珀罗腔镜 | Concave Spherical / Fabry-Pérot Cavity Mirror | **3** | 16.7% | 4 | 3 | `oap_mirror` | `int_01`, `nano_03`, `uf_03` |
| **12** | `fiber_polarization_controller` | 光纤偏振控制器（三环式） | Fiber Polarization Controller (FPC) | **3** | 16.7% | 3 | 2 | 无 (`null`) | `fib_02`, `fib_03`, `int_03` |
| **13** | `iris_aperture` | 可变孔径光阑 | Variable Iris Diaphragm | **3** | 16.7% | 3 | 2 | `pinhole` | `mic_03`, `uf_02`, `uf_03` |
| **14** | `power_meter_osa` | 光功率计探头 / 光纤光谱分析仪 | Optical Power Meter / Fiber OSA | **3** | 16.7% | 3 | 1 | `detector_photodiode` | `fib_01`, `fib_02`, `fib_03` |
| **15** | `single_photon_detector` | 单光子探测器 (SPAD 阵列 / SNSPD) | Single-Photon Detector (SPAD / SNSPD) | **3** | 16.7% | 3 | 2 | `detector_photodiode` | `int_02`, `int_03`, `mic_01` |
| 16 | `diffraction_grating` | 衍射光栅（反射/透射式） | Diffraction Grating | 2 | 11.1% | 3 | 2 | `mirror_flat_45` | `thz_03`, `uf_03` |
| 17 | `balanced_photodetector` | 平衡光电探测器 (BPD) | Balanced Photodetector (BPD) | 2 | 11.1% | 2 | 2 | `detector_photodiode` | `thz_01`, `uf_01` |
| 18 | `eom_aom_modulator` | 电光 / 声光调制器 (EOM / AOM) | Bulk Electro-Optic / Acousto-Optic Modulator | 2 | 11.1% | 2 | 1 | `znte_crystal` | `int_01`, `int_02` |
| 19 | `gas_cell_cuvette` | 气体吸收池 / 液体比色皿 | Gas Absorption Cell / Optical Cuvette | 2 | 11.1% | 2 | 2 | `sample_stage` | `thz_02`, `uf_02` |
| 20 | `optical_chopper` | 光学斩波器 | Optical Chopper Wheel | 2 | 11.1% | 2 | 2 | `pinhole` | `thz_01`, `uf_01` |
| 21 | `slm_dmd_modulator` | 空间光调制器 (SLM / DMD) | Spatial Light Modulator / DMD | 2 | 11.1% | 2 | 2 | `mirror_flat_45` | `mic_02`, `thz_03` |
| 22 | `galvo_scanner_pair` | 双轴振镜扫描器 (Galvo X-Y) | X-Y Galvanometer Mirror Scanner | 1 | 5.6% | 1 | 1 | `mirror_flat_45` | `mic_01` |
| 23 | `metasurface_nanopillar_array` | 全介质超表面纳米柱阵列 | Dielectric Metasurface Nanopillar Array | 1 | 5.6% | 1 | 1 | `multilayer_sample` | `nano_02` |
| 24 | `rf_traveling_wave_electrode` | 共面 GSG 微结构行波射频电极 | Coplanar GSG RF Traveling-Wave Electrode | 1 | 5.6% | 1 | 1 | `multilayer_sample` | `nano_01` |
| 25 | `spinning_disk_microlens` | 共聚焦转盘（微透镜与针孔阵列盘） | Spinning-Disk Microlens & Pinhole Rotor | 1 | 5.6% | 1 | 1 | `pinhole` | `mic_02` |
| 26 | `wollaston_prism` | 沃拉斯顿偏振分束棱镜 | Wollaston Polarizing Prism | 1 | 5.6% | 1 | 1 | `bs_cube` | `thz_01` |

---

## 4. 光学材质缺口统计表（按语料出现频次降序，共 15 项）

> 基准：`references/components_spec.json` 当前 `meta.material_hints` 仅含 13 项（`glass_NBK7`, `glass_fused_silica`, `glass_Si`, `glass_SiO2`, `metal_aluminum`, `metal_protected_silver`, `metal_gold`, `metal_anodized_black`, `semiconductor_gaas`, `semiconductor_si_hr`, `crystal_znte`, `polymer_tpx`, `film_poly_linbo3`）。以下 15 种高频光学材料尚未入库：

| 排名 | 建议材质 ID | 中文名称 | 类别 | 出现案例数 | 占比 | 跨场景数 (/6) | 推荐折射率 / PBR 视觉参数要点 |
|---:|---|---|---|---:|---:|---:|---|
| **1** | `coating_ito_dichroic` | 二向色 / ITO 干涉镀膜 | `thin_film_coating` | **8** | 44.4% | 4 | 半透虹彩反射膜（`metallic=0.55`, `roughness=0.12`, `transmission=0.40`）；补齐现有 `dichroic_mirror` 缺失的 `material_hints` 键 |
| **2** | `crystal_tgg_yig` | TGG / YIG 法拉第磁光晶体 | `magneto_optic` | **6** | 33.3% | 4 | TGG `IOR=1.95`（淡青透明柱）；YIG 深红棕金属光泽（1550 nm 隔离器） |
| **3** | `semiconductor_ingaas_mct` | InGaAs / MCT 红外光敏半导体 | `detector_semiconductor` | **6** | 33.3% | 4 | 深蓝灰镜面光敏窗（`base=[0.14, 0.18, 0.28]`, `metallic=0.6`, `roughness=0.15`），用于 1.3–10 µm 探测窗 |
| **4** | `dielectric_ta2o5` | 五氧化二钽 ($\mathrm{Ta_2O_5}$) 高折射率膜 | `high_index_dielectric` | **5** | 27.8% | 4 | `IOR=2.08–2.12`，淡紫蓝高透介质层；同步补齐 `specs/fig1_device.yaml` 已用的 1D PhC DBR 材质 |
| **5** | `crystal_linbo3_single` | 单晶铌酸锂 (X/Z-cut TFLN & PPLN) | `electro_optic_crystal` | **4** | 22.2% | 3 | `IOR=2.21/2.14` @1550 nm，高透青绿晶体（区别于现有不透明/半哑光 `film_poly_linbo3`） |
| **6** | `dielectric_tio2` | 二氧化钛 ($\mathrm{TiO_2}$) 高折射率介质 | `high_index_dielectric` | **4** | 22.2% | 3 | `IOR=2.40` @532 nm，高折澄澈略带暖白高光，可见光超表面与滤光片核心材料 |
| **7** | `crystal_bbo_lbo` | 硼酸盐非线性晶体 (BBO / LBO / YCOB) | `nonlinear_crystal` | **2** | 11.1% | 1 | `IOR=1.61–1.67`，全透明微青晶体块（`transmission=0.95`, `roughness=0.02`） |
| **8** | `crystal_calcite_yvo4` | 方解石 / $\mathrm{YVO_4}$ 双折射晶体 | `birefringent_crystal` | **2** | 11.1% | 2 | `IOR=1.66/1.49`（方解石），高消光比偏振棱镜/沃拉斯顿棱镜材质 |
| **9** | `crystal_ktp_ppktp` | 磷酸钛氧钾 (KTP / PPKTP) 晶体 | `nonlinear_crystal` | **2** | 11.1% | 2 | `IOR=1.74–1.83`，透明微淡蓝紫晶体，用于 532 nm SHG 与 1550 nm SPDC |
| **10** | `dielectric_si3n4` | 氮化硅 ($\mathrm{Si_3N_4}$) 集成波导芯层 | `integrated_waveguide` | **2** | 11.1% | 2 | `IOR=2.00–2.04`，低损耗可见-近红外 PIC 波导（淡蓝灰半透特征色以区别于 `glass_Si` 与 `glass_SiO2`） |
| **11** | `glass_ule_zerodur` | ULE / Zerodur 超低膨胀微晶玻璃 | `specialty_glass` | **2** | 11.1% | 2 | `IOR=1.48`，微磨砂半透琥珀/乳灰玻璃（`roughness=0.25`, `transmission=0.65`），光学腔间隔体 |
| **12** | `oil_immersion_index` | 显微浸润油 ($n = 1.518$) | `immersion_medium` | **2** | 11.1% | 1 | `IOR=1.518`，微黄全透液滴（`transmission=0.98`, `roughness=0.01`） |
| **13** | `crystal_gap_gaas_eo` | GaP / GaSe 宽带太赫兹电光晶体 | `electro_optic_crystal` | **1** | 5.6% | 1 | `IOR=3.19` @800 nm（GaP 琥珀橙半透晶体，区别于亮黄 `crystal_znte`） |
| **14** | `crystal_teo2_ao` | 二氧化碲 ($\mathrm{TeO_2}$) 声光晶体 | `acousto_optic_crystal` | **1** | 5.6% | 1 | `IOR=2.26`，高折无色晶体块 + 侧壁压电换能器镀金电极 |
| **15** | `glass_caf2_znse_kbr` | 中红外光学基底 ($\mathrm{CaF_2}$ / ZnSe / KBr) | `ir_glass_crystal` | **1** | 5.6% | 1 | $\mathrm{CaF_2}$ `IOR=1.41` 无色全透；ZnSe `IOR=2.43` 特征琥珀黄半透（MIR 辨识度极高） |

---

## 5. 下一批优先入库 Top 15 清单（Roadmap Backlog）

基于上述频次统计、跨场景覆盖度以及“是否存在可用临时替代件 (`fallback == null`)”，建议分 **3 个冲刺波次（Wave 1–3）** 将以下 **Top 15 元件**（同步配套其关键光学材质）纳入 `references/components_spec.json`（v1.3.0 / v2.0.0）与 `optics_kb/blender/builders.py`：

| 优先级 | 波次 | 目标元件 ID | 频次 | 建议 `category` | 极简几何基元 (`primitives`) 与端口 (`ports`) 设计要点 | 配套入库材质 (`material_hints`) |
|---:|---|---|---:|---|---|---|
| **1** | Wave 1 | `single_mode_fiber_patch` | 11/18 | `fiber_optics` | 3D Bezier 光纤曲线（黄/蓝外护套 + 透明 `SiO2` 裸纤/插芯端面）；端口 `in` / `out` 支持任意切向；同时支持盘绕光纤卷 (`spool`) 参数 | `glass_fused_silica`（已有） |
| **2** | Wave 1 | `optical_filter_bandpass_notch` | 9/18 | `passive_filter` | `cylinder` 镀膜玻璃圆片 + `torus` 黑色/阳极氧化铝环（边缘标注通带色环）；端口 `in (+X)`、`out (+X)` | `coating_ito_dichroic`, `dielectric_ta2o5`, `dielectric_tio2` |
| **3** | Wave 1 | `fiber_collimator` | 7/18 | `fiber_optics` | 阶梯黑铝镜筒 + 前端 `aspheric` 玻璃面 + 后端 FC/APC 金属螺纹接头；端口 `fiber_in (-X)`、`collimated_out (+X)` | `metal_anodized_black`, `glass_fused_silica` |
| **4** | Wave 1 | `aspheric_achromatic_lens` | 6/18 | `passive_refractive` | 双层胶合圆盘（区分高低折射率胶合缝）或非球面薄凸盘 + 镜环；端口 `in (+X)`、`out (+X)` | `glass_NBK7`, `glass_fused_silica` |
| **5** | Wave 1 | `optical_isolator` | 6/18 | `passive_polarization` | 黑色圆柱磁体外壳 + 内部磁光晶体柱 + 表面单向透射箭头标识；端口 `in (+X)`、`out (+X)`（强约束单向传播） | `crystal_tgg_yig` |
| **6** | Wave 2 | `polarizing_bs_cube` | 5/18 | `passive_splitter` | 立方体玻璃 + 45° 对角线偏振分束膜（带 s/p 偏振语义标记）；端口 `in (+X)`、`transmit (+X, p)`、`reflect (+Z, s)` | `glass_NBK7`, `coating_ito_dichroic` |
| **7** | Wave 2 | `nonlinear_crystal` | 4/18 | `crystal` | 参数化晶体薄片/长方体 + 可选温控炉 (`oven: bool`) 与周期极化条纹 (`poled: bool`)；端口 `in (+X)`、`out (+X)`、`optic_axis (axis)` | `crystal_bbo_lbo`, `crystal_linbo3_single`, `crystal_ktp_ppktp` |
| **8** | Wave 2 | `piezo_mirror_stage` | 4/18 | `actuator` | 镜片/平台 + 背面多层压电陶瓷堆 (`PZT`) 或精密微动导轨 + 行程双向箭头；端口 `in`、`reflect`/`sample_plane`、`travel_axis (axis)` | `metal_protected_silver`, `metal_aluminum` |
| **9** | Wave 2 | `photonic_waveguide_chip` | 4/18 | `integrated_photonics` | 分层衬底 (`Si` + `SiO2` BOX) + 参数化挤出条形/梯形脊形波导（直线/S弯/Y分束）；端口 `wg_in (+X)`、`wg_out (+X)` | `dielectric_si3n4`, `crystal_linbo3_single`, `glass_Si` |
| **10** | Wave 2 | `fiber_chip_coupler` | 4/18 | `integrated_photonics` | 支持 `mode: grating_1d | grating_2d | edge_taper`；端口 `fiber_port (+Z/-X)` 与 `wg_port (+X)` 实现自由空间/光纤到片上耦合 | `glass_Si`, `dielectric_si3n4`, `glass_SiO2` |
| **11** | Wave 3 | `curved_cavity_mirror` | 3/18 | `passive_reflective` | 平凹圆柱玻璃基片 + 前表面高反介质膜弧面 + 可选半透腔体间隔环；端口 `in (+X)`、`reflect (-X)`、`transmit (+X)` | `dielectric_ta2o5`, `glass_ule_zerodur` |
| **12** | Wave 3 | `fiber_polarization_controller` | 3/18 | `fiber_optics` | 底座 + 3 个可倾角光纤绕环（QWP-HWP-QWP 三环经典造型）；端口 `fiber_in`、`fiber_out` | `metal_anodized_black`, `glass_fused_silica` |
| **13** | Wave 3 | `iris_aperture` | 3/18 | `support` | 外圈黑铝环 + 内部 6–8 片重叠虹膜叶片（参数化 `aperture_mm`）；端口 `in (+X)`、`out (+X)` | `metal_anodized_black` |
| **14** | Wave 3 | `power_meter_osa` | 3/18 | `detector` | 扁平圆盘/矩形光功率探头（带大口径吸光/InGaAs 光敏靶面）或台式 OSA 光纤接口盒；端口 `in (+X)` | `semiconductor_ingaas_mct` |
| **15** | Wave 3 | `single_photon_detector` | 3/18 | `detector` | 紧凑黑铝盒体 + 可选 `array: 5x5` SPAD 像素网格面或 FC 光纤制冷接口 (SNSPD)；端口 `in (+X)` | `semiconductor_ingaas_mct`, `metal_anodized_black` |

> **附：Top 16–21 高价值专项候选（Wave 4 备选）**：`diffraction_grating`（2/18，超快脉冲压缩器与光谱仪核心）、`balanced_photodetector`（2/18，THz-EOS 与量子零差探测刚需）、`eom_aom_modulator`（2/18，锁频与相位调制）、`gas_cell_cuvette`（2/18，FTIR 与 Z-scan）、`optical_chopper`（2/18，锁相调制）、`slm_dmd_modulator`（2/18，波前整形与结构光显微）。若优先推进超快/太赫兹专项，可将 `diffraction_grating` 与 `balanced_photodetector` 提前至 Wave 2。

---

## 6. 本地复现与自动校验

所有统计数字与来源可达性均可随时一键复核：

```bash
# 全量校验（Schema + 27 元件 / 13 材质互斥 + 在线 Crossref DOI / arXiv / Thorlabs 验证）
python corpus/verify_structured_corpus.py

# 离线导出完整频次 JSON
python corpus/verify_structured_corpus.py --offline --dump-stats
```
