# 桥梁检查车 v3 仿真归档

这台工作站在 E 盘完成 ANSYS 求解。WLB 外置盘接到 F 盘时，程序会把符合条件的大型结果归档，核验成功后释放原盘对应的空间。原目录保留文件链接。**归档只有一份数据，仍需单独备份重要结果。**

## 新对话接手

从本机 `E:\反力架\反力架\三六重工v2` 打开项目。先看 [项目规则第 7 节](../../../AGENTS.md)，核对 `git status --short --branch`，确认工作的分支和下列归档脚本都在。常用分支是 `feature-intelligent-design-v3`。其他副本、旧版程序或 Git 尚未包含的文件，需要单独核实。**规则写在项目里，程序按入口执行。** 无需复制上一轮对话。新开无关目录、自己启动 Workbench 或直接调用外部求解器，不会触发这里的代码。

从仓库根目录执行以下命令，先看 `runs` 默认求解目录、`archive` 归档目标、`wlb` 连接状态和 `pending` 待处理数。`minimum_mib` 与 `formats` 给出可归档的最低大小及文件类型。断盘仍可在 E 盘有足够空间时运行。断盘期间无法读取已迁到 WLB 的原始文件。

```powershell
$python = 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe'
& $python -I -B -S -X utf8 .\LlmWpfPrototype\Research\Storage\archive_results.py --status
```

## 查找、核验和补归档

1. 双击 `E:\ANSYS_APDL_Workspace\archive_state\查看仿真归档.lnk`，或在 v3 中依次进入“跨断面智能选型”“查看同桥实算”“ANSYS 复算”“归档记录”。独立入口使用 Debug 版的 `--archive-results` 参数，无需打开聊天服务。
2. 可搜索算例名、全路径、旧 C 盘路径、文件名或 SHA-256。空格可组合多个关键词，例如 `phase2 W01` 或 `疲劳文本`。列表的容量取自归档回执。部分 Windows 工具只显示链接自身的 0 字节。
3. 选中记录后，可复制下方的原路径、归档位置或校验值。“复制读取路径”会复制 E 盘路径。“打开算例目录”进入 E 盘的原始算例目录。部分旧版 Python 读取器直接接受含中文的 C 盘完整路径时会报文件头错误，可改用 E 盘路径，或在算例目录内按文件名读取。“核验原路径”会完整读取选中文件并比对 SHA-256，大文件可能需要等待。
4. 未接 WLB 时可以查本机记录。新的已登记结果先留在 E 盘。接回正确的 WLB 后点“刷新记录”和“补归档”。也可以在“ANSYS 复算”页直接补归档。按钮只重试已登记的待归档文件，不会重新求解、调用模型或扫描其他文件。
5. 如提示原文件改变、求解锁仍在或文件校验值异常，请先保留原目录和外置盘现状，检查该算例的求解日志、锁和回执。不要删除 `.wlb-original`、`.partial` 或手动修改索引。涉及中断的归档会在条件恢复后按同一回执重试。

## 位置和范围

| 内容 | 位置 |
| --- | --- |
| 常规运行目录 | `E:\ANSYS_APDL_Workspace\runs` |
| 研究检查 | `E:\ANSYS_APDL_Workspace\research_checks` |
| 登记整车复算 | `E:\Codex\ChatGPT\main-code-20261215\artifacts\host_design_20261217\v3_recheck` |
| 本机索引、队列、备用链接 | `E:\ANSYS_APDL_Workspace\archive_state` |
| 历史大文件 | `F:\ANSYS_Archive\History-20261217` |
| 新归档文件 | `F:\ANSYS_Archive\Auto` |
| 外置盘校验与路径记录 | `F:\ANSYS_Archive\_control` |

- v3 五域批处理、已登记整车复算、第五章参数化求解和局部载荷求解均已接入。第三章约束转换、扩展验证和云图批处理也接入了相同归档程序，存储流程按离线测试核验。没有扫描磁盘的后台任务。
- 从平台打开外部 ANSYS 启动器时，初始工作目录和临时目录在 `runs\manual_launcher` 的独立子目录中。外部界面仍允许自行更改设置，手工求解不会自动登记。通过平台查看旧云图时，遇到 `truss_case.lock` 或结果不可读会提示并停止，避免冲掉现有任务。
- 正常入口采用独立算例目录。新结果仅选择至少 16 MiB 且文件头符合对应 MAPDL 类型的 `.rst`、`.mode`、`.full`、`.esav`、`.emat` 和 `.r001`。11 份旧 APDL 疲劳文本只在历史迁移时逐一登记。普通文本、输入、命令流、日志、CSV、JSON、图片、数据库、模型、知识库和程序环境均不进入大文件归档。
- 每次先确认 E 盘和指定 WLB 卷的身份。归档使用唯一名称，校验文件标识、时间、长度和 SHA-256。程序在原目录重新打开文件并与本地数据对照，通过后才释放本地原件。预留链接使用 Windows 卷 ID，接入另一块 F 盘不会被当作已登记的 WLB。程序只在 WLB 按正确盘符接入时补存。
- 单独用第五章参数化脚本生成命令流或求解时，默认目录重名会自动使用新目录。显式传入 `--workdir` 时，请使用 E 盘新的算例目录。已有求解结果、恢复文件、指标表、审计记录或作业锁的目录会拒绝再次写入。更换作业名也无法隔离同目录中的 `metrics.csv` 和 `apdl_audit.json`。
- 已归档文件需要连接外置盘才能读。**不要在旧目录用相同作业名覆盖求解。** 外部工具通过原路径写入时可能直接改变归档内容。复算请新建算例。历史封存脚本中要求文件实体位于 E 盘的检查仍会拒绝文件链接，可通过归档记录独立核对路径和内容。原封存脚本和原回执保留。
- 可用空间、链接、校验值或在用状态异常时，先保留数据。求解日志不完整、未经支持的目录或结果签名不符时，文件留在原处，可能无法登记到队列。此时请检查程序提示和该次算例。归档状态不代表结构已经通过工程审查。

## 给新脚本接入归档

1. 先选用已有的求解入口。不要在旧目录重算或递归删除旧文件。使用默认的 `runs` 子目录，显式传入 `--workdir` 或 `JC_APDL_RUNS_ROOT` 时也要检查路径属于 `archive_results.py` 的 `ROOTS`。未登记目录不会自动归档。不得给原始 CAD、程序目录或整个盘符添加例外。
2. Python 脚本可参照 `ThesisExperiments/Ch3_ConstraintTransition/run_ch3_constraint_transition.py`，从本仓库导入 `solver_storage`。下面是五域批处理的接入位置。保留原先的求解、退出码、日志与指标检查，只有全部完成后才执行最后一行。

```python
from pathlib import Path
from solver_storage import new_batch_directory, solver_environment, archive_completed_results

folder = new_batch_directory(Path(r"E:\ANSYS_APDL_Workspace\runs\study"), "case_001")
env = solver_environment(folder)
# 在 folder 内生成命令流，使用 cwd=folder 和 env=env 求解，随后核对日志和指标。
receipt = archive_completed_results(folder, "truss_case", "batch")
```

3. C# 入口按 `ApdlBatchRunner` 设置本机工作目录与临时目录，核验成功后 `await SolverResultArchive.SubmitAsync(folder, job, kind)`。已登记整车复算由 `LocalMapdl` 核验回执并提交，单独运行底层 `recheck.py` 不能代替这个入口。
4. 核对作业名和结果类型。所有类型都要求作业锁已解除、求解日志含正常结束标识且无错误。新格式需要先添加专门的检查和测试，不可借用其他类型或伪造指标。

| 类型 | 作业名 | 归档前的依据 |
| --- | --- | --- |
| `batch` | `truss_case` | `metrics.csv` 和 `solver.out` |
| `paired` | `checkfe` | `v3_recheck` 下单次求解的 `checked.json`、12 个结果步、结果指纹和 `case.out` |
| `parametric` | 对应的作业名 | `apdl_audit.json`、`metrics.csv` 和 `作业名.out` |
| `footprint` | `foot` | `footprint.json` 的三个区域和 `foot.out` |
| `cad_case` | `checkfe` | 仅供已核验的研究目录适配，要求 `results.json`、`solve.json` 和 `case.out` |

`--submit` 返回的 `case_registered`、`case_archived`、`case_pending`、`case_unconfirmed` 仅统计本次提交的文件。普通提交可顺带补存一个旧文件，`archived` 包含此次补存，`pending` 是全部待归档数。没有符合条件的文件时，本次计数可为零。没有有效回执、提示 `unconfirmed` 或有未确认的文件时，先查该算例的路径、日志、文件头及真实队列。不要把“未登记”当成“已排队”，也不要为归档重跑求解。

第三章脚本保留历史模板的 SHA-256 约束，本次接入时的 v3 模板与其不同。模板校验失败应停止，不能为测归档而改哈希。重名时创建新目录，扩展验证可读取已完成的指标缓存。指标缓存命中不会补录旧目录。

## 新增或修改批处理后的离线检查

从仓库根目录运行。第一组检查归档、离线队列、路径和校验。第二组检查 `LlmWpfPrototype` 和 `ThesisExperiments` 中常见的 Python、C#、PowerShell 求解启动方式，并在独立临时目录模拟旧脚本的重名、断盘与失败。它们不启动求解器，不向生产队列或 WLB 写入测试结果。静态检查只能发现识别范围内的直接调用，外部工具或动态拼接的命令仍须逐个核对。真实运行后再查本次回执和“归档记录”。

```powershell
$python = 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe'
& $python -I -B -S -X utf8 .\Tests\PairedV3Checks\archive_checks.py
if ($LASTEXITCODE -ne 0) { throw '归档测试未通过' }
& $python -I -B -S -X utf8 .\Tests\PairedV3Checks\storage_entry_checks.py
if ($LASTEXITCODE -ne 0) { throw '求解入口检查未通过' }
```

## 本机维护

在仓库的 `LlmWpfPrototype\Research\Storage` 目录操作。上文的 `--status` 不读取外置盘的大型结果文件。`completed` 只统计新文件。历史批次另存于 `archive_state\history`。仅在 `reserve` 中对应扩展名的预留链接耗尽、且当前账户无法创建符号链接时，才需要在管理员 PowerShell 7.2 或更新版本中运行下面的命令。它只在 E 盘补充预留链接。随后可使用“补归档”。

```powershell
.\New-ArchiveLinkReserve.ps1 -Cases 256
```

普通账户无需为每次求解提升权限。不要手工重命名或删除 `archive_state\links` 中的预留链接。部分预留链接在使用前没有目标文件，属于正常现象。

