# 证据索引与复核方法

engineering_release: false　·　mm-N-MPa-tonne-s

## 原生执行记录

批处理使用 ANSYS 18.0，单路 SMP，每作业 2 线程。首次启动时间 2027-01-02T04:15:32.554295+00:00，末次退出时间 2027-01-02T07:48:52.821990+00:00，各作业墙钟时间合计 3.1678 h。每次启动前检查独占状态和 WLB，退出后完成结果与警告核验、登记与读回才允许下一个作业启动。

启动器和负责计算的工作进程均按同一作业记录。时间边界来自提交与退出记录，进程采样还核对独立求解数和父子关系。采样的最低可用内存只代表采样时刻，不等同于进程累计分配量。TEMP、TMP、TMPDIR、ANSYS_TMP 和 ANSYS_SCRATCH 全部指向 E 盘。

|序号|作业及证据|静力状态或壳载荷步|退出码|错误|警告|最小可用 / MiB|秒|归档数|
|---:|---|---:|---:|---:|---:|---:|---:|---:|
|1|[v5_b12_A](../buckling_attribution/v5_b12_A/evidence.json)|216|0|0|0|2700|221.01|4|
|2|[v5_b12_B](../buckling_attribution/v5_b12_B/evidence.json)|216|0|0|0|2392|214.96|4|
|3|[v5_b12_A_direct](../buckling_attribution/v5_b12_A_direct/evidence.json)|216|0|0|219|2416|200.68|4|
|4|[v5_b12_B_direct](../buckling_attribution/v5_b12_B_direct/evidence.json)|216|0|0|219|2536|197.36|4|
|5|[v5_b12_shear](../buckling_attribution/v5_b12_shear/evidence.json)|216|0|0|219|2569|198.48|4|
|6|[v5_b12_linear](../buckling_attribution/v5_b12_linear/evidence.json)|216|0|0|0|2443|156.60|1|
|7|[v5_n05_A](../buckling_attribution/v5_n05_A/evidence.json)|132|0|0|0|2733|121.14|4|
|8|[v5_n05_B](../buckling_attribution/v5_n05_B/evidence.json)|132|0|0|0|2694|118.17|4|
|9|[v5_n05_A_direct](../buckling_attribution/v5_n05_A_direct/evidence.json)|132|0|0|0|2750|116.02|4|
|10|[v5_n05_B_direct](../buckling_attribution/v5_n05_B_direct/evidence.json)|132|0|0|0|2393|120.62|4|
|11|[v5_n05_shear](../buckling_attribution/v5_n05_shear/evidence.json)|132|0|0|0|2634|120.62|4|
|12|[v5_n05_linear](../buckling_attribution/v5_n05_linear/evidence.json)|132|0|0|0|2724|92.81|1|
|13|[v52_p01065_working_base](../m1_nlgeom_unified/v52_p01065_working_base/evidence.json)|3|0|0|1|1707|801.83|4|
|14|[v52_p01065_proof105_base](../m1_nlgeom_unified/v52_p01065_proof105_base/evidence.json)|3|0|0|1|2277|753.58|4|
|15|[v52_p01083_working_base](../m1_nlgeom_unified/v52_p01083_working_base/evidence.json)|3|0|0|1|2279|825.70|4|
|16|[v52_p01083_proof105_base](../m1_nlgeom_unified/v52_p01083_proof105_base/evidence.json)|3|0|0|1|1860|812.43|4|
|17|[v52_p01101_working_base](../m1_nlgeom_unified/v52_p01101_working_base/evidence.json)|3|0|0|1|2402|725.22|4|
|18|[v52_p01101_proof105_base](../m1_nlgeom_unified/v52_p01101_proof105_base/evidence.json)|3|0|0|1|2029|757.63|4|
|19|[v52_p01047_proof105_base](../m1_nlgeom_unified/v52_p01047_proof105_base/evidence.json)|3|0|0|1|1907|810.44|4|
|20|[v52_p01047_proof105_fine](../m1_nlgeom_unified/v52_p01047_proof105_fine/evidence.json)|3|0|0|1|1552|2184.45|4|
|21|[v52_p01047_proof105_minus10](../m1_nlgeom_unified/v52_p01047_proof105_minus10/evidence.json)|3|0|0|1|3550|747.48|4|
|22|[v52_p01047_proof105_plus10](../m1_nlgeom_unified/v52_p01047_proof105_plus10/evidence.json)|3|0|0|1|3105|749.42|4|
|23|[V5-B08](../non_uniform_native/V5-B08/evidence.json)|216|0|0|0|4186|186.78|4|
|24|[V5-B07](../non_uniform_native/V5-B07/evidence.json)|216|0|0|219|3981|170.81|2|

个别作业最后一次轮询发生在启动器退出附近，父进程查询已失效。此前采样已确认同一工作进程 PID，末次没有新增求解 PID，退出后再次确认无残留。对应作业为 v5_b12_B_direct。

[完整台账](../job_ledger.csv) · [逐次采样](process_samples.csv) · [执行汇总](execution.json) · [WLB 登记](../wlb_receipts.csv)

## 警告逐条复核

按每份 .err 和 .out 的出现顺序匹配消息、CPU 时间与时钟，复核求解器终止汇总。记录原始 .err 摘要和 LF 文本摘要。矩阵警告另从 .out 回查系数极值与单元号，按静力、模态预应力及对应屈曲预应力分析块定位，再从 RST 核对单元类型。

|作业|矩阵系数比范围|最大值 / 最小值的单元类型|静力批次|模态预应力|屈曲预应力|其他|
|---|---:|---|---:|---:|---:|---:|
|v5_b12_A_direct|1.151377e+08 至 1.151377e+08|BEAM188 / COMBIN14|1|2|216|0|
|v5_b12_B_direct|1.150834e+08 至 1.150834e+08|BEAM188 / COMBIN14|1|2|216|0|
|v5_b12_shear|1.141028e+08 至 1.141028e+08|BEAM188 / COMBIN14|1|2|216|0|
|V5-B07|1.468955e+08 至 1.468955e+08|BEAM188 / COMBIN14|1|2|216|0|

系数比大于 10⁸ 的提示共 876 条。该比值反映已报告的单元最大矩阵系数跨度，不能当作线性系统条件数。静力支承平衡、约束反力、弹簧力、模态约束、屈曲根回读与等效串联支承对照是分别核对的依据。保留警告，不据此保证任意参数变化下的数值精度。

本轮 PRETS179 保持初始方向的警告共 10 条。逐作业核对三步结果、四根正轴力、接触压力与穿透、锁定伸长和切口向量。该方向约定限制大转动情形的外推。旧七站有 14 条同类记录，单独核对其封存文件。

[本轮逐条记录](../warning_review.csv) · [旧七站记录](../m1_nlgeom_unified/archived_warning_review.csv)

## 命令流与后处理

1. 全组预检以 mechanics_audit 导出 24 份输入。对 A 组按原字节求解，使用 reduce_buckling_results 和 decompose_buckling。C 组先比对材料门禁和图指针，再加入同一套平衡、根值和模态输出。预检与实际执行分别记录。
2. 整车命令流以纯文本分段封存。每案的 load_blocks.json 保存完全相同的连续 F 指令块，键为该块 ASCII 字节的 SHA-256。每份 executed_deck.json 按 parts 顺序记录固定文本或块键。顺序拼接即可逐字节还原。两份 preflight_deck.json 使用相同方法。下方示例仅读取、还原并核验输入。

```python
from pathlib import Path
from hashlib import sha256
import json
for f in Path(".").glob("*/*/*_deck.json"):
    doc = json.loads(f.read_bytes())
    table = json.loads((f.parents[1] / doc["blocks_file"]).read_bytes())["loads"]
    text = "".join(t["text"] if "text" in t else table[t["concentrated_load_block"]] for t in doc["parts"])
    raw = text.encode("ascii")
    assert len(raw) == doc["bytes"] and sha256(raw).hexdigest() == doc["sha256"]
```

3. B 组原始输入含两行执行目录注释。交付的 .mac 仅去掉这两行，其他逐行比对，原件与去路径副本各有摘要。诊断使用 diagnose_moment_exports，工厂计算调用 run_factory_checks 和 validate_factory_checks。旧七站只读复核原始证据、输入、错误文件、结果及回执。
4. D 组读取静力 RST 中全部物理节点的三向平移和转角，按同名荷载传给 deformed_obstacle。保留各状态的六自由度场哈希和节点极值。大型求解结果由 WLB 回执关联，求解输出摘录仅保留验证所需行。

静力位移单位为 mm，力和力矩以 N、N·mm 计。表中 kN、kg 是对原生 N、tonne 的显式换算，频率以 Hz 计。屈曲振型的幅值受归一化约定影响，不能当作实际静力挠度。

[输入对照表](input_index.csv) · [源码与引用记录摘要](source_digests.json) · [保护项复核](protected_inputs.json) · [离线检查](offline_checks.json)

## 独立完整性复核

在本次交付根目录读取 SHA256SUMS_LF。每行是 64 位小写十六进制摘要、两个空格和包内相对路径。清单不含自身，文件名按字典序排列。下列检查同时覆盖缺失、多出、重复、换行差异与内容差异。

```python
from pathlib import Path
from hashlib import sha256
root = Path(".")
manifest = root / "SHA256SUMS_LF"
def row(path):
    raw = path.read_bytes()
    raw.decode("utf-8")
    assert raw.endswith(b"\n") and b"\r" not in raw
    return sha256(raw).hexdigest() + "  " + path.as_posix() + "\n"
files = sorted((p for p in root.rglob("*") if p.is_file() and p != manifest), key=Path.as_posix)
assert manifest.read_bytes() == "".join(map(row, files)).encode("utf-8")
print(len(files), "PASS")
```

[回到总报告](../stage3a_v52_native_cae_report.md)
