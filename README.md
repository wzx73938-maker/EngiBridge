# EngiBridge

Windows 本地工程文件转换工具，支持 CAD、二维图纸、激光切割轮廓、表面和仿真网格、科学数据及办公文档。可以为每个文件选择不同的目标格式，一次提交多个转换任务。

**v2.1.3** · 53 种公开格式 · 142 个转换器 · [AGPL-3.0-only](LICENSE)

## 从图片到激光切割轮廓

把 PNG、JPG 或单页 TIFF 拖入工作台，选 DXF 或 SVG，设置深色或浅色前景，填写已知的轮廓宽度（毫米），再调整黑白阈值。宽度不含图像外部留白。留空时按图像 DPI 换算，缺失时采用 96 DPI。DXF 在 CUT 层以毫米输出圆和闭合多段线，SVG 使用圆或路径保存对应的弧段。

![工作台配置图片转换](docs/screens/v213-laser.png)

- 默认使用**平滑圆弧**，适合圆孔、圆角和斜边。**像素原边**保留阈值分割产生的台阶，适合逐像素比对。两种模式均可离线使用。
- 描边提取前景边界，细笔画可能生成内外两条线。没有中心线识别或切缝补偿，上机前请复核孔位、轮廓和尺寸。有原始矢量图时优先直接转换。
- [v2.1.3 精度对照、限制和 API 参数](docs/TRACE_v2.1.3.md) · 本版还修复了 16 位灰度图转 JPG、PDF 时的亮度问题，以及嵌套 AMF 装配转换时的部件位置问题。
- [工程转换范围与精度样例](docs/ENGINEERING_v2.1.1.md) · [PDF、Word 与图片转换及本地 API](docs/DOCUMENT_CONVERSION.md)

## 安装与运行

此仓库发布源码。准备 Windows、Python 3.12、uv、Node.js 22.12+、npm 和 WebView2 运行时。在 PowerShell 中执行以下命令。

```powershell
git clone https://github.com/wzx73938-maker/EngiBridge.git
Set-Location EngiBridge
uv sync --locked --extra data --extra mesh --extra cae --extra cad --extra drawing --extra win --dev
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
uv run --no-sync python -m engibridge
```

构建 Windows 目录版可运行 `uv run --no-sync python scripts/build_win.py`。脚本会生成前端资源，构建并测试应用，再将通过验证的程序置于 `dist/EngiBridge/`。双击其中的 `EngiBridge.exe` 启动。移动程序时保留整个目录，包括 `_internal`。

## 开发验证

在单独的 PowerShell 窗口中运行。临时配置和输出放在项目构建目录，避免影响日常转换记录。

```powershell
$env:WIN_PD_OVERRIDE_LOCAL_APPDATA = "$PWD\build\test-profile"
$env:WIN_PD_OVERRIDE_APPDATA = $env:WIN_PD_OVERRIDE_LOCAL_APPDATA
$env:ENGIBRIDGE_OUTPUT_DIR = "$PWD\build\test-output"
$env:ENGIBRIDGE_DISABLE_EXTERNAL_APPS = "1"
uv run --no-sync python scripts/gate.py
$env:ENGIBRIDGE_DISABLE_EXTERNAL_APPS = "0"
uv run --no-sync python scripts/gate.py
```

## 转换能力

可用方向取决于输入文件内容和已安装的引擎。常用开放格式可在本地处理，部分专有格式仍需对应软件及许可。复杂版式、字体、装配约束、物理场和单位并非在所有格式间都能完整保留。首次安装依赖需要联网或预先缓存依赖。

| 类别 | 按上述步骤安装的本地引擎 | 可选 Python 扩展（`uv sync --extra ...`） | 本机软件/CLI 桥接（已装自动启用） |
| --- | --- | --- | --- |
| **3D CAD B-Rep** | **OpenCASCADE (Gmsh 5.0)**：`.step/.stp` ↔ `.iges/.igs` ↔ `.brep`（内部按毫米处理）、**`.fcstd`（优先使用 FreeCAD，缺失时提取内嵌 B-Rep 实体）**；高/中/低 3 档曲面离散直出 3D 网格与 3D 四面体仿真体网格 | `cadquery-ocp`（`--extra cad-ocp`） | `.sldprt/.sldasm/.slddrw`（SOLIDWORKS COM 直出 STL/STEP/IGES/X_T/DXF/PDF）、`.catpart/.catproduct`（CATIA V5 COM）、`.fcstd`（FreeCAD 参数化增强） |
| **3D 表面网格** | `.stl`（Binary/ASCII 切换 + 顶点焊接）、`.obj`、`.ply`、`.off`、`.3mf`、`.glb`、`.gltf`、`.amf`（ISO/ASTM 52915） | — | — |
| **CAE 仿真网格** | `.msh`（Gmsh 4.1 混合单元 + 物理场 / Fluent）、`.vtk`、`.vtu`、`.inp`、`.bdf/.nas`、`.cgns`（2D/3D `Elements_t` + `FlowSolution` 物理场）、`.med`、`.cdb`、`.su2`、`.xdmf/.xmf`（单网格）、`.mesh/.meshb`（Medit，输出 .mesh）、`.avs`（AVS-UCD）、`.dat`（Tecplot ASCII） | — | — |
| **2D 工程图纸** | PNG / JPG / 单页 TIFF → DXF / SVG 轮廓、`.dxf` ↔ `.svg`、`.dxf/.svg → .pdf/.png`、矢量 `.pdf → .dxf/.svg`（按纸面毫米提取路径） | — | `.dwg ↔ .dxf`（ODA File Converter） |
| **文档与图片** | PDF ↔ DOCX，TXT ↔ DOCX，TXT ↔ PDF，PNG / JPG / TIFF 互转及与 PDF 互转 | — | 安装 Word 后优先使用原生 DOCX 导出 PDF |
| **科学计算 / MATLAB** | `.mat`（v4~v7.2 含嵌套 struct/稀疏矩阵/复数 与 v7.3 HDF5）、`.csv`（GB18030/UTF-8 读取、UTF-8 BOM 输出、多表自动分目录）、`.tsv`、`.txt`/`.dat`（数值工程表）、`.xlsx`（支持多 Sheet）、`.json`、`.h5/.hdf5`、`.npy`、`.npz` | `.parquet`（`--extra parquet`） | — |

## 源码与许可

- [后台与本地 API](src/engibridge/api) · [OpenAPI 规范](docs/openapi.json) · [转换器](src/engibridge/converters) · [路由与任务执行](src/engibridge/core) · [前端](frontend/src) · [回归测试](tests)
- 项目源码采用 [GNU Affero General Public License v3.0 only](LICENSE)。第三方依赖使用各自的许可证，版本见 [uv.lock](uv.lock) 和 [package-lock.json](frontend/package-lock.json)。[PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html) 和 [Gmsh](https://gmsh.info/) 由各自项目维护。
- 本仓库不分发商业软件、用户图纸或预编译的第三方依赖。反馈问题时请附上版本、源格式、目标格式和脱敏的最小复现样件。
