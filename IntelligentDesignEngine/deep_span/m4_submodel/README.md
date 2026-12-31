# V4 局部壳模型、焊接热点与拼接法兰筛查

本包只生成参考筛查结果。所有整车、局部模型、疲劳结果和证据包均保留 `engineering_release=False`、`reference_screening_only=True`。没有实测循环谱时，每辆车每个节点只计算一次工作峰值与对应空载之间的往返。该损伤值不能解释为整车寿命。

## 操作入口

从仓库根目录运行。编译模式在内存中生成两车六份宏，核对 `docs/v4_flagships/` 中的台账和 M2 模型，无需 CAD 内核或求解器。第一条编译命令使用原代表站，第二条按工厂检查的控制站和预紧力编译。

```powershell
$py = 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe'
& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel --compile-only
& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel --compile-only --factory-governing --preload-n 155000 --np 2
```

可用 `--vehicle fish`、`--vehicle custom` 或完整设计编号只选一辆车。编译模式显式指定 `--output-dir` 时，会创建一个全新的 E 盘目录，写入宏和 `compiled.json`。其中 `analysis_run=false`。默认不写文件。

实算前按仓库的 [仿真归档说明](../../../LlmWpfPrototype/Research/Storage/README.md) 核对工作区和存储状态。实算入口检查 v180、WLB、待归档队列、原全局结果文件与哈希。每次只启动一个求解进程，使用两个 SMP 线程。已发布的同名目录受保护，复验直接使用下文的只读命令。

```powershell
& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel --run --factory-governing --preload-n 155000 --np 2 --output-dir docs/v4_flagships/submodel_v4
if ($LASTEXITCODE -eq 0) { & $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel.v41_factory --write }
```

- 运行目录位于 `E:\ANSYS_APDL_Workspace\runs\wave2_submodel_v4_<UTC时间>`。求解完成后逐项核查日志、节点、接触、预紧、六自由度位移、反力及独立 RST 应力，再按 `parametric` 类型提交归档。
- 报告默认直接发布到 `docs/v4_flagships/submodel_v4/`。`--output-dir` 指定新的 E 盘目录。历史树 `docs/l4_wave2/` 禁止写入。
- `--run --resume <原运行目录>` 复核已完成的作业，跳过已存在的求解，补齐缺少的作业。恢复时保持车辆、谱、预紧力和 FAT 参数一致。若 WLB 有待归档项，先接回指定卷并补归档。保留日志不完整、未登记或验证失败的现场供排查。
- `--offline --output-dir <已发布的本次目录>` 复验新版证据包。只传 `--offline` 会查找 `docs/l4_wave2/submodel_r2r3/` 下最新的历史封存批次。`--verify-sealed` 只核验第一版历史文件和诊断记录。
- 输出表 `m4_submodel_summary.csv` 给出各节点的控制路径及损伤。`m4_submodel_report.md` 包含各工况的循环、应力范围和螺栓响应。`m4_submodel_evidence.json` 记录输入、逐路径读数、求解诊断、RST 比对和归档回执。

### 只读复验

```powershell
& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel --verify-sealed
& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel --offline
& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel --offline --output-dir docs/v4_flagships/submodel_v4
& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel.v41_factory --verify
```

接好 WLB 且没有在跑的求解作业时，可另用 `& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel --verify-native` 重新读取 E 盘原路径上的每个 RST 和所有归档票据。该命令不启动求解，不提交归档。

工厂复验读取原规范合同、初始工厂检查与两车全局模型，调用 `extract_proof_inputs` 重算工况和连接内力，按原有字段核对每组螺栓、焊缝和支承反力。工厂检查固定单线程 BLAS，MAPDL 使用两个 SMP 线程。若浮点舍入使控制沉降标签改变，复验先调取该站两端逐工况内力。只有同一载荷工况下两个沉降位置均达到该分量峰值，差值不超过 1e−9 kN 或 1e−9 kN·m 时才保留封存标签。该检查不改变峰值或利用率。

`v41_factory --write` 还需接好 WLB。该命令从两份拼接 RST 抽取 PRETS179 控制节点的位移与锁定反力，和 BEAM188 轴力比对后封存。`--verify` 根据封存读数离线复算。各车按实算站点 ID 提交 `submodel_prying_evidence`。整车共用系数的假设单独存入 `vehicle_wide_sensitivity`，未实算站的原结论保留在 `after`。系数下限为 1。若带符号的名义拉力全部为负，局部工况不能证明受拉时的撬力放大。

## 同源范围

R1 的 `Level3Graph` 与 `reconstruct.py` 提供材料、零件、孔和真实切平面。按 V4.0 护栏版本在进程内重建封存整车，逐项核对 `docs/v4_flagships/` 中的几何和物理哈希、`*_occurrences.csv` 零件规格与体积、`*_mates_gaps.json` 端面、座板与螺栓配对。M2 文件保留旧配方标签，V4 清单和整车原生计算均须为 `v4prod`。实算只接受 `runs/v4_flagships` 下经哈希核验的全局解。以下尺寸单位为 mm。

| 车辆 | 根弦杆 RHS | 门架腿 RHS | 底板 | 斜撑 RHS | 代表性下弦对接站 X |
|---|---|---|---|---|---:|
| M1_L3_FISHBELLY_35_4M | 160×80×8 | 160×80×8 | 200×16×80 | 80×60×5 | 425.609756 |
| C02_DEEP_TWIN_OBS_38M | 160×80×8 | 160×80×8 | 200×16×80 | 80×60×5 | −5554.720280 |

- `w2_root` 含真实底板和立柱，立柱在第一道斜撑座下方截断。两车的 `diaphragm`、`doubler` 均为 0，实物清单也未列出门架内隔板或贴板。塔端螺栓处的背衬隔板属于另一节点。带补强的 R1 变型按实物行生成两块隔板、翼缘及两侧贴板，贴板按完全贴合的偏心组合截面处理，沿 1∶3 端坡分带取平均厚度。
- `w2_stay` 含相对门架腿轴线左右对称的 −X / +X 直斜撑和向负 Z 侧延伸的纵撑。A 撑两端接入弦杆与立柱，Z 撑在实际轴线法向截断。
- `w2_splice` 默认选择离原点最近的内部分段下弦法兰。两车此处均为 240×230×25 板。使用 `--factory-governing` 时从原工厂检查读取控制站，M1 为 P01083 下弦 290×230×20，C02 为 P00710 上弦 310×230×20。四个 Ø22 孔穿 M20，局部孔心为 `(dy,dz)=(±60,±80)` 的四种组合。每侧两块 PL10 三角肋，贴弦边长 75。物流优化建议站不改变实物位置。V4 两车的 DFM 记录均通过。
- 壳模型用中面和共节点表达相交部位，管角为直边交线，未建实体焊缝或螺纹。底板周边和立柱有施焊空间的两侧使用斜坡喉部壳。名义焊脚按薄壁厚度的 0.8 倍估计，最小 3 mm 且不超过薄壁厚度。实际焊脚、坡口、圆角、热影响区及网格收敛仍需核实。

## 对接面与载荷步

左右法兰各自保留独立节点，板外法向相反。内侧 BOT 面分别生成 TARGE170 和 CONTA174，考虑壳厚。接触采用增广拉格朗日法，摩擦系数 0.30。每根 BEAM188 螺杆单独在中点用 PSMESH 切分，建立 PRETS179。外侧八片 Ø22 至 Ø37 环带各以独立导引节点和分布式 MPC 传力。Ø37 仅为假设的承压范围，未把垫圈计入实物清单。

1. 全部切口保持零位移，逐渐施加每栓预紧力。默认筛查假设为 110 kN，工厂控制站使用 `--preload-n 155000` 与原回执核对。需复核螺栓等级、有效应力面积、拧紧工艺及预紧损失。
2. 锁定预紧伸长，加载峰值边界位移。
3. 保持锁定，回到同一环境、支撑及沉降条件的空载边界。根部和斜撑无预紧步，直接求峰值和空载。

法兰采用 `NLGEOM,OFF` 小变形假设，接触非线性使用自动子步、非对称完全牛顿迭代和线搜索。按 `SET,n,LAST` 对照步末时间、实际轴力、接触压力、穿透和张开。预紧读数允许 ±2% 偏差，最大穿透筛查阈值为 0.01 mm，力和力矩残差均须小于 1%。这些是本包的数值检查，不能代替设计验收。PRETS179 的加载方向固定，较大螺栓转角须另行评估。锁定后轴力增量同时含直接拉力和可能的撬力效应，单凭增量无法分离撬力。单次加载卸载也不能证明摩擦滞回已经稳定。

## 焊趾应力与循环谱

每个外载状态在弦杆两端的冠面、四角相邻两壁和关键焊趾独立读回。根部、斜撑、法兰依次有 20、27、20 条路径。每条路径沿所属壁面在 0.4t、0.9t、1.0t、1.4t 设置真实节点，通过指定面上的应力张量投影得到带符号法向应力。共用角点的相邻面分别计算。底壁等延伸路径提供对照筛查，不能自动认定为独立焊接细节。单元等效应力峰值另作奇异性排查。

- 线性外推为 `1.67σ₀.₄ − 0.67σ₁.₀`。默认使用二次外推 `2.52σ₀.₄ − 2.24σ₀.₉ + 0.72σ₁.₄`。在同一条路径上分别外推两状态，再取差的绝对值。全压循环同样采用全范围。
- 采用 [IIW Hobbacher 第二版](https://link.springer.com/book/10.1007/978-3-319-23757-2) 焊态钢结构热点应力参考曲线。暂选 FAT 90，可用 `--fat-class 100` 选择经确认的其他细节。以焊趾所在壁板的 t 计算 `FAT_eff = FAT × (25 / max(25,t))^k`，默认 k = 0.30。薄板不提高 FAT。基准为 2×10⁶ 次，拐点 10⁷ 次，两段斜率 3、5，变幅谱低应力区继续累计。
- 对每条路径分别计算 `D = Σ nᵢ/Nᵢ`，按同一条双斜率曲线反算总循环数及 2×10⁶ 次的等效应力范围，最后按 D 选控制路径。零范围贡献零损伤。这里未引入载荷次序、焊根、螺纹、多轴或低周疲劳模型。
- 焊接部位全应力范围口径参照 [GB 50017—2017 第 16 章](https://gf.cabr-fire.com/article-34694.htm)。GB 名义应力分类、容许值以及 [GB/T 3811](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=4F6CEE797EBFF2A3E3B96DC198AE18DA) 的工作级别需另行核定。Modified Goodman 仅在另行传入非焊接母材应力时作为附表，绝不参与焊趾控制路径、等效范围或损伤计算。

### 可选工作谱

向编译或实算命令追加 `--cycles full_load=12000 half_load=20000 eccentric=1500 braking=500` 即会按两车、三个节点和四种工况生成 24 个独立作业。此处数字仅用于演示，须由使用方替换。工况各自从匹配空载出发，每行均表示完整循环次数。

| 名称 | 全局边界来源 |
|---|---|
| working_peak | 最大工作名义应力对应的配对状态，排除停放与试验载荷。只能单独使用 |
| full_load | RATED 及其基线 |
| half_load | 对线性全局 RATED 与基线之间的增量取 50%，局部接触仍独立求解 |
| eccentric | PATCH 及其基线 |
| braking / braking_negative | BRAKE+1 / BRAKE−1 与各自的制动空载 |

### Python 接口

```python
from IntelligentDesignEngine.deep_span.m4_submodel import (
    WeldCycle, compile_flagships, evaluate_weld_fatigue, extract_flagship_joints,
)

root, stay, splice = extract_flagship_joints("fish")
jobs = compile_flagships("custom", spectrum={"full_load": 100, "braking": 10})
example = evaluate_weld_fatigue(
    [WeldCycle("full_load", 100, -210, -120), WeldCycle("braking", 10, 50, -30)],
    thickness_mm=10, fat_class_mpa=90, spectrum_assumption="合成数据，仅演示计算接口",
)
```

命令核查依据为本机 Release 18.0 的 Commands Reference（PSMESH、SLOAD、ESURF）、Element Reference（SHELL181、CONTA174、TARGE170、BEAM188、PRETS179）和 Programmer’s Reference 中的结果文件说明。离线编译、历史结果读回与新模型的真机验证分开记录。
