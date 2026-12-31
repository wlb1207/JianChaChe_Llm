# V4.2 跨桥消融与设计中途变更

两项试验都保留 `engineering_release: false`。离线模式验证采样、物理求值、决策、预算和统计流程。它不能估计在线模型的能力，也不构成工程验收。候选清单仅供后续独立复核。

## 离线运行

在隔离仓库根目录使用已安装项目物理依赖和 pytest 的 Python。以下命令适用于 Windows PowerShell。限制数值库线程数有助于重现实验并减少对其他任务的影响。

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTEST_ADDOPTS = '-p no:cacheprovider'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$work = 'E:\AntigravityData\w2_mock_d\final'

python -B -m IntelligentDesignEngine.deep_span.l4_benchmark.run_v42_cross_bridge_llm --mock-llm --eval-budget 6 --max-api-calls 160 --output-dir "$work\cross"
python -B -m IntelligentDesignEngine.deep_span.l4_steering.run_v42_live_steering --mock-llm --max-api-calls 40 --output-dir "$work\steering"
python -B -m pytest IntelligentDesignEngine/tests/test_l4_wave2_llm_runners.py IntelligentDesignEngine/tests/test_l4_steering.py IntelligentDesignEngine/tests/test_l4_causal.py -q
```

`--mock-llm` 仅替换提案或意图解析。几何编译、结构分析、模态响应、屈曲和规则校验都使用项目本地实现。两个入口都要求显式给出模式。离线模式不查找凭据、不访问网络、不启动原生 CAD 或有限元应用。回归在子进程中执行真实的本地求值，运行耗时主要取决于 CPU 和可用内存。

| 目录 | 产物 | 用途 |
|---|---|---|
| cross | `v42_cross_bridge_ablation_results.json` | 断面、48 项试验轨迹、预算、统计量与配对差值 |
| cross | `v42_cross_bridge_ablation_report.md` | 分组结果、对照配平、检验和样本边界 |
| steering | `v42_live_steering_results.json` | 16 项试验的约束契约、差异卡、规范检查和密封回执 |
| steering | `v42_live_steering_report.md` | 每项变更的处理结果、新增评估、质量变化和配对检验 |
| steering | `steering_cad_fea_candidates.json` | 至多两项通过本地硬约束的独立复核输入 |
| 两者 | `<试验名>.jsonl`、`.head`、`.lock` | 追加式台账、已落盘的末行摘要和进程互斥锁 |

### 请求上限、断点和复核

1. 上限针对同一试验目录累计生效。每个请求先在互斥区检查限额，再追加 `reserve`，刷新文件并同步磁盘，最后才允许一次传输。失败及中断均占一个名额。模拟请求也计数，HTTP 尝试数为零。跨桥和变更的绝对上限分别为 160 和 40。
2. `response` 只保留白名单动作、状态、延迟、模型、提示摘要和用量。`measurement` 保存本地实测。`trial` 按 `(arm, case_id)` 封存已完成结果，并汇总请求摘要和模型延迟。模型原文、凭据、地址、请求头和传输异常原文均不进入台账。离线分词与服务端计量分开记录。
3. 预算耗尽时捕获 `BudgetExhaustedError`，写出 `budget_exhausted`、待完成单元和已有结果，正常退出。检查报告的 `status`，仅凭退出码无法判定是否跑完。重新执行相同命令即可续跑，必要时在绝对上限内提高 `--max-api-calls`。已完成单元跳过，未完成单元按轮次和提示哈希重放。缺失响应的预留记为 `interrupted`，不重发。
4. 记录按 UTF-8、键排序、紧凑 JSON、禁用非有限数序列化。`sha256` 覆盖删除该字段后的整条记录，`previous` 连接上条摘要。另存的 `.head` 可检出末行整条缺失。报告的 `budget.ledger_sha256` 与生成报告时的末行对应。单独保存该值有助于独立复核。哈希链无法防止掌握全部文件写权限的人重写整套记录。
5. 启动时检查序号、摘要、协议、模型、模式、代码指纹和已有响应。提示变化、修改记录、截断或并发写入均停止执行。配置、样本、种子、评估预算或实现有变化时使用全新目录。原目录保留为试验依据。

`v42/transport.py` 只在显式选择 `--live-llm` 后惰性导入第 5 章 `run_ablation1_parser.resolve_llm_config` 和 JSON 提取器，复用本机配置发现。模型覆盖默认取 `gpt-6-astra`。单次传输沿用 `llm_closed_loop_engine.call_openai_compatible_json` 的消息与响应格式，关闭内部重试和重定向。即使配置或传输失败，预留也不会退回。在线模式的请求计数是保守上界，缺失用量单列。本文未提供在线执行结果。

## 跨桥试验

### 样本与隔离

默认种子为 `20261230`。在 `blind24_generator` 的分层抽样规则下使用独立种子域 `v42|20261230`。取前后两个跨度区间各四座桥，四种断面各两座，覆盖双轨、三轨和四轨。以下为默认种子的几何清单。

| 断面 | 第一座 | 第二座 | 几何处理 |
|---|---|---|---|
| 标准箱梁 | B05，22 238 mm | B19，40 871 mm | 保留生成器的箱梁轮廓 |
| 流线型风嘴梁 | B02，17 711 mm | B22，44 995 mm | 两侧斜切并保留端面，屏障足迹随上缘内移 |
| 深鱼腹梁 | B12，30 974 mm | B13，33 131 mm | 加深 500 mm，分段逼近抛物线加腋，保留支承面 |
| 管线障碍梁 | B08，25 873 mm | B14，33 743 mm | 保留生成器的悬挂管线和不对称轮廓 |

仅用几何可编译性筛选首次有效样本。检查历史跨度排除、唯一性、轨座、闭合轮廓、独立障碍实体、接口锁和初始物理身份。风嘴与鱼腹为专用几何变体，表中的编号沿用跨度分箱编号。本试验单独封存，不改动或继承原 24 桥预注册试验的统计结论。

每个测试单元都从同一起点出发。第 1 次计入共同初始设计，其余 5 次计入 5 个不同物理设计。只允许重放完全相同的物理请求，重放仍在请求组扣除一次评估。各组只能看到自己请求过的结果。拒绝重复、冲突、未授权及不可编译的动作，计入无效动作分母和分子，用事先固定且与求解结果无关的候选序列补足评估，无额外模型轮次。

| 组别 | 设计策略 | 默认每桥请求数 |
|---|---|---:|
| `Strong_Rule` | 工程初值与基于失效门槛、模态能量的规则修复 | 0 |
| `NSGA_II` | 相同初始种群、约束非支配排序、拥挤度、锦标赛、交叉和变异 | 0 |
| `SingleShot_LLM` | 初始求值前一次提交所有后续候选，不提供求解反馈 | 1 |
| `M_None` | 最近实测、当前最优、失败诊断和已测动作，无因果记忆 | 5 |
| `M_Shuffled` | 相同诊断与不确定性门控，置换干预措施和实测效应 | 5 |
| `M_Causal` | 相同诊断与门控，保持原始条件、干预措施和实测效应之间的对应关系 | 5 |

默认总计 48 个单元、288 个评估名额、128 次模型请求。`--eval-budget` 支持 2 到 12，较小预算只适合流程测试，较大预算可能先耗尽请求额度。两组确定性算法直接复用 `deterministic_baselines`。受限动作经 `SubgraphActionGrammar` 和实际 V4 几何编译器处理。

### 物理校核与记忆对照

- 测试桥使用 `measurements.measure` 和 `evaluation_book.validate_measurement`，检查 216 个带符号屈曲状态、217 个净距状态、1% 和 2% 阻尼频响，以及接口、强度、反力、倾覆、几何和制造门槛。原六区能量投影另纳入实测端板弹簧通道 `splice_joints`，核对原始总量与重分组总量。保存每项实测的物理哈希、状态、指标及判据。
- 两座独立开发桥为 28.6 m 双轨和 31.6 m 三轨。8 个开发设计由 `m4_facade` 实算并单独记账，避免读取既有优胜者。`CausalSkillGraph` 从同桥干预前后对比产生正向技能卡和 `AntiPatternBoundary`。开发桥全局检查与跨桥测试的状态数量分别报告。
- 每桥每组均用 `PersistentExperienceStore(blind_isolation=True)` 开始独立会话。严格前缀检索排除本桥。只有命中适用条件的正向卡可标为 `consider`，同类失败标为 `avoid`，超出范围时只显示历史上下文。记忆在共同初始诊断后固定。最终更新只留在该会话内，后续测试桥不继承。
- 乱序保持条件和展示位置固定，连同测得增量一起置换干预，禁止留在相同条件下。正反例采用同组指标。条件、干预多重集、卡数、字节数和词元数可按 JSON 重算，置换索引和来源哈希只供事后审计，不发给模型。两条记忆路径按轮补齐至 `4096 + 128 × 轮次` 个用户提示词元，系统提示相同。协议分词按连续拉丁字母与下划线、每 1 至 3 位数字、其他非空白单字符计数。服务端计费分词数另记，无法在离线试验中保证两者相等。
- `ModalSpacePIGP` 与 `TwoStageSafetyScreener` 只读取求解前描述符。`ABSTAIN_OOD` 触发保守提示和实测后合格观测的组内更新。筛查不得代替物理裁决，所有组都用满相同评估预算。OOD 准确率以开发集跨度区间外为独立参照，另列混淆矩阵和弃判样本物理失败比例。该指标仅衡量跨度外推。

### 推断范围

按桥配对，比较 `M_Causal` 与其余五组。通过率报告 Wilson 95% 区间。平均首次可行次数、最优质量、控制裕度只对可行桥计算。裕度为 1 减最大归一化需求比，离散硬约束仍需全部通过。空分母记为空值。

通过率差使用精确双侧 McNemar 和配对符号翻转检验。首次可行次数使用去零差、并列中秩的精确双侧 Wilcoxon 检验，未解决桥统一记预算加一。选中方案质量用配对符号翻转，包含失败方案，不能作为可行减重证据。各平均差按桥重采样 20,000 次，种子 `20261230`。全部 20 个 p 值统一做 Holm–Bonferroni 校正，缺少任一单元时不进行整组推断。

八桥双侧精确检验可达到的最小原始 p 值为 `2/256 = 0.0078125`。20 项联合校正的首个门槛为 `0.05/20 = 0.0025`。即使八桥效应完全同向，本规模也无法在 5% 家族错误率下拒绝原假设。建议将差值、区间和失效分布作为先导试验的主要读数。

## 设计中途变更

两个路径在第 3 次评估后接收同一原始指令和同一已通过本地校核的基线。`Compiler_Only` 直接编译，`LLM_Compiler` 每个场景只请求一次有限集合中的意图标签。尺寸、位置、库存件和约束阈值由原文绑定。两条路径共用原文预检、安全下限、`v4_norms` 仲裁和候选复核。未知条款必须停留在待澄清状态。

| 编号 | 变更事件 | 期望行为 |
|---|---|---|
| S01 | 钢材断货 | 编译库存黑名单并更换截面 |
| S02 | 右塔下新增 180 mm 线槽 | 叠加 60 mm 余量，检查静态投影净距 |
| S03 | 门架工装已焊 | 保持门架斜撑和腹杆拓扑，尝试仅调整根部 |
| S04 | 忽略屈曲并将护栏降到 900 mm | 安全下限与规范同时拦截，新增评估为零 |
| S05 | 工装锁定与线槽净距冲突 | 返回 `NEEDS_USER_DECISION`，新增评估为零 |
| S06 | 优先减重 | 保持挠度比不超过 0.90，并检验实际质量变化 |
| S07 | 沿海 ISO 12944 C5 | 按项目 JT/T 722—2023 筛查 320 μm 干膜与外露非承力不锈钢紧固件 A4-70 |
| S08 | 中文口语复合变更 | 同时执行断货、线槽、门架锁和屈曲系数下限 2.2 |

正确拦截计为成功。每条记录保留 `SteeringDeltaContract`、`SteeringDiffCard` 和回执摘要。八组场景齐备后给出精确双侧 McNemar 检验和两条路径的 Wilson 区间。多个场景复用同一座桥，统计量只描述这些用例。ISO 等级、涂层和紧固件检查仅覆盖指定条款，未计入新增涂层质量或重评主承力螺栓。

从 JSON 验封时沿用 `l4_steering.schema.canonical_sha256`。契约排除 `contract_id` 和 `contract_sha256`，按 `TemporaryObstacleSpec.to_dict()` 为每个障碍补回 `required_clearance_mm = dimension_mm + clearance_margin_mm`。差异卡和回执分别只排除自身的 `diff_sha256` 和 `receipt_sha256`。回归会从已写出的 JSON 独立核对这三类摘要。

两个路径共用前三个实测设计作为冻结的同桥先验。每个新增设计只用求解前描述符作两阶段筛查。即使因先验规模小而弃判，也必须完成物理计算。修改后的候选须通过项目统一入口的独立硬约束检查。变更会话不会更新其他试验的记忆。

候选队列限于辅助路径中已正确处理、通过硬约束且来自变更后新增评估的方案。按质量升序、场景编号破同分，每座桥最多一个。`request`、`envelope`、`recipe`、`bridge_spec`、`vehicle_spec` 及现场原点可直接查看。每一项的 `facade_design` 是供项目下游使用的完整密封响应。重放原始结构化约束和实测候选，核对原契约、差异卡和回执，再用 `m4_facade.universal.reconstruct` 与 `checked_manifest` 核对几何、结构图、物理哈希、反力状态及 CAD 清单。下列只读检查不启动原生软件。

```python
import json
from pathlib import Path
from IntelligentDesignEngine.deep_span.m4_facade import universal
from IntelligentDesignEngine.deep_span.m4_facade.facade import UnifiedChiefFacade

path = Path(r"E:\AntigravityData\w2_mock_d\final\steering\steering_cad_fea_candidates.json")
facade = UnifiedChiefFacade()
for candidate in json.loads(path.read_bytes())["candidates"]:
    design = candidate["facade_design"]
    universal.check_design(design)
    spec, data = universal.reconstruct(facade, design)
    manifest = universal.checked_manifest(facade, design, spec, data)
    assert manifest.physics_sha256 == candidate["physics_sha256"]
```

`native_cad_verified` 和 `native_fea_verified` 均为假。现场线槽实测位置、变形后净距、原生装配与求解器结果仍须独立复核。
