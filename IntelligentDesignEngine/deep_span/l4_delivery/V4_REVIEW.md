# V4 规范仲裁与交付复核

所有输出保持 `engineering_release: false`。命令在仓库根目录执行。以下示例使用 PowerShell 和已安装项目依赖的 Python。

## 仲裁与导出

```powershell
$python = 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe'
$cli = 'IntelligentDesignEngine.deep_span.m4_facade.cli'
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$request = @{
    span_m = 35.4
    rail_count = 3
    headroom_mm = 2180.0
    work_wind_m_s = 13.8
    park_wind_m_s = 30.0
    corrosion_env = 'inland'
    owner_overrides = @{guard_height_mm = 1300.0}
    query = '护栏高度 防脱轨 1.5倍静载 10.9S高强螺栓'
    engineering_release = $false
}
$request | ConvertTo-Json -Depth 6 -Compress | & $python -B -X utf8 -m $cli adjudicate-norms --stdin
```

也可用 `--request-json` 读取 UTF-8 文件，或逐项传入同名短横线参数。请勿在 JSON 和参数中重复同一个字段。成功仲裁返回单行 `V4-NORM-CONTRACT-1`，退出码为 0。业务判断取 `status`。

| 状态 | 审查动作 |
| --- | --- |
| PASS | 继续对照实模与实算值。加严请求可能已生效，但现有设计仍可能不达标。 |
| CONFLICT_BLOCKED | 查看 conflicts。非法放宽保留原控制值，返回 CONFLICT_ILLEGAL_RELAXATION。 |
| WAIVER_REQUIRED | 查看 waivers，待签事项不会自动批准。 |

优先调用 Track 1 的 `v4_norms`。仅在该模块缺失时读取已校验的 9 套本地知识包和 9 套阶段 0 增量目录。目录级参数须复核适用版本与条文原文。两套实现的检索结果和回执哈希可以不同，回放使用归档的回执。

```powershell
& $python -B -X utf8 -m $cli export-delivery --design-json $designFile --output-dir $newFolder
```

`$designFile` 指向同版本生成的已封存设计，`$newFolder` 为 E 盘新目录。导出时重新核对几何、物理模型和装配清单。旧包可用原回执回放，若编译器或设计已变化，应重新生成设计后再导出。

通过 `--manufacturing-dir` 指定已有制造包目录或其清单文件。未指定时优先调用 Track 2 的离线制造包导出器。模块缺失时报告 NOT_PROVIDED。已提供但残缺、哈希错误或源装配不符的制造包会触发错误。

## 出厂校核输入

`export-delivery --stdin` 接收包含 `design`、`output_dir` 的 JSON 对象。可附 `norm_contract` 或 `norm_request`，两者互斥。`manufacturing_dir` 指向制造包，`factory_inputs` 用于补充本车图纸、工艺或试验记录中的参数。

| factory_inputs 字段 | 单位与处理 |
| --- | --- |
| point_load_kn、distributed_load_kn、dynamic_coefficient | 集中、均布荷载以 kN 计。倍率只作用于活载，动载系数作用于自重和放大后的活载。 |
| dynamic_cycles、hold_minutes、residual_deformation_mm | 动载次数、静载持荷分钟数、实测卸载挠度差。缺少卸载记录时，低于屈服的计算结论仅属弹性预测。 |
| bolt_group 或 bolt_groups | 附加法兰校核，保留模型原有接头。内力字段为 axial_kn、shear_kn、moment_knm。孔位 bolt_positions_mm 以板中心为原点，flange_dims_mm 顺序为高、宽、厚。撬力采用 prying_factor 或按 prying_lever_mm 与边距估算。 |
| submodel_prying_evidence | 以 station_id 为键提供 SHELL181 加劲法兰复核记录。也可在单个 bolt_group 内直接附一条记录。 |
| weld 或 welds | 焊脚 fillet_mm、每条毛长 length_mm、条数 weld_count、焊材设计强度 strength_mpa、质量等级 quality_grade。单一通用详图用于全部接头，分项详图按 station_id 匹配。保留各接头内力包络，未提供详图的接头仍待核。 |
| hanger | 每轨吊杆数 hangers_per_rail、分担驻车风的吊杆数 wind_resisting_hangers、单杆抗拔承载力 pullout_capacity_kn。缺少承载力时仅给出需求，不能确认抗拔安全系数。 |

`run_factory_checks(bundle_or_metrics, norm_contract=None)` 接收交付输入包或独立指标。独立算例可直接提供 dead_load_kn、rated_capacity_kn、dynamic_max_stress_mpa、static_max_stress_mpa、allowable_stress_mpa、yield_mpa，以及各组连接和吊杆参数。工作应力按荷载比外推仅供估算。`overall_pass` 表示五项计算及所附仲裁状态，签审还须检查条款矩阵、探伤报告和实体试验。

### 加劲法兰撬力复核

`evaluate_factory_checks` 与 `run_factory_checks` 调用同一实现。每组先按简化系数计算拉剪组合，取组合利用比和板件承压利用比的较大值。保留 `simplified_prying_factor`、`simplified_governing_util` 和 `simplified_passed`。单组记录优先，其次使用 `factory_inputs.submodel_prying_evidence[station_id]`，最后才查 `default`。只有记录适用于所有未单独指定的法兰时才应提供默认值。若记录另附 `station_id`，必须与使用该记录的组一致。

记录必须包含非空字符串 `submodel_id`、64 位十六进制 `result_sha256`、有限数 `prying_factor >= 1`、布尔值 `ansys_zero_error=true`、`shell181_contact_verified=true` 和 `engineering_release=false`。可附文字 `stiffened_flange_note` 和非负 `max_bolt_tension_kn`，两者留在回执中供复查。复核保留原荷载和螺栓群分配的拉力，仅替换撬力系数。记录不合格会报错，不能用默认值掩盖。离线程序检查字段、重新计算并核对回执摘要。结果文件本体、来源、模型适用性和接触分析结论需要另行核实。

| `multi_fidelity_escalation.status` | 判定 |
| --- | --- |
| `NOT_EVALUATED` | 资料不全或孔位无法计算，不能通过。 |
| `NOT_REQUIRED` | 简化利用比不超过 1，保留原判定，独立构造检查仍须通过。 |
| `ESCALATE_TO_SHELL181_SUBMODEL` | 简化利用比超过 1，缺少匹配的复核记录，保持未通过。 |
| `RESOLVED_BY_SHELL181_SUBMODEL` | 采用复核系数后，利用比与独立检查均通过。 |
| `STILL_FAIL_AFTER_SUBMODEL` | 已采用复核系数，仍有项目未通过。 |

多组明细见 `bolt_group_gb50017.locations`。采用复核值时，各组保留 `submodel_id`、`submodel_result_sha256`、`submodel_prying_factor` 及相应记录。汇总见 `multi_fidelity_escalation_summary.status_counts` 和计算书附录 C.2。旧回执按原字段和原摘要核对。采用子模型的回执不能省略复核记录。

## 异地复核

将导出时返回的 `manifest_sha256` 独立留存。校验时从可信记录读取它。SHA-256 可以核对内容一致性，无法单独证明签发人身份。

```powershell
@{
    manifest_path = $manifestFile
    expected_manifest_sha256 = $trustedDigest
} | ConvertTo-Json -Compress | & $python -B -X utf8 -m $cli verify-replay --stdin
```

`verified` 反映文件与回执一致性。变更、缺失和字段错误分别查看 hash_mismatches、missing_files、tampered_fields 与 errors。跨机传输应保留原字节，换行转换也会改变文件哈希。完整交付回执另以 receipt_sha256 封存并反查清单，避免循环引用。制造包中的 manifest_sha256 指向源装配，manifest_file_sha256 对应制造清单文件字节。
