# EngiBridge

**Windows 本地文件转换工作台**　·　v2.1.4　·　53 种公开格式　·　[AGPL-3.0-only](LICENSE)

把线稿转成单线路径，把带孔零件图转成补偿过切缝的 DXF，或者把 STEP、仿真网格、表格和文档放在同一批队列里分别导出。文件在本机处理。安装绘图依赖后，图片描图和切缝补偿无需外部 CAD 软件。

[安装与运行](#安装与运行) · [图片转 DXF 和 SVG](#图片转-dxf-和-svg) · [转换能力](#转换能力) · [常见问题](#常见问题) · [本地 API](#本地-api)

![工作台同时配置定位板的切缝补偿和刻绘图的中心线](docs/screens/v214-laser.png)

## 第一次转换

还没有程序时，先按 [安装与运行](#安装与运行) 从源码启动。

1. 启动 EngiBridge，打开「设置」选择输出文件夹和同名文件处理方式。建议先用「自动重命名」保留不同版本。
2. 把文件拖入「转换工作台」，或按 `Ctrl+O` 添加文件。可一次选择多种格式。每行右侧选择目标格式，上方的「批量统一目标」可为兼容项一起设置。
3. 在文件下方调整参数。点开转换路径旁的提示，了解是否需要近似拟合、光栅化或丢失部分信息。
4. 点击「全部同时转换」。完成后打开输出目录。多页 PDF、多个数据表或带配套资源的模型可能产生多个文件，请保留整个输出目录。
5. 在「转换记录」查找结果或重新转换。常用任务可在「快捷操作」保存为预设。启用拖入自动转换前，请确认预设目标与参数适用于这批文件。

## 图片转 DXF 和 SVG

支持 **PNG、JPG、单页 TIFF**。先选目标 DXF 或 SVG，再根据图形用途选模式。若已有原始矢量图，优先直接转换，避免截图引入像素误差。

| 选择 | 适合什么 | 输出和注意事项 |
| --- | --- | --- |
| **中心线** | 线稿、描字、刻线、单笔轨迹 | 沿笔画中间取一条路径。开放端保持开放，分叉处拆成相接的线段，圆环可拟合为一个圆。切换时清空并禁用切缝补偿。 |
| **平滑圆弧**（默认） | 实心零件、圆孔、圆角、斜切边 | 提取前景的外框和内孔。符合条件时用圆、弧段和直线替代像素台阶。可补偿切缝。 |
| **像素原边** | 像素图案、极窄缺口、检查拟合前的边界 | 按阈值分割后的像素边界描图。逐像素对照时把切缝设为 0。 |

**同一张圆环图有两种用途。** 要沿圆环中间刻一道线，用中心线。要切出一片垫圈，选平滑圆弧，保留内外两个圆。中心线会作用于整张图片。若同一张图里既有刻线又有切穿外框，建议分图转换，分别配置加工工序。

### 试一下单线刻绘

下载原始 [线稿 PNG](docs/samples/strokes.png)，选择 SVG 或 DXF，点「深色轮廓」「中心线」，宽度留空，黑白阈值保持 128。此图含一个圆、一个十字、一段半圆弧和一条斜线。回读应得到 **1 个圆和 6 条开放路径**，其中十字分为四臂。

笔画端点按像素中心定位。例如一条横向覆盖 100 像素的单线，首尾像素中心相距 99 像素。孤立像素不形成刀路。断笔、粘连、粗细剧变和低分辨率的交叉笔画可能造成断线或额外短枝，导出后应放大检查。

### 试一下切缝补偿

下载原始 [定位板 PNG](docs/samples/plate.png)，选 DXF、深色轮廓、平滑圆弧，轮廓宽度填 `100`，黑白阈值填 `128`，切缝宽度填 `0.20`。在 CAD 中按毫米读回中心轨迹，可核对下表。

| 部位 | 原图标称尺寸 | 补偿后轨迹尺寸 |
| --- | ---: | ---: |
| 外框 | 100 × 60 mm | 100.20 × 60.20 mm |
| 四个圆孔 | 直径 8 mm | 直径 7.80 mm |
| 中间矩形槽 | 32 × 14 mm | 31.80 × 13.80 mm |

输入的是**完整切缝宽度**。示例中的 0.20 mm 会让每侧沿废料方向偏移 0.10 mm。外框向外，孔洞向内，孔内的岛再向外。按包围关系判断内外，前景应代表要保留的材料。补偿只用于本次从图片提取的闭合轮廓，不会自动修改已有的 DXF 或 SVG。

- 切缝留空或填 0 即关闭。示例数值只用于核对软件。实际值请根据材料与当前工艺试切测量。**设备软件已做补偿时，请勿再补偿一次。**
- 圆、符合条件的半圆与相切圆角保留真实弧段。其他曲线可能细分后再偏移。检测到接触、重叠、轮廓合并或孔槽消失时会报错，避免静默丢失细节。
- 输出是几何图纸。软件不设置功率、速度、切割顺序或设备指令。导入加工软件后，核对单位、尺寸、孔位、开放端和走线预览。以上数据来自文件回读，尚未进行实机切割。

### 如何控制尺寸和细节

- **轮廓宽度**为补偿前全部前景的总宽，单位 mm，不计外部留白。已知尺寸时直接填写，高度按比例换算。留空采用图片 DPI，缺失时按 96 DPI。按 DPI 换算时，每像素为 `25.4 / DPI` 毫米。
- **前景与阈值**决定哪些像素被保留。白底黑线选深色，黑底白线选浅色。深色模式下，灰线断开可适当提高阈值，相邻线粘连可降低阈值。浅色模式方向相反。推荐用无损原图。
- **输出几何**采用毫米。DXF 使用 CUT 图层、CIRCLE 和 LWPOLYLINE，弧段以 bulge 保存。SVG 使用圆、折线、多边形或带 A 命令的路径，支持本工具生成的简单开放和闭合圆弧回读。导入软件若把描边扩展成面，可能重新出现双边，请关闭描边转轮廓。
- **图像限制**为 2500 万像素、单边 10 万像素。过密图案或过粗笔画可能触发计算量保护。优先裁掉空白、清除背景噪点或分区处理。

## 安装与运行

**已有 Windows 目录版**时，解压整个文件夹后运行 `EngiBridge.exe`，保留同级的 `_internal`。

**从源码启动**时，首次下载依赖需联网或使用本地缓存。准备 Windows、Python 3.12、uv、Node.js 22.12+、npm 和 WebView2 运行时。在 PowerShell 中执行以下命令。

```powershell
git clone https://github.com/wzx73938-maker/EngiBridge.git
Set-Location EngiBridge
uv sync --locked --extra data --extra mesh --extra cae --extra cad --extra drawing --extra win --dev
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
uv run --no-sync python -m engibridge
```

额外需要 Parquet 或 OCP 时，在上面的 `uv sync` 命令中追加 `--extra parquet` 或 `--extra cad-ocp`，保留原来的参数。绘图组包含 Shapely，旧环境升级后请重新执行依赖同步与前端构建。

构建 Windows 目录版可运行 `uv run --no-sync python scripts/build_win.py`。脚本会生成前端资源，构建并测试应用，再将通过验证的程序置于 `dist/EngiBridge/`。双击其中的 `EngiBridge.exe` 启动。移动程序时保留整个目录，包括 `_internal`。

## 转换能力

当前注册 53 个公开格式条目和 142 个转换器，数量包含同扩展名的不同格式及内部转换步骤。可用方向取决于输入文件内容和已安装的引擎。常用开放格式可在本地处理，部分专有格式仍需对应软件及许可。复杂版式、字体、装配约束、物理场和单位并非在所有格式间都能完整保留。

| 类别 | 按上述步骤安装的本地引擎 | 可选 Python 扩展（`uv sync --extra ...`） | 本机软件/CLI 桥接（已装自动启用） |
| --- | --- | --- | --- |
| **3D CAD B-Rep** | 通过 Gmsh 的 OpenCASCADE 内核处理 `.step/.stp` ↔ `.iges/.igs` ↔ `.brep`（内部按毫米处理）。可从 `.fcstd` 提取内嵌实体。提供三档精度，支持表面网格与四面体体网格 | `cadquery-ocp`（`--extra cad-ocp`） | `.sldprt/.sldasm/.slddrw`（SOLIDWORKS COM 直出 STL/STEP/IGES/X_T/DXF/PDF）、`.catpart/.catproduct`（CATIA V5 COM）、`.fcstd`（FreeCAD 参数化增强） |
| **3D 表面网格** | `.stl`（Binary/ASCII 切换 + 顶点焊接）、`.obj`、`.ply`、`.off`、`.3mf`、`.glb`、`.gltf`、`.amf`（ISO/ASTM 52915） | — | — |
| **CAE 仿真网格** | `.msh`（Gmsh 4.1 混合单元 + 物理场 / Fluent）、`.vtk`、`.vtu`、`.inp`、`.bdf/.nas`、`.cgns`（2D/3D `Elements_t` + `FlowSolution` 物理场）、`.med`、`.cdb`、`.su2`、`.xdmf/.xmf`（单网格）、`.mesh/.meshb`（Medit，输出 .mesh）、`.avs`（AVS-UCD）、`.dat`（Tecplot ASCII） | — | — |
| **2D 工程图纸** | PNG / JPG / 单页 TIFF → DXF / SVG 轮廓、中心线与切缝补偿、`.dxf` ↔ `.svg`、`.dxf/.svg → .pdf/.png`、矢量 `.pdf → .dxf/.svg`（按纸面毫米提取路径） | — | `.dwg ↔ .dxf`（ODA File Converter） |
| **文档与图片** | PDF ↔ DOCX，TXT ↔ DOCX，TXT ↔ PDF，PNG / JPG / TIFF 互转及与 PDF 互转 | — | 安装 Word 后优先使用原生 DOCX 导出 PDF |
| **科学计算 / MATLAB** | `.mat`（v4~v7.2 含嵌套 struct/稀疏矩阵/复数 与 v7.3 HDF5）、`.csv`（GB18030/UTF-8 读取、UTF-8 BOM 输出、多表自动分目录）、`.tsv`、`.txt`/`.dat`（数值工程表）、`.xlsx`（支持多 Sheet）、`.json`、`.h5/.hdf5`、`.npy`、`.npz` | `.parquet`（`--extra parquet`） | — |

### 文档、图纸与工程文件怎么选

| 需要完成的工作 | 操作建议 | 转换后检查 |
| --- | --- | --- |
| PDF 转 Word | 选 DOCX。「智能编辑」尽量恢复可编辑文本，复杂页保留为图片。「原样保版」按页面嵌入高清图片。 | 扫描件没有 OCR。核对公式、单位、特殊字符和分页。 |
| PDF 转图片 | 选 PNG、JPG 或 TIFF。默认 300 DPI，可选 150 或 600 DPI。 | 每页一张，核对文件数量。细字和线条优先选 PNG。 |
| Word 转 PDF | 输入 DOCX。可用时优先调用 Word，否则使用内置排版。 | 内置排版可能改变字体、页眉、浮动对象和分页。 |
| PDF 中的图纸转 CAD | 矢量 PDF 直接选 DXF 或 SVG。扫描图先转 PNG，再描图并输入已知宽度。 | 纸面毫米与模型尺寸可能不同，按图上已知尺寸复核比例。 |
| 实体模型做打印或展示 | STEP、IGES 或 BREP 转 STL、OBJ 等。曲面较多时提高 CAD 离散精度。 | 检查包围盒、单位、法向和网格封闭性。STL 无法恢复原始参数化特征树。 |
| 仿真网格换格式 | 优先选择能承载所需单元和场数据的目标。保留 XDMF 引用的配套文件。 | 核对节点、单元、物理分组、场名称和数值。 |
| MATLAB 与表格交换 | 多维数组、稀疏矩阵或复数优先使用 MAT / MAT 7.3。普通表格可选 CSV 或 XLSX。 | 检查工作表、列名、前导零和长编号。CSV 的显示还受打开软件的自动类型识别影响。 |

更多细节见 [文档转换说明](docs/DOCUMENT_CONVERSION.md) 和 [工程精度样例](docs/ENGINEERING_v2.1.1.md)。

## 常见问题

**没有专业软件能用吗？** 可以。图片描图、切缝补偿、常用网格与科学数据转换使用本地库。FCStd 可尝试提取嵌入的 B-Rep 实体。专有格式仍可能需要厂商软件。安装后到「本机引擎」重新检测，查看当前可用方向。要测试不调用外部应用的路径，可在启动前设置 `$env:ENGIBRIDGE_DISABLE_EXTERNAL_APPS = "1"`，恢复时改回 `"0"` 并重启。

**为什么有些格式不能反向转换？** 工作台按源文件和引擎计算可用路径。扩展名相同的文件可能有不同内部结构。像素图不含曲线约束，网格通常不含原始建模步骤。转换前请查看每行的损失提示。

**线条很细却有两条边？** 选中心线并检查源图是否已经有两根独立线。相邻的两笔会分别保留。若原图本来就是两条边，不建议靠扩大阈值强行合并。

**切缝过宽或轮廓相交怎么办？** 切缝归零后对照原图，检查窄槽、相接的角和孔间距。例如槽宽 0.10 mm，切缝 0.08 mm 时两边的轨迹间距仅剩 0.02 mm。达到 0.10 mm 会让该槽消失，程序会拒绝这个样件。请按实测切缝和设计间隙调整，避免只为消除提示填入错误数值。

## 本地 API

完成安装后，可在项目目录运行以下 PowerShell 命令。它只在本机启动服务，使用当前终端生成的临时令牌。端口 8765 已被占用时请改用空闲端口。

```powershell
$env:ENGIBRIDGE_TOKEN = (uv run --no-sync python -c "import secrets; print(secrets.token_urlsafe(32))")
$env:ENGIBRIDGE_OUTPUT_DIR = "$PWD\build\example-output"
uv run --no-sync python -m engibridge --browser --port 8765
```

服务在前台运行，按 `Ctrl+C` 停止。调用程序应与服务使用相同的令牌，例如由同一个父进程向二者传递 `ENGIBRIDGE_TOKEN`。不要公开令牌。接口基址为 `http://127.0.0.1:8765/api`。

| 接口 | 用途 |
| --- | --- |
| `GET /api/health`、`GET /api/engines` | 查询版本与引擎 |
| `POST /api/inspect` | 用 `{"path":"E:\\图纸\\line.png"}` 获取可用目标与路径 |
| `POST /api/jobs` | 提交单项任务，返回的 `id` 用于后续查询 |
| `GET /api/jobs/{id}` | 检查 `state`、`route`、`outputs`、`error`。多文件结果读取整个 `outputs` |
| `POST /api/batches`、`GET /api/batches/{batch_id}` | 批量提交与查询。请求体中的 `items` 是任务数组 |

以下为两种 `POST /api/jobs` 请求示例，路径需改为本机绝对路径。请求头使用 `X-EngiBridge-Token` 和 `Content-Type: application/json`。

```json
{
  "source_path": "E:\\图纸\\line.png",
  "target_format": "svg",
  "options": { "trace_mode": "centerline", "trace_threshold": 128 }
}
```

```json
{
  "source_path": "E:\\图纸\\plate.png",
  "target_format": "dxf",
  "options": {
    "trace_mode": "smooth",
    "trace_width_mm": 100,
    "trace_threshold": 128,
    "trace_invert": false,
    "trace_kerf_mm": 0.20
  }
}
```

`trace_mode` 可用 `smooth`、`pixel`、`centerline`。阈值为 1 到 254 的整数。浅色前景设 `trace_invert` 为 `true`。省略宽度按 DPI 换算。中心线与非零切缝同时提交会报错。PDF 转 Word 用 `docx_mode` 的 `smart` 或 `layout`，出图用 `dpi`。

完整接口见 [OpenAPI](docs/openapi.json)。图纸实现可从 [图片入口](src/engibridge/converters/drawing/trace.py)、[中心线](src/engibridge/converters/drawing/centerline.py)、[轮廓拟合](src/engibridge/converters/drawing/trace_geometry.py)、[切缝补偿](src/engibridge/converters/drawing/kerf.py) 和 [DXF / SVG 读写](src/engibridge/converters/drawing/dxf_svg_conv.py) 开始阅读。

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


在 254 DPI 合成图上对比 PNG → DXF 和 PNG → SVG → DXF。9 种形状共 18 次回读，轮廓数量符合预期，未检出完全重合的边或零长度边。带凹口的尖角图形从 v2.1.3 的 38 个节点降到 8 个。沿参考图形和结果双向采样，DXF 的最大采样偏差由 1.0003 降至 0.0249 像素。这组结果只反映合成图和特定阈值下的文件回读。测量方法见 [v2.1.3 基线记录](docs/TRACE_v2.1.3.md)，该历史版本尚无中心线和切缝补偿。

[中心线测试](tests/unit/test_centerline.py) · [补偿测试](tests/unit/test_kerf.py) · [尖角与旋转图形](tests/unit/test_complex_profiles.py) · [导出回读](tests/unit/test_laser_modes.py)

## 源码与许可

- [后台与本地 API](src/engibridge/api) · [OpenAPI 规范](docs/openapi.json) · [转换器](src/engibridge/converters) · [路由与任务执行](src/engibridge/core) · [前端](frontend/src) · [回归测试](tests)
- 项目源码采用 [GNU Affero General Public License v3.0 only](LICENSE)。第三方依赖使用各自的许可证，版本见 [uv.lock](uv.lock) 和 [package-lock.json](frontend/package-lock.json)。[PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html) 和 [Gmsh](https://gmsh.info/) 由各自项目维护。
- 本仓库不分发商业软件、用户图纸或预编译的第三方依赖。反馈问题时请附上版本、源格式、目标格式和脱敏的最小复现样件。
