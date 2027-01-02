# V5.2 六桥盲测与同桥四意图比较（在线模型）

mode: live · mock_llm: false · model: gpt-6-astra  
calls_used: 30 / 210 · http_attempts: 30  
ledger_sha256: 1c5ee957344b8682199e96f1e0890c8d6612d59b6a78bff6463d6270e38d6afe（按意图名汇总四份决策账本链尾）

六座桥与原十五桥、四座开发桥分别按桥号、跨度、包络和去名几何校验。每次独立重建四座开发桥的先验，资格解与搜索使用不同物理账本。固定规则每桥运行一次，同桥不同权重仅重新计分。

协同组外环使用在线模型提案。各有效观测来自本地物理计算。18 套规范按可核验项目裁决，缺证条款保留未核验，CAD 仅检查编译及装配中间表示。全部决策冻结后另行复算入选方案在给定车位的各静力工况受载净距，未做行走扫掠。全部结果保持 engineering_release=false。

|桥号|算法|意图|硬门槛|质量 kg|费用 元|工时 h|安全储备|净空余量 mm|综合效用|
|---|---|---|---|---:|---:|---:|---:|---:|---:|
|V52-BLIND01|Strong_Rule|balanced|通过|8845.16|243624.71|464.90|0.18760|108.91|-0.038729|
|V52-BLIND01|V52_NeuroSymbolic_Collab|balanced|通过|8943.40|244049.74|430.95|0.02631|108.89|-0.019588|
|V52-BLIND02|Strong_Rule|balanced|通过|9635.91|252526.17|478.62|0.12503|132.00|-0.690447|
|V52-BLIND02|V52_NeuroSymbolic_Collab|balanced|通过|10622.19|257767.61|445.53|0.17870|132.00|-0.689852|
|V52-BLIND03|Strong_Rule|balanced|通过|11190.54|289342.88|533.34|0.23395|132.00|-0.851550|
|V52-BLIND03|V52_NeuroSymbolic_Collab|balanced|未通过|—|—|—|—|—|—|
|V52-BLIND04|Strong_Rule|balanced|通过|13764.40|300019.94|575.75|0.13508|110.00|-0.150775|
|V52-BLIND04|V52_NeuroSymbolic_Collab|balanced|通过|18374.94|328829.70|550.76|0.00257|110.00|-0.031662|
|V52-BLIND05|Strong_Rule|balanced|通过|12712.67|279813.92|534.57|0.05845|132.00|-0.846420|
|V52-BLIND05|V52_NeuroSymbolic_Collab|balanced|未通过|—|—|—|—|—|—|
|V52-BLIND06|Strong_Rule|balanced|通过|16773.44|350756.32|652.00|0.13718|45.80|-0.176187|
|V52-BLIND06|V52_NeuroSymbolic_Collab|balanced|通过|17327.22|414688.92|641.08|0.52416|31.66|-0.163152|
|V52-BLIND03|V52_NeuroSymbolic_Collab|lightweight|通过|12327.63|294698.26|552.27|0.23638|132.00|-0.100162|
|V52-BLIND03|V52_NeuroSymbolic_Collab|economy_efficiency|通过|11395.69|311671.13|568.01|0.06889|132.00|-0.106855|
|V52-BLIND03|V52_NeuroSymbolic_Collab|high_wind_reserve|通过|15194.62|307534.12|543.50|0.14306|182.00|-1.170085|

## 入选方案受载净距复核

|桥号|算法|意图|静力工况数|障碍数|最小受载净距下界 mm|结论|
|---|---|---|---:|---:|---:|---|
|V52-BLIND01|Strong_Rule|balanced|216|0|—|无障碍物|
|V52-BLIND01|V52_NeuroSymbolic_Collab|balanced|216|0|—|无障碍物|
|V52-BLIND02|Strong_Rule|balanced|216|1|180.26|通过|
|V52-BLIND02|V52_NeuroSymbolic_Collab|balanced|216|1|180.09|通过|
|V52-BLIND03|Strong_Rule|balanced|216|2|173.38|通过|
|V52-BLIND04|Strong_Rule|balanced|216|0|—|无障碍物|
|V52-BLIND04|V52_NeuroSymbolic_Collab|balanced|216|0|—|无障碍物|
|V52-BLIND05|Strong_Rule|balanced|216|1|170.05|通过|
|V52-BLIND06|Strong_Rule|balanced|216|0|—|无障碍物|
|V52-BLIND06|V52_NeuroSymbolic_Collab|balanced|216|0|—|无障碍物|
|V52-BLIND03|V52_NeuroSymbolic_Collab|lightweight|216|2|175.02|通过|
|V52-BLIND03|V52_NeuroSymbolic_Collab|economy_efficiency|216|2|177.28|通过|
|V52-BLIND03|V52_NeuroSymbolic_Collab|high_wind_reserve|216|2|227.72|通过|

## V52-BLIND03 的交叉计分

每行使用同一权重重新评价各列的实测结果，综合效用越低越好。缺测不计胜出。

|权重|lightweight|economy_efficiency|high_wind_reserve|balanced|Strong_Rule|
|---|---:|---:|---:|---:|---:|
|lightweight|-0.100162|-0.146952|0.088226|—|-0.186026|
|economy_efficiency|-0.153579|-0.106855|-0.154572|—|-0.182677|
|high_wind_reserve|-1.199029|-1.064381|-1.170085|—|-1.203951|
|balanced|-0.818652|-0.784856|-0.905819|—|-0.851550|
