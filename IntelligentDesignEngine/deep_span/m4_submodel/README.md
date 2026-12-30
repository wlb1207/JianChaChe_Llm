# R2-R3 局部壳模型与焊接热点疲劳筛查

本包只生成参考筛查结果。所有整车、局部模型、疲劳结果和证据包均保留 `engineering_release=False`、`reference_screening_only=True`。没有实测循环谱时，每辆车每个节点只计算一次工作峰值与对应空载之间的往返。该损伤值不能解释为整车寿命。

## 操作入口

从仓库根目录运行。编译模式在内存中生成两车六份宏，读取 R2-R2 已保存的台账和 M2 模型，无需 CAD 内核或求解器。

```powershell
& 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe' -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel --compile-only
```

可用 `--vehicle fish`、`--vehicle custom` 或完整设计编号只选一辆车。编译模式显式指定 `--output-dir` 时，会创建一个全新的 E 盘目录，写入宏和 `compiled.json`。其中 `analysis_run=false`。默认不写文件。

**仅供协调者合入主仓后运行**。先按仓库的 [仿真归档说明](../../../LlmWpfPrototype/Research/Storage/README.md) 核对工作区和存储状态。下列命令检查 v180、WLB、待归档队列、原全局结果文件与哈希。每次只启动一个求解进程，使用两个线程。

```powershell
& 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe' -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel --run
```

- 运行目录位于 `E:\ANSYS_APDL_Workspace\runs\wave2_submodel_r2r3_<UTC时间>`。求解完成后逐项核查日志、节点、接触、预紧、六自由度位移、反力及独立 RST 应力，再按 `parametric` 类型提交归档。
- 报告默认发布到 `docs/l4_wave2/submodel_r2r3/<本次运行目录名>/`。用 `--output-dir` 可指定其他 E 盘发布根目录。程序拒绝封存树 `docs/l4_wave2/submodel/` 和已有的同名发布目录。
- `--run --resume <原运行目录>` 复核已完成的作业，跳过已存在的求解，补齐缺少的作业。恢复时保持车辆、谱、预紧力和 FAT 参数一致。若 WLB 有待归档项，先接回指定卷并补归档。保留日志不完整、未登记或验证失败的现场供排查。
- `--offline --output-dir <已发布的本次目录>` 复验新版证据包。只传 `--offline` 会查找默认根目录下最新的已封存批次。`--verify-sealed` 只核验旧版历史文件和诊断记录。
- 输出表 `m4_submodel_summary.csv` 给出各节点的控制路径及损伤。`m4_submodel_report.md` 包含各工况的循环、应力范围和螺栓响应。`m4_submodel_evidence.json` 记录输入、逐路径读数、求解诊断、RST 比对和归档回执。

## 同源范围

R1 的 `Level3Graph` 与 `reconstruct.py` 提供材料、零件、孔和真实切平面。由 R2 专用配方重建整车，逐项核对 `docs/l4_wave2/r2_flagships/` 中几何和物理哈希、`*_occurrences.csv` 零件规格与体积、`*_mates_gaps.json` 端面、座板与螺栓配对。下表尺寸单位均为 mm。

| 车辆 | 根弦杆 RHS | 门架腿 RHS | 底板 | 斜撑 RHS | 代表性下弦对接站 X |
|---|---|---|---|---|---:|
| M1_L3_FISHBELLY_35_4M | 160×80×10 | 120×80×8 | 160×16×80 | 100×70×8 | 425.609756 |
| C02_DEEP_TWIN_OBS_38M | 160×80×10 | 140×80×10 | 180×16×80 | 79×59×5 | −5554.720280 |

- `w2_root` 含真实底板和立柱，立柱在第一道斜撑座下方截断。两车的 `diaphragm`、`doubler` 均为 0，实物清单也未列出门架内隔板或贴板。塔端螺栓处的背衬隔板属于另一节点。带补强的 R1 变型按实物行生成两块隔板、翼缘及两侧贴板，贴板按完全贴合的偏心组合截面处理，沿 1∶3 端坡分带取平均厚度。
- `w2_stay` 含相对门架腿轴线左右对称的 −X / +X 直斜撑和向负 Z 侧延伸的纵撑。A 撑两端接入弦杆与立柱，Z 撑在实际轴线法向截断。
- `w2_splice` 选择离原点最近的内部分段下弦法兰。两车此处均为 240×230×25 板，四个 Ø22 孔穿 M20，局部孔心为 `(dy,dz)=(±60,±80)` 的四种组合。每侧两块 PL10 三角肋，贴弦边长 75。其他站可通过 `extract_innovative_joints(..., splice_x_mm=..., parts=...)` 提取 20 mm 板和倾斜弦杆。物流优化建议站不改变实物位置。两车的原始 DFM 焊接可达性审查均未通过。
- 壳模型用中面和共节点表达相交部位，管角为直边交线，未建实体焊缝或螺纹。底板周边和立柱有施焊空间的两侧使用斜坡喉部壳。名义焊脚按薄壁厚度的 0.8 倍估计，最小 3 mm 且不超过薄壁厚度。实际焊脚、坡口、圆角、热影响区及网格收敛仍需核实。

## 对接面与载荷步

左右法兰各自保留独立节点，板外法向相反。内侧 BOT 面分别生成 TARGE170 和 CONTA174，考虑壳厚，法向采用拉格朗日乘子、切向采用罚函数，摩擦系数 0.30。每根 BEAM188 螺杆单独在中点用 PSMESH 切分，建立 PRETS179。外侧八片 Ø22 至 Ø37 环带各以独立导引节点和分布式 MPC 传力。Ø37 仅为假设的承压范围，未把垫圈计入实物清单。

1. 全部切口保持零位移，逐渐施加每栓 110 kN 预紧力。该值为可通过 `--preload-n` 调整的筛查假设。需复核螺栓等级、有效应力面积、拧紧工艺及预紧损失。
2. 锁定预紧伸长，加载峰值边界位移。
3. 保持锁定，回到同一环境、支撑及沉降条件的空载边界。根部和斜撑无预紧步，直接求峰值和空载。

法兰开启 `NLGEOM,ON`，自动子步配合完全牛顿迭代和线搜索。按 `SET,n,LAST` 对照步末时间、实际轴力、接触压力、穿透和张开。预紧读数允许 ±2% 偏差，最大穿透筛查阈值为 0.01 mm，力和力矩残差均须小于 1%。这些是本包的数值检查，不能代替设计验收。PRETS179 的加载方向固定，较大螺栓转角须另行评估。锁定后轴力增量同时含直接拉力和可能的撬力效应，单凭增量无法分离撬力。单次加载卸载也不能证明摩擦滞回已经稳定。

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
