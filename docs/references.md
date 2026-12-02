# 开源代码库 & 3D 资产来源清单（已验证）

> 全部链接均经搜索验证真实存在（2026-12-01）。星数为检索快照，仅用于判断成熟度。**授权协议以仓库 LICENSE 文件为准**；厂商 CAD 为"免费下载、非开源"，商用/再分发前请核对厂商条款。

## 1. 3D 光路生成脚本 / 插件（代码优先）

| 名称 | URL | 格式/语言 | 核心可复用点 | 授权 |
|---|---|---|---|---|
| **blender-optics-simulator** | https://github.com/emircbngl/blender-optics-simulator | Blender 插件 / Python (`bpy`) | 实时光束追迹（几何光线+高斯光束 ABCD、Jones/Stokes、色散、干涉）、35 类元件、26 套一键光路、真实光机件、`optics_api` 无头 API + MCP bridge；`examples/michelson.py`、`mach_zehnder.py` 等可直接 `blender -b -P` 跑 | GPL-3.0-or-later |
| **blender-optical-figure** | https://github.com/MLMI-HUST/blender-optical-figure | Claude Code Skill + `bpy` 工具包 | `assets/optics_kit.py`（参数化元件库 + `wavelength_to_rgb` + `beam`/`lens`/`mirror`/`dichroic`/`objective_focus_cone` + 材质预设 + S1/S2/S3 风格）；`references/OPTICS_REFERENCE.md`、`STYLES.md`、`COUPLING.md`；两个 `.blend` 元件资产包 | **无 LICENSE**（1★；`.blend` 与 `optics_kit.py` 均未授权，仅本地参考，不得随产物分发） |
| **blender-agent (blender-laser)** | https://github.com/ptrthomas/blender-agent | Python (`bpy`) | `scene.ray_cast` 帧循环激光引擎：`BOUNCES` 反射次数、`RAY_LENGTH`、`BEAM_RADIUS`，多跳反射 + Geometry Nodes 可视化 | **无 LICENSE**（保留所有权利，只能读思路、不能复用代码） |
| **OpticsWorkbench (FreeCAD)** | https://github.com/chbergmann/OpticsWorkbench | FreeCAD Workbench / Python | 自由空间几何光线追迹：Ray/Beam/2D 束、Mirror/Lens/Absorber、Sellmeier 材料、衍射光栅（Ludwig 1973）、命中统计与 CSV 导出 | LGPL-3.0 |
| **OpticalSetupCAD** | https://github.com/chrbeckm/OpticalSetupCAD | Python / CadQuery | 用真实厂商 `.step` 件拼装光路：`beam`（半径/颜色/圆或矩形）、`line`/`markers`/`table` 辅助、`calculate_angle`；以 x 轴为光束轴 | AGPL-3.0 |
| **ray-optics** | https://github.com/ricktu288/ray-optics | JavaScript (Web) | 2D 几何光学交互仿真：分束镜/二向色镜、理想透镜/面镜、衍射光栅、色散、SVG 导出——**光路拓扑与元件物理关系的权威 2D 参考** | Apache-2.0 |

> **授权提示（2026-12-01 核对）**：`blender-optical-figure` 与 `blender-agent` **没有 LICENSE**（默认保留所有权利：代码不可复用、不可再分发，只能读思路）；`OpticalSetupCAD` 是 **AGPL-3.0**（强 copyleft，通过网络提供服务也会触发）；`blender-optics-simulator` 是 **GPL-3.0**（衍生作品需开源）。本仓库不随仓分发任何上述第三方源码，仅保留上游链接供研究查阅。

## 2. 物理光学 / 追迹计算库（作为光束物理校验后端）

| 名称 | URL | 用途 | 授权 |
|---|---|---|---|
| poppy | https://github.com/spacetelescope/poppy | 物理光学传播（Fraunhofer/Fresnel、PSF、JWST 孔径建模），`pip install poppy` | BSD-3-Clause |
| prysm | https://github.com/brandondube/prysm | 衍射 PSF/MTF、相位恢复 | MIT |
| LightPipes | https://github.com/opticspy/lightpipes | 波前传播、干涉、衍射（上手最快） | BSD-3-Clause |
| diffractsim | https://github.com/rafael-fuente/diffractsim | 角谱法衍射可视化 | MIT |
| mjhoptics/ray-optics | https://github.com/mjhoptics/ray-optics | Python 几何光线追迹与镜头设计 | BSD-3-Clause（420★） |
| gdsfactory | https://github.com/gdsfactory/gdsfactory | 光子芯片版图/器件设计（光子芯片光路参考） | MIT |

> 综合索引：`liuziguang/optics-master`（https://github.com/liuziguang/optics-master）维护了一份很全的光学开源清单（仿真/仪器控制/稳频/光谱/显微/光机）。

## 3. 轻量化 3D 光学元件模型库（可下载）

| 来源 | URL | 格式 | 说明 |
|---|---|---|---|
| **Thorlabs（每个产品页）** | https://www.thorlabs.com/ | STEP / SolidWorks / eDrawing / Zemax(ZAR) | 每个产品页"下载"区含 `Download Step`、`Solidworks`、`eDrawing / 3D Model`、Zemax；国产镜像 https://www.thorlabschina.cn/ |
| **Edmund Optics（每个产品页）** | https://www.edmundoptics.com/（中文 https://www.edmundoptics.cn/ ） | STEP / Zemax(zar/zmx) / Code V / PDF | 产品页"View 3D Model / STEP / Zemax / Code V"；例：角锥棱镜 #43-301、平凸透镜 #45-507 |
| GrabCAD Library | https://grabcad.com/library | STEP/IGES/SLDPRT/STL 等 | 社区型 CAD 库，检索 optics/lens/mirror/optical |
| Kurokesu/3d_models | https://github.com/Kurokesu/3d_models | STEP | M12/C-mount 工业镜头等 STEP 件 |
| peterforgacs/3d_models | https://github.com/peterforgacs/3d_models | STEP | 镜头/适配环 STEP（Kurokesu 的早期 fork） |
| UC2 (openUC2) | https://github.com/openUC2/UC2-GIT | STEP/STL + 3D 打印件 | 模块化开源光学系统（显微镜/光谱仪），含光机件模型 |
| PHYTEC 镜头 CAD | https://www.phytec.com/ | STEP | 20+ S-mount 镜头 STEP（含视场角 FOV 可视化） |
| TraceParts / 3D ContentCentral / PARTcommunity | https://www.traceparts.com/ · https://www.3dcontentcentral.com/ · https://b2b.partcommunity.com/ | 多格式 | 标准件/光机结构件 CAD 聚合 |
| McMaster-Carr CAD | https://www.mcmaster.com/cad-models/ | STEP | 光机五金/支杆/夹具（非光学件，用于光机结构） |

> 提示：厂商 STEP 含大量工业细节（螺丝、沉头孔、散热片），导入后**必须先简化**（去除非功能面、合并实体、重定位原点到光学功能面），否则违背"极简科研风"。

## 4. 材质与渲染技巧

| 来源 | URL | 可复用点 |
|---|---|---|
| BlendAtlas Gaussian Beam Shader | https://blendatlas.com/products/realistic-gaussian-beam-shader | 高斯光束体积着色：束腰/瑞利长度/光斑尺寸，Cycles 优先（**免费**，Gumroad；作参数参考） |
| Blender 官方手册·原理化 BSDF | https://docs.blender.org/manual/en/latest/render/shader_nodes/shader/principled.html | PBR 参数语义；镜面 `specular=((ior-1)/(ior+1))²/0.08` |
| EEVEE 光束体积光（bilibili） | https://m.bilibili.com/opus/575818491492276105 | 节点模拟光束体积光流程（扇形/尾部过渡、噪声、颜色变化） |
| 本仓实现 | `optics_kb/core/utils.py`、`references/style_guide.md` | 本仓库独立实现的波长配色、材质预设与三档科研渲染风格规范 |

## 5. 顶刊/论文风格参考（OA，验证真实）

| 文献/来源 | URL | 参考价值 |
|---|---|---|
| *Optica* 12(4):546 (2025), Benea-Chelmus 等（Vodopyanov 末位） | https://doi.org/10.1364/OPTICA.544333 | 典型 EOS 装置示意：NIR 蓝、THz 红伪彩，OAP/BS/EO 晶体/λ/4/沃拉斯顿/BPD 的标注惯例 |
| SciDraw 光路示意图规范 | https://sci-draw.com/blog/scientific-schematic-diagram-examples | 直线光束、只标关键元件、无装饰台面、白底矢量、箭头类型（实/虚/点线）约定 |
| arXiv `physics.optics` | https://arxiv.org/list/physics.optics/recent | 检索 3D experimental setup/schematic 的最新装置图风格 |
| 本仓光学规范 | `references/components_spec.json`、`optics_kb/core/optics_math.py` | 波长→颜色、折射率、二向色镜透反几何、物镜 NA 锥、IR/THz 伪彩等工程规则 |

## 6. 缺失 / 待补充环节

1. **纯微纳/片上（on-chip）3D 光路**的现成资产仍少：光子芯片波导/光栅耦合器 3D 版需按需在 `optics_kb/blender/builders.py` 中扩展。
2. **非线性晶体、电光晶体、声光调制器、光栅**的通用 3D 原型不在主流库中，需用最近元件 + `role` 标注（见 `components_spec.json` 的约定）。
3. **太赫兹/中红外光束**无行业统一的伪彩色，需在图注自行声明配色。
4. 厂商 CAD 均为"免费下载、非开源"，**商用/再分发受限**，论文用途需自行核对。
