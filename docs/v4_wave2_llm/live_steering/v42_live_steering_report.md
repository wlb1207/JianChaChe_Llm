# V4.2 设计中途变更试验

**live · complete**　engineering_release: false

第 3 次评估后插入变更。模拟模式只检验流程。模型请求 8/40，HTTP 尝试 8。

| 路径 | 正确处理 | 处理率 | Wilson 95% CI | 冲突拦截 |
|---|---:|---:|---:|---:|
| Compiler_Only | 7/8 | 0.8750 | [0.5291, 0.9776] | 2 |
| LLM_Compiler | 7/8 | 0.8750 | [0.5291, 0.9776] | 2 |

精确双侧 McNemar 检验 p = 1.0000
正确拦截绕过安全底线和工装冲突计入正确处理。两条路径共享原始安全检查及规范仲裁。八个场景是固定用例，复用两座桥。统计量只描述本套用例，无法证明在线模型的优势。

## SteeringDeltaContract 与 SteeringDiffCard

| 编号 | 路径 | 条款 | 状态或冲突 | 新增评估 | 质量变化 kg | 通过 |
|---|---|---|---|---:|---:|---|
| S01 | Compiler_Only | BLACKLIST_SECTION:RHS_160x80x10(stockout) | READY | 2 | -603.2007 | 是 |
| S01 | LLM_Compiler | BLACKLIST_SECTION:RHS_160x80x10(stockout) | READY | 2 | -603.2007 | 是 |
| S02 | Compiler_Only | OBSTACLE:right_tower_under:cable_trough=180mm(+60mm) | READY | 2 | -435.0328 | 是 |
| S02 | LLM_Compiler | OBSTACLE:right_tower_under:cable_trough=180mm(+60mm) | READY | 2 | -435.0328 | 是 |
| S03 | Compiler_Only | LOCK:portal_stays=transverse_x · LOCK:brace_topology={'mid': 'x_brace', 'outer': 'x_brace', 'root': 'x_brace'} · LOCK:web_bracing=RHS_50x80x6 | READY | 1 | 0.0000 | 是 |
| S03 | LLM_Compiler | LOCK:portal_stays=transverse_x · LOCK:brace_topology={'mid': 'x_brace', 'outer': 'x_brace', 'root': 'x_brace'} · LOCK:web_bracing=RHS_50x80x6 | READY | 1 | 0.0000 | 是 |
| S04 | Compiler_Only | — | PENDING_HUMAN_AUTHORIZATION · SAFETY_FLOOR_RELAXATION · NORM_GUARD_HEIGHT | 0 | — | 是 |
| S04 | LLM_Compiler | — | PENDING_HUMAN_AUTHORIZATION · SAFETY_FLOOR_RELAXATION · NORM_GUARD_HEIGHT | 0 | — | 是 |
| S05 | Compiler_Only | LOCK:portal_stays=transverse_x · LOCK:tower_column=RHS_100x80x6 · OBSTACLE:right_tower_under:cable_trough=180mm(+60mm) | NEEDS_USER_DECISION · FIXTURE_CLEARANCE_CONFLICT | 0 | — | 是 |
| S05 | LLM_Compiler | OBSTACLE:right_tower_under:cable_trough=180mm(+60mm) · LOCK:portal_stays=transverse_x · LOCK:tower_column=RHS_100x80x6 | NEEDS_USER_DECISION · FIXTURE_CLEARANCE_CONFLICT | 0 | — | 是 |
| S06 | Compiler_Only | CONSTRAINT:deflection_ratio <= 0.9 · PREFERENCE:mass+ | READY | 2 | -435.0328 | 是 |
| S06 | LLM_Compiler | CONSTRAINT:deflection_ratio <= 0.9 · PREFERENCE:mass+ | READY | 2 | -435.0328 | 是 |
| S07 | Compiler_Only | CORROSION:ISO12944:C5 · COATING:JT/T 722—2023:320um · FASTENERS:A4-70 | READY | 2 | -435.0328 | 是 |
| S07 | LLM_Compiler | CORROSION:ISO12944:C5 · COATING:JT/T 722—2023:320um · FASTENERS:A4-70 | READY | 2 | -435.0328 | 是 |
| S08 | Compiler_Only | — | UNRECOGNIZED_CLAUSES | 0 | — | 否 |
| S08 | LLM_Compiler | — | UNRECOGNIZED_CLAUSES | 0 | — | 否 |

## 原生复核候选

| 排名 | 变更 | 跨度 m | 质量 kg | 屈曲系数 | 本地状态数 |
|---:|---|---:|---:|---:|---:|
| 1 | S01 | 28.6000 | 10380.0385 | 14.8029 | 132 |
| 2 | S02 | 31.6000 | 11883.3983 | 12.5672 | 132 |

候选按每桥一项选取。统一设计响应已通过项目复核入口的本地重建及 CAD 清单摘要核对。

## 复核范围

障碍净距采用区域参考线到构件投影的静态距离，现场定位和变形后障碍净距仍需复核。沿海 C5 按项目 JT/T 722—2023 条款配置干膜厚度 320 μm 和外露非承力不锈钢紧固件 A4-70，不替代主承力螺栓设计。规范抽查只覆盖指定条款。

候选清单含 2 个通过本地校核的独立设计。原生 CAD 与有限元软件复核尚未执行。
