# D1 研究报告：从 2D 光学示意图半自动反推 3D 场景与出图

> 输入单例：THz-TDS 示意图（`tests/fixtures/thz_tds_sample.{pdf,png}`，支持通过 `--legacy-pdf` 传入旧版描边 PDF 做对照诊断）。
> 人工真值基准：`reconstruct/ground_truth_thz_tds.json`（16 个光学元件 + 16 条有向光束，对应 `build_thz_tds_v9.py` / `光路图_制作说明.md`）。

## 1. 定量精度评测（对比人工版）

| 阶段 | 元件 Precision | 元件 Recall | **元件 F1** | 连接 Precision | 连接 Recall | **连接 F1** |
|---|---:|---:|---:|---:|---:|---:|
| 纯 2D 自动提取（Raw Auto） | 1.0000 | 0.9375 | **0.9677** | 0.9333 | 0.8750 | **0.9032** |
| 结合 A1 物理约束补齐（Physics-Guided） | 1.0000 | 1.0000 | **1.0000** | 1.0000 | 1.0000 | **1.0000** |

- 验收对照（阈值 ≥ 0.90）：纯 2D 自动即已达成 **Node F1 = 0.9677**、**Edge F1 = 0.9032**；经 A1 物理约束补齐漏检的无标号抬升镜 `M_b` 后达到 **Node F1 = 1.0000**、**Edge F1 = 1.0000**。

## 2. 下游质量门禁（A1 + B1 + B2）

- **A1 布局求解**：`feasible = True`，节点 `16/16`，光束 `16`。
- **B1 物理检查**：`ok = True`，硬错误 `0` 条。
- **B2 视觉检查**：`ok = True`，warnings = `[]`，留白 `0.8962`，最小字号 `6.2 pt`，标签最大 IoU `0.0`。

## 3. 全部识别失败案例与根因分析（不掩盖）

| 失败/歧义码 | 根因与现象 | 对策与启示 |
|---|---|---|
| `F_OUTLINED_CALLOUTS_LEGACY` | 旧版金标 PDF (op_path_174mm.pdf) 使用 path_effects 白描边，导致图内 16 个编号被转为矢量路径，PyMuPDF 仅提取到 0 个主图编号（图例可提取 12 条）；改用 fonttype=42 无描边 PDF 后提取率提升至 16/16。 | 出图端强制用 `fonttype=42` + 矩形底衬替代描边；对历史位图需接入 OCR/模板检测。 |
| `F_VOCAB_APPROX` | 标号 8 (Optical wedge pair) 在 v1.2.0 基线 27 元件词表中无同名件，功能近似映射为 `waveplate_quarter` | 在 `components_spec.json` 扩展 `optical_wedge_pair` 与 `wollaston_prism` 词条，减少功能降级。 |
| `F_VOCAB_APPROX` | 标号 9 (Wollaston prism) 在 v1.2.0 基线 27 元件词表中无同名件，功能近似映射为 `polarizer` | 在 `components_spec.json` 扩展 `optical_wedge_pair` 与 `wollaston_prism` 词条，减少功能降级。 |
| `F_OAP_VERTICAL_OVERLAP` | 2 片 OAP 在 2D 投影中空间间距仅 0.143（共用编号 6），单凭局部像素无法判断准直/聚焦先后，需依据波段流向（Sample→低层 OAP1→高层 OAP2→ZnTe）消歧。 | 引入多视角/波段流向约束，或由用户在 2D 标注区分 `6a/6b`。 |
| `F_UNLABELED_MIRROR_MISSED` | 参考图探测臂存在 4 面折转镜（M_a/M_b/M_c/M_d），但图中仅标注了 3 个编号 `3`（抬升镜 M_b 与 M_a 在 2D 透视下垂向叠合且无编号），纯 2D 检测漏检 M_b，导致探测臂直接预测 M_a→DL（在 3D 物理求解时被 A1 发现需补齐折转镜）。 | A1 物理求解器的不可行冲突码（`E_PORT_DIR`）可反向触发自动插入折转镜。 |
| `F_COLLINEAR_BEAM_OVERLAP` | 探测红光（M_d→ZnTe）与 THz 橙光（OAP2→ZnTe）在 ZnTe 前共线重合，RGB 像素发生混合，单纯依靠局部像素分割易丢失重合光段，需结合电光采样双输入物理先验补全。 | 单靠 RGB 无法分解共线叠加光束，需保留光学器件端口先验（如 EO 采样必为双光束输入）。 |

## 4. 效率对比（人工 vs 半自动流水线）

| 流程阶段 | 人工建模（THz-TDS v1–v9 实录） | 本流水线实测（`reconstruct/pipeline.py`） |
|---|---|---|
| 2D 读图与拓扑整理 | ~30 min | 0.18 s |
| 3D 坐标排布与姿态对齐（A1） | ~90 min（9 版迭代调参） | 7.37 s |
| Blender 建模、布光、渲染 + 标注 | ~120 min | 8.22 s |
| **总耗时** | **~4.0 h（240 min）** | **0.26 min（15.77 s，提速约 913×）** |

> 说明：自动版产出的是**物理自洽的工程原型图**（可直接用于审稿/初稿与快速迭代），若要达到手工精调 v9 的镜头构图与材质打光质感，仍需约 5–10 min 的人工相机/材质微调（总耗时约 6–11 min vs 人工 4 h）。

## 5. 产物清单

- `reconstruct/out/extracted.json`：2D 文本/图例与红/橙光束像素分割原始特征
- `reconstruct/out/reconstructed_topology.json`：推断出的 3D 光学拓扑
- `reconstruct/out/reconstructed_layout.json`：A1 求解后的世界坐标与姿态
- `reconstruct/out/reconstructed_thz_tds.blend`：Blender 3D 场景
- `reconstruct/out/reconstructed_fig.{png,pdf,svg}`：最终自动渲染并标注的 3D 成品图
