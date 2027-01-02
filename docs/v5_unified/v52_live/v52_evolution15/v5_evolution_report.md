# V5.2 五维工程意图与局部协同

状态为 complete，工程意图为 balanced。HTTP 尝试 239 次。仅供研究，工程放行标记为 engineering_release=false。
在线提案由本地物理复核。
全部方案共用安全、动力学、制造装配、18 套规范和三维障碍门槛。缺证条款保持未核验，CAD 仅为离线编译预检。静态障碍净空至少 60 mm。

仅合格方案按同桥初始设计归一化，质量、采购运输费和制造维保工时取正向损耗，安全与净空储备取负向损耗。综合效用越低越好。

| 质量权重 | 造价权重 | 工时权重 | 安全储备权重 | 净空余量权重 |
| ---: | ---: | ---: | ---: | ---: |
| 0.2 | 0.2 | 0.2 | 0.2 | 0.2 |

每臂六个槽位含初始设计，各语言模型臂最多五次调用。标准化组使用相同图语法和约束反馈，不读历史卡片和代理模型。内环先筛预测改进，复算后仅接受合格且效用严格降低的候选。改善率以全部内环实算为分母，无实算时记作缺测。

| 方法 | 通过 | 合格效用均值 | 提案调用 | 局部修复 | 内环改善/实算 | 改善率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Strong_Rule | 15/15 | -0.2903 | 0 | 0 | 0/0 | — |
| Hybrid_NSGA_II | 7/15 | -0.279439 | 0 | 0 | 0/0 | — |
| FreeForm_NoGrammar_LLM | 0/15 | — | 75 | 0 | 0/0 | — |
| Standardized_NoMemory_LLM | 8/15 | -0.108962 | 75 | 0 | 0/0 | — |
| V5_OnlineCausal_DualLoop | 10/15 | -0.315837 | 47 | 0 | 3/10 | 0.3 |
| V52_NeuroSymbolic_Collab | 10/15 | -0.320726 | 42 | 11 | 5/7 | 0.714286 |

## 逐桥核对

各列依次对应上表的六种方法，数字为首次通过全部硬门槛的槽位。“失败”表示预算内无可行解，“—”表示试验未完成。独立修复列仅列出资格校核用的操作数，不计入任何一臂。

| 桥号 | 跨度（m） | 轨数 | 梁型 | 初始失效 | 独立修复 | 规则 | 进化 | 自由 | 标准化 | 双环 | 协同 |
| --- | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V5-B01 | 24 | 2 | 标准箱梁 | walking_floor | 6 | 2 | 2 | 失败 | 4 | 2 | 2 |
| V5-B02 | 35.75 | 3 | 流线风嘴 | rail、seat、FRF_Z、walking_floor | 7 | 2 | 失败 | 失败 | 失败 | 失败 | 4 |
| V5-B03 | 42.3 | 4 | 深鱼腹梁 | dfm、rail、seat、FRF_Y、FRF_Z、arm、strength、walking_floor | 8 | 2 | 失败 | 失败 | 4 | 5 | 失败 |
| V5-B04 | 32.75 | 2 | 管槽障碍 | walking_floor、obstacle_clash | 7 | 2 | 失败 | 失败 | 失败 | 2 | 2 |
| V5-B05 | 45.1 | 4 | 标准箱梁 | rail、seat、FRF_Z、FRF_Y、walking_floor、arm | 7 | 2 | 2 | 失败 | 5 | 2 | 失败 |
| V5-B06 | 27.95 | 2 | 流线风嘴 | walking_floor | 6 | 2 | 失败 | 失败 | 4 | 失败 | 失败 |
| V5-B07 | 37.45 | 3 | 管槽障碍 | dfm、rail、seat、walking_floor、obstacle_clash | 8 | 2 | 失败 | 失败 | 失败 | 2 | 3 |
| V5-B08 | 40.05 | 3 | 深鱼腹梁 | rail、seat、FRF_Y、arm | 7 | 2 | 失败 | 失败 | 5 | 2 | 2 |
| V5-B09 | 34.6 | 2 | 标准箱梁 | FRF_Z、arm、walking_floor、FRF_Y、strength | 8 | 4 | 失败 | 失败 | 4 | 2 | 4 |
| V5-B10 | 46.5 | 4 | 流线风嘴 | rail、FRF_Y、seat、FRF_Z、walking_floor、arm | 7 | 2 | 失败 | 失败 | 5 | 4 | 3 |
| V5-B11 | 31.25 | 3 | 深鱼腹梁 | rail、seat | 7 | 2 | 2 | 失败 | 失败 | 失败 | 失败 |
| V5-B12 | 43.45 | 4 | 管槽障碍 | rail、seat、FRF_Y、arm、walking_floor、obstacle_clash | 8 | 2 | 2 | 失败 | 2 | 3 | 2 |
| V5-B13 | 25.65 | 2 | 标准箱梁 | walking_floor | 6 | 2 | 6 | 失败 | 失败 | 3 | 2 |
| V5-B14 | 38.85 | 3 | 流线风嘴 | rail、seat、walking_floor、FRF_Z、arm | 7 | 2 | 5 | 失败 | 失败 | 失败 | 5 |
| V5-B15 | 29.5 | 2 | 管槽障碍 | walking_floor、obstacle_clash | 7 | 2 | 2 | 失败 | 失败 | 失败 | 失败 |

## 跨桥力学经验更新与迁移

每桥每个学习臂另有 3 次对照预算。所有臂完成搜索后才允许实测对照，不得用于当前桥选优、代理拟合或补足失败槽位。各臂独立累计经验。直接归因包含单动作、单动作对照和留一实测，其他项为条件加性估计。

| 方法 | 对照送算 | 直接归因 | 总归因 | 直接比例 |
| --- | ---: | ---: | ---: | ---: |
| V5_OnlineCausal_DualLoop | 40 | 60 | 141 | 0.425532 |
| V52_NeuroSymbolic_Collab | 42 | 66 | 152 | 0.434211 |

## 完整十五桥配对描述

效用差取前者减后者，只统计双方均通过的桥。

| 前者 | 后者 | 通过数差 | 共同通过 | 平均效用差 |
| --- | --- | ---: | ---: | ---: |
| Standardized_NoMemory_LLM | FreeForm_NoGrammar_LLM | 8 | 0 | — |
| V5_OnlineCausal_DualLoop | Standardized_NoMemory_LLM | 2 | 7 | -0.0589271 |
| V52_NeuroSymbolic_Collab | V5_OnlineCausal_DualLoop | 0 | 8 | 0.00579621 |
| V52_NeuroSymbolic_Collab | Strong_Rule | -5 | 10 | -0.00727362 |
| V52_NeuroSymbolic_Collab | Hybrid_NSGA_II | 3 | 4 | -0.0852413 |
