# EngiBridge 2.1.0 文档转换与维护

本机程序位于 `dist/EngiBridge/EngiBridge.exe`，移动时保留同级的 `_internal`。本次验证样例在本机 `dist/v2.1.0/验证样例`，不纳入源码。转换使用本地文件和本地引擎。工作台按输入格式列出目标，参数放在对应文件下方，交互参考了 [Filee](https://github.com/KnifeLemon/Filee)。


## 选哪条路径

| 拖入 | 可以选择 | 转换行为 |
| --- | --- | --- |
| PDF | DOCX | 默认“智能编辑”。简单水平文字按行恢复，保留字号、颜色和部分字形样式。有图、矢量路径、旋转、可疑字符等页面优先使用整页图片。“原样保版”将所有页面作为 300 DPI 图片按原尺寸比例嵌入。超出 Word 22 英寸边长的页面按比例缩小。 |
| PDF | PNG、JPG、TIFF | 每页一张，提供 150、300、600 DPI。默认 300。多页交付在同一目录，文件名带四位起始页码。文字和细线优先用 PNG 或 TIFF。 |
| PDF | TXT | 提取文字层，页间用换页符分隔。无可靠文字层或检测到异常编码时停止。有文字层的混合页面也不会识别图片内的文字。 |
| PDF | DXF、SVG | 仅提取矢量路径。按纸面毫米处理旋转和坐标，需按标注复核模型比例。不能从扫描件反推原始 CAD 约束。 |
| DOCX | PDF、PNG、JPG、TIFF、TXT | 导出 PDF 优先 Microsoft Word，未安装或首步报告可恢复的引擎错误时回退至内置排版。出图经 PDF 中转。TXT 只取正文和表格文字。 |
| TXT | DOCX、PDF、PNG、JPG、TIFF | 严格读取 UTF-8、带 BOM 的 UTF-16，UTF-8 解码失败时尝试 GB18030。符合数值表特征的 .txt 仍走科学数据转换。 |
| PNG、JPG、TIFF | 其余两种图片、PDF、DOCX | 图片互转不经过 PDF。多帧 TIFF 可逐帧导出或转多页 PDF。JPEG 有损且透明底转白。图片转 Word 通过 PDF 保版。 |

## 质量边界

- 未加入 OCR。扫描件、复杂页面按图保存，不能直接编辑图中的文字。PDF 字形映射错误但编码表面合法时仍可能产生错字。编辑模式会重排，关键数值和公式请与原件核对。需要优先保留外观时选原样保版。
- 内置 Word 引擎支持正文、基本样式、表格、嵌入图片、分节和常见手动分页。分页、字体、编号、浮动对象和页眉页脚可能变化，部分高级内容不保留。检测到无法处理的公式、图表、嵌入对象时中止。离线重排后回读文字，对比去除空白并做 NFC 规范化后的字符，异常即停止。该检查不验证空格、字形外观和表格位置。
- PDF 图片导出及嵌入 Word 限每页 5500 万像素。超过时调低出图 DPI 或缩小页面。DOCX 限解压总量 512 MiB、正文 XML 32 MiB。加密 PDF 请提供已解锁的副本。旧 .doc、宏文档和从图片识别文本不在本版范围。
- 格式目录有 51 个公开条目，包含同一扩展名的不同格式。引擎状态与内容决定实际可用性。专有 CAD、DWG 仍可能依赖相应软件。

## 后台代码和接口

- [格式目录](../src/engibridge/core/formats.py) 和 [文件检测](../src/engibridge/core/detect.py) 负责扩展名与内容判断。文档复用 drawing 分类。
- [转换插件](../src/engibridge/converters/drawing/documents.py) 定义 19 条直接转换边，含 Word 原生和离线两种实现。[Word 读写与排版](../src/engibridge/converters/drawing/word.py) 用标准库读写 OOXML，内置排版使用 PyMuPDF Story。[图纸提取](../src/engibridge/converters/drawing/pdf_png_conv.py) 独立处理矢量几何。
- [路由](../src/engibridge/core/graph.py) 限制文档多跳，防止多页图片中转时只剩首页，或把图片包装成 PDF 后再提取 CAD 路径。[引擎探针](../src/engibridge/engines/apps.py) 检测 Word 注册信息。[执行器](../src/engibridge/core/executor.py) 和 [队列](../src/engibridge/core/jobs.py) 在独立进程中运行、串行调度 COM、上报实际回退路线。Word 独立实例只读打开，不加入最近文件。宏或非超链接外部资源不走原生路径。
- [前端行控件](../frontend/src/features/workspace/WorkspaceItemRow.tsx) 和 [状态管理](../frontend/src/store/appStore.ts) 负责按行传参。修改已完成任务的选项会让该行重新就绪。
- [FastAPI 服务](../src/engibridge/api/server.py) 复用原有本地鉴权。使用当前实例的 `X-EngiBridge-Token`，先向 `POST /api/inspect` 提交 `{"path":"E:\\样本\\说明.pdf"}`，按返回的 `targets` 选择可用格式。向 `POST /api/jobs` 提交以下请求。

```json
{"source_path":"E:\\样本\\说明.pdf","target_format":"docx","options":{"docx_mode":"smart"}}
```

`docx_mode` 也可设为 `layout`。出图时将目标换为 `png`、`jpg` 或 `tiff`，使用 `{"dpi":300}`。混合批量请求向 `POST /api/batches` 发送 `{"items":[...]}`。通过 `GET /api/jobs/{job_id}` 查询状态、实际 `route` 和全部 `outputs`，多页时不要只取 `primary_output`。

## 开发与复测

在仓库根目录运行，完整依赖见 [pyproject.toml](../pyproject.toml) 和 [uv.lock](../uv.lock)。测试见 [文档和图纸回归用例](../tests/unit/test_documents.py)。使用新建的 PowerShell 会话隔离测试配置。

```powershell
uv sync --locked --extra data --extra mesh --extra cae --extra cad --extra drawing --extra win --dev
npm.cmd --prefix frontend ci
$env:WIN_PD_OVERRIDE_LOCAL_APPDATA="$PWD\build\audit_profile"
$env:WIN_PD_OVERRIDE_APPDATA=$env:WIN_PD_OVERRIDE_LOCAL_APPDATA
$env:ENGIBRIDGE_DISABLE_EXTERNAL_APPS="1"
uv run --no-sync pytest tests/unit/test_documents.py -q
uv run --no-sync python scripts/gate.py
$env:ENGIBRIDGE_DISABLE_EXTERNAL_APPS="0"
uv run --no-sync python scripts/gate.py
npm.cmd --prefix frontend run build
uv run --no-sync python -m PyInstaller --distpath dist\review --workpath build\review packaging\engibridge.spec
```

## 2026-12-26 验证记录

- 两种模式完整门禁通过。Python 208 通过、2 跳过、3 未选，前端 43 通过。跳过的依赖是 OCP 与 pyarrow，5 条依赖弃用警告仍在。新增 20 项后端用例和 2 项界面用例。
- 正文、扫描图、横版图纸共 3 页，智能模式保留正文可编辑，保版模式含 3 张图。真实 Word 打开两种文件再输出均为 3 页。按页面定位修复了横版上边框被裁的问题。
- 65 条工程记录共 3 页。原生、内置重排、PDF 转 DOCX 再经 Word 导出，逐页去除空白后字符序列相同，各页为 1080、1080、440 个字符。带外部模板关系的副本触发回退，实际路线为 documents.docx_pdf。
- 成品两种环境共执行 17 项文档与图片批量任务，另测工程记录、回退、600 DPI 和旋转图纸。300 × 200 点页面以 600 DPI 导出为 2500 × 1667 像素。测试 PDF 的 PNG 和 TIFF 在 150 DPI 下逐像素与同一引擎的整页渲染结果相同。72 点线段经旋转提取后长 25.40000057 mm，三次曲线保留 4 个控制点。
- 工程回归含 65 次源码转换及 38 种源格式的离线成品抽测。FreeCAD 和内置引擎的同一样件均得到 40 × 25 × 15 mm 水密网格。未覆盖每个方向或 CATIA、ODA 真机。
- Edge 连接成品本地服务，模拟拖入、按行切换参数、批量输出及改选后重转。两种尺寸无队列横向溢出。桌面程序隔离启动后有响应并正常退出。未手动验证资源管理器拖放，也未在全新 Windows 机器测试。离线测试在同一台电脑上禁用并核对外部引擎状态。
