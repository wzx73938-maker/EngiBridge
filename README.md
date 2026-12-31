# EngiBridge

**面向机械设计、仿真与制造的本地工程文件转换工具**　·　Windows　·　v2.1.14　·　[AGPL-3.0-only](LICENSE)

[**下载 Windows x64 免安装版（159 MiB）**](https://github.com/wzx73938-maker/EngiBridge/releases/download/v2.1.14/EngiBridge-v2.1.14-Windows-x64.zip) · [版本说明与校验值](https://github.com/wzx73938-maker/EngiBridge/releases/tag/v2.1.14) · [全部版本](https://github.com/wzx73938-maker/EngiBridge/releases)

同一个 STEP 零件，设计人员需要可编辑的实体，打印人员需要封闭的 STL，仿真人员需要填满内部的四面体网格。EngiBridge 可以从同一份源文件分别导出这三类结果，在转换前显示所用路径和可能损失的信息。文件在本机处理。

[安装与运行](#安装与运行) · [第一次转换](#第一次转换) · [法兰实测](#同一份-step-的三种用途) · [复杂装配](#复杂装配怎么检查漏件) · [仿真数据回读](#仿真数据回读) · [CGNS 多区域](#cgns-多区域与高阶单元怎么转) · [格式清单](#转换能力) · [激光切割与刻绘](#图片转-dxf-和-svg) · [本地 API](#本地-api)

![同一个六孔法兰导出的高精度 STL、标准 STL 和四面体 VTU 剖视](docs/screens/v215-engineering.png)

*上图由 [六孔法兰 STEP](docs/samples/flange.step) 的实际转换结果绘制。右图隐藏了一部分四面体，便于观察内部单元。*

| 下游要做什么 | 建议路径 | 哪些信息需要特别留意 |
| --- | --- | --- |
| 换一套 CAD 继续设计 | STEP ↔ BREP，或按接收方要求交换 IGES | 保留解析曲面有利于修改孔和圆角。装配关系、特征树、颜色可能丢失。 |
| 切片打印或三维展示 | STEP → STL，OBJ ↔ GLB，3MF → STL | 曲面会变成三角面。STL 不记录单位，带材质的模型要保留贴图。 |
| 从几何建网或转交网格 | STEP → VTU，VTU ↔ Gmsh MSH，VTU → OBJ 提取外表面 | 建网、换格式、提取表面是三种不同操作。只导出外表面会丢掉体单元和物理场。 |
| 从图纸生成加工路径 | 矢量 PDF → DXF，DXF ↔ SVG，PNG → DXF / SVG | 先核对图纸比例。刻线选中心线，切穿零件选闭合轮廓。 |

**有专业软件时**，工作台会根据本机可用引擎选择路径。例如，可通过 FreeCAD 将 FCStd 导出为 STEP 再生成 STL。**没有专业软件时**，内置 Gmsh / OpenCASCADE 可直接处理 STEP、IGES、BREP，也能尝试提取 FCStd 中已保存的实体。后者不会重新计算参数化模型，若文件未保存有效实体，请从原软件导出 STEP。SOLIDWORKS、CATIA 原生文件和 DWG 的依赖见[格式清单](#转换能力)。

## v2.1.14 工程互转更新

| 手里的文件 | 转换后怎么验收 |
| --- | --- |
| 带重复实例的 3MF，或带多层空定位节点的 GLB | 导出 OBJ 或 3MF 后核对件数与位置。修复了零件名为 `world` 时丢失位移，以及空节点被写成重复零件或无效引用的问题。回归样件中，两件的 X 质心分别为 −20 和 50，导出 OBJ 后两值保持不变。 |
| 带应力张量或重叠集合的网格 | VTK 与 VTU 按行保存 3×3 张量的 9 个分量。回读时逐项核对数值和节点、单元归属。外部查看器可能将其显示为 9 分量数组，需自行选择张量显示方式。 |
| 没装 FreeCAD 时收到的 FCStd | 内置路径先核对 `Document.xml` 中的几何引用。缺件、重复成员或清单无法解析时会停止。没有清单的旧包仍可提取内嵌几何，但无法据此判断装配是否完整。 |

## 第一次转换

下载免安装版后，解压整个 ZIP 并运行 `EngiBridge.exe`。可以先用 `Samples` 里的法兰、网格和装配样件试转。需要从源码启动时，请看[安装与运行](#安装与运行)。

![工作台的文件拖放区和可按类别浏览的格式目录](docs/screens/v2113-idle-1180.png)

首页的「支持格式」列出程序识别的格式。点选 CAD、网格、仿真、图纸与文档或数据即可查看扩展名。多个扩展名可以对应同一种格式，例如 `.step` 和 `.stp`。具体能转成哪些格式，取决于源文件和本机可用的引擎。

1. 启动 EngiBridge，打开「设置」选择输出文件夹和同名文件处理方式。建议先用「自动重命名」保留不同版本。
2. 把文件拖入「转换工作台」，或按 `Ctrl+O` 添加文件。可一次选择多种格式。每行右侧选择目标格式，上方的「批量统一目标」可为兼容项一起设置。
3. 用上方的「CAD 离散精度」和「STL 编码」调整网格输出。图片或文档的转换参数在对应文件下方。悬停在转换路径旁的警告图标上，可以查看近似拟合、光栅化等可能损失的信息。
4. 点击「全部同时转换」。完成后打开输出目录。多页 PDF、多个数据表或带配套资源的模型可能产生多个文件，请保留整个输出目录。
5. 在「转换记录」查找结果或重新转换。常用任务可在「快捷操作」保存为预设。启用拖入自动转换前，请确认预设目标与参数适用于这批文件。

![在同一队列中将 CGNS、GLB 和 STEP 分别转为 VTU、OBJ 和 STL](docs/screens/v2113-queue-1180.png)

### 批量调整时，哪些文件会改变

- **查看队列**。右上角只列出队列中已有的类别。切换类别后，标题旁会显示当前文件数和合计大小。批量目标默认显示前五项，点「更多格式」查看其余可用目标。格式旁的数字表示当前只有部分文件兼容该目标，并给出兼容的文件数。
- **先筛选，再设置**。例如队列中有 STEP 和 VTU，都能转成 STL。先选「CAD」，再点上方的 STL，只会改变当前筛选中兼容的 CAD 文件。精度和编码也以当前筛选为准。**「全部同时转换」仍然提交整个队列中符合条件的任务**，启动前可以切回「全部」复核。
- **看到「混合」**，表示队列中同一参数有不同取值。保留现状会按各文件的设置转换，点选某档才会统一。切换到转换记录再回来，控件会读取文件实际保存的参数。
- **使用键盘**。用 Tab 聚焦文件右侧的目标格式，按 Enter 展开。用 ↑ 或 ↓ 移动，Enter 选择，Esc 关闭并回到原按钮。完成后，文件下方显示实际输出名称，同名文件自动重命名时也可直接核对。

[浅色首页](docs/screens/v2113-idle-1180.png) · [深色首页](docs/screens/v2113-dark-1180.png) · [小窗口队列](docs/screens/v2113-queue-960.png)

## 安装与运行

只用内置引擎时，在 PowerShell 中设置 `$env:ENGIBRIDGE_DISABLE_EXTERNAL_APPS='1'` 再运行 `.\EngiBridge.exe`。关闭程序，执行 `Remove-Item Env:ENGIBRIDGE_DISABLE_EXTERNAL_APPS` 后再启动即可重新探测本机软件。两种模式各自重新核对引擎状态。仅有 SOLIDWORKS 安装记录而缺少 COM 注册时，原生转换不可用，请让提供方另存为 STEP、IGES 或 DXF。

**Windows x64 免安装版**需要 [Microsoft Edge WebView2 运行时](https://developer.microsoft.com/microsoft-edge/webview2/)，无需单独安装 Python 或 Node.js。请保留 `EngiBridge.exe` 同级的 `_internal`，升级时解压到新目录。当前程序未做 Windows 代码签名，可在 PowerShell 中用 `Get-FileHash .\EngiBridge-v2.1.14-Windows-x64.zip -Algorithm SHA256` 与 [SHA256SUMS.txt](https://github.com/wzx73938-maker/EngiBridge/releases/download/v2.1.14/SHA256SUMS.txt) 核对。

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

## 同一份 STEP 的三种用途

下载 [flange.step](docs/samples/flange.step) 的原始文件，拖入工作台。这个法兰外径 80 mm，底板厚 8 mm，凸台外径 40 mm、高 12 mm，中心通孔直径 24 mm。另有 6 个直径 7 mm 的通孔，均布在直径 62 mm 的分度圆上。

1. **继续设计**。目标选 BREP，再将结果导回 STEP。重新打开后应有 1 个实体。检查总高 20 mm、中心孔和六个安装孔。需要交换实体时，可直接保留这条路径，避免先转 STL 丢掉曲面定义。
2. **打印或看外形**。目标选 STL，在「CAD 离散精度」中切换轻量、标准、高精度。先用标准检查方向和尺寸，圆孔较多时再比较高精度。三档都从原始 STEP 生成。把已有的粗糙 STL 再保存一次，无法补回原始曲率。
3. **准备仿真**。从 STEP 直接选 VTU。在内置 Gmsh 体网格路径上，选择「CAD 离散精度」来调整四面体密度。打开结果检查内部是否有四面体。再按求解器要求检查单元质量、局部网格密度，设置材料、边界条件与载荷。已有仿真网格时，直接从网格转换能保留更多原始信息。

### 这次实测得到什么

在 Windows 目录版 v2.1.6 中禁用外部应用，分别转换并重新读取输出。按圆柱体积相加、扣除通孔，参考体积为 **44,396.9874 mm³**。

| 从原 STEP 导出 | 回读结果 | 体积（mm³） | 体积相对偏差 |
| --- | ---: | ---: | ---: |
| BREP → STEP | 1 个实体 | 44,396.9874 | < 0.000001% |
| STL · 轻量 | 6,538 个三角面 | 44,119.8396 | 0.6242% |
| STL · 标准 | 22,666 个三角面 | 44,303.9904 | 0.2095% |
| STL · 高精度 | 209,782 个三角面 | 44,386.6324 | 0.0233% |
| VTU · 轻量 | 12,851 个四面体 | 44,119.8397 | 0.6242% |
| VTU · 标准 | 33,685 个四面体 | 44,231.0936 | 0.3737% |
| VTU · 高精度 | 211,454 个四面体 | 44,351.6283 | 0.1022% |

另用可选的 OCP 8.0.1.2.0 读取原始 STEP、中间 BREP 和导回的 STEP。三份模型都通过实体有效性检查，均识别出 9 个圆柱面。6 个安装孔半径均为 3.5 mm，孔中心位于半径 31 mm 的圆周上，间隔 60°。

三份 STL 均封闭，包围盒均为 80 × 80 × 20 mm。三档 VTU 分别包含 3,886、9,150、47,369 个节点，所有四面体的有向体积均为正。高精度档的单元数约为标准档的 6.3 倍，请为大型模型预留更多时间和内存。实体由 OpenCASCADE 计算体积，STL 由封闭三角面计算，VTU 则累加四面体体积。相对偏差取体积差的绝对值除以参考体积。

**体积接近仍可能存在局部尺寸偏差。** 这些数字只对应这份样件和当次运行。网格数量随引擎和参数变化，交付前请用接收软件复核孔径、孔距、薄壁和单位。仿真还需验证网格收敛性。

## 复杂装配怎么检查漏件

装配体转完后，先核对零件数量和总尺寸，再分别检查实体体积和独立薄片面积。只有实体算对，仍可能漏掉壳单元。

| 下载样件 | 在工作台依次转换 | 在接收软件中检查 |
| --- | --- | --- |
| [实体与两张独立薄片 STEP](docs/samples/mixed.step) | STEP → VTU，或 STEP → VOL → VTU | 实体体积 24 mm³，独立薄片面积分别为 12 和 2 mm²。模型沿 X 方向总长 16 mm。独立薄片保留三角形，实体外皮不会再算一层独立壳。 |
| [六层复用与镜像 3MF](docs/samples/array.3mf) | 3MF → GLB → 3MF | 左右各 64 个实例，回到 3MF 后总长 384 mm、宽 4 mm、高 6 mm。若改用 STL，检查 1,536 个三角面和 6,144 mm³ 总体积。 |
| [不同模型复用同一编号的 3MF](docs/samples/ordered.3mf) | 3MF → OBJ | 按 X 坐标排序应有 3 个实体，宽度依次为 7.000028、2.000008、2.000008 mm。样件有意保留了 1.000004 倍的 X 向缩放。 |
| [旋转和镜像复用的 GLB](docs/samples/plates.glb) | GLB → OBJ，或 GLB → 3MF → OBJ | 两块板各为 20 × 1000.004 × 5，中心分别位于 (−38, 30, 0) 和 (12, 30, 0)。这些数值采用文件坐标单位，导入后请核对单位。 |

- **实体和薄片混合建网**适用于 STEP、BREP、IGES。独立曲面代表面几何，壳厚、材料、接触及约束需要在求解器中定义。直接把 STL 转成网格格式通常只得到表面单元。
- **3MF 跨模型引用**。程序按包内模型路径和对象编号查找零件，以主模型的摆放指令为准，避免子模型的独立摆放混入装配。若引用缺失、形成循环、变换奇异或模型长度单位不一致，转换会停止。原 CAD 的设计树和装配配合不会随网格恢复。
- **GLB 和 glTF 装配**。读取静态实例时保留有意设置的微小缩放和剪切。遇到零缩放等会压扁零件的变换会提示错误。镜像件转成表面网格后，请同时检查法向与尺寸。
- **微小缩放与远端实例**。长度换算分别作用于零件局部几何和摆放偏移，减少远端坐标对近端零件的影响。导出 3MF 时，名称以 `camera` 开头的实体节点会加上 `part_` 前缀，避免被导出器当作相机略过。
- **怎么查位置偏差**。把[英寸装配测试件](docs/samples/rotated.3mf)转成 STL。两个实例先发生局部平移，再绕 Z 轴旋转 90° 并摆放。按毫米查看，包围盒下角应为 `(203.2, 50.8, -76.2)`，上角应为 `(558.8, 101.6, 76.2)`。只数零件无法发现整体错位。STL 本身不记录单位。

## 仿真数据回读

换格式后，节点编号可能变化。对照坐标核查场值，才能发现温度或位移错配。下面三份样件可分别检查几何、物理场和集合成员。

| 下载原始样件 | 在工作台依次转换 | 预期结果 |
| --- | --- | --- |
| [曲面六面体](docs/samples/curved-hex.vtu) | VTU → OBJ | 27 节点单元有 1 个内部节点。外表面保留 26 个节点，形成 48 个三角面。最高点 Z = 2.375，若只取角点则为 2。 |
| [双分区温度与应力](docs/samples/zones.vtu) | VTU → Gmsh MSH → VTU | 5 个节点的 Temperature 依次为 298 至 302。两个四面体的 Stress 分别为 17.5、21.25，物理标签为 71、82，几何标签为 5、6。 |
| [重叠约束区域](docs/samples/overlap.inp) | Abaqus INP → VTU → INP | 坐标 (1, 0, 0) 的节点同时属于 FIXED 和 LOAD。下方四面体同时属于 BODY 和 CONTACT，三角面也属于 CONTACT。 |

- **保留多实体分区**。STEP 或 BREP 中相互分离的实体转 VTU / Gmsh MSH 后，可以按 `gmsh:geometrical` 分别选取网格。两块尺寸为 2 × 3 × 4 和 3 × 4 × 5 mm 的长方体回读得到两个编号，按编号求和的四面体体积分别为 24 和 60 mm³。编号由建网引擎生成，不能据此还原原始装配名称或材料。
- **使用传统 VTK 交换数据**。可经 INP → VTK → INP 传递重叠的节点集和单元集。传统 VTK 中的中文、空格等字符会编码为 ASCII，EngiBridge 根据第二行标题还原名称和集合。第三方软件改写标题后会按普通字段读取，建议保留原文件。
- **保留重叠集合**。同一个节点可以同时属于多个集合。EngiBridge 将每个集合写成一个独立的 0/1 字段，节点字段名为 `EngiBridge:NSET:集合名`，单元字段名为 `EngiBridge:ELSET:集合名`。在其他软件查看 VTU 时，可筛选值为 1 的成员。用本工具直接转回 INP 可恢复集合。若第三方重存文件时删除了末尾的 XML 标记，字段将按普通数据读取。编号与顺序可能变化，空单元集合会略过。材料、载荷和分析步仍需在求解器中复核。

- **高阶单元转表面**时，20 节点和 27 节点六面体会使用边中点，27 节点单元还使用面心。相邻单元共享的内部面会被剔除。得到的三角面仍近似原曲面。
- **写入 Gmsh MSH** 时，通常使用 4.1，按实体重排节点时同步调整连接关系和节点场。若同一单元块有多种标签，或实体分类无法一致写出，会改用 2.2 逐单元记录标签。上面的双分区样件就会使用 2.2。节点实体分类或集合可能丢失，接收端若限定版本请先确认。
- **验证范围**见[工程格式互转测试](tests/unit/test_engineering_accuracy.py)和[几何与场数据测试](tests/unit/test_engineering_transfer.py)。前者用长方体覆盖 8 种表面格式之间的 56 个方向，用单四面体覆盖 16 个仿真网格格式条目之间的 240 个方向（含 UGRID 文本与二进制）。测试回读格式和几何，复杂装配、混合单元及求解器专有数据需要另行验证。

### Netgen VOL 与 AFLR UGRID 怎么选

下载 [双四面体 UGRID](docs/samples/channel.ugrid)，拖进工作台，选择 **Netgen VOL**。将导出的 `.vol` 再转为 **AFLR UGRID** 或 **VTU**。读回后应有 5 个节点、2 个四面体和 6 个边界三角形。两个体积按坐标单位计算分别为 4 和 5，边界编号 11、22 各有 3 个面。

| 文件 | 适用场景 | 保留内容与限制 |
| --- | --- | --- |
| Netgen `.vol` | 交换有限元网格与整数分区 | 支持线性单元和部分二次单元（如 10 节点四面体）。保留一组 `netgen:index` 编号。导出编号范围 0 至 100,000，未指定时默认 1。 |
| AFLR `.ugrid` | 交换 CFD 基本网格与表面边界编号 | 读写 ASCII 文本，坐标按双精度处理。支持三角形、四边形、四面体、金字塔、棱柱和六面体。仅表面保留 `ugrid:ref` 编号。不支持高阶单元和追加数据段。 |
| AFLR 二进制 `.lb8.ugrid` | 在 CFD 工具之间传递二进制网格 | 读入 `.b4`、`.lb4`、`.b8`、`.lb8`、`.b8l`、`.lb8l` 六种 C 二进制编码。统一导出小端双精度坐标、32 位整数编号。单精度源文件已丢失的精度无法恢复。 |

**二进制网格怎么转**。下载 [LB8 测试件](docs/samples/channel.lb8.ugrid)，保留文件名中的 `.lb8`。选择「AFLR UGRID」导出文本，或选择 VTU 检查单元。反向转换时选「AFLR UGRID 二进制 (LB8)」。重名时会生成 `channel (1).lb8.ugrid`。程序在分配网格数组前核对文件长度和计数，不支持 Fortran 记录、追加段或高阶单元。

Netgen 和 UGRID 写出后都会回读坐标、单元连接和编号。它们不会保留完整场数据、载荷、求解参数和材料名称。需要传递温度或应力时建议用 VTU。将几何转成网格后，还需在求解器里定义并核查边界条件。

### CGNS 多区域与高阶单元怎么转

#### 同名区域与结构化网格

下载 [多 Base 测试件 blocks.cgns](docs/samples/blocks.cgns)，在工作台先转为 **VTU**，再把 VTU 转回 **CGNS**。两个区域都叫 `Block`，分别归属不同的 Base。回读时按完整路径检查。

| 路径 | 节点排列（i × j × k） | 中间网格 | 第一个节点的温度 | 第一个单元的压力 |
| --- | --- | --- | ---: | ---: |
| `Base0/Block` | 5 × 3 | 15 个节点，8 个四边形 | 273.125 | 10.25 |
| `Base1/Block` | 5 × 4 × 3 | 60 个节点，24 个六面体 | 373.125 | 11.25 |

- **保留网格结构**。程序将一维、二维、三维结构化网格展开为线段、四边形、六面体，沿 i 方向优先编号。回写前逐行核对单元连接和顺序，再恢复多维坐标、节点场和单元场。中间文件请保留 `EngiBridge:CGNS:` 开头的点和单元数据。新版能读回 v2.1.11 的 v1 分区标记。
- **同一 Base 中的混合网格**。结构化区域与非结构化区域可以共存，各区的单元维度与物理空间维度需符合该 Base 的定义。不同 Base 可有不同维度。输出含结构化区域时，不要在中间文件中焊接节点、重划网格或重排单元。
- **适用范围**。支持直角坐标分量和完整排列的场。请先移除非零 Rind 虚拟层，单独导出结构化区域内额外的显式单元。若中间软件删除全部分区标记，程序无法推断原始 Base 和结构化排列。详见[多 Base 往返测试](tests/unit/test_cgns_bases.py)和[结构化网格测试](tests/unit/test_cgns_structured.py)。

#### 非结构化网格与高阶单元

用 [双区域冷却网格 cooling.cgns](docs/samples/cooling.cgns) 检查流体与固体的交界面。两个区域各有一个十节点四面体，共用面上的 6 对节点坐标重合，温度却不同。若按坐标合并，界面两侧的数据会混在一起。

1. 将样件拖入工作台，选 **VTU**。结果应有 20 个节点和 2 个 `tetra10` 单元。保留点数据和单元数据中以 `EngiBridge:CGNS:` 开头的分区标记。
2. 将 VTU 再转成 **CGNS**，打开 `Cooling`，检查下表。坐标原点在两个区域各出现一次。温度属于节点，压力属于单元。
3. 同一样件也可经 **VTK、Gmsh MSH 或 XDMF** 回转。外部工具重存时若移除两组标记，程序就无法还原分区。仅剩一组标记、编号越界或单元错误引用另一区域节点时，程序会停止并提示检查。

| 回读项 | Fluid | Solid |
| --- | ---: | ---: |
| 节点数 / 体单元数 | 10 / 1 | 10 / 1 |
| 区内连接编号 | 1 到 10 | 1 到 10 |
| 原点 Temperature | 273.125 | 283.125 |
| CellCenter Pressure | 100.125 | 101.125 |

**支持的单元**包括下列 19 种，可分别存放或在 `MIXED` 段里交错排列。写出时按连续的同类单元分段。单元编号和局部节点次序决定中间节点落在哪条边、哪个面上，核查时应同时看几何和场值。

| 类型 | 支持的节点数 |
| --- | --- |
| 点、线 | 点 1，线 2 / 3 |
| 三角形、四边形 | 三角形 3 / 6，四边形 4 / 8 / 9 |
| 四面体、金字塔 | 四面体 4 / 10，金字塔 5 / 13 / 14 |
| 棱柱、六面体 | 棱柱 6 / 15 / 18，六面体 8 / 20 / 27 |

- **选择中间格式**。常用二次单元优先用 VTU。14 节点金字塔没有直接对应的 VTU 类型，可选 Gmsh MSH。本机 Gmsh 5.0.0 原生 CGNS 读写器处理 13 节点金字塔时会报节点重排错误，此类单元建议在 EngiBridge 中通过 VTU 交换。XDMF 建议只用于同类高阶单元。UGRID 仅支持线性单元。
- **分区和场**。支持多个 Base 下的结构化与非结构化区域，以及完整排列的 `Vertex`、`CellCenter` 场。某个区域缺少的场在中间网格中用 NaN 占位，回写时按标记移除。低维边界上的附加单元值写入 `EngiBridgeBoundaryData`，第三方软件可能不读取。边界条件、区域连接关系和求解器配置需重新设置。
- **向量与张量**。每个分量单独写出，例如三分量速度写为 `VelocityX`、`VelocityY`、`VelocityZ`。EngiBridge 回读时根据附加标记恢复数组形状。第三方软件若清除标记，分量将作为独立标量读取。
- **范围与兼容性**。不支持局部索引场和任意多面体。写出 CGNS 时不压缩数据，以便未启用压缩过滤器的读取器打开。实测本机 Gmsh 直接打开多区域 CGNS 时会合并重合节点并跳过多区域节点场，检查两侧温度请使用 EngiBridge 回转的 VTU 或按区读取 CGNS。

参见[多区域往返测试](tests/unit/test_cgns_zones.py)、[高阶节点顺序测试](tests/unit/test_cgns_elements.py)和 [CGNS 官方单元编号说明](https://cgns.org/standard/SIDS/convention.html)。

**AVS-UCD 往返**会按单元类型转换局部节点顺序，按编号关联场值。遇到节点编号重复、场值缺行或分量数冲突会提示错误，避免把温度或应力分配给错误的节点或单元。

### 薄壁模型与远离原点的零件

读取 STL 时，软件在每个实体内只合并坐标完全相同的顶点，避免挤掉很薄的间隙。原图中微小的开缝也会保留，请在切片前检查封闭性。

导出二进制 STL、PLY、GLB 或 glTF 时，坐标要写成单精度。如果转换会让三角面退化或翻面，程序会停止该次导出。需要保留原坐标时，可在工作台选择 **STL → ASCII** 或改用 **OBJ**。允许调整原点时，也可将零件移到原点附近再导出。单精度仍可能造成局部尺寸误差，应检查关键尺寸。

## 转换能力

当前注册 56 个公开格式条目和 148 个转换器，数量包含同扩展名的不同格式及内部转换步骤。可用方向取决于输入文件内容和已安装的引擎。常用开放格式可在本地处理，部分专有格式仍需对应软件及许可。复杂版式、字体、装配约束、物理场和单位并非在所有格式间都能完整保留。

| 类别 | 按上述步骤安装的本地引擎 | 可选 Python 扩展（`uv sync --extra ...`） | 本机软件/CLI 桥接（已装自动启用） |
| --- | --- | --- | --- |
| **3D CAD B-Rep** | 通过 Gmsh 的 OpenCASCADE 内核处理 `.step/.stp` ↔ `.iges/.igs` ↔ `.brep`（内部按毫米处理）。可从 `.fcstd` 提取内嵌实体。表面离散和内置四面体建网均可选三档精度 | `cadquery-ocp`（`--extra cad-ocp`） | `.sldprt/.sldasm/.slddrw`（SOLIDWORKS COM 直出 STL/STEP/IGES/X_T/DXF/PDF）、`.catpart/.catproduct`（CATIA V5 COM）、`.fcstd`（FreeCAD 参数化增强） |
| **3D 表面网格** | `.stl`（Binary/ASCII 切换 + 顶点焊接）、`.obj`、`.ply`、`.off`、`.3mf`、`.glb`、`.gltf`、`.amf`（ISO/ASTM 52915） | — | — |
| **CAE 仿真网格** | `.msh`（Gmsh 4.1 或 2.2，详见[标签与物理场](#仿真数据回读) / Fluent）、`.vtk`、`.vtu`、`.inp`、`.bdf/.nas`、`.cgns`（多 Base、多区域、结构化网格、19 种单元、节点与单元场）、`.med`、`.cdb`、`.su2`、`.xdmf/.xmf`（单网格）、`.mesh/.meshb`（Medit，输出 .mesh）、`.vol`（Netgen）、`.ugrid`（AFLR ASCII 和 C 二进制）、`.avs`（AVS-UCD）、`.dat`（Tecplot ASCII） | — | — |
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

更多细节见 [文档转换说明](docs/DOCUMENT_CONVERSION.md) 和 [早期工程样例（v2.1.1）](docs/ENGINEERING_v2.1.1.md)。

## 图片转 DXF 和 SVG

支持 **PNG、JPG、单页 TIFF**。先选目标 DXF 或 SVG，再根据图形用途选模式。若已有原始矢量图，优先直接转换，避免截图引入像素误差。

| 选择 | 适合什么 | 输出和注意事项 |
| --- | --- | --- |
| **中心线** | 线稿、描字、刻线、单笔轨迹 | 沿笔画中间取一条路径。开放端保持开放，分叉处拆成相接的线段，圆环可拟合为一个圆。切换时清空并禁用切缝补偿。 |
| **平滑圆弧**（默认） | 实心零件、圆孔、圆角、斜切边 | 提取前景的外框和内孔。符合条件时用圆、弧段和直线替代像素台阶。可补偿切缝。 |
| **像素原边** | 像素图案、极窄缺口、检查拟合前的边界 | 按阈值分割后的像素边界描图。逐像素对照时把切缝设为 0。 |

**同一张圆环图有两种用途。** 要沿圆环中间刻一道线，用中心线。要切出一片垫圈，选平滑圆弧，保留内外两个圆。中心线会作用于整张图片。若同一张图里既有刻线又有切穿外框，建议分图转换，分别配置加工工序。

![工作台配置切缝补偿和中心线的示例](docs/screens/v216-laser.png)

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

### 用长圆孔校验 DXF 与 SVG 的比例和圆弧

下载 [长圆孔校验图 SVG](docs/samples/slot-check.svg)，在工作台转为 DXF，再把 DXF 转成 SVG。用 CAD 的测量工具核对下表。**请量轮廓线，画布含留白。** 本例画布为 100 × 60 mm，零件外形为 80 × 40 mm。

| 检查位置 | 应读到的尺寸和几何 |
| --- | --- |
| 外框 | 80 × 40 mm，四角 R4，闭合 |
| 左右两个圆孔 | 直径 6 mm，孔中心距 60 mm |
| 中间长圆孔 | 总长 30 mm、宽 10 mm，两个 R5 半圆和两段 20 mm 直线，组成一条闭合多段线 |

- **SVG → DXF** 可保留等比缩放、旋转或镜像后的圆弧，包括相对路径、紧凑写法和等半径圆角矩形。弧段保存在多段线的凸度（bulge）中。非等比拉伸后的圆弧可能变成椭圆，按曲线采样输出。
- **DXF → SVG** 对默认黑白连续线的平面轮廓，支持独立 ARC、LWPOLYLINE 和 R12 二维 POLYLINE 的真实圆弧，包括法向量为 −Z 的镜像轮廓。无单位 DXF 的每个绘图单位按 1 mm 处理，请核对原图比例。带宽度、拟合或倾斜的多段线使用通用渲染。带标注、块、特殊线型或颜色的图纸可能走通用渲染，回读时请复核曲线和图层。
- **加工前** 请核对原图单位、孔距和路径数量。无物理画布尺寸的 SVG 按每个用户单位 1 mm 解释。复杂样式表建议先转换为基本图元，避免隐藏图元被误读。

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

以下为三种 `POST /api/jobs` 请求示例，路径需改为本机绝对路径。请求头使用 `X-EngiBridge-Token` 和 `Content-Type: application/json`。

从 STEP 生成高精度二进制 STL。内置 CAD 表面离散与体网格划分的参数 `cad_quality` 可选 `draft`、`standard`（默认）、`high`。若接收端要求 ASCII STL，将 `stl_ascii` 改成 `true`。

```json
{
  "source_path": "E:\\CAD\\flange.step",
  "target_format": "stl",
  "options": { "cad_quality": "high", "stl_ascii": false }
}
```

从图片提取单线或补偿过切缝的闭合轮廓。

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

完整接口见 [OpenAPI](docs/openapi.json)。

**工程转换的后台入口**

1. [文件检测](src/engibridge/core/detect.py)识别输入，[路径计算](src/engibridge/core/graph.py)结合本机引擎、代价和转换步数选择可用路径。
2. [执行器](src/engibridge/core/executor.py)按顺序运行转换器。可从 [CAD 实体交换](src/engibridge/converters/cad/gmsh_occ_conv.py)、[表面与体网格转换](src/engibridge/converters/cae/bridges.py)和 [Gmsh 读写](src/engibridge/converters/cae/gmsh_conv.py)追踪几何和场数据。
3. [任务管理](src/engibridge/core/jobs.py)记录状态并返回结果。添加转换方向时，可先用上方三个样件做回读测试。

图纸实现可从 [图片入口](src/engibridge/converters/drawing/trace.py)、[中心线](src/engibridge/converters/drawing/centerline.py)、[轮廓拟合](src/engibridge/converters/drawing/trace_geometry.py)、[切缝补偿](src/engibridge/converters/drawing/kerf.py) 和 [DXF / SVG 读写](src/engibridge/converters/drawing/dxf_svg_conv.py) 开始阅读。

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
