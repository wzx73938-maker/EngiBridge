import type { EngiBridgeApi, HistoryQuery } from './client';
import type {
  AppSettings,
  AppSettingsPatch,
  BatchItemError,
  BatchJobCreate,
  BatchJobOut,
  BatchOut,
  EngineOut,
  Fidelity,
  FormatInfo,
  HistoryListOut,
  HistoryRecord,
  InspectResponse,
  InstallHintOut,
  JobCreate,
  JobOut,
  MixedBatchCreate,
  QuickPreset,
  RouteHopOut,
  ServerEvent,
  TargetOption,
} from './types';

const DEFAULT_MOCK_PRESETS: QuickPreset[] = [
  {
    id: 'preset-3d-print-stl',
    name: '3D 打印直出（高精度水密 STL）',
    description: '将 CAD 实体或网格按高精度水密三角化输出为二进制 STL',
    target_format: 'stl',
    source_categories: ['cad', 'mesh'],
    options: { cad_quality: 'high', stl_ascii: false },
    builtin: true,
    icon: 'printer',
  },
  {
    id: 'preset-web-glb',
    name: '网页预览轻量化（GLB）',
    description: '将三维模型或 CAD 零件快速转为单文件 Web3D GLB',
    target_format: 'glb',
    source_categories: ['cad', 'mesh'],
    options: { cad_quality: 'standard' },
    builtin: true,
    icon: 'globe',
  },
  {
    id: 'preset-excel-xlsx',
    name: 'Excel 工程表（多 Sheet 无损 XLSX）',
    description: '将 MATLAB / HDF5 / CSV / JSON 等科学数据转为中文兼容 XLSX',
    target_format: 'xlsx',
    source_categories: ['data'],
    options: {},
    builtin: true,
    icon: 'table',
  },
  {
    id: 'preset-drawing-pdf',
    name: '图纸快速出图（高清矢量 PDF）',
    description: '将 DXF / SVG 二维工程图自动反色并嵌入中文字体导出 PDF',
    target_format: 'pdf',
    source_categories: ['drawing'],
    options: {},
    builtin: true,
    icon: 'file-text',
  },
];

function createDefaultMockSettings(): AppSettings {
  return {
    language: 'zh-CN',
    theme: 'dark',
    accent: 'signal-orange',
    show_blueprint_grid: true,
    enable_glass: true,
    compact_mode: false,
    output_dir: 'C:\\Users\\Engineer\\Desktop',
    output_dir_is_default: true,
    conflict_policy: 'rename',
    max_concurrency: 2,
    default_cad_quality: 'standard',
    default_stl_ascii: false,
    drop_behavior: 'manual',
    auto_preset_id: null,
    notify_on_complete: true,
    auto_open_output: false,
    history_enabled: true,
    history_limit: '200',
    close_behavior: 'ask',
    shortcuts: {
      open_files: 'Ctrl+O',
      start_convert: 'Ctrl+Enter',
      clear_queue: 'Ctrl+Shift+Backspace',
      nav_workspace: 'Ctrl+1',
      nav_history: 'Ctrl+2',
      nav_presets: 'Ctrl+3',
      nav_engines: 'Ctrl+4',
      nav_settings: 'Ctrl+,',
      toggle_theme: 'Ctrl+Shift+T',
    },
    presets: DEFAULT_MOCK_PRESETS.map((p) => ({ ...p, source_categories: [...p.source_categories], options: { ...p.options } })),
  };
}

export type MockSampleFile = {
  label: string;
  path: string;
  ext: string;
  category: FormatInfo['category'];
};

export const MOCK_SAMPLE_FILES: readonly MockSampleFile[] = [
  {
    label: '涡轮壳体零件',
    path: 'C:\\Users\\Engineer\\CAD\\turbine_housing_rev04.sldprt',
    ext: 'SLDPRT',
    category: 'cad',
  },
  {
    label: '装配支架模型',
    path: 'C:\\Users\\Engineer\\CAD\\mounting_bracket_ap242.step',
    ext: 'STEP',
    category: 'cad',
  },
  {
    label: '流体仿真网格',
    path: 'C:\\Users\\Engineer\\CAE\\nozzle_tet_mesh.msh',
    ext: 'MSH',
    category: 'cae',
  },
  {
    label: '总装工程图',
    path: 'C:\\Users\\Engineer\\Drawings\\gearbox_layout.dxf',
    ext: 'DXF',
    category: 'drawing',
  },
  {
    label: '台架实验数据',
    path: 'C:\\Users\\Engineer\\Data\\vibration_run08_v73.mat',
    ext: 'MAT',
    category: 'data',
  },
];

const MOCK_FORMATS: readonly FormatInfo[] = [
  {
    id: 'step',
    label: 'STEP AP242',
    extensions: ['.step', '.stp'],
    category: 'cad',
    ecosystems: ['SolidWorks', 'CATIA', '通用'],
    description: '国际标准中性三维 B-Rep 实体格式',
  },
  {
    id: 'iges',
    label: 'IGES',
    extensions: ['.iges', '.igs'],
    category: 'cad',
    ecosystems: ['通用', '老版 CAD'],
    description: '通用三维曲面与实体交换格式',
  },
  {
    id: 'brep',
    label: 'OpenCASCADE BREP',
    extensions: ['.brep', '.brp'],
    category: 'cad',
    ecosystems: ['OpenCASCADE', 'FreeCAD'],
    description: 'OpenCASCADE 原生精确拓扑几何',
  },
  {
    id: 'x_t',
    label: 'Parasolid',
    extensions: ['.x_t'],
    category: 'cad',
    ecosystems: ['SolidWorks', 'NX'],
    description: 'Parasolid 几何内核交换格式',
  },
  {
    id: 'sldprt',
    label: 'SOLIDWORKS 零件',
    extensions: ['.sldprt'],
    category: 'cad',
    ecosystems: ['SolidWorks'],
    description: 'SOLIDWORKS 原生单零件工程模型',
  },
  {
    id: 'stl',
    label: 'STL 网格',
    extensions: ['.stl'],
    category: 'mesh',
    ecosystems: ['3D 打印', '通用'],
    description: '三维三角面片网格格式',
  },
  {
    id: 'obj',
    label: 'Wavefront OBJ',
    extensions: ['.obj'],
    category: 'mesh',
    ecosystems: ['通用', '渲染'],
    description: '轻量化多边形网格与法线格式',
  },
  {
    id: 'ply',
    label: 'PLY 点云/网格',
    extensions: ['.ply'],
    category: 'mesh',
    ecosystems: ['三维扫描', '点云'],
    description: '扫描点云与三角网格通用存储',
  },
  {
    id: '3mf',
    label: '3MF 增材制造',
    extensions: ['.3mf'],
    category: 'mesh',
    ecosystems: ['3D 打印', 'Bambu / Prusa'],
    description: '含单位与完整拓扑信息的现代打印格式',
  },
  {
    id: 'glb',
    label: 'glTF Binary (GLB)',
    extensions: ['.glb'],
    category: 'mesh',
    ecosystems: ['Web3D', '展示'],
    description: '单文件轻量化实时三维展示格式',
  },
  {
    id: 'msh_gmsh',
    label: 'Gmsh 网格',
    extensions: ['.msh'],
    category: 'cae',
    ecosystems: ['Gmsh', '有限元'],
    description: 'Gmsh 四面体/六面体仿真网格',
  },
  {
    id: 'vtu',
    label: 'VTK Unstructured',
    extensions: ['.vtu'],
    category: 'cae',
    ecosystems: ['ParaView', 'VTK'],
    description: 'ParaView 非结构化有限元可视化网格',
  },
  {
    id: 'vtk',
    label: 'VTK Legacy',
    extensions: ['.vtk'],
    category: 'cae',
    ecosystems: ['ParaView', 'CAE 通用'],
    description: '经典科学计算可视化网格格式',
  },
  {
    id: 'inp',
    label: 'Abaqus INP',
    extensions: ['.inp'],
    category: 'cae',
    ecosystems: ['Abaqus', 'CalculiX'],
    description: 'Abaqus 有限元求解器输入网格',
  },
  {
    id: 'dxf',
    label: 'AutoCAD DXF',
    extensions: ['.dxf'],
    category: 'drawing',
    ecosystems: ['AutoCAD', '通用二维'],
    description: '开源二维工程图纸矢量交换格式',
  },
  {
    id: 'dwg',
    label: 'AutoCAD DWG',
    extensions: ['.dwg'],
    category: 'drawing',
    ecosystems: ['AutoCAD'],
    description: 'AutoCAD 原生二进制工程图纸',
  },
  {
    id: 'svg',
    label: 'SVG 矢量图',
    extensions: ['.svg'],
    category: 'drawing',
    ecosystems: ['矢量通用', '激光切割'],
    description: '可缩放二维矢量图形文件',
  },
  {
    id: 'pdf',
    label: 'PDF 工程出图',
    extensions: ['.pdf'],
    category: 'drawing',
    ecosystems: ['审图打印', '通用'],
    description: '便携式矢量工程审图文档',
  },
  {
    id: 'png',
    label: 'PNG 高清预览图',
    extensions: ['.png'],
    category: 'drawing',
    ecosystems: ['图片预览'],
    description: '无损压缩位图图纸预览',
  },
  {
    id: 'mat73',
    label: 'MATLAB v7.3 (HDF5)',
    extensions: ['.mat'],
    category: 'data',
    ecosystems: ['MATLAB'],
    description: '基于 HDF5 的 MATLAB 科学计算数据文件',
  },
  {
    id: 'csv',
    label: 'CSV 表格',
    extensions: ['.csv'],
    category: 'data',
    ecosystems: ['Excel', '通用'],
    description: '逗号分隔纯文本工程数据表',
  },
  {
    id: 'xlsx',
    label: 'Excel 工作簿',
    extensions: ['.xlsx'],
    category: 'data',
    ecosystems: ['Excel', 'WPS'],
    description: '多工作表结构化电子表格',
  },
  {
    id: 'json',
    label: 'JSON 数据',
    extensions: ['.json'],
    category: 'data',
    ecosystems: ['通用', '脚本'],
    description: '结构化轻量文本交换数据',
  },
  {
    id: 'hdf5',
    label: 'HDF5 科学数据',
    extensions: ['.h5', '.hdf5'],
    category: 'data',
    ecosystems: ['HDF5', 'Python / MATLAB'],
    description: '分层多维科学数值数组容器',
  },
  {
    id: 'parquet',
    label: 'Apache Parquet',
    extensions: ['.parquet'],
    category: 'data',
    ecosystems: ['Pandas', 'Polars'],
    description: '高压缩列式工程实验数据存储',
  },
  {
    id: 'npz',
    label: 'NumPy NPZ',
    extensions: ['.npz'],
    category: 'data',
    ecosystems: ['NumPy', 'Python'],
    description: '压缩多数组 NumPy 归档文件',
  },
];

const ODA_HINT: InstallHintOut = {
  title: '安装 ODA File Converter（免费）',
  url: 'https://www.opendesign.com/guestfiles/oda_file_converter',
  free_alternative: '可直接在 CAD 中另存为 DXF 跳过 DWG 转换',
};

const CATIA_HINT: InstallHintOut = {
  title: '本机未检测到 CATIA V5',
  url: 'https://www.3ds.com/products/catia',
  free_alternative: '请让模型提供方在 CATIA 中导出 STEP AP242',
};

const MOCK_ENGINES: readonly EngineOut[] = [
  {
    id: 'py:OCP',
    name: 'OpenCASCADE (OCP)',
    kind: 'py',
    available: true,
    version: '7.7.2',
    location: '.venv/Lib/site-packages/OCP',
    detail: 'B-Rep 实体读写与曲面离散化内核',
    install_hint: null,
  },
  {
    id: 'py:trimesh',
    name: 'Trimesh',
    kind: 'py',
    available: true,
    version: '4.5.3',
    location: '.venv/Lib/site-packages/trimesh',
    detail: '三维表面网格读写与修复引擎',
    install_hint: null,
  },
  {
    id: 'py:meshio',
    name: 'meshio + Gmsh',
    kind: 'py',
    available: true,
    version: '5.3.5',
    location: '.venv/Lib/site-packages/meshio',
    detail: '多求解器有限元仿真网格转换引擎',
    install_hint: null,
  },
  {
    id: 'py:ezdxf',
    name: 'ezdxf',
    kind: 'py',
    available: true,
    version: '1.3.4',
    location: '.venv/Lib/site-packages/ezdxf',
    detail: '二维 DXF/SVG/PDF 工程图纸引擎',
    install_hint: null,
  },
  {
    id: 'py:scipy',
    name: 'SciPy + h5py + Pandas',
    kind: 'py',
    available: true,
    version: '1.14.1',
    location: '.venv/Lib/site-packages/scipy',
    detail: 'MATLAB / HDF5 / 表格科学计算数据引擎',
    install_hint: null,
  },
  {
    id: 'app:solidworks',
    name: 'SOLIDWORKS',
    kind: 'app',
    available: true,
    version: '2024 SP3.1',
    location: 'C:\\Program Files\\SOLIDWORKS Corp\\SOLIDWORKS\\SLDWORKS.exe',
    detail: '已通过注册表 COM 接口检测到本机安装',
    install_hint: null,
  },
  {
    id: 'app:freecad',
    name: 'FreeCAD Headless',
    kind: 'app',
    available: true,
    version: '1.0.0',
    location: 'C:\\Program Files\\FreeCAD 1.0\\bin\\FreeCADCmd.exe',
    detail: '开源三维 CAD 命令行桥接引擎',
    install_hint: null,
  },
  {
    id: 'app:catia',
    name: 'CATIA V5',
    kind: 'app',
    available: false,
    version: '',
    location: '',
    detail: '注册表未找到 CATIA.Application COM 组件',
    install_hint: CATIA_HINT,
  },
  {
    id: 'cli:oda',
    name: 'ODA File Converter',
    kind: 'cli',
    available: false,
    version: '',
    location: '',
    detail: '未检测到 ODAFileConverter.exe，DWG 互转暂不可用',
    install_hint: ODA_HINT,
  },
];

function findFormat(id: string): FormatInfo {
  const fmt = MOCK_FORMATS.find((item) => item.id === id);
  if (!fmt) {
    throw new Error(`Unknown mock format: ${id}`);
  }
  return fmt;
}

function makeTarget(
  targetId: string,
  displayPath: string[],
  hops: RouteHopOut[],
  fidelity: Fidelity,
  lossNotes: string[],
  options?: { available?: boolean; missingEngines?: string[]; installHints?: InstallHintOut[] },
): TargetOption {
  const available = options?.available ?? true;
  return {
    format: findFormat(targetId),
    route: {
      id: `route-${displayPath.join('-')}`,
      display_path: displayPath,
      hops,
      fidelity,
      cost: hops.length * 1.2 + (fidelity === 'lossless' ? 0 : 8),
      loss_notes: lossNotes,
    },
    available,
    missing_engines: options?.missingEngines ?? [],
    install_hints: options?.installHints ?? [],
  };
}

function buildInspectResponse(rawPath: string): InspectResponse {
  const normalized = rawPath.trim();
  const fileName = normalized.split(/[/\\]/).pop() ?? normalized;
  const dotIdx = fileName.lastIndexOf('.');
  const ext = dotIdx >= 0 ? fileName.slice(dotIdx).toLowerCase() : '';

  if (ext === '.sldprt') {
    return {
      source_path: normalized,
      file_name: fileName,
      size_bytes: 18_420_736,
      detection: {
        format_id: 'sldprt',
        confidence: 0.99,
        method: 'magic',
        candidates: ['sldprt'],
        notes: '检测到 OLE2 复合文档及 SOLIDWORKS 特征流',
      },
      source_format: findFormat('sldprt'),
      targets: [
        makeTarget(
          'step',
          ['sldprt', 'step'],
          [
            {
              converter_id: 'bridges.sw_export_step',
              source: 'sldprt',
              target: 'step',
              fidelity: 'lossless',
              requires: ['app:solidworks'],
            },
          ],
          'lossless',
          [],
        ),
        makeTarget(
          'x_t',
          ['sldprt', 'x_t'],
          [
            {
              converter_id: 'bridges.sw_export_xt',
              source: 'sldprt',
              target: 'x_t',
              fidelity: 'lossless',
              requires: ['app:solidworks'],
            },
          ],
          'lossless',
          [],
        ),
        makeTarget(
          'iges',
          ['sldprt', 'step', 'iges'],
          [
            {
              converter_id: 'bridges.sw_export_step',
              source: 'sldprt',
              target: 'step',
              fidelity: 'lossless',
              requires: ['app:solidworks'],
            },
            {
              converter_id: 'cad.iges_write',
              source: 'step',
              target: 'iges',
              fidelity: 'metadata_loss',
              requires: ['py:OCP'],
            },
          ],
          'metadata_loss',
          ['特征树与零件颜色元数据在 IGES 中不保留'],
        ),
        makeTarget(
          'glb',
          ['sldprt', 'step', 'glb'],
          [
            {
              converter_id: 'bridges.sw_export_step',
              source: 'sldprt',
              target: 'step',
              fidelity: 'lossless',
              requires: ['app:solidworks'],
            },
            {
              converter_id: 'cad.step_tessellate',
              source: 'step',
              target: '@trimesh',
              fidelity: 'approximate',
              requires: ['py:OCP'],
            },
            {
              converter_id: 'mesh.glb_write',
              source: '@trimesh',
              target: 'glb',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
          ],
          'approximate',
          ['实体 B-Rep 曲面将离散为三角面片（弦高公差 0.1 mm），不可逆还原参数化特征'],
        ),
        makeTarget(
          'stl',
          ['sldprt', 'step', 'stl'],
          [
            {
              converter_id: 'bridges.sw_export_step',
              source: 'sldprt',
              target: 'step',
              fidelity: 'lossless',
              requires: ['app:solidworks'],
            },
            {
              converter_id: 'cad.step_tessellate',
              source: 'step',
              target: '@trimesh',
              fidelity: 'approximate',
              requires: ['py:OCP'],
            },
            {
              converter_id: 'mesh.stl_write',
              source: '@trimesh',
              target: 'stl',
              fidelity: 'metadata_loss',
              requires: ['py:trimesh'],
            },
          ],
          'approximate',
          ['曲面离散为三角面片（弦高公差 0.1 mm），STL 不保存单位与材质'],
        ),
        makeTarget(
          '3mf',
          ['sldprt', 'step', '3mf'],
          [
            {
              converter_id: 'bridges.sw_export_step',
              source: 'sldprt',
              target: 'step',
              fidelity: 'lossless',
              requires: ['app:solidworks'],
            },
            {
              converter_id: 'cad.step_tessellate',
              source: 'step',
              target: '@trimesh',
              fidelity: 'approximate',
              requires: ['py:OCP'],
            },
            {
              converter_id: 'mesh.3mf_write',
              source: '@trimesh',
              target: '3mf',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
          ],
          'approximate',
          ['曲面离散为三角面片（弦高公差 0.1 mm），保留毫米单位元数据'],
        ),
        makeTarget(
          'vtu',
          ['sldprt', 'step', 'vtu'],
          [
            {
              converter_id: 'bridges.sw_export_step',
              source: 'sldprt',
              target: 'step',
              fidelity: 'lossless',
              requires: ['app:solidworks'],
            },
            {
              converter_id: 'cad.gmsh_volume_mesh',
              source: 'step',
              target: '@mesh',
              fidelity: 'approximate',
              requires: ['py:meshio'],
            },
            {
              converter_id: 'cae.vtu_write',
              source: '@mesh',
              target: 'vtu',
              fidelity: 'lossless',
              requires: ['py:meshio'],
            },
          ],
          'approximate',
          ['由 Gmsh 自动生成四面体体网格（默认尺寸 2.0 mm）'],
        ),
        makeTarget(
          'dwg',
          ['sldprt', 'dxf', 'dwg'],
          [
            {
              converter_id: 'bridges.sw_export_dxf',
              source: 'sldprt',
              target: 'dxf',
              fidelity: 'structure_loss',
              requires: ['app:solidworks'],
            },
            {
              converter_id: 'drawing.oda_dxf_to_dwg',
              source: 'dxf',
              target: 'dwg',
              fidelity: 'lossless',
              requires: ['cli:oda'],
            },
          ],
          'structure_loss',
          ['仅导出正交投影轮廓视图'],
          { available: false, missingEngines: ['cli:oda'], installHints: [ODA_HINT] },
        ),
      ],
    };
  }

  if (ext === '.step' || ext === '.stp') {
    return {
      source_path: normalized,
      file_name: fileName,
      size_bytes: 6_240_120,
      detection: {
        format_id: 'step',
        confidence: 1.0,
        method: 'magic',
        candidates: ['step'],
        notes: '文件头匹配 ISO-10303-21 标准 STEP 实体',
      },
      source_format: findFormat('step'),
      targets: [
        makeTarget(
          'iges',
          ['step', 'iges'],
          [
            {
              converter_id: 'cad.step_read',
              source: 'step',
              target: '@shape',
              fidelity: 'lossless',
              requires: ['py:OCP'],
            },
            {
              converter_id: 'cad.iges_write',
              source: '@shape',
              target: 'iges',
              fidelity: 'metadata_loss',
              requires: ['py:OCP'],
            },
          ],
          'metadata_loss',
          ['部分装配名称在 IGES 中简化'],
        ),
        makeTarget(
          'brep',
          ['step', 'brep'],
          [
            {
              converter_id: 'cad.step_read',
              source: 'step',
              target: '@shape',
              fidelity: 'lossless',
              requires: ['py:OCP'],
            },
            {
              converter_id: 'cad.brep_write',
              source: '@shape',
              target: 'brep',
              fidelity: 'lossless',
              requires: ['py:OCP'],
            },
          ],
          'lossless',
          [],
        ),
        makeTarget(
          'stl',
          ['step', 'stl'],
          [
            {
              converter_id: 'cad.step_read',
              source: 'step',
              target: '@shape',
              fidelity: 'lossless',
              requires: ['py:OCP'],
            },
            {
              converter_id: 'cad.step_tessellate',
              source: '@shape',
              target: '@trimesh',
              fidelity: 'approximate',
              requires: ['py:OCP'],
            },
            {
              converter_id: 'mesh.stl_write',
              source: '@trimesh',
              target: 'stl',
              fidelity: 'metadata_loss',
              requires: ['py:trimesh'],
            },
          ],
          'approximate',
          ['实体曲面离散为三角面片（弦高 0.1 mm），STL 不含单位信息'],
        ),
        makeTarget(
          'glb',
          ['step', 'glb'],
          [
            {
              converter_id: 'cad.step_read',
              source: 'step',
              target: '@shape',
              fidelity: 'lossless',
              requires: ['py:OCP'],
            },
            {
              converter_id: 'cad.step_tessellate',
              source: '@shape',
              target: '@trimesh',
              fidelity: 'approximate',
              requires: ['py:OCP'],
            },
            {
              converter_id: 'mesh.glb_write',
              source: '@trimesh',
              target: 'glb',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
          ],
          'approximate',
          ['实体曲面离散为三角面片（弦高 0.1 mm）'],
        ),
        makeTarget(
          'vtu',
          ['step', 'vtu'],
          [
            {
              converter_id: 'cad.gmsh_volume_mesh',
              source: 'step',
              target: '@mesh',
              fidelity: 'approximate',
              requires: ['py:meshio'],
            },
            {
              converter_id: 'cae.vtu_write',
              source: '@mesh',
              target: 'vtu',
              fidelity: 'lossless',
              requires: ['py:meshio'],
            },
          ],
          'approximate',
          ['使用 Gmsh 对实体划分四面体仿真网格'],
        ),
      ],
    };
  }

  if (ext === '.stl') {
    return {
      source_path: normalized,
      file_name: fileName,
      size_bytes: 4_118_520,
      detection: {
        format_id: 'stl',
        confidence: 0.98,
        method: 'magic',
        candidates: ['stl'],
        notes: '检测到二进制 STL 头部及三角面片计数校验通过',
      },
      source_format: findFormat('stl'),
      targets: [
        makeTarget(
          'glb',
          ['stl', 'glb'],
          [
            {
              converter_id: 'mesh.stl_read',
              source: 'stl',
              target: '@trimesh',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
            {
              converter_id: 'mesh.glb_write',
              source: '@trimesh',
              target: 'glb',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
          ],
          'lossless',
          [],
        ),
        makeTarget(
          '3mf',
          ['stl', '3mf'],
          [
            {
              converter_id: 'mesh.stl_read',
              source: 'stl',
              target: '@trimesh',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
            {
              converter_id: 'mesh.3mf_write',
              source: '@trimesh',
              target: '3mf',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
          ],
          'lossless',
          [],
        ),
        makeTarget(
          'obj',
          ['stl', 'obj'],
          [
            {
              converter_id: 'mesh.stl_read',
              source: 'stl',
              target: '@trimesh',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
            {
              converter_id: 'mesh.obj_write',
              source: '@trimesh',
              target: 'obj',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
          ],
          'lossless',
          [],
        ),
        makeTarget(
          'ply',
          ['stl', 'ply'],
          [
            {
              converter_id: 'mesh.stl_read',
              source: 'stl',
              target: '@trimesh',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
            {
              converter_id: 'mesh.ply_write',
              source: '@trimesh',
              target: 'ply',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
          ],
          'lossless',
          [],
        ),
      ],
    };
  }

  if (ext === '.msh') {
    return {
      source_path: normalized,
      file_name: fileName,
      size_bytes: 9_850_112,
      detection: {
        format_id: 'msh_gmsh',
        confidence: 0.99,
        method: 'magic',
        candidates: ['msh_gmsh', 'msh_fluent'],
        notes: '检测到 $MeshFormat 头部，识别为 Gmsh v4 仿真网格',
      },
      source_format: findFormat('msh_gmsh'),
      targets: [
        makeTarget(
          'vtu',
          ['msh_gmsh', 'vtu'],
          [
            {
              converter_id: 'cae.gmsh_read',
              source: 'msh_gmsh',
              target: '@mesh',
              fidelity: 'lossless',
              requires: ['py:meshio'],
            },
            {
              converter_id: 'cae.vtu_write',
              source: '@mesh',
              target: 'vtu',
              fidelity: 'lossless',
              requires: ['py:meshio'],
            },
          ],
          'lossless',
          [],
        ),
        makeTarget(
          'inp',
          ['msh_gmsh', 'inp'],
          [
            {
              converter_id: 'cae.gmsh_read',
              source: 'msh_gmsh',
              target: '@mesh',
              fidelity: 'lossless',
              requires: ['py:meshio'],
            },
            {
              converter_id: 'cae.inp_write',
              source: '@mesh',
              target: 'inp',
              fidelity: 'metadata_loss',
              requires: ['py:meshio'],
            },
          ],
          'metadata_loss',
          ['Gmsh 物理组名称映射为 Abaqus 集合名'],
        ),
        makeTarget(
          'glb',
          ['msh_gmsh', 'glb'],
          [
            {
              converter_id: 'cae.gmsh_read',
              source: 'msh_gmsh',
              target: '@mesh',
              fidelity: 'lossless',
              requires: ['py:meshio'],
            },
            {
              converter_id: 'cae.mesh_to_trimesh',
              source: '@mesh',
              target: '@trimesh',
              fidelity: 'structure_loss',
              requires: ['py:trimesh'],
            },
            {
              converter_id: 'mesh.glb_write',
              source: '@trimesh',
              target: 'glb',
              fidelity: 'lossless',
              requires: ['py:trimesh'],
            },
          ],
          'structure_loss',
          ['仅提取体网格外表面三角面片，内部体单元不保留'],
        ),
        makeTarget(
          'xlsx',
          ['msh_gmsh', 'xlsx'],
          [
            {
              converter_id: 'cae.gmsh_read',
              source: 'msh_gmsh',
              target: '@mesh',
              fidelity: 'lossless',
              requires: ['py:meshio'],
            },
            {
              converter_id: 'cae.mesh_to_table',
              source: '@mesh',
              target: '@table',
              fidelity: 'structure_loss',
              requires: ['py:scipy'],
            },
            {
              converter_id: 'data.xlsx_write',
              source: '@table',
              target: 'xlsx',
              fidelity: 'lossless',
              requires: ['py:scipy'],
            },
          ],
          'structure_loss',
          ['导出节点坐标与单元连接表（nodes / cells 两张工作表）'],
        ),
      ],
    };
  }

  if (ext === '.dxf') {
    return {
      source_path: normalized,
      file_name: fileName,
      size_bytes: 1_942_080,
      detection: {
        format_id: 'dxf',
        confidence: 0.99,
        method: 'magic',
        candidates: ['dxf'],
        notes: '检测到标准 ASCII DXF SECTION 段头',
      },
      source_format: findFormat('dxf'),
      targets: [
        makeTarget(
          'svg',
          ['dxf', 'svg'],
          [
            {
              converter_id: 'drawing.dxf_read',
              source: 'dxf',
              target: '@drawing',
              fidelity: 'lossless',
              requires: ['py:ezdxf'],
            },
            {
              converter_id: 'drawing.svg_write',
              source: '@drawing',
              target: 'svg',
              fidelity: 'lossless',
              requires: ['py:ezdxf'],
            },
          ],
          'lossless',
          [],
        ),
        makeTarget(
          'pdf',
          ['dxf', 'pdf'],
          [
            {
              converter_id: 'drawing.dxf_read',
              source: 'dxf',
              target: '@drawing',
              fidelity: 'lossless',
              requires: ['py:ezdxf'],
            },
            {
              converter_id: 'drawing.pdf_write',
              source: '@drawing',
              target: 'pdf',
              fidelity: 'metadata_loss',
              requires: ['py:ezdxf'],
            },
          ],
          'metadata_loss',
          ['图层编辑属性在 PDF 中展平为矢量路径'],
        ),
        makeTarget(
          'png',
          ['dxf', 'png'],
          [
            {
              converter_id: 'drawing.dxf_read',
              source: 'dxf',
              target: '@drawing',
              fidelity: 'lossless',
              requires: ['py:ezdxf'],
            },
            {
              converter_id: 'drawing.png_write',
              source: '@drawing',
              target: 'png',
              fidelity: 'rasterize',
              requires: ['py:ezdxf'],
            },
          ],
          'rasterize',
          ['矢量工程图将栅格化为 300 DPI 位图预览'],
        ),
        makeTarget(
          'dwg',
          ['dxf', 'dwg'],
          [
            {
              converter_id: 'drawing.oda_dxf_to_dwg',
              source: 'dxf',
              target: 'dwg',
              fidelity: 'lossless',
              requires: ['cli:oda'],
            },
          ],
          'lossless',
          [],
          { available: false, missingEngines: ['cli:oda'], installHints: [ODA_HINT] },
        ),
      ],
    };
  }

  if (ext === '.mat') {
    return {
      source_path: normalized,
      file_name: fileName,
      size_bytes: 14_680_064,
      detection: {
        format_id: 'mat73',
        confidence: 0.97,
        method: 'magic',
        candidates: ['mat73'],
        notes: '偏移 512 处检测到 HDF5 签名，识别为 MATLAB v7.3',
      },
      source_format: findFormat('mat73'),
      targets: [
        makeTarget(
          'hdf5',
          ['mat73', 'hdf5'],
          [
            {
              converter_id: 'data.mat73_read',
              source: 'mat73',
              target: '@table',
              fidelity: 'lossless',
              requires: ['py:scipy'],
            },
            {
              converter_id: 'data.hdf5_write',
              source: '@table',
              target: 'hdf5',
              fidelity: 'lossless',
              requires: ['py:scipy'],
            },
          ],
          'lossless',
          [],
        ),
        makeTarget(
          'parquet',
          ['mat73', 'parquet'],
          [
            {
              converter_id: 'data.mat73_read',
              source: 'mat73',
              target: '@table',
              fidelity: 'lossless',
              requires: ['py:scipy'],
            },
            {
              converter_id: 'data.parquet_write',
              source: '@table',
              target: 'parquet',
              fidelity: 'structure_loss',
              requires: ['py:scipy'],
            },
          ],
          'structure_loss',
          ['多个 MATLAB 变量将合并为单表或主矩阵导出'],
        ),
        makeTarget(
          'xlsx',
          ['mat73', 'xlsx'],
          [
            {
              converter_id: 'data.mat73_read',
              source: 'mat73',
              target: '@table',
              fidelity: 'lossless',
              requires: ['py:scipy'],
            },
            {
              converter_id: 'data.xlsx_write',
              source: '@table',
              target: 'xlsx',
              fidelity: 'lossless',
              requires: ['py:scipy'],
            },
          ],
          'lossless',
          [],
        ),
        makeTarget(
          'csv',
          ['mat73', 'csv'],
          [
            {
              converter_id: 'data.mat73_read',
              source: 'mat73',
              target: '@table',
              fidelity: 'lossless',
              requires: ['py:scipy'],
            },
            {
              converter_id: 'data.csv_write',
              source: '@table',
              target: 'csv',
              fidelity: 'structure_loss',
              requires: ['py:scipy'],
            },
          ],
          'structure_loss',
          ['CSV 仅保存主二维矩阵，高维变量元数据不保留'],
        ),
        makeTarget(
          'npz',
          ['mat73', 'npz'],
          [
            {
              converter_id: 'data.mat73_read',
              source: 'mat73',
              target: '@table',
              fidelity: 'lossless',
              requires: ['py:scipy'],
            },
            {
              converter_id: 'data.npz_write',
              source: '@table',
              target: 'npz',
              fidelity: 'lossless',
              requires: ['py:scipy'],
            },
          ],
          'lossless',
          [],
        ),
        makeTarget(
          'json',
          ['mat73', 'json'],
          [
            {
              converter_id: 'data.mat73_read',
              source: 'mat73',
              target: '@table',
              fidelity: 'lossless',
              requires: ['py:scipy'],
            },
            {
              converter_id: 'data.json_write',
              source: '@table',
              target: 'json',
              fidelity: 'metadata_loss',
              requires: ['py:scipy'],
            },
          ],
          'metadata_loss',
          ['浮点矩阵序列化为十进制文本数组'],
        ),
      ],
    };
  }

  return {
    source_path: normalized,
    file_name: fileName,
    size_bytes: 12_800,
    detection: {
      format_id: null,
      confidence: 0,
      method: 'none',
      candidates: [],
      notes: '未匹配已知工程格式扩展名或文件头魔数',
    },
    source_format: null,
    targets: [],
  };
}

export type MockApiOptions = {
  inspectDelayMs?: number;
  stepDelayMs?: number;
};

export function createMockApi(options: MockApiOptions = {}): EngiBridgeApi {
  const inspectDelayMs = options.inspectDelayMs ?? 180;
  const stepDelayMs = options.stepDelayMs ?? 240;
  const listeners = new Set<(event: ServerEvent) => void>();
  const activeTimers = new Map<string, ReturnType<typeof setTimeout>[]>();
  const jobs = new Map<string, JobOut>();
  let engines: EngineOut[] = [...MOCK_ENGINES];
  let outputDir = 'C:\\Users\\Engineer\\Desktop';
  let isDefaultDir = true;
  let jobCounter = 0;
  let batchCounter = 0;

  const emit = (event: ServerEvent) => {
    for (const listener of listeners) {
      listener(event);
    }
  };

  const clearJobTimers = (jobId: string) => {
    const list = activeTimers.get(jobId);
    if (list) {
      for (const timer of list) {
        clearTimeout(timer);
      }
      activeTimers.delete(jobId);
    }
  };

  const launchMockJob = (req: JobCreate, staggerMs = 0): JobOut => {
    jobCounter += 1;
    const id = `mock-job-${jobCounter}`;
    const inspection = buildInspectResponse(req.source_path);
    const targetOpt = inspection.targets.find((t) => t.format.id === req.target_format);
    if (!targetOpt) {
      throw new Error(`无可用路由到达目标格式：${req.target_format}`);
    }

    const created: JobOut = {
      id,
      state: 'running',
      progress: 0.05,
      message: '正在读取源文件并初始化转换进程',
      source_path: req.source_path,
      target_format: req.target_format,
      route: targetOpt.route,
      outputs: [],
      primary_output: null,
      error: null,
      created_at: Date.now(),
      finished_at: null,
    };
    jobs.set(id, created);
    emit({ type: 'job.created', ts: Date.now(), payload: created });

    const shouldFail = req.source_path.toLowerCase().includes('fail');
    const stem = inspection.file_name.replace(/\.[^.]+$/, '');
    const primaryExt = targetOpt.format.extensions[0] ?? `.${targetOpt.format.id}`;
    const desktopOutput = `${outputDir}\\${stem}${primaryExt}`;
    const hops = targetOpt.route.hops;
    const timers: ReturnType<typeof setTimeout>[] = [];

    const schedule = (delayMs: number, fn: () => void) => {
      const timer = setTimeout(() => {
        const current = jobs.get(id);
        if (!current || current.state === 'cancelled') {
          return;
        }
        fn();
      }, delayMs);
      timers.push(timer);
    };

    hops.forEach((hop, idx) => {
      const fraction = Math.min(0.9, (idx + 1) / (hops.length + 0.4));
      schedule(staggerMs + stepDelayMs * (idx + 1), () => {
        const msg = `执行第 ${idx + 1}/${hops.length} 跳：${hop.converter_id} (${hop.source} → ${hop.target})`;
        emit({
          type: 'job.log',
          ts: Date.now(),
          payload: { job_id: id, level: 'info', message: msg, ts: Date.now() },
        });
        const updated: JobOut = {
          ...(jobs.get(id) ?? created),
          progress: fraction,
          message: msg,
        };
        jobs.set(id, updated);
        emit({ type: 'job.progress', ts: Date.now(), payload: updated });
      });
    });

    if (!shouldFail) {
      schedule(staggerMs + stepDelayMs * hops.length + Math.max(20, Math.round(stepDelayMs * 0.5)), () => {
        const delivering: JobOut = {
          ...(jobs.get(id) ?? created),
          progress: 0.96,
          message: '正在写入目标目录',
        };
        jobs.set(id, delivering);
        emit({ type: 'job.progress', ts: Date.now(), payload: delivering });
      });
    }

    schedule(staggerMs + stepDelayMs * (hops.length + 1), () => {
      if (shouldFail) {
        const failed: JobOut = {
          ...(jobs.get(id) ?? created),
          state: 'failed',
          finished_at: Date.now(),
          message: '转换过程发生几何拓扑错误',
          error: {
            code: 'CONVERSION_FAILED',
            message: '源文件存在损坏的曲面边界，无法完成离散化。',
            hint: '请在原 CAD 软件中执行「几何诊断与修复」后重新导出 STEP。',
            details: 'OCP.BRepCheck_Analyzer: invalid wire orientation on Face #14',
          },
        };
        jobs.set(id, failed);
        emit({
          type: 'job.log',
          ts: Date.now(),
          payload: {
            job_id: id,
            level: 'error',
            message: '转换失败：OCP.BRepCheck_Analyzer invalid wire orientation',
            ts: Date.now(),
          },
        });
        emit({ type: 'job.failed', ts: Date.now(), payload: failed });
        clearJobTimers(id);
        return;
      }

      emit({
        type: 'job.log',
        ts: Date.now(),
        payload: {
          job_id: id,
          level: 'info',
          message: `产物已原子交付至输出目录：${desktopOutput}`,
          ts: Date.now(),
        },
      });
      const succeeded: JobOut = {
        ...(jobs.get(id) ?? created),
        state: 'succeeded',
        progress: 1,
        message: '转换完成，已保存至桌面',
        outputs: [desktopOutput],
        primary_output: desktopOutput,
        finished_at: Date.now(),
      };
      jobs.set(id, succeeded);
      emit({ type: 'job.succeeded', ts: Date.now(), payload: succeeded });
      clearJobTimers(id);
    });

    activeTimers.set(id, timers);
    return created;
  };

  const mockSettings: { current: AppSettings } = { current: createDefaultMockSettings() };
  let mockHistory: HistoryRecord[] = [
    {
      id: 'hist-mock-1',
      created_at: Date.now() - 3600_000,
      finished_at: Date.now() - 3598_200,
      duration_ms: 1800,
      state: 'succeeded',
      source_path: 'C:\\Users\\Engineer\\CAD\\mounting_bracket_ap242.step',
      source_name: 'mounting_bracket_ap242.step',
      source_format: 'step',
      source_category: 'cad',
      source_size_bytes: 6_240_120,
      target_format: 'stl',
      display_path: ['step', 'stl'],
      primary_output: 'C:\\Users\\Engineer\\Desktop\\mounting_bracket_ap242.stl',
      outputs: ['C:\\Users\\Engineer\\Desktop\\mounting_bracket_ap242.stl'],
      output_size_bytes: 2_180_440,
      output_exists: true,
      error_message: '',
      options: { cad_quality: 'high' },
    },
  ];
  const mockBatches = new Map<string, BatchOut>();

  return {
    async health() {
      return { status: 'ok', version: '2.1.12', mock: true };
    },

    async listFormats() {
      return [...MOCK_FORMATS];
    },

    async listEngines() {
      return [...engines];
    },

    async rescanEngines() {
      await new Promise((resolve) => setTimeout(resolve, inspectDelayMs));
      engines = [...MOCK_ENGINES];
      emit({ type: 'engines.updated', ts: Date.now(), payload: [...engines] });
      return [...engines];
    },

    async getOutputDir() {
      return { path: outputDir, is_default: isDefaultDir };
    },

    async setOutputDir(nextPath: string | null) {
      if (!nextPath || !nextPath.trim()) {
        outputDir = 'C:\\Users\\Engineer\\Desktop';
        isDefaultDir = true;
      } else {
        outputDir = nextPath.trim();
        isDefaultDir = false;
      }
      mockSettings.current = {
        ...mockSettings.current,
        output_dir: outputDir,
        output_dir_is_default: isDefaultDir,
      };
      return { path: outputDir, is_default: isDefaultDir };
    },

    async chooseOutputDir() {
      return null;
    },

    async getSettings() {
      return { ...mockSettings.current };
    },

    async updateSettings(patch: AppSettingsPatch) {
      const next = { ...mockSettings.current, ...patch };
      if (patch.reset_output_dir) {
        outputDir = 'C:\\Users\\Engineer\\Desktop';
        isDefaultDir = true;
        next.output_dir = outputDir;
        next.output_dir_is_default = true;
      } else if (typeof patch.output_dir === 'string' && patch.output_dir.trim()) {
        outputDir = patch.output_dir.trim();
        isDefaultDir = false;
        next.output_dir = outputDir;
        next.output_dir_is_default = false;
      }
      mockSettings.current = next;
      return { ...mockSettings.current };
    },

    async resetSettings() {
      mockSettings.current = createDefaultMockSettings();
      outputDir = mockSettings.current.output_dir;
      isDefaultDir = true;
      return { ...mockSettings.current };
    },

    async getHistory(query?: HistoryQuery): Promise<HistoryListOut> {
      const q = (query?.q ?? '').trim().toLowerCase();
      const cat = query?.category && query.category !== 'all' ? query.category : null;
      const st = query?.state && query.state !== 'all' ? query.state : null;
      const filtered = mockHistory.filter((item) => {
        if (q && !item.source_name.toLowerCase().includes(q) && !item.target_format.toLowerCase().includes(q)) {
          return false;
        }
        if (cat && item.source_category !== cat) return false;
        if (st && item.state !== st) return false;
        return true;
      });
      const page = Math.max(1, query?.page ?? 1);
      const pageSize = Math.max(1, query?.page_size ?? 50);
      const start = (page - 1) * pageSize;
      return {
        items: filtered.slice(start, start + pageSize),
        total: filtered.length,
        page,
        page_size: pageSize,
      };
    },

    async deleteHistory(id: string) {
      mockHistory = mockHistory.filter((h) => h.id !== id);
    },

    async clearHistory() {
      const removed = mockHistory.length;
      mockHistory = [];
      return { removed };
    },

    async cleanupMissingHistory() {
      const before = mockHistory.length;
      mockHistory = mockHistory.filter((h) => h.output_exists);
      return { removed: before - mockHistory.length };
    },

    async openLogDir() {
      // No-op in mock mode
    },

    async inspect(path: string) {
      await new Promise((resolve) => setTimeout(resolve, inspectDelayMs));
      return buildInspectResponse(path);
    },

    async createJob(req: JobCreate) {
      const job = launchMockJob(req, 0);
      const insp = buildInspectResponse(req.source_path);
      mockHistory = [
        {
          id: `hist-${job.id}`,
          created_at: Date.now(),
          finished_at: Date.now() + 800,
          duration_ms: 800,
          state: 'succeeded',
          source_path: req.source_path,
          source_name: insp.file_name,
          source_format: insp.source_format?.id ?? 'unknown',
          source_category: insp.source_format?.category ?? 'data',
          source_size_bytes: insp.size_bytes,
          target_format: req.target_format,
          display_path: job.route.display_path,
          primary_output: `${outputDir}\\${insp.file_name.replace(/\.[^.]+$/, '')}.${req.target_format}`,
          outputs: [`${outputDir}\\${insp.file_name.replace(/\.[^.]+$/, '')}.${req.target_format}`],
          output_size_bytes: Math.round(insp.size_bytes * 0.6),
          output_exists: true,
          error_message: '',
          options: req.options ?? {},
        },
        ...mockHistory,
      ];
      return job;
    },

    async createMixedBatch(req: MixedBatchCreate): Promise<BatchOut> {
      batchCounter += 1;
      const batchId = `mock-mixed-${batchCounter}`;
      const submittedJobs: JobOut[] = [];
      const errors: BatchItemError[] = [];
      req.items.forEach((item, idx) => {
        const lower = item.source_path.toLowerCase();
        if (lower.includes('missing') || lower.includes('broken')) {
          errors.push({
            source_path: item.source_path,
            error: {
              code: 'FILE_NOT_FOUND',
              message: `文件不存在或无法读取：${item.source_path.split(/[/\\]/).pop() ?? item.source_path}`,
              hint: '请确认源文件未被移动或删除。',
              details: '',
            },
          });
          return;
        }
        const job = launchMockJob(
          {
            source_path: item.source_path,
            target_format: item.target_format,
            route_id: item.route_id,
            options: item.options,
          },
          idx * Math.min(60, Math.round(stepDelayMs * 0.25)),
        );
        submittedJobs.push(job);
      });
      const batch: BatchOut = {
        batch_id: batchId,
        state: submittedJobs.length > 0 ? 'running' : 'failed',
        total: req.items.length,
        completed: errors.length,
        succeeded: 0,
        failed: errors.length,
        cancelled: 0,
        progress: req.items.length > 0 ? errors.length / req.items.length : 1,
        created_at: Date.now(),
        finished_at: submittedJobs.length > 0 ? null : Date.now(),
        jobs: submittedJobs,
        errors,
      };
      mockBatches.set(batchId, batch);
      return batch;
    },

    async cancelBatch(batchId: string): Promise<BatchOut> {
      const existing = mockBatches.get(batchId);
      if (!existing) {
        throw new Error(`Unknown batch: ${batchId}`);
      }
      const nextJobs = existing.jobs.map((j) => {
        clearJobTimers(j.id);
        return j.state === 'running' || j.state === 'queued'
          ? { ...j, state: 'cancelled' as const, finished_at: Date.now() }
          : j;
      });
      const updated: BatchOut = {
        ...existing,
        state: 'cancelled',
        jobs: nextJobs,
        cancelled: nextJobs.filter((j) => j.state === 'cancelled').length,
        finished_at: Date.now(),
      };
      mockBatches.set(batchId, updated);
      return updated;
    },

    async retryBatchFailed(batchId: string): Promise<BatchOut> {
      const existing = mockBatches.get(batchId);
      if (!existing) {
        throw new Error(`Unknown batch: ${batchId}`);
      }
      return existing;
    },

    async createBatchJobs(req: BatchJobCreate): Promise<BatchJobOut> {
      batchCounter += 1;
      const batchId = `mock-batch-${batchCounter}`;
      const submittedJobs: JobOut[] = [];
      const errors: BatchItemError[] = [];

      req.source_paths.forEach((rawPath, idx) => {
        const lower = rawPath.toLowerCase();
        if (lower.includes('missing') || lower.includes('broken')) {
          errors.push({
            source_path: rawPath,
            error: {
              code: 'FILE_NOT_FOUND',
              message: `文件不存在或无法读取：${rawPath.split(/[/\\]/).pop() ?? rawPath}`,
              hint: '请确认源文件未被移动或删除。',
              details: '',
            },
          });
          return;
        }
        const inspection = buildInspectResponse(rawPath);
        if (!inspection.source_format) {
          errors.push({
            source_path: rawPath,
            error: {
              code: 'DETECTION_FAILED',
              message: `无法识别文件「${inspection.file_name}」的格式。`,
              hint: '请确认源文件属于受支持的工程格式。',
              details: '',
            },
          });
          return;
        }
        const targetOpt = inspection.targets.find((t) => t.format.id === req.target_format);
        if (!targetOpt || !targetOpt.available) {
          errors.push({
            source_path: rawPath,
            error: {
              code: 'NO_ROUTE',
              message: `暂无从 ${inspection.source_format.id.toUpperCase()} 到 ${req.target_format.toUpperCase()} 的可用转换路径。`,
              hint: '请选择该文件支持的目标格式。',
              details: '',
            },
          });
          return;
        }
        const job = launchMockJob(
          {
            source_path: rawPath,
            target_format: req.target_format,
            options: req.options,
          },
          idx * Math.min(80, Math.round(stepDelayMs * 0.35)),
        );
        submittedJobs.push(job);
      });

      return {
        batch_id: batchId,
        target_format: req.target_format,
        jobs: submittedJobs,
        errors,
      };
    },

    async cancelJob(id: string) {
      clearJobTimers(id);
      const current = jobs.get(id);
      if (current && current.state === 'running') {
        const cancelled: JobOut = {
          ...current,
          state: 'cancelled',
          message: '已由用户取消转换任务',
          finished_at: Date.now(),
        };
        jobs.set(id, cancelled);
        emit({
          type: 'job.log',
          ts: Date.now(),
          payload: {
            job_id: id,
            level: 'warning',
            message: '收到取消信号，工作进程已安全终止',
            ts: Date.now(),
          },
        });
        emit({ type: 'job.cancelled', ts: Date.now(), payload: cancelled });
      }
    },

    async reveal() {
      // No-op in browser mock mode; UI displays a confirmation toast.
    },

    async openFileDialog() {
      return [];
    },

    subscribe(handler) {
      listeners.add(handler);
      return () => {
        listeners.delete(handler);
      };
    },

    windowControls: {
      minimize() {},
      toggleMaximize() {},
      close() {
        emit({ type: 'window.close_requested', ts: Date.now(), payload: {} as Record<string, never> });
      },
      requestClose() {
        emit({ type: 'window.close_requested', ts: Date.now(), payload: {} as Record<string, never> });
      },
      minimizeToTray() {},
      quitApp() {},
      showWindow() {},
      available: false,
    },
  };
}
