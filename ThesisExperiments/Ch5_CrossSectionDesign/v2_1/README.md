# v2.1 载荷/质量契约与离线评分修订

这是明确选择的新版本。上级目录封存的v2代码、协议、逐题结果与报告均保持原样；不会猴补在线模型、改动WPF入口或重新运行ANSYS/CAD。

## 调用修复后的需求处理

```python
from v2_1.requirement_contract import normalize_requirement
audit = normalize_requirement(raw_model_reply, user_text, previous_state)
requirement = audit["requirement"]
# 在进一步设计前检查blocking_issues；保留physical_quantities/provenance。
```

`rated_load_kn`只表示额定载荷。质量上限仍兼容旧的`soft_mass_cap_kg`字段名，但实际软/硬性质由`soft_mass_waivable`及canonical的`hard_mass_cap_kg`/`preferred_mass_cap_kg`明确表达。`actual_self_mass_kg`与上限分开。总重是否包含载荷、行走和其他部件必须另行确认，不能直接把总重上限等同APDL模型质量上限。

## 测试与回放

在上级`Ch5_CrossSectionDesign`目录执行：

```powershell
E:\python3.12.0\python.exe -X utf8 -m unittest discover -s v2_1 -p test_revision.py -v
E:\python3.12.0\python.exe -X utf8 v2_1\replay_saved_parser.py --output <全新的结果目录>
```

回放只读保存的三模型原始回复，并重建共同后处理前的规则输出。它先验证规则旧入口24/24与原结果逐字段相等，再按新处理/评分运行。输出目录已存在时拒绝覆盖；旧结果另存字节副本及前后哈希。

## 评分约定

- 主指标：全部14个指定字段正确、几何签名一致、无契约阻断问题。
- 分别输出原始回复全字段、处理后全字段、几何签名；不让几何一致掩盖载荷错误。
- 去除`hard_locks`标签后的可执行字段匹配仅为明确标注的次指标，保留全字段成绩。
- CAD/CAE端到端验收标记`NOT_EVALUATED`。A/B不合并成34个完整工程任务。
- B组只对保存轨迹进行证据重评，不运行FEA；运行判定不读取答案标签。无完备证书时不能把预算内未找到判成已证明无解。
- 本批是旧任务上的事后修订/回归；不称为v2.1独立盲测，不新增显著性主张。原图几何校准、强规则基线和新留出任务仍属后续工作。
