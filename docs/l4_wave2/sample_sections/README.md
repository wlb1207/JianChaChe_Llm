# 桥梁断面样图与 Track E 调用说明

本目录适用于 Track D 的 `b787360` 工作树。两份样图均为程序绘制的合成工程示例，含可提取的中文字形、矢量轮廓、图框和尺寸线。所有结果均为研究验证稿，`engineering_release` 永远为 `false`。

## 样图读回基准

横向尺寸和坐标以 mm 计。X 原点取图中横断面中心，Y 原点取梁底最低点，向上为正。

| 文件 | 桥宽 × 梁高 | 支承与识别预期 | 轨位 X |
|---|---|---|---|
| [32 m 斜腹板单箱双室](sample_box_girder_32m.pdf) | 32000 × 3680 | 梁底宽 16000，内室 2 处，外部障碍 0 处 | −6000、0、6000 |
| [28 m 五肋 T 梁](sample_five_rib_t_beam_28m.pdf) | 28000 × 3200 | 5 段支承面，1 处独立管廊，范围为 X 800 至 2000、Y −215 至 −15 | −5600、5600 |

两图均有 1 页，预期 `parse_mode="VECTOR_EXTRACTED"`、`mm_per_point=40`。图框、尺寸界线和内室均不计入外部障碍。[生成脚本](generate_samples.py) 使用 ReportLab 和本机中文字体。解析时无需安装 ReportLab。若重制文件，应重新获取摘要。

## 可解压的完整交付样例

两份 ZIP 均从本目录 PDF 经离线 CLI 预览、演示确认、选型、交付和回放生成。演示时指定梁底到走道为 2275 mm。样图无实桥勘察背书，`human_confirmed=true` 只模拟操作者核对。两份设计各检查 132 个名义工况，另以四个角点各检查 132 个状态。每份文件夹含 `design.json`、`envelope.json`、`bundle.json`、`calculation.docx`、`calculation.md`、BOM 的 JSON 和 CSV、总装 DXF 和 SVG、`replay_manifest.json`、`receipt.json` 共 11 项。回放清单核验其中 9 个交付文件。清单和回执不自计入文件数。

| 断面与下载 | 选型输入及结果 | 快速角点复核 |
|---|---|---|
| [32 m 箱梁交付包](sample_box_girder_32m_delivery.zip) | `name="箱梁32m"`，`search_budget=24`，S02 右塔电缆槽。共评估 16 轮，选出 `L4-d3afcfac06f5432f`。最近构件 `P00226` 外弦杆，名义静态净距 517.819 mm，扣除 180 mm 槽体与 60 mm 余量后剩 277.819 mm | **4/4 通过**。四角点的 Ritz 屈曲系数为 2.6501 至 2.7861（>= 2.20 筛查下限），最大应力 151.34 MPa。不能据此推断其他工况的可靠度 |
| [28 m 五肋 T 梁交付包](sample_five_rib_t_beam_28m_delivery.zip) | `name="五肋T梁28m"`，`search_budget=12`，`steering_text="综合评价"`，保留图中管廊。共评估 4 轮，选出 `L4-639d9e3a631d12ad` | **4/4 通过**。四角点的 Ritz 屈曲系数最小值 3.7371，最大应力 132.19 MPa。不能据此推断其他工况的可靠度 |

两份样例均为 `decision_status="READY"`。该状态描述名义选型，角点筛查在导出时单独计算。`uq_summary.status="COMPLETED"` 只表明已完成计算。界面仍应始终检查 `all_corners_passed` 和 `failed_checks`。两个 ZIP 均不含原生装配或外部求解结果。封存的 CAD 路径具有 `planned_only=true`。

| 存档 | 字节数 | SHA-256 |
|---|---:|---|
| `sample_box_girder_32m_delivery.zip` | 652019 | `c3b2f60a85bf900565bf67385364fc14ad6176e1c4662a6b96783bbc1bda93b3` |
| `sample_five_rib_t_beam_28m_delivery.zip` | 363043 | `c2f5d1766af94f729518301d558d9530f5193b2cd1007539de874b992f10bccf` |

## 调用方式

工作目录取仓库根目录。用 UTF-8 写入单个 JSON 对象，关闭标准输入，分别读取标准输出、标准错误和退出码。`--request-json -` 表示标准输入，也可传 UTF-8 文件路径。下例将 `command` 写在 JSON 内，亦可放在 `cli` 后作位置命令。两者同时出现时须一致，同一参数不可在命令行和 JSON 重复指定。

```powershell
$python = 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe'
$entry = 'IntelligentDesignEngine.deep_span.m4_facade.cli'
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = $OutputEncoding
'{"command":"parse-pdf","pdf_path":"docs/l4_wave2/sample_sections/sample_box_girder_32m.pdf","page_index":0}' |
    & $python -B -X utf8 -m $entry --request-json -
```

[JSON Schema 2020-12](track_e_contract.schema.json) 的根节点校验下表七种带 `command` 的请求。使用位置命令时可引用相应的 `$defs` 定义。可选字段未使用时建议省略。JSON Schema 负责结构检查，Python 端还会核验摘要、参数冲突、目录、锁、候选证据和物理门限。

| JSON 中的 `command` | 位置命令的请求定义 | 返回对象或需读取的字段定义 |
|---|---|---|
| `parse-pdf` | `ParsePdf` | 预览返回 `L4-PDF-DRAFT-1`，确认后返回 `M4-SECTION-1`，`envelope` 符合 `Envelope` |
| `design-universal` | `DesignUniversal` | `SealedDesign`，成功选型后满足 `ReadyDesign` |
| `steer-design` | `SteerDesign` | `ReviewFlags`、`steering_contract`。带设计续算时另有 `design`，位置净距见 `ObstacleCheck` |
| `export-delivery` | `ExportDelivery` | `M4-DELIVERY-1`，`uq_summary` 符合 `UqSummary` |
| `verify-replay` | `VerifyReplay` | `verified`、`files_valid`、`files_checked`、`errors` |
| `build-sw-dual` | `BuildSwDual` | `DualReceipt` |
| `run-submodel` | `RunSubmodel` | `SubmodelReceipt` |

从 JSON 文件传入整份设计时还可使用 `--design-json 文件名`。这是命令行参数，不能作为请求体中的 `design_json` 字符串。WPF 应保留原始封存对象，可用 `JsonElement.Clone()` 和 `Utf8JsonWriter` 传递。避免手工拼接或把原始对象包装成带引号的 JSON 文本。受控操作的 `output_dir` 和确认位是 `design` 的同级字段。

| 退出码 | `status` | 应用处理 |
|---|---|---|
| 0 | `PASS` | 请求已处理。仍须检查 `decision_status`、`requires_human_confirmation`、`has_unrecognized_clauses` 或相应的实机标志 |
| 1 | `FAIL` | 完全未识别条款或回放失败。保留上一有效设计并显示详情 |
| 2 | `ERROR` | JSON 请求被拒绝或执行异常。读取 `error_type`、`error`，不得自动补确认或删锁 |

所有命令拒绝 `engineering_release:true`。回调只允许由可信 Python 宿主注入。封存对象使用原始 JSON 片段传递，避免把 `2180.0` 转成 `2180`、删字段、改空值或重算摘要。`design-universal` 的整份结果就是 `design`，后续 `steer-design` 的新版本取响应中的 `design`。CLI 运输字段 `status` 不参与顶层设计或回执哈希。

## PDF 预览和复核

先预览，展示 `source_sha256`、`page_index`、`extraction_backend`、`dimension_annotations`、`deck_polygon_mm`、`interior_voids_mm`、`rail_markers_x_mm`、`obstacles_mm`、`proposed_envelope` 和 `guidance`。预览的 `confirmed_envelope` 为 `null`。`PARTIAL_VECTOR_NEEDS_REVIEW` 须补齐或更正可核对的几何。`RASTER_ONLY_MANUAL_REQUIRED` 须另行输入断面。页码从 0 开始。下列请求分别选取两张样图的首页。

```json
{"command":"parse-pdf","pdf_path":"docs/l4_wave2/sample_sections/sample_box_girder_32m.pdf","page_index":0}
```

```json
{"command":"parse-pdf","pdf_path":"docs/l4_wave2/sample_sections/sample_five_rib_t_beam_28m.pdf","page_index":0}
```

待用户核对比例、支承条带、轨位、障碍和走道标高后，用同一文件与页码回传预览摘要。下例的 2275 mm 是人为指定的演示参数。可在 `confirmed_envelope` 中回传编辑后的 `polyline`、`obstacles` 和 `rail_seats_mm`。`soffit_clearance_mm` 可放在顶层或该对象内，只传一次。

```json
{
  "command": "parse-pdf",
  "pdf_path": "docs/l4_wave2/sample_sections/sample_box_girder_32m.pdf",
  "page_index": 0,
  "source_sha256": "019c2bd8799ef04b1860387801c5ad8f521be1dff19b3779354a2578dc0d4491",
  "human_confirmed": true,
  "span_m": 32,
  "rail_count": 3,
  "soffit_clearance_mm": 2275
}
```

```json
{
  "command": "parse-pdf",
  "pdf_path": "docs/l4_wave2/sample_sections/sample_five_rib_t_beam_28m.pdf",
  "page_index": 0,
  "source_sha256": "1f0e8dfbee7653eeab256570360fb7196000bd187a78ae4c481eb7e4eae2a496",
  "human_confirmed": true,
  "span_m": 28,
  "rail_count": 2,
  "soffit_clearance_mm": 2275
}
```

核对成功时 `requires_human_confirmation=false`，`confirmed_envelope` 与 `envelope` 是同一份 `L4-ENVELOPE-1`。将其完整放到 `design-universal.envelope` 中即可。文件摘要变更时重新预览。DXF 路径可用 `parse-dxf` 加 `dxf_path`、`span_m` 和 `rail_count` 得到同类型包络。例如可传 `{"command":"parse-dxf","dxf_path":"survey.dxf","span_m":32,"rail_count":3}`。

### 图纸适用范围

- PDF 和 DXF 的文件上限均为 32 MiB。PDF 优先选用可用且提取完整的 PyMuPDF 或 pypdf 矢量结果。内置流读取器限制解压、对象、路径、递归和文本规模，对加密文件、超限内容和不确定比例拒绝或转人工。矩形视口支持裁剪，复杂裁剪与未闭合路径应人工检查。扫描件没有 OCR 推断。无单位的尺寸标注可显式传 `unit_hint`（`mm`、`cm` 或 `m`）。
- 纯 Python 可读 UTF-8 与 GBK/GB18030 文本 DXF，展开本地图块、阵列、镜像和非均匀缩放，支持椭圆与有理样条。只有拟合点的样条会提示复核插值近似。已装 ezdxf 时优先使用它的 B 样条求值和二进制文件读取能力。无此依赖时，二进制图需另存为文本 DXF。外部参照须在出图端绑定，不跟随外部路径。
- 图框和箱室识别依赖闭合性、位置、比例或明确图层。显式障碍与凹槽内的管线保留。`interior_voids_mm` 用于表达剖面空腔。若人工重绘 PDF 的外轮廓，将不再沿用旧内室坐标。应由操作者复核多视图、尺寸冲突、轨位和现场管线。

## 真实输入与会话续算

```json
{
  "command": "design-universal",
  "span_m": 32,
  "rail_count": 3,
  "section": "box",
  "soffit_clearance_mm": 2275,
  "search_budget": 12,
  "persistent_store_path": "E:\\SolidWorks_CAD_Workspace\\cache\\track_e_project_001.json",
  "blind_isolation": false,
  "engineering_release": false
}
```

此例使用参数化断面。导入 PDF 时用已复核的 `envelope` 代替 `section`、`span_m`、`rail_count` 和 `soffit_clearance_mm`。`envelope`、`polyline`、`dxf_path` 只能选一个。可用不改变封存内容的 Python 代码组合请求，`reviewed` 表示上一步 JSON 响应。

```python
design_request = dict(command="design-universal", envelope=reviewed["envelope"],
                      blind_isolation=True, search_budget=12)
```

| 字段 | 类型与缺省 | 约束或效果 |
|---|---|---|
| `soffit_clearance_mm` | 有限数值或 `null` | 下限为站立包络高度 1800 mm。均未指定时采用基线走道标高差 2180 mm。若封存断面已给值，重复指定须一致。实际输入见 `selected.walkway_to_soffit_mm` |
| `persistent_store_path` | 字符串或 `null`，缺省 `null` | 选择 E 盘本地 `.json` 经验库。按 DOE 与物理摘要校验、去重、原子更新。按项目隔离，不能与模型缓存同名 |
| `blind_isolation` | JSON 布尔，初次默认 `false` | 为 `true` 时跳过磁盘模型缓存和跨会话经验库的读写，保留基线训练折和本设计已封存的历史。继续交互时省略则沿用设计内的配置 |
| `search_budget` | 整数 6、12 或 24 | 新方案默认 12，续算可覆盖 |
| `run_uq` | JSON 布尔，默认 `true` | 仅用于 `export-delivery`。关闭后返回 `uq_summary.status="NOT_RUN"`、`sample_count=0` 和 `reason` |

模型缓存默认保存在 `E:\SolidWorks_CAD_Workspace\cache\m4_facade_surrogate_cache.json`。测评宿主可用环境变量 `M4_FACADE_CACHE_PATH` 指向独立的 E 盘 JSON 文件。模型按 DOE、校准证据、训练折签名和超参数核验。`surrogate_screen` 含 `cache_status`、`bank_sha256`、`calibration_multipliers`、`persistence_enabled`、`blind_isolation` 与 `restored_observations`。常见状态为 `SEALED_FOLD`、`ARD_HIT`、`NATIVE_HIT`、`ISOLATED_FOLD`。兼容分支从封存参数重建矩阵因子，不进行超参数优化。代理分数仅供筛选。

本机用互相独立的 Python 进程、干净缓存目录和同一封存训练折验证了以下两条路径。计时只含 `OnlineEvaluator` 初始化，不含解释器启动、模块导入、候选编译和物理校核。

| 模型接口 | 冷启动 | 再次加载 | 校验结果 |
|---|---:|---:|---|
| `b787360` 的基线接口 | 6.578 s | 0.940 s，`ARD_HIT` | 156 个训练点，93 个 GP，五个校准乘子均来自封存折 |
| 只读载入同机 Track C 的 `save_cache/load_cache` 接口 | 6.658 s | 1.071 s，`NATIVE_HIT` | 同一训练折与五个乘子。新增的 `min_rail_kn`、`min_seat_kn`、`min_overturning_margin` 在该 DOE 中无观测，保留在 `unobserved_channels` |

各自冷、热两次的探针预测均值与标准差一致。另将两份示例的 30 个进程内物理计算观测正序、逆序各写入一次，新进程读取 30 条并增至 186 个训练点。盲测进程保持 156 个训练点，未读取或改写这两份缓存文件。工程验收不能使用代理预测代替支承、稳定和抗倾覆检查。

## 交互指令

`steer-design` 和 `steering` 接受 `instruction` 或 `steering_text`，二选一。可不带设计检查条款，实际改案须提供完整 `design`。以下代码只组装请求。变量 `design` 是上一份校验通过的封存对象。

```python
steer_request = dict(command="steer-design", design=design,
                     instruction="右端塔下方新增电缆槽 180 mm 余量 60 mm",
                     blind_isolation=True)
```

顶层和 `steering_contract` 均有 `unrecognized_clauses: string[]`、`has_unrecognized_clauses: boolean`、`warning_zh: string`、`decision_status: string`。完全识别时分别为 `[]`、`false`、`""` 和该层的实际状态。部分识别时保留可执行约束，界面应始终展示原片段和警告。条款编译结果和候选选型结果分别查看，条款可执行仍可能没有合格候选。以下为完全未识别时的响应节选。

```json
{
  "schema": "M4-STEERING-1",
  "status": "FAIL",
  "decision_status": "UNRECOGNIZED_CLAUSES",
  "unrecognized_clauses": ["疲劳寿命不少于200万次"],
  "has_unrecognized_clauses": true,
  "warning_zh": "未识别到有效工程条款，已停止自动选型。请人工核对或补充可计算的指标和单位。疲劳寿命不少于200万次",
  "selected_design_id": null,
  "engineering_release": false
}
```

S02 对应 `steering_contract.temporary_obstacles[]` 中的 `zone="right_tower_under"`、`dimension_mm=180` 和 `clearance_margin_mm=60`。查看 `design.selected.obstacle_clearances_mm.right_tower_under`、`obstacle_checks[]`、`hard_gates.temporary_obstacles` 和 `auto_redesigned_on_steer`。每条记录提供 `available_mm`、`required_mm`、`residual_mm`、`passed`。不足 240 mm 的候选被拒绝，搜索可修改斜坡步距与桁高，仍须通过全部物理门限。只有区域描述时，`obstacle_geometry.assumed_regions=true`，参考线与最近构件分别见 `reference_segments_mm`、`nearest_part_ids`。静态二维投影按切口端面计算，圆形五金使用外包框。现场坐标、受载变形和运动扫掠需另行核对。

`obstacle_checks[]` 同时返回 `obstacle_id`、`zone`、`nearest_part_id` 和 `nearest_part_kind`。可按编号展示每处障碍的最近构件，不能以桥侧净距代替塔下净距。无区域说明时 `decision_status="NEEDS_USER_DECISION"` 且 `steering_contract.conflicts[].code="OBSTACLE_LOCATION_REQUIRED"`。无法测量时 `available_mm` 与 `residual_mm` 为 `null`，不得当作通过。区域参考线以外轨中点为 X 原点，以梁底最低点为 Y 原点，与 PDF 中的横断面中心可能有横向偏移。

另以 32 m 三轨参数化断面做对照，保持站立包络为 1800 mm。把核定净高从 2250 改为 2350 mm，实际走道 Y 坐标从 −2250 变为 −2350 mm，节点标高发生变化。`geometry_sha256` 前 14 位分别为 `e724c1d1a25bcd` 和 `896af469cb7dba`，`physics_sha256` 前 14 位分别为 `a1deab4aac1be1` 和 `627a3260947ce1`。

在同类参数化断面上，采用默认净高 2180 mm，另设 450 mm 槽体和 60 mm 余量。把桁高从 1900 调至 1700 mm 并选择 270 mm 的斜坡步距后，右塔下方投影净距从 507.406 增至 515.970 mm，跨过 510 mm 门限。两次最近构件均为 `P00389` 外弦杆。此对照只展示几何退让，入选仍需通过结构、制造和其他约束。

可信 Python 宿主可注入 `llm_parser(clause)`，返回 `{"metric":"max_deflection_mm","operator":"<=","threshold":3,"unit":"mm"}` 这一类型的单条硬约束。指标、单位和阈值须通过白名单检查，缺少实测指标时不予通过。可注入 `llm_proposer(request)`，固定 `gpt-6.1-sol`，只收当轮诊断和语法允许的 1 至 4 个动作。重复、越权、幻觉或协议错误最多尝试 3 次，再回到确定性搜索。两个入口默认均离线，JSON 不接受可执行回调。

## 实机命令与回执

以下代码只构造两个请求对象，不启动任何应用。`design` 必须是 `M4-UNIVERSAL-1` 的完整响应，须有 `decision_status="READY"`、真实的进程内物理证据、封存摘要及四项来源哈希。只有操作者针对相应操作明确确认后才可发送。两个确认位严格接受 JSON `true`。缺失、`false`、`1`、`"true"` 均被拒绝。

```python
cad_request = dict(command="build-sw-dual", design=design,
                   output_dir=r"E:\SolidWorks_CAD_Workspace\exports\project_001\run_01",
                   confirm_live_cad=True)
shell_request = dict(command="run-submodel", design=design,
                     output_dir=r"E:\SolidWorks_CAD_Workspace\exports\project_001\run_02",
                     confirm_live_solver=True)
```

两个入口共用 `E:\SolidWorks_CAD_Workspace\tmp\m4_facade_live.lock`。`PermissionError` 表示确认不足，`RuntimeError` 含 `busy` 时表示锁占用，`FileExistsError` 表示同名回执已存在。`output_dir` 是回执目录，使用独立的 E 盘普通文件夹。实际装配、求解文件由各子系统在各自工作区内隔离生成。响应均有 `command`、`schema`、`execution_mode`、`provenance`、`receipt_path`、`receipt_sha256` 和 `engineering_release=false`。

如通过 `--design-json` 另行传入交付包内的 `design.json`，则两个请求的标准输入可分别写成下列 JSON。此处用于说明字段，两个命令都须由操作员逐次明确确认。使用纯标准输入时，请将完整设计对象作为同级 `design` 字段加入相应请求，不能同时使用 `--design-json`。

```json
{"command":"build-sw-dual","output_dir":"E:\\SolidWorks_CAD_Workspace\\exports\\project_001\\run_01","confirm_live_cad":true,"engineering_release":false}
```

```json
{"command":"run-submodel","output_dir":"E:\\SolidWorks_CAD_Workspace\\exports\\project_001\\run_02","confirm_live_solver":true,"engineering_release":false}
```

| 命令 | 专有响应字段 | 显示规则 |
|---|---|---|
| `build-sw-dual` | `schema="M4-SW-DUAL-1"`，`dual_assembly_paths` 含 `pure_sldasm`、`bridge_scene_sldasm`、`inspection_html`、`bom_excluded_ref=true`、`planned_only` 和 `engineering_release=false`。另有 `readback[]`、`native_readback_verified` | 仅 `execution_mode="native"`、`planned_only=false` 且 `native_readback_verified=true` 时显示实机装配完成。分别展示重开文件的 `file_sha256`、`instances` 和 `warning_mask` |
| `run-submodel` | `schema="M4-SUBMODEL-1"`，`element="SHELL181"`、`analysis_run`、`reports[]`、`boundary_source="in_process_peak_and_matched_tare"`、`coverage_complete`、`excluded_joints[]` | 仅 `execution_mode="native"` 且 `analysis_run=true` 时显示已求解。逐项显示 `joint_id`。未覆盖节点同时显示 `reason`。`coverage_complete=false` 时禁止报告全节点通过 |

`UnifiedChiefFacade(cad_runner=..., solver_runner=...)` 的注入只替代外部执行，保留确认、互斥、封存核对、模型重建和命令流检查。注入回执始终为 `execution_mode="injected_offline"`、`planned_only=true` 或 `analysis_run=false`。原生 CAD 分支用 E 盘专用解释器逐级生成两套装配并重开核验。原生求解分支依次处理支持的节点，在 `E:\ANSYS_APDL_Workspace\runs` 建算例，按现有归档接口校验与提交。任何回执均无工程放行效力。

离线联调中，32 m 与 28 m 两份设计分别生成 2220 和 2138 个检查车零件实例。独立的 CAD 解释器只读重建了 8 和 9 个顶层子装配，并检查了 24 和 16 组轨道接触。32 m 样例的四个水平运输段共用一个父装配，各段零件和紧固件的归属独立核对。子模型分别编译了 2 和 1 个可建模节点的 SHELL181 双工况命令流。两例各有一处 `spatial_xz_portal_stay_node` 过渡点超出局部截取范围，均返回 `coverage_complete=false`。本次无实机装配回读和外部求解。

## 图表交付与回放

```python
export_request = dict(command="export-delivery", design=design,
                      output_dir=r"E:\SolidWorks_CAD_Workspace\exports\project_001\delivery_01",
                      run_uq=True)
verify_request = dict(command="verify-replay",
                      manifest_path=delivery["paths"]["manifest_json"],
                      expected_provenance=design["provenance"])
```

输出使用新目录。`paths.calc_book_docx` 含断面投影图、实际限值比和剩余裕度图。`paths.drawing_dxf` 使用毫米模型空间，跨度、梁高、外轨距分别在 `DIM_SPAN`、`DIM_HEIGHT`、`DIM_GAUGE`。`uq_summary.method="wind_live_corners"` 时，`sample_count=4`，风压和活载各取 0.95 及 1.05 倍，`survival_count` 记录通过组合数，`states_evaluated` 记录实际组合总数。该筛查复用不变结构的 2% 阻尼频响，采用 Ritz 屈曲初筛，`probabilistic=false`、`signed_buckling_recomputed=false`。不得把角点通过比例解释为可靠度或样本外统计。回放须核对 `verified`、`files_valid`、`files_checked` 及来源哈希。

计算书区分项目门限和逐杆规范复核。可对照 [GB/T 3811—2008](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=4F6CEE797EBFF2A3E3B96DC198AE18DA) 的许用应力法，以及 [GB 50017—2017 第 7.2 节](https://jncc.jinan.gov.cn/module/download/downfile.jsp?classid=0&filename=c24799cca3194d3ba1d87c72caa1c3ef.pdf#page=74) 的轴心受压稳定验算。材料、稳定系数、构件轴力或载荷组合缺项时保留待核标记。

解压样例包后，将 `verify-replay` 的 `manifest_path` 设为解压目录中的 `replay_manifest.json`，`expected_provenance` 取 `design.json` 的同名来源对象 `provenance`。CLI 导出响应里的 `paths` 为绝对路径，包内 `receipt.json` 则用相对文件名以支持换目录回放。DXF 图签标明 `engineering_release: false`。断面内室绘于 `SECTION_VOIDS` 层。两份样例的跨度、梁高、外轨距依次为 32000、3680、12000 mm 和 28000、3200、11200 mm。

## 验证与文件清单

四套离线测试在仓库根目录运行。`--basetemp` 是 pytest 的独占临时目录，启动时 pytest 会重建该目录。

```powershell
uv run --offline --python E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe --with pytest -m pytest IntelligentDesignEngine/tests/test_l4_dxf.py IntelligentDesignEngine/tests/test_l4_steering.py IntelligentDesignEngine/tests/test_m4_facade.py IntelligentDesignEngine/tests/test_l4_delivery.py -q --basetemp=E:\SolidWorks_CAD_Workspace\tmp\pytest_track_d
```

指定命令在本机得到 `273 passed in 422.61s (0:07:02)`。四个测试文件依次为 67、61、129、16 项，无失败、无跳过。运行时禁写字节码、禁用 pytest 的项目缓存，把模型缓存指向本次临时目录，并使用单线程 BLAS。两份交付包分别在空目录重新导出，清单覆盖的 9 个文件均与相应存档逐字节相同。时间戳所在的清单和回执另作回放验证。

除默认解析环境外，另以 PyMuPDF + ezdxf、pypdf + ezdxf 分别运行断面测试，均为 67 项通过。纯 Python（`-I -S`）、pypdf、PyMuPDF 三条读取路径对两份样例均返回 `VECTOR_EXTRACTED`，按相同演示参数复核后的完整包络与交付包内的 `envelope.json` 一致。用 ezdxf 1.4.5 独立读取两份样例 DXF，均为 0 个错误、0 个自动修复。Word 另行渲染两份计算书，每份 4 页、2 张内嵌数据图。此处验证覆盖文件内容、回放和注入式命令，不包含 WPF、实机 CAD、外部有限元求解或在线模型。

本工作树相对 `b787360` 共修改 32 个原文件，新增 19 个文件。表中路径相对于仓库根目录。未执行暂存或提交。

| 目录 | 修改 | 新增 |
|---|---|---|
| `IntelligentDesignEngine/deep_span/l4_delivery/` | [`bom_and_drawing.py`](../../../IntelligentDesignEngine/deep_span/l4_delivery/bom_and_drawing.py)、[`calc_book.py`](../../../IntelligentDesignEngine/deep_span/l4_delivery/calc_book.py)、[`replay_verifier.py`](../../../IntelligentDesignEngine/deep_span/l4_delivery/replay_verifier.py) | [`figures.py`](../../../IntelligentDesignEngine/deep_span/l4_delivery/figures.py) |
| `IntelligentDesignEngine/deep_span/l4_dxf/` | [`_pdf_stream.py`](../../../IntelligentDesignEngine/deep_span/l4_dxf/_pdf_stream.py)、[`dxf_parser.py`](../../../IntelligentDesignEngine/deep_span/l4_dxf/dxf_parser.py)、[`envelope_adapter.py`](../../../IntelligentDesignEngine/deep_span/l4_dxf/envelope_adapter.py)、[`pdf_importer.py`](../../../IntelligentDesignEngine/deep_span/l4_dxf/pdf_importer.py)、[`svg_overlay.py`](../../../IntelligentDesignEngine/deep_span/l4_dxf/svg_overlay.py) | [`_dxf_geometry.py`](../../../IntelligentDesignEngine/deep_span/l4_dxf/_dxf_geometry.py)、[`_pdf_backends.py`](../../../IntelligentDesignEngine/deep_span/l4_dxf/_pdf_backends.py)、[`_pdf_codecs.py`](../../../IntelligentDesignEngine/deep_span/l4_dxf/_pdf_codecs.py) |
| `IntelligentDesignEngine/deep_span/l4_steering/` | [`__init__.py`](../../../IntelligentDesignEngine/deep_span/l4_steering/__init__.py)、[`compiler.py`](../../../IntelligentDesignEngine/deep_span/l4_steering/compiler.py)、[`schema.py`](../../../IntelligentDesignEngine/deep_span/l4_steering/schema.py) | — |
| `IntelligentDesignEngine/deep_span/m4_facade/` | [`__init__.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/__init__.py)、[`analysis.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/analysis.py)、[`calculation.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/calculation.py)、[`cli.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/cli.py)、[`compilation.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/compilation.py)、[`contracts.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/contracts.py)、[`decisions.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/decisions.py)、[`delivery.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/delivery.py)、[`diagnosis.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/diagnosis.py)、[`envelopes.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/envelopes.py)、[`facade.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/facade.py)、[`imports.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/imports.py)、[`projection.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/projection.py)、[`rewrites.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/rewrites.py)、[`screening.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/screening.py)、[`search.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/search.py)、[`universal.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/universal.py) | [`corners.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/corners.py)、[`live.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/live.py)、[`model_cache.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/model_cache.py)、[`native_package.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/native_package.py)、[`obstacles.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/obstacles.py)、[`proposals.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/proposals.py)、[`sw_worker.py`](../../../IntelligentDesignEngine/deep_span/m4_facade/sw_worker.py) |
| `IntelligentDesignEngine/tests/` | [`test_l4_delivery.py`](../../../IntelligentDesignEngine/tests/test_l4_delivery.py)、[`test_l4_dxf.py`](../../../IntelligentDesignEngine/tests/test_l4_dxf.py)、[`test_l4_steering.py`](../../../IntelligentDesignEngine/tests/test_l4_steering.py)、[`test_m4_facade.py`](../../../IntelligentDesignEngine/tests/test_m4_facade.py) | — |
| `docs/l4_wave2/sample_sections/` | — | [`.gitignore`](./.gitignore)、[`README.md`](./README.md)、[`generate_samples.py`](./generate_samples.py)、[`sample_box_girder_32m.pdf`](./sample_box_girder_32m.pdf)、[`sample_box_girder_32m_delivery.zip`](./sample_box_girder_32m_delivery.zip)、[`sample_five_rib_t_beam_28m.pdf`](./sample_five_rib_t_beam_28m.pdf)、[`sample_five_rib_t_beam_28m_delivery.zip`](./sample_five_rib_t_beam_28m_delivery.zip)、[`track_e_contract.schema.json`](./track_e_contract.schema.json) |
