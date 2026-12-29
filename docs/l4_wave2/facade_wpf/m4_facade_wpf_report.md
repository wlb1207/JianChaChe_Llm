# Wave 2 · Step 2.3　通用断面设计与 WPF 验证报告

**研究级辅助设计　`engineering_release: false`**　2026-12-29（北京时间）

WPF 与 CLI 分别读取新建的 31.6 m 非对称三轨 DXF，生成候选、执行断货指令并导出交付包。两端选中 `L4-439d9dd807030ebc`，结构图、几何、物理和证据四项 SHA-256 全部相同。BOM 两种格式、三视图两种格式、计算书两种格式、装配数据和断面数据共 8 份文件逐字节一致。完整回放校验 9/9，改动隔离副本的 BOM 后为 8/9，程序拒绝通过。

**两项使用限制**　筛选采用 2% 阻尼，竖向峰值为 4.253 mm/s²/N。按 1% 阻尼复算时为 7.015，高于本轮筛选值 6.0。还需核实实际阻尼。清单另计的拼接和绝缘件质量尚未回代。未经原生 CAD 关闭重开回读、外部有限元复核或实物验证，不能用于制造、施工或人员作业批准。

[下载 31.6 m 演示包](L4-31.6m-research-kit.zip) · [逐文件变更清单](modified_files.md) · [主界面全流程](verification/wpf/03-full.png) · [三视图](demo_31_6m/delivery/L4-439d9dd807030ebc_ga_2d.svg) · [Word 计算书](demo_31_6m/delivery/calculation.docx) · [回放回执](demo_31_6m/verification.json)

## 1　桌面操作

1. 在主窗口上方点 **L4 通用断面**。原有四张首页卡片保留。输入连续跨度 15–50 m 和 2、3 或 4 条轨道。断面可选标准箱梁、五肋 T 梁、双箱阶梯底、闭合多段线或 ASCII DXF。多段线用毫米坐标点数组，附加障碍物用多组点数组，空数组表示没有附加障碍。图纸原有障碍会保留。
2. 复现本例时选 [custom_31_6.dxf](demo_31_6m/custom_31_6.dxf)，填入 **自定义非对称箱梁 31.6 m**，设 31.6 m、3 轨。名称参与断面摘要。点击 **预览断面**，确认 8 个顶点、1 处障碍及轨位 −6160、0、6160 mm。在 **指定轨位与荷载** 核对作业和额定荷载各 15 kN、工作和停放风压 200 和 800 Pa、横坡 0%。轨位留空时由支承区域计算。
3. 选 X_BRACE、自动主桁、transverse_x，材料分区留空对象。安全裕度、刚度动态、净空覆盖、制造成本、轻量化依次设 30、30、20、15、5，点击 **计算候选方案**。权重只影响合规方案排序。输入变化后旧结果失效，调权后须重新应用或计算。
4. 输入“保持登车接口不变，RHS_50x80x4 断货，减重优先。”，点击 **应用偏好与指令**。查看方案变化、被排除的规格和质量差。**编译 CAD 清单** 与 **提取 SHELL181 节点** 分别只产生中间表示和节点定义。
5. **默认事件** 读取冻结的演化记录。**载入事件** 可选另一份事件 JSON。面板展示事件集统计，单个方案另列代理筛选动作。点击 **导出交付包** 后可 **打开目录**、**验证回放**。也可单独选择 `replay_manifest.json` 验证完整目录。
6. 默认 L4 输出在 `E:\SolidWorks_CAD_Workspace\users\<用户名>\L4` 下按操作分目录。测试进程通过 `JC_USER_DATA_ROOT` 使用各自的 E 盘隔离目录。工作副本的兜底目录为 `E:\SolidWorks_CAD_Workspace\models\DefaultModel`。没有 E 盘时仅允许可用的非 C 盘项目 Workspace。Python 桥仍需指定的 E 盘解释器与项目源码。

[首页](verification/wpf/01-home.png) · [断面预览](verification/wpf/02-section.png) · [荷载输入](verification/wpf/08-inputs.png) · [双栏](verification/wpf/04-narrow.png) · [双栏证据](verification/wpf/05-evidence.png) · [单栏输入](verification/wpf/06-compact.png) · [单栏结果](verification/wpf/06b-compact-results.png) · [单栏回放](verification/wpf/07-compact-end.png)

## 2　31.6 m 实算与人工干预

本轮新建的 [输入图](demo_31_6m/custom_31_6.dxf) 含 BRIDGE_SECTION 和 OBSTACLE 两个图层，左右腹板转折坐标不同。梁底障碍范围为 x = 2850–3300 mm、y = −150 至 −15 mm。标准断面也走同一断面校验，不依赖 F01–F12 编号。支承带、轨距、几何合法性、净空和材料约束仍适用。接受任意合规输入不保证一定存在满足约束的候选。

[原始运行记录](demo_31_6m/run.json) 记录了 8 个独立 Python 进程的耗时。下表中的退出码反映命令执行，设计决策由返回值单独给出。

| 命令 | 退出码 | 秒 | 决策或产物 |
| --- | --- | --- | --- |
| `parse-dxf` | 0 | 1.642 | [断面 JSON](demo_31_6m/section/envelope.json) · [SVG 预览](demo_31_6m/section/overlay.svg) |
| `design-universal` | 0 | 109.496 | READY　[初始候选与反力](demo_31_6m/initial_design.json) |
| `steering` | 0 | 1.801 | READY　[指令差异](demo_31_6m/steering.json) · [干预后方案](demo_31_6m/steered_design.json) |
| `evolution-panel` | 0 | 1.642 | [统计](demo_31_6m/evolution_summary.json) · [逐事件曲线](demo_31_6m/evolution.json) |
| `cad-manifest` | 0 | 9.042 | [装配 IR](demo_31_6m/cad/manifest.json) · [构建步骤](demo_31_6m/cad/L4_e04f5c143c66cba2.sw_build_plan.json) |
| `submodel-extract` | 0 | 8.240 | [节点与切割面](demo_31_6m/joints/shell181_joints.json) |
| `export-delivery` | 0 | 9.308 | [交付回执](demo_31_6m/delivery/receipt.json) |
| `verify-replay` | 0 | 1.844 | [回放清单](demo_31_6m/delivery/replay_manifest.json) · [验证结果](demo_31_6m/verification.json) |

腹杆断货后，决策从 `L4-9dac906a2948eed9` 的 RHS_50x80x4 改为 `L4-439d9dd807030ebc` 的 RHS_50x80x5。锁住登车接口后，3 个候选中有 2 个满足本轮条件。减重优先是一项偏好，不能让断货规格重新入选。结构质量从 11,653.845 kg 增至 11,895.713 kg，增加 **241.87 kg**。

逐工况反力按每轨两座计算。检查所有正负沉降组合、额定载荷、105% 载荷、制动和停放工况。对 132 个工况的 396 个单轨合力和 792 个支座反力逐项核对，支座刚度法与刚度方程残差对照的最大差约为 7.61 × 10⁻¹² kN。各项最小值可能来自不同工况。下表采用本次程序判据。

| 校核项 | 本例控制值 | 判据或含义 |
| --- | --- | --- |
| 单轨合力 | 20.182 kN | ≥ 6 kN |
| 单座反力 | 9.591 kN | > 0 kN，零反力也拒绝 |
| 抗倾覆系数，额定 / 105% / 停放 | 4.427 / 4.217 / 400.903 | 分别 ≥ 1.50 / 1.50 / 1.25 |
| 最大轮压 | 11.112 kN | ≤ 38 kN |
| 峰值应力 / 强度利用率 | 156.68 MPa / 0.678 | 本例 Q355B，利用率 ≤ 0.90 |
| 屈曲系数 | 19.072015 | ≥ 2.20，全部 132 个有符号几何刚度工况 |
| 受载最小净距下界 | 57.00 mm | 台车与结构分开校核 |
| 2% 阻尼峰值 Z / Y | 4.253 / 2.369 mm/s²/N | 两轴均 ≤ 6.0 |
| 1% 阻尼峰值 Z / Y | 7.015 / 2.460 mm/s²/N | 敏感性分析，Z 向需复核 |

### 交付件与证据

- [BOM CSV](demo_31_6m/delivery/L4-439d9dd807030ebc_bom.csv) 和 [BOM JSON](demo_31_6m/delivery/L4-439d9dd807030ebc_bom.json) 共 192 项，构件质量 11,895.71 kg，另计拼接和绝缘件 138.83 kg，合计 12,034.54 kg。排序采用的采购运输指标与清单分项成本口径不同，不相加。
- [SVG 三视图](demo_31_6m/delivery/L4-439d9dd807030ebc_ga_2d.svg) 和 [DXF 三视图](demo_31_6m/delivery/L4-439d9dd807030ebc_ga_2d.dxf) 由 216 种零件、2,145 个实例投影。独立检查逐条比对了 6,435 条构件投影。另附 [断面图](verification/overlay.png) 和 [三视图预览](verification/ga_final.png)。
- [Word](demo_31_6m/delivery/calculation.docx) 与 [Markdown](demo_31_6m/delivery/calculation.md) 同源。Word 16.0 以只读方式打开并导出 PDF，再按 135 dpi 转为 PNG。已逐页检查 [支承条件与反力](verification/word/calculation-1.png)、[动力与决策](verification/word/calculation-2.png)、[分段与证据](verification/word/calculation-3.png)，表格、上标、单位和页脚完整。文档 SHA-256 为 `dcc3e2d60ea6ebc09b51011387857110e3026098607a4ee795ffdf3fbabad908`。
- [交付数据](demo_31_6m/delivery/bundle.json)、[封存设计](demo_31_6m/delivery/design.json)、[断面](demo_31_6m/delivery/envelope.json) 与上述 6 份成果一同进入 `L4-REPLAY-1`。清单与回执在这 9 份文件之外。回放不触发重新求解。清单校验可以发现相对于已知摘要的改动，不提供第三方签名或可信时间戳。
- [独立核验](verification/demo_checks.json) 记录全部 24 个演示文件的哈希。[异地副本试验](verification/relocated_replay.json) 校验归档迁移、篡改识别及越界请求。复制完整目录后退出 0，仅篡改副本中的 BOM 后退出 1，非法输入退出 2。

| 标识 | SHA-256 |
| --- | --- |
| `envelope_sha256` | `e04f5c143c66cba2988936d0069bd06dc4dd0ba2b87510c532ce4ca1c482af7f` |
| `events_sha256` | `3407467aaf5d889131fdbd572c2b68b26cc24189091b98b159ec4a0e928feb68` |
| `structural_graph_sha256` | `4803dd558de63c83aba67350faab5ec6ae15ee7ba4468eed82ab5f552e046b29` |
| `geometry_sha256` | `72b8b5768c1869370c3bb8ac84f3e6f071601576bfe2b10e4daf2174e65dbcad` |
| `physics_sha256` | `439d9dd807030ebc40b91f1dba4a695c3d09b1ba6a50e4f48b577c4159d903a6` |
| `evidence_sha256` | `651cbb0bd4c4a5706e99df7bc64e09bb3abbb2f842264c4b07082b21fb737bb6` |

同一断面两端的请求原文有差异。WPF 显式传入默认腹杆、门架、空材料覆盖和作业荷载，CLI 采用等价默认值。`design.json` 的请求原文和响应摘要因此不同，清单与回执各自封存。两边的 8 份相同文件和四项摘要由 [运行记录](verification/runners.json) 列出。

### 代理模型与证据边界

严格读取原有 `l4_b_evolution_events.json`，113 条事件均通过检查。81 条校准中，8 条域内演化，24 条弃权。总体为 **CALIBRATING**，平均 σ 从 0.827603 降至 0.193141，下降 76.663%。留出探针 MAE 从 0.293285 降至 0.280045，下降 4.514%。这些统计来自历史事件。本次演示没有新增实车数据，也没有训练在线模型。

所选方案的 ModalSpacePIGP 动作为 **ABSTAIN_OOD**，原因是安全概率落在不确定区间。代理分数 0.867188 不能用作结构可靠度。本轮按进程内力学模型逐工况计算，未启动 ANSYS 或 SolidWorks，未做不确定性抽样。提取的变高度根部门架与 `dfm_bolted_splice_flange` 是 SHELL181 子模型定义，未求解节点应力。

## 3　边界与构型验证

[场景运行汇总](verification/domain_matrix.json) · [复现实验脚本](verify_domains.py)。每个成功场景均执行实际通用设计、装配 IR 编译、节点提取、交付及带预期摘要的回放。表中数量是实例数，不是零件种类或原生 CAD 实体验收数。

| 场景 | 跨度 m | 轨数 | 腹杆 / 主桁 | CAD 实例 | 反力最小值，轨 / 座 kN | 回放或拒绝 |
| --- | --- | --- | --- | --- | --- | --- |
| Short2 | 15 | 2 | x_brace / uniform | 1350 | 26.894 / 12.122 | 9/9 |
| K2 | 15.5 | 2 | k_brace / uniform | 1326 | 30.219 / 13.527 | 9/9 |
| W2 | 15.5 | 2 | warren / uniform | 1230 | 26.075 / 11.767 | 9/9 |
| FRFfailure | 25 | 3 | x_brace / haunched_root | — | 不交付 | 6 案宽频响应失败，拒绝导出 |
| Hybrid | 31.6 | 3 | pratt / fish_belly | 2734 | 21.046 / 9.967 | 9/9 |
| Recess3 | 31.6 | 3 | x_brace / haunched_root | 2116 | 17.794 / 8.751 | 9/9 |
| Standard3 | 31.6 | 3 | x_brace / haunched_root | 2105 | 18.409 / 8.665 | 9/9 |
| Long2 | 50 | 2 | x_brace / uniform | 2583 | 75.689 / 29.852 | 9/9 |
| Long4 | 50 | 4 | x_brace / uniform | 2788 | 12.771 / 6.094 | 9/9 |

Hybrid 采用自定义多段线、底部障碍、pratt、fish_belly、spatial_xz，门架 Q460C、步道 6082-T6，其余分区保留默认材料。K2 在斜段过渡位置增补 8 块连接板并计入装配和清单。Recess3 采用双箱阶梯底。25 m 三轨负例所有候选均触发竖向宽频响应限制，返回 `NEEDS_USER_DECISION`，直接请求导出也没有创建目录。

## 4　代码与构建

- `LlmWpfPrototype/.build_out/bin/<项目名>` 和 `LlmWpfPrototype/.build_out/obj/<项目名>` 分开管理编译产物和中间文件。默认编译项排除输出树。四个配套项目通过 `ProjectReference` 引用本工作区。三个检查程序使用自身目录中的 `.build_out/bin`，BonusAuditRunner 显式导入主项目 props。
- 知识库 JSON、Markdown、TXT、PNG 均设置 `CopyToOutputDirectory=Always`。主程序、4 个配套项目及发布目录分别与源码比对，90/90 文件相同，含 58 个 Markdown、19 个 PNG、10 个 JSON 和 3 个 TXT。
- `m4_facade.facade.UnifiedChiefFacade` 继承历史离线门面。旧版模块的 SHA-256 为 `b9a86c374a997b875a0de650b563e4c0eb303f9a3c4b50593d410c020cf9a8d4`。包级入口和历史 `m4_facade.unified_facade.UnifiedChiefFacade` 指向同一实现。原 `unified_facade.py` 的文件摘要由冻结的代理协议校验，保留其字节。通用设计延迟导入力学包，旧离线自检仍保持轻量。详见 [10 项自检](verification/facade_self_check.json)。
- 通过 `l4_dxf` 约束断面，`custom_envelope`、`generative_grammar` 和 `dfm_logistics` 生成、检验构型。`l4_steering` 生成指令补丁与差异卡，`build_evolution_panel(strict=True)` 严格核验历史事件。`l4_delivery.adapters.build_delivery_bundle_from_upstream` 接收同源装配、节点和计算数据。装配与节点分别调用 `m4_cad_sw` 和 `m4_submodel`。
- C# 桥以仓库根目录为工作目录，调用 E 盘 Python 模块，采用 UTF-8 JSON 标准输入输出，提供超时与取消。旧画布先取得 `CadSupportDomainVerdict`。仅两个兼容属性保留 `IsConcept` 名称，均只描述自定义角度，无业务调用者以此字段拒绝已支持的构型。`CustomAngleMode` 保留原有静力试验边界，不能冒充可编译的 L4 装配。旧接口的原生成功位保持为假，另从 `L4Design` 和 `L4Manifest` 读取研究证据。
- 先消除 C# 整数形式浮点值对摘要的影响，再用已有 DSL 的私有函数绑定向两处稀疏特征值计算传入相同的非对称起始向量。求解容差、自由度、判据与未舍入结果保留。修正前跨进程屈曲系数相差约 2.8 × 10⁻¹⁰，修正后本机两个入口的证据摘要相同。未修改冻结模块的全局函数。
- 数据库旧归档标记只作历史信息。新记录不再被标成正式放行。六份研究 CSV 均带 `engineering_release` 列，旧记录标记按 `legacy_archive_flag` 展示。未改写现有用户数据库记录。

### .NET 构建与发布

.NET SDK 9.0.314，目标 net8.0-windows，x64。下表取最后一轮 `dotnet build <项目路径> --nologo`。详见 [程序集、时间与知识库摘要](verification/builds.json)。

| 项目 | 配置 | 警告 | 错误 | 退出码 | 耗时 |
| --- | --- | --- | --- | --- | --- |
| LlmWpfPrototype | Debug | 0 | 0 | 0 | 00:00:01.96 |
| RagEntryChecks | Debug | 0 | 0 | 0 | 00:00:07.20 |
| PairedV3Checks | Debug | 0 | 0 | 0 | 00:00:01.64 |
| UpperChordTransactionChecks | Debug | 0 | 0 | 0 | 00:00:01.66 |
| BonusAuditRunner | Debug | 0 | 0 | 0 | 00:00:01.68 |

`dotnet publish LlmWpfPrototype/LlmWpfPrototype.csproj -c Release -p:PublishProfile=ReleaseWinX64 --nologo` 退出 0。发布路径为 `LlmWpfPrototype/.build_out/publish/LlmWpfPrototype/win-x64/LlmWpfPrototype.exe`。该版本依赖 .NET 桌面运行时，L4 功能还需要本机 Python 环境和仓库内的包与事件文件。未制作为可脱离仓库运行的安装程序。

### .NET 运行与视检

三个检查程序使用各自的 `dotnet run --project <项目路径> --no-build`，没有外部 AppOutput 参数。完整桥接与离屏渲染以另外两个独立进程运行。详见 [运行记录](verification/runners.json)。

| 入口 | 退出码 | 核验范围 |
| --- | --- | --- |
| RagEntryChecks | 0 | 完整入口，日志含 78 行 PASS。按输出行统计，不折算断言数 |
| PairedV3Checks | 0 | 791 条记录，4B 为 222，4D 合计 99。Stage 2 断言 190 条 |
| UpperChordTransactionChecks | 0 | 40 通过，0 失败，使用临时文件和 CAD 代理 |
| RagEntryChecks --m4-facade-e2e | 0 | 多段线、支持域、真实 CLI、两次 K_BRACE 冻结输入、9 份文件、篡改拒绝 |
| RagEntryChecks --render-m4 | 0 | 真实 DXF 和交付流程，9 张 144 dpi PNG，0 个绑定错误，四项摘要独立比对 |

Paired 的应用 DLL 摘要与本轮主项目相同。内存模拟 20 次，HTTP 请求 0 次。独立桥接检查使用两轨 K 形构型和不在旧模板表内的节数，故意不给原生宏文件，CAD 和分析分支仍产生相同的四项摘要。改变冻结文件后，CAD 入口拒绝继续。另用临时 SQLite 检查历史归档标记、新案例和六张 CSV 的研究状态。

离屏加载真实 WPF 控件树，记录数据绑定错误并调用对应命令。覆盖 760、960、1440、1580 个设备无关像素宽度。逐图检查标题、断面和轨位、五轴权重、阻尼警示、指令卡、曲线、按钮及回放状态，未见控件重叠、控件内截字或水平溢出。窄屏采用纵向滚动。详见 [图片尺寸和摘要](verification/wpf/render.json)。测试通过控件命令传入真实文件路径，未自动操作系统文件选择对话框。

| 独立启动 | 启动秒数 | 可见秒数 | 采样 | 异常弹窗 | 退出码 | 残留 |
| --- | --- | --- | --- | --- | --- | --- |
| [Debug](verification/startup.json) | 3.765 | 5.000 | 62 | 0 | 0 | 0 |
| [ReleaseWinX64](verification/startup_published.json) | 3.578 | 5.063 | 63 | 0 | 0 | 0 |

两次均启动独立的离线桌面进程，进程启动前无同名实例。只对测试进程的主窗口发送 WM_CLOSE，检查应用日志、可见窗口、挂起状态、退出码和残留进程。既有用户 CAD 进程未关闭。

## 5　Python 全量回归

[逐模块 JUnit 摘要、源码哈希与耗时](verification/python.json)。共 **498 通过、0 失败、0 错误、0 跳过**。各模块使用独立解释器。按最终测试文件的最后一次完整模块运行计数，未将重复运行相加。耗时为模块自身用时，部分并行。

| 测试文件 | 运行时 | 通过 | 失败 / 错误 / 跳过 | 退出码 | 秒 |
| --- | --- | --- | --- | --- | --- |
| `test_cli.py` | Windows 3.12.0 | 4 | 0 / 0 / 0 | 0 | 1.485 |
| `test_l4_causal.py` | Windows 3.12.0 | 11 | 0 / 0 / 0 | 0 | 5.823 |
| `test_l4_delivery.py` | Pyodide 3.12.7 | 10 | 0 / 0 / 0 | 0 | 4.994 |
| `test_l4_dxf.py` | Windows 3.12.0 | 39 | 0 / 0 / 0 | 0 | 1.589 |
| `test_l4_physics.py` | Windows 3.12.0 | 20 | 0 / 0 / 0 | 0 | 63.669 |
| `test_l4_steering.py` | Windows 3.12.0 | 25 | 0 / 0 / 0 | 0 | 5.126 |
| `test_l4_surrogate.py` | Windows 3.12.0 | 21 | 0 / 0 / 0 | 0 | 22.410 |
| `test_m1_governance.py` | Windows 3.12.0 | 46 | 0 / 0 / 0 | 0 | 7.985 |
| `test_m1_physics.py` | Windows 3.12.0 | 35 | 0 / 0 / 0 | 0 | 29.600 |
| `test_m2_core.py` | Windows 3.12.0 | 11 | 0 / 0 / 0 | 0 | 8.606 |
| `test_m2_vision.py` | Windows 3.12.0 | 10 | 0 / 0 / 0 | 0 | 5.882 |
| `test_m2_vision_m3_nlp.py` | Windows 3.12.0 | 37 | 0 / 0 / 0 | 0 | 11.736 |
| `test_m3_blind.py` | Windows 3.12.0 | 18 | 0 / 0 / 0 | 0 | 2207.594 |
| `test_m3_nlp_nego.py` | Windows 3.12.0 | 34 | 0 / 0 / 0 | 0 | 11.744 |
| `test_m4_cad_sw.py` | Windows 3.12.0 | 44 | 0 / 0 / 0 | 0 | 80.407 |
| `test_m4_facade.py` | Windows 3.12.0 | 79 | 0 / 0 / 0 | 0 | 297.738 |
| `test_m4_submodel.py` | Windows 3.12.0 | 54 | 0 / 0 / 0 | 0 | 45.059 |

### 运行环境与复核限制

- 早期一次同进程诊断为 407 通过、3 失败、33 错误。旧 A3 导入缺失触发错误，两个模块的轻量导入断言会读到其他模块已装入的全局状态，冻结的交付包还会把含原目录名的绝对路径写入回执。修复 A3 后按文件分别运行 pytest 9.2.0。首次分进程全套运行通过 495 项。随后仅更新过的测试文件按模块整套重跑，图像 CLI 从 3 项增到 4 项，门面从 77 项增到 79 项。以上 498 项为最终汇总。
- 16 个文件、488 项由 Windows CPython 3.12.0 执行。冻结的 `test_l4_delivery.py` 共 10 项由 Node 24.15.0、Pyodide 0.27.7 的 CPython 3.12.7 运行。NODEFS 将真实 E 盘源码和输出分开挂载，保留源码目录原名供禁词断言使用，测试输出挂到 `/out`。未改测试、未删断言。单一 Windows 进程运行全部原测试仍会遇到上述路径和导入状态问题。真实 31.6 m CLI 和 WPF 交付都在 Windows 上生成，门面保存相对路径。
- `run_a3_verify.py` 的导入兼容层只加载与旧 A3 封印匹配的文件。当前 T2 已移除 A3 的绘图与评审接口，旧证据还绑定原验证器自身。使用原有本地历史工作树，核对 10 个源码摘要和 2 个产物摘要后私有加载。可通过 `JC_A3_FROZEN_ROOT` 指定这套完整旧目录。缺失或哈希变化会停止回放，未刷新旧封印。[离线回放](verification/a3_replay.json) 验证 40 份 SSE 记录和原有 68,736 个令牌，在线调用为 0。
- 图像台账默认指向 r6。已用 [二维图](verification/m2_review_drawing.json) 和 [已有三维截图](verification/m2_review_3d.json) 检查单图入口。离线结果只说明图像能解码和可读。`--live` 需要用户显式启用，本次仅验证替身调用，没有向在线模型发送图像。
- 真实桌面进程和离屏 WPF 命令均已验证。本轮没有启动原生 SolidWorks 或 ANSYS，未进行真实焊缝、疲劳、节点应力或整车工况验收。[归档与进程检查](verification/storage_processes.json) 显示 WLB 已连接、待归档 0，已完成 858 项为原有记录。本次没有新增求解器结果。

## 6　中性化与文件边界

[范围审计](verification/scope_audit.json) 和 [改动前后哈希](verification/file_changes.json) 使用本次开始时的文件快照。统计范围为项目、三个检查程序、BonusAuditRunner、DeepSpan、引擎测试及两轮文档，排除构建产物、缓存、日志、报告临时目录、符号链接和目录联接。未操作 Git，未修改原始母型。清单记录本次变化，不计入会话开始前已有的工作区差异。

- WPF 共扫描 325 份源码、配置和文本文件。旧厂商中英文标记共 9 行原文匹配，用户可见文案命中 **0**。5 个文件分别涉及历史环境变量别名 4 行、旧 DPAPI 熵与只读回退 2 行、预览脱敏规则 1 行、统一显示清洗规则 1 行、存储说明中的真实目录 1 行。磁盘检索按仓库标记和原路径进行，显示文字另行处理。移除的旧发布配置文件名只在变更审计中列出。
- 24 个演示文件逐个检查，包含 Word 内部 XML 与关系文件，旧厂商标识命中 0。五个项目及构建 props 的旧共享构建路径命中 0。`WebKnowledgeFallbackService.cs` 保持原字节，SHA-256 为 `024272021f26c81fe559b686d03be1fde38f7ac84b0e09d340e5a3e0a9b34edc`。
- 受保护的 11 个目录共 114 份快照文件，前后文件名与 SHA-256 均相同，保护范围差异 0。源码、知识库、配置和测试共 82 个文件发生变化，新增 22、修改 59、删除 1。全部路径和新增证据见 [逐文件清单](modified_files.md)。

## 7　复现

在当前 E 盘仓库根目录打开独立的 Windows PowerShell 5.1 会话。以下变量只用于该会话。旧知识库和受保护证据无需复制或改写。

```powershell
$root = (Get-Location).Path
if ([IO.Path]::GetPathRoot($root) -ne 'E:\') { throw 'Expected E: workspace' }
$build = Join-Path $root 'LlmWpfPrototype\.build_out'
$proof = Join-Path $root 'docs\l4_wave2\facade_wpf'
$py = 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe'
$demo = Join-Path $proof 'demo_31_6m'
$case = Join-Path $build ('temp\verify_' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($case)
$env:TEMP = $env:TMP = $env:TMPDIR = $case
$env:DOTNET_CLI_HOME = Join-Path $build 'cli'
$env:NUGET_PACKAGES = Join-Path $build 'nuget'
$env:NUGET_HTTP_CACHE_PATH = Join-Path $build 'http'
$env:NUGET_PLUGINS_CACHE_PATH = Join-Path $build 'plugins'
$env:PYTHONUTF8 = $env:PYTHONDONTWRITEBYTECODE = '1'
$env:OPENBLAS_NUM_THREADS = $env:MKL_NUM_THREADS = $env:OMP_NUM_THREADS = '1'
$env:NUMBA_CACHE_DIR = $env:MPLCONFIGDIR = $env:XDG_CACHE_HOME = $case
$env:JC_RAG_ISOLATED_CAD = $env:JC_DISABLE_WEB_FALLBACK = '1'
$env:JC_PAIRED_TMP = $env:JC_PAIRED_TEMP = $case
$env:JC_PAIRED_REAL_RECHECK = $env:JC_PAIRED_WLB_CHECK = $null
$env:JC_PAIRED_ARCHIVE_LOOKUP = $env:JC_PAIRED_RETRY_TEST = $null
$env:JC_PAIRED_UI_OUTPUT = Join-Path $case 'paired'
$env:JC_CH5_ROOT = Join-Path $root 'ThesisExperiments\Ch5_CrossSectionDesign'
$env:JC_USER_DATA_ROOT = Join-Path $case 'user'
$env:JC_CUSTOM_MATERIALS_PATH = Join-Path $case 'materials.json'
$module = 'IntelligentDesignEngine.deep_span.m4_facade.cli'
& $py -B -X utf8 -m $module verify-replay --manifest-path "$demo\delivery\replay_manifest.json"
& $py -B -X utf8 "$proof\verify_demo.py"
```

只验证既有文件时运行上面两条核验命令即可。若使用 ZIP，请先完整解压到 E 盘独立目录，保留目录层级，再将 `$demo` 指向解压后的 `demo_31_6m`，并给 `verify_demo.py` 传入 `$demo`。已实际解压并逐个核对 24 份文件，随后在解压目录复验 9/9。ZIP 仅用于传输，内部的回放清单负责校验。若要重新计算，`run_demo.py` 默认在本报告目录下创建带时间戳的新目录，遇到同名目录会停止。`verify_domains.py` 在本机构建目录中创建独立的九场景输出。单图入口缺省离线。

```powershell
& $py -B -X utf8 "$proof\run_demo.py"
& $py -B -X utf8 "$proof\verify_domains.py"
& $py -B -X utf8 -m $module --offline-self-check
& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m2_vision.cli --review-drawing "$proof\verification\ga_final.png"
& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m3_nlp_nego.run_a3_verify --offline
& $py -B -X utf8 "$proof\prepare_test_runtime.py"
& $py -B -X utf8 "$proof\verify_python.py"
```

`--review-3d <图片路径>` 适用于三维截图。`prepare_test_runtime.py` 缺省只验证已安装的项目本地测试工具。新环境需备齐依赖，`--install` 选项可在本项目构建目录下载测试工具，不写求解器虚拟环境。本次核验了本地依赖及校验值，未执行一轮全新机器安装。分模块报告位于 `LlmWpfPrototype/.build_out/audit/python`。

```powershell
$projects = @(
  'LlmWpfPrototype\LlmWpfPrototype.csproj',
  'Tests\RagEntryChecks\RagEntryChecks.csproj',
  'Tests\PairedV3Checks\PairedV3Checks.csproj',
  'Tests\UpperChordTransactionChecks\UpperChordTransactionChecks.csproj',
  'ThesisExperiments\Ch4_CadSubmodelAndAgent\BonusAuditRunner\BonusAuditRunner.csproj'
)
foreach ($project in $projects) {
    dotnet build $project --nologo
    if ($LASTEXITCODE -ne 0) { throw $project }
}
foreach ($project in $projects[1..3]) {
    dotnet run --project $project --no-build
    if ($LASTEXITCODE -ne 0) { throw $project }
}
dotnet run --project $projects[1] --no-build -- --m4-facade-e2e
dotnet run --project $projects[1] --no-build -- --render-m4 "$case\wpf" "$demo\custom_31_6.dxf"
dotnet publish $projects[0] -c Release -p:PublishProfile=ReleaseWinX64 --nologo
& $py -B -X utf8 "$proof\smoke_wpf.py"
& $py -B -X utf8 "$proof\smoke_wpf.py" --published
```

[演示生成](run_demo.py) · [独立核验](verify_demo.py) · [启动监督](smoke_wpf.py) · [pytest 调度](verify_python.py) · [测试工具检查](prepare_test_runtime.py) · [交付模块运行时](delivery_pytest.cjs)
