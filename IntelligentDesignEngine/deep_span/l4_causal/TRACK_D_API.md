# Track D 接入 Track C

所有接口均用于研究预筛，`engineering_release` 永久为 `False`。本文件只描述调用契约，Track C 未修改或启动门面、求解器或客户端。下方签名省略已绑定的 `self` 和 `cls`，类名后的括号表示构造参数。

## 建议的会话入口

```python
from IntelligentDesignEngine.deep_span.l4_causal import (
    AntiPatternBoundary, CausalSkillCard, CausalSkillGraph, PersistentExperienceStore,
)
from IntelligentDesignEngine.deep_span.l4_surrogate import (
    ModalSpacePIGP, ModalStateObservation, TwoStageSafetyScreener, support_targets_from_metrics,
)

def open_track_c(directory, *, blind_isolation=False, expected_bank_sha256=None,
                 expected_payload_sha256=None):
    store = PersistentExperienceStore(directory, blind_isolation=blind_isolation)
    graph, screener = store.load_session(
        expected_bank_sha256=expected_bank_sha256,
        expected_payload_sha256=expected_payload_sha256,
    )
    return store, graph, screener

def measured_observation(payload, row):
    if (row.get("engineering_release", False) is not False or
            payload.get("physics_sha256", row["physics_sha256"]) != row["physics_sha256"]):
        raise ValueError("invalid release flag or inconsistent physical design")
    fields = dict(payload)
    fields.update(support_targets_from_metrics(row["metrics"]))
    fields.update(physics_sha256=row["physics_sha256"],
                  solver_converged=row["hard_gates"]["solver_converged"],
                  zero_clash_verified=row["hard_gates"]["zero_clash"])
    return ModalStateObservation(**fields)
```

- 为各研究项目选独立的绝对 E 盘目录。首次无文件且未指定预期摘要时，返回空图和 `None`。有预期摘要但文件缺失时抛出 `FileNotFoundError`。摘要不符时抛出 `ValueError`，保留原文件。
- `blind_isolation=True` 时入口始终返回新空图和 `None`，保存返回 `None`，不探测文件。每个盲测顺序独立创建实例，只能用本轮许可的训练折初始化。此开关仅控制这个存储实例。盲测流程也须跳过独立 `load_cache`、`save_cache`、历史候选和已有内存对象。
- 首次拟合可沿用门面的 `ModalSpacePIGP(**ONLINE)` 和 `TwoStageSafetyScreener(model, **policy(len(train)))`，再调用 `screener.seed_bank(train)`。构造器默认 6 阶，双侧档案需 18 阶。`ONLINE` 显式设置了 `refit_every=100`，需要默认的 10 步周期时在传参前覆盖。
- 正常退出或一座桥完成后调用 `receipt = store.save_session(graph, screener)`。下次可直接恢复模型、策略、去重索引、决策和反馈，不要再次合并已保存的历史。将回执保存在可信的独立位置用于固定快照身份。新旧模型使用相同训练数据时也可能有不同的校准值。
- `measured_observation` 的 `payload` 是门面已完成物理身份校验并组好模态、应力、挠度、屈曲及宽频字段的字典。原始结果与预筛候选须对应同一物理设计。保留现有完整硬门控，含项目更严格的限值。

## 观测与判定

从 `IntelligentDesignEngine.deep_span.l4_surrogate` 导入。旧字段位置不变，末尾三项为可选实测值。适配器识别 `rail_kn`、`seat_kn`、`k_nom`、`k_105`、`k_park`，也接受三个规范名。拒绝相互矛盾的读数。安全条件为轨反力 ≥ 6 kN、座反力 > 0 kN、三个工况归一化抗倾覆系数最小值 ≥ 1。

```text
support_targets_from_metrics(metrics: Mapping[str, Any]) -> dict[str, float | None]
overturning_margin(k_nom: float, k_105: float, k_park: float) -> float
SafetyLimits(
    max_stress_mpa: float = 250.0, max_live_deflection_ratio: float = 1.0,
    max_broadband_z_acc: float = 6.0, max_broadband_y_acc: float = 6.0, min_lambda_cr: float = 2.2,
    engineering_release: bool = False, min_rail_kn: float = 6.0, min_seat_kn: float = 0.0,
    min_overturning_margin: float = 1.0,
)
ModalStateObservation(
    observation_id: str, bridge_id: str, topology_family: str, descriptors: dict[str, float],
    hz: tuple[float, ...], omega_rad_s: tuple[float, ...], modal_effective_mass_z: tuple[float, ...],
    modal_effective_mass_y: tuple[float, ...], participation_z: tuple[float, ...],
    participation_y: tuple[float, ...], stress_mpa: float, live_deflection_ratio: float,
    lambda_cr: float, broadband_z_acc: float, broadband_y_acc: float,
    broadband_z_by_damping: dict[str, float], broadband_y_by_damping: dict[str, float],
    solver_converged: bool = True, zero_clash_verified: bool = True, stress_limit_mpa: float = 250.0,
    physics_sha256: str = '', prescription_id: str | None = None, engineering_release: bool = False,
    side_participation_z: tuple[tuple[float, ...], ...] | None = None,
    side_participation_y: tuple[tuple[float, ...], ...] | None = None,
    min_rail_kn: float | None = None, min_seat_kn: float | None = None,
    min_overturning_margin: float | None = None,
)
```

`observation.channel_status`、`model.channel_status` 和 `prediction.channel_status` 标明缺测的 `UNOBSERVED`。旧样本缺一项就撤下该项联合判定，补录完整训练库后重新 `fit`。历史档案缺项的查询同样弃判。全新候选只传求解前元数据与描述符。预筛必须调用 `classify_prediction` 或 `screen_and_step`，缺测时保守下界 `p_safe=0` 的补数不能用作剪枝证据。

## 后验与在线更新

`training_hash` 是静态方法，按已核验观测的原始顺序计算，包含实测标签。传入的训练库须与本次快照中的全部观测一致，含在线增量。可从 `model.observation_index`、`model.training_bank_sha256` 查看。两种 `load_cache` 都是类方法，均拒绝 C 盘。调用 `fit` 开始新的独立拟合。调用 `update_online` 沿用原训练折、MAC 参考、校准值和增量计数。

```text
ModalSpacePIGP(
    *, n_modes: int = 6, band_hz: tuple[float, float] = (1.35, 3.3),
    damping_ratios: tuple[float, ...] = (0.01, 0.02, 0.03), n_mc_samples: int = 256,
    frf_base_grid: int = 64, mc_seed: int = 20261228, max_lbfgs_iter: int = 35,
    refit_every: int = 10, calibrate_prior: bool = False, mode_tracking: str = 'mac',
)
ModalSpacePIGP.fit(observations: Sequence[ModalStateObservation]) -> ModalSpacePIGP
ModalSpacePIGP.training_hash(observations: Sequence[ModalStateObservation]) -> str
ModalSpacePIGP.predict(
    item: ModalStateObservation | Mapping[str, float] | np.ndarray, *,
    limits: SafetyLimits | None = None,
) -> SurrogatePrediction
ModalSpacePIGP.set_calibration_multipliers(
    multipliers: Mapping[str, float], *, state_std_scale: float | None = None,
) -> None
ModalSpacePIGP.update_online(observation: ModalStateObservation) -> ModalSpacePIGP
ModalSpacePIGP.save_cache(path: str | Path) -> str
ModalSpacePIGP.load_cache(
    path: str | Path, *, expected_bank_sha256: str | None = None,
    expected_payload_sha256: str | None = None,
) -> ModalSpacePIGP
```

`screen_and_step` 仅在 `ABSTAIN_OOD` 时调用传入的回调，已接纳的记录自动更新。独立恢复已核验的观测用 `screener.update_online`，同一物理哈希只能接纳一次，无需接触内部集合。模型保留收敛、零碰撞的力学失败样本，技能图使用更严格的正向条件。

```text
TwoStageSafetyScreener(
    surrogate: ModalSpacePIGP | None = None, *, limits: SafetyLimits = DEFAULT_SAFETY_LIMITS,
    p_safe_pass_threshold: float = 0.95, p_unsafe_prune_threshold: float = 0.99,
    sigma_ood_threshold: float = 0.25, prune_sigma_multiplier: float = 2.25,
    support_distance_threshold: float = 2.1, min_bank_for_decision: int = 5,
    min_bank_for_evolved: int = 8, evolved_abstention_cap: float = 0.65, abstention_window: int = 12,
    trial_id: str = 'l4_screening',
)
TwoStageSafetyScreener.seed_bank(initial_observations: Sequence[ModalStateObservation]) -> int
TwoStageSafetyScreener.classify_prediction(pred: SurrogatePrediction) -> tuple[str, tuple[str, ...]]
TwoStageSafetyScreener.screen_and_step(
    candidate: ModalStateObservation | Mapping[str, Any], *,
    solver_callback: Callable[[Any], ModalStateObservation],
    heldout_probe: Sequence[ModalStateObservation] | None = None, trace: dict | None = None,
) -> ScreeningDecision
TwoStageSafetyScreener.update_online(observation: ModalStateObservation) -> TwoStageSafetyScreener
TwoStageSafetyScreener.save_cache(path: str | Path) -> str
TwoStageSafetyScreener.load_cache(
    path: str | Path, *, expected_bank_sha256: str | None = None,
    expected_payload_sha256: str | None = None,
) -> TwoStageSafetyScreener
```

## 技能、反例和反馈

从 `IntelligentDesignEngine.deep_span.l4_causal` 导入。按桥递增分配 `arrival_index`，先检索，完成当前桥后再登记反馈和来源。严格前缀会检查技能、反例和反馈。新调用应明确传入 `source_passed`、`solver_converged`、`verified_zero_clash` 和求解结果 SHA-256。传入真实违规量，不能把质量或目标函数绝对值填入 `after_violation`。

- `source_passed=False` 或旧字段 `mechanism_signature["source_pass"]=False` 只生成反例。残余违规量大于零不得入正向库。原有未改善、冲突、未核验或不收敛的无效正向请求仍会抛出异常。仅对返回的 `CausalSkillCard` 计正向技能数。
- 推荐只传递机理。对 `increase_lateral_portal_stiffness`、`widen_elbow_bay_pitch`、`add_haunch_depth` 等动作，按目标桥可用的参数和约束选择实现。用 `rec.instantiate(target_parameters)` 将已有无量纲倍率作用于目标桥同名正值，输出与输入同单位。无倍率时返回空字典，表示只有方向。来源卡的 `operator_sequence` 仅作溯源。门面应按 `rec.mechanism_action_class` 映射动作，不能直接把 `rec.operator_sequence` 拆成目标桥截面指令。
- 推荐附 `applicable_regime_bounds`、`credible_interval_95`、`posterior_credibility` 和反例惩罚。完成目标桥的碰撞与全部硬门控复核后再传 `target_passed`。盲测时不能把外部库的后验带入当前顺序。

```text
BridgeRegimeFingerprint(
    span_to_depth_ratio: float, rail_count: int, asymmetry_ratio: float, barrier_height_ratio: float,
    slope_pct: float, material_regime: str, section_kind: str, bridge_id: str = '',
    wind_exposure_ratio: float = 0.0, engineering_release: bool = False,
)
FailureDiagnosisVector(
    dominant_failure_mode: str, broadband_z_ratio: float, broadband_y_ratio: float,
    governing_freq_hz: float, mse_subsystem_weights: Mapping[str, float], clash_pair: str = 'none',
    buckling_ratio: float = 0.0, uq_fragility: float = 0.0, stress_ratio: float = 0.0,
    deflection_ratio: float = 0.0, engineering_release: bool = False,
)
NegativeTransferBreaker(
    *, prior_alpha: float = 2.0, prior_beta: float = 1.0, credibility_trip_threshold: float = 0.36,
    prob_unreliable_trip: float = 0.85, max_negative_events: int = 2, trip_on_clash: bool = True,
    default_exclusion_radius: float = 1.35, default_penalty_radius: float = 2.4,
    regression_tolerance: float = 1e-06,
)
CausalSkillGraph(
    *, breaker: NegativeTransferBreaker | None = None, regime_weight: float = 0.42,
    diagnosis_weight: float = 0.58, regime_scale: float = 2.1, use_mahalanobis: bool = True,
)
CausalSkillGraph.ingest_completed_bridge(
    bridge_id: str, arrival_index: int, *, regime_fingerprint: BridgeRegimeFingerprint,
    failure_diagnosis: FailureDiagnosisVector, operator_sequence: Sequence[str],
    expected_delta_vector: Mapping[str, float], verified_zero_clash: bool,
    source_physics_sha256: str, mechanism_signature: Mapping[str, Any] | None = None,
    before_violation: float | None = None, after_violation: float | None = None,
    skill_id: str | None = None, source_passed: bool = True, solver_converged: bool = True,
    target_regime: str | None = None, mechanism_action_class: str | None = None,
    applicable_regime_bounds: Mapping[str, tuple[float, float]] | None = None,
    parameter_ratios: Mapping[str, float] | None = None,
) -> CausalSkillCard | AntiPatternBoundary
CausalSkillGraph.retrieve(
    *, query_regime: BridgeRegimeFingerprint, query_diagnosis: FailureDiagnosisVector,
    top_k: int = 3, current_arrival_index: int | None = None, exclude_bridge_id: str | None = None,
    strict_prefix: bool = True, target_regime: str | None = None,
) -> tuple[RetrievalRecommendation, ...]
RetrievalRecommendation.instantiate(target_parameters: Mapping[str, float]) -> dict[str, float]
CausalSkillGraph.record_transfer_outcome(
    *, skill_id: str, target_bridge_id: str, arrival_index: int,
    target_regime: BridgeRegimeFingerprint, before_diagnosis: FailureDiagnosisVector,
    after_diagnosis: FailureDiagnosisVector, exclusion_radius: float | None = None,
    penalty_radius: float | None = None, target_passed: bool | None = None,
) -> dict[str, Any]
```

## 经验库与校验

`save_session` 保存一份可整体恢复的 `experience_store.json`。轻量的 `save(graph, model)` 或显式传入索引只写图和索引，不包含 GP 因子。`save(graph)` 保留现有索引和同文件中的筛选器。`load()` 返回可解包的 `ExperienceSnapshot(graph, observation_index)`，另有属性 `training_bank_sha256`。`load_session()` 遇到仅有索引的库会返回已恢复的图和 `None`。

所有保存返回规范化负载的 SHA-256，盲测保存除外。内嵌摘要校验内容完整性。若还要识别被另一份有效文件替换的快照，读取时需传可信的 `expected_payload_sha256`。独立缓存可用 `expected_bank_sha256=snapshot.training_bank_sha256` 与轻量索引配对。

```text
PersistentExperienceStore(directory: str | Path, *, blind_isolation: bool = False)
PersistentExperienceStore.save_session(
    graph: CausalSkillGraph, screener: TwoStageSafetyScreener,
) -> str | None
PersistentExperienceStore.load_session(
    *, expected_bank_sha256: str | None = None, expected_payload_sha256: str | None = None,
) -> tuple[CausalSkillGraph, TwoStageSafetyScreener | None]
PersistentExperienceStore.save(
    graph: CausalSkillGraph, surrogate: ModalSpacePIGP | None = None, *,
    observation_index: tuple[dict[str, Any], ...] | None = None,
) -> str | None
PersistentExperienceStore.load(
    *, expected_bank_sha256: str | None = None, expected_payload_sha256: str | None = None,
) -> ExperienceSnapshot
```

## MAC 对照

从 `IntelligentDesignEngine.deep_span.l4_surrogate` 导入。默认 `mode_tracking="mac"`，对照为 `"index"`。拟合参考仅使用训练折，预测不读取待测桥的振型或响应。配对顺序将频率、两轴及两侧振型一起重排。

```text
modal_assurance_criterion(reference: np.ndarray, candidate: np.ndarray) -> np.ndarray
ModalBranchTracker.fit(observations: Sequence[ModalStateObservation], n_modes: int) -> ModalBranchTracker
ModalBranchTracker.permutation(observation: ModalStateObservation) -> tuple[int, ...]
ModalBranchTracker.align(observation: ModalStateObservation) -> tuple[np.ndarray, np.ndarray, np.ndarray]
```

## 离线验证范围

### 逐桥留出的宽频响应误差

使用 Wave 1B 归档的 14 座桥，每桥 12 个方案。每折用其余 156 个样本拟合 18 阶双侧模型和 MAC 参考。测试时只给设计描述符。采用 2% 阻尼，`calibrate_prior=True`、`max_lbfgs_iter=35`、`n_mc_samples=256`，不另拟合内层响应区间乘子。纯序号均值指标与封存结果一致。下表为 MAE，单位沿用归档的 mm/s²/N。原始数据也用于比较配对策略，这些数字只反映开发集表现。

| 留出桥 | Z 纯序号 | Z MAC | Y 纯序号 | Y MAC |
| --- | ---: | ---: | ---: | ---: |
| F01 | 2.4430 | 1.8221 | 0.5653 | 0.9896 |
| F02 | 3.1480 | 2.6743 | 1.1337 | 1.0585 |
| F03 | 2.4810 | 1.6745 | 3.1370 | 2.1328 |
| F04 | 2.4524 | 1.3097 | 1.1543 | 0.5398 |
| F05 | 2.3083 | 2.8011 | 1.4151 | 2.4911 |
| F06 | 2.8805 | 2.6106 | 1.6553 | 2.1926 |
| F07 | 6.4777 | 5.8328 | 2.7823 | 1.9033 |
| F08 | 2.7911 | 1.9424 | 1.4514 | 0.4682 |
| F09 | 3.4317 | 2.1180 | 2.2501 | 1.5839 |
| F10 | 3.2655 | 4.6907 | 1.8214 | 2.0816 |
| F11 | 3.9346 | 2.8925 | 2.1317 | 2.1829 |
| F12 | 3.2040 | 3.3672 | 2.8828 | 2.2107 |
| C01_ASYM_DUCT_26M | 1.2270 | 1.5122 | 1.6074 | 1.4809 |
| C02_DEEP_TWIN_OBS_38M | 3.2850 | 3.3045 | 2.1915 | 2.6840 |
| ALL | 3.0950 | 2.7538 | 1.8700 | 1.7143 |

Z 向 R² 从 0.2419 升到 0.3310，Y 向从 0.4449 升到 0.5587。Z 向有 9 座桥的 MAE 改善，Y 向有 8 座。F05、F10、C02 两向均退化。独立复算 168 组振型在 1%、2%、3% 阻尼下的两轴峰值，重排前后 1,008 项的最大相对差为 3.27×10⁻¹⁶。这个差值只检验已知振型的传递函数等价性。

按 `study_data.BRIDGES[i::3]` 分成三组，每次留出整组桥，同样预算下 Z 向 MAE 从 3.6305 增至 3.7723，R² 从 −0.0491 降至 −0.1545。Y 向 MAE 从 2.1247 降至 2.0522，R² 从 0.3924 升至 0.3989。跨多桥外推仍不稳定。归档 168 个方案均缺三个安全通道，任何一个都不能据此自动放行或剪枝。

`tests/test_l4_surrogate.py` 的 `_archived_branch_comparison()` 默认按表中预算复算。常规 pytest 以 10 次优化迭代和 64 次采样检查同一逐桥拆分的改进方向。

### 缓存和技能回放

- 单线程、93 个 GP、优化上限 8 次的三次中位数测量中，156 条种子加一条在线记录的冷拟合耗时 3.020 秒。增量步骤耗时 0.039 秒，含读盘与校验共 0.355 秒。未计入求解、门面和客户端。完整三项安全标签会再增加 3 个 GP。
- Blind24-v1 的 3 个顺序、72 个检索时点按原始初始诊断回放。原先 55 条获提拔的来源记录全部零碰撞，全部未通过硬门控。新规则生成 55 条反例、0 张正向卡，72 个时点均无可迁移推荐。该回放只验证失败卡拦截，未重新求解候选方案。
