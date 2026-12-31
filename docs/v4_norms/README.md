# 检查车规范索引、离线检索与设计审计

**本版供研究筛查，永久保持 `engineering_release: false`。** 索引冻结于 2026-12-30。`PASS` 只说明请求未触发仲裁冲突或所报参数通过了适用检查。实桥尺寸、现场风况、结构承载力、型式试验和工程签署均需独立证据。

[18 套清单与摘要](v4_18_standards_catalog.json) · [整车合成样例](example_design.json) · [正版原文接入说明](../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/_pdfs/README.md)

[离线检索和限值仲裁基准报告](v4_rag_benchmark_report.md) · [逐题排名与冲突记录](v4_rag_benchmark_results.json) · [螺栓群与 SHELL181 复核输入](../../IntelligentDesignEngine/deep_span/l4_delivery/V4_REVIEW.md)

## 使用方式

在仓库根目录调用。输入支持冻结的蛇形命名 JSON 对象，以及同名 Python 关键字参数。`to_dict()` 返回可独立修改的副本，`to_json()` 返回一个对象的规范 JSON 字符串。

```python
from pathlib import Path
import json
from IntelligentDesignEngine.deep_span.v4_norms import (
    OfflineRAG, adjudicate_normative_contract, audit_design_against_contract,
    load_registry, verify_contract,
)

registry = load_registry()
hits = OfflineRAG(registry).search("JT/T 1430—2022 A.4.4", top_k=3)
assert hits[0]["rule_id"] == "JT1430-EXT-STATIC"
contract = adjudicate_normative_contract({
    "span_m": 35.4, "rail_count": 3, "work_wind_m_s": 13.8, "park_wind_m_s": 30.0,
    "corrosion_env": "inland", "headroom_mm": 2180.0,
    "owner_overrides": {"guard_height_mm": 1300},
    "query": "护栏高度 防脱轨 1.5倍静载 10.9S高强螺栓",
    "engineering_release": False,
}, registry=registry)
assert verify_contract(contract.to_dict())
design = json.loads(Path("docs/v4_norms/example_design.json").read_bytes())
report = audit_design_against_contract(design, contract)
assert report["overall_pass"] and not report["engineering_release"]
```

复用同一个 `OfflineRAG` 可避免重复建索引。检索先归一化全半角、连接号、乘号和大小写，再按词项、中文二元及三元片段进行 BM25F 排序。结构化字段分别计权。指定标准号时限定标准，指定年份时还须匹配版本。查询未收录的版本不会回退到其他年代。复合包内按子标准返回命中。命中仅供追溯，改变查询不会改变主控限值。

常规导入会经过现有 `deep_span` 父包的数值模块初始化。纯标准库进程可以从根目录指定两个导入路径，避开父包初始化。以下命令禁用站点包和字节码写入。

```powershell
& 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe' -B -I -S -X utf8 -c "import sys; sys.path[:0]=['.', 'IntelligentDesignEngine/deep_span']; from v4_norms import search_rules; print(search_rules('防脱轨', 1))"
```

## 18 套的统计口径

原库 272 条记录覆盖六个存储区，其中 54 条是标准规则。检索器仅把标准规则与新增内容合并。其他 218 条记录保留在 `registry.knowledge`，不会混入规范命中。清单中的 `rule_count` 计算原文件的规则，`indexed_rule_count` 另计附属于本包的扩展。扩展有独立 ID 和 SHA-256，仍沿用原包 ID。目录中多份标准合成一套时，`standards` 提供各自的编号、实施日期和官方链接。

| 基线包 | 原规则 | 扩展 | 增量包 | 新规则 |
| --- | ---: | ---: | --- | ---: |
| GB 4053.2—2009 | 3 | 0 | GB 4053.1—2009 | 4 |
| GB 50017—2017 | 10 | 2 | GB 4053.3—2009 | 2 |
| GB 50429—2007 | 4 | 0 | GB 1589—2016 | 1 |
| GB 50661—2011 | 4 | 2 | JTG D81、JT/T 646.1、.2、.4 | 4 |
| GB/T 1591—2018 | 3 | 0 | GB/T 1231、3632、3098.1、3098.6 | 5 |
| GB/T 3811—2008 | 16 | 0 | GB/T 11263、6892、3618、YB/T 4001.1 | 4 |
| GB/T 6728—2025 | 4 | 0 | JT/T 722、GB/T 1804、19804 | 3 |
| GB/T 制图规范组合包 | 4 | 0 | JTG D60、JTG/T 3360-01 | 3 |
| JT/T 1430—2022 | 6 | 13 | GB/T 5226.1、4208 | 2 |
| **合计** | **54** | **17** | **增量合计** | **28** |

合并后有 **99 条**。契约 `provenance_tiers` 按包计为 9 和 9，按可检索规则计为 71 和 28。

- `VERIFIED_FROM_LOCAL_PDF` 沿用冻结契约的等级名。当前实际核对的是 `KnowledgeBase/*/verified/` 中的已核验摘录和原始摘要。由 `evidence_rule_id` 定位原摘录。制图包包含图例和制图实践，不能将所有图例当作国家标准原文。
- `VERIFIED_PUBLIC_CATALOG` 证明题名和版本来源。目录主题不冒充细则号。工程数值沿用阶段 0 的 `public_engineering_limits`，需按所选产品、环境和真实工况复核。尤其要区分运输筛查外廓与整车道路许可、项目防腐膜厚与完整涂装体系、抗拔比值与锚固承载力计算。

### 版本复核

- [JT/T 1430—2022 行业目录](https://std.samr.gov.cn/hb/search/stdHBDetailed?id=E3D422193A516ACDE05397BE0A0A1120)列示 2022-09-09 实施。基线元数据据此填写，冻结示例中的 2022-07-01 留在清单差异记录。
- 阶段 0 的涂装公差组合字段保留原字符串。分项日期按 [GB/T 1804—2000 官方页](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=1BF8CFBC644315488F68433EEC2F9D58)记录为 2000-12-01。线性公差 m 和配套形位公差 K 分别追溯到 GB/T 1804 和 JT/T 1430 中引用的 GB/T 1184。
- [GB 4053 系列 2025 版](https://openstd.samr.gov.cn/bzgk/std/std_list?p.p1=0&p.p2=GB4053.&p.p90=circulation_date&p.p91=desc)自 2027-01-01 实施。[JT/T 722—2026](https://std.samr.gov.cn/hb/search/stdHBDetailed?id=608911B81333F1C1E06397BE0A0A2FB5)和 [GB/T 19804—2026](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=26D9676656F053E98B6ED1D257F7E268)分别自 2027-02-01 和 2027-04-01 实施。补充提醒 [GB 1589—2026](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=4D3012CFBFC22E978490A99C72BFCE77)自 2027-07-01 实施。到期需重新审核，运行时不会自动替换规则。
- [GB/T 1231—2024](https://std.samr.gov.cn/gb/search/gbDetailed?id=234D7936AA75E194E06397BE0A0AA0A9)于 2025-04-01 合并替代原四项连接副标准。[GB/T 11263—2024](https://std.samr.gov.cn/gb/search/gbDetailed?id=25940C3CEEF98A9AE06397BE0A0A525A)于 2025-05-01 替代 2017 版。
- JT/T 646.2—2025 涉及[材料与检测](https://std.samr.gov.cn/hb/search/stdHBDetailedCNF?id=3E9724FEC77A92D9E06397BE0A0A2E6B)。直立屏体及[全封闭声屏障](https://std.samr.gov.cn/hb/search/stdHBDetailedCNF?id=3E9724FEC77B92D9E06397BE0A0A2E6B)用实桥尺寸构造参考包络。桥面防撞墙和声屏障均为 `Ref_Only / BOM=Exclude`。

## 仲裁与输入约定

默认请求采用冻结示例的 35.4 m、3 轨、工作 13.8 m/s、驻车 30 m/s、内陆、净高 2180 mm。显式申报的尺寸不会自动裁剪。未提供净高时，默认值只在可行区间内取值。

### 腐蚀环境与项目干膜下限

命令行、契约和设计审计接受下列环境名称或 ISO 12944 等级，忽略首尾空白和大小写。表中膜厚沿用本项目 `V4-DFT` 的筛查值，具体涂层体系仍须按耐久性要求复核。

| 契约 `corrosion_env` | 其他环境名 | 可输入的等级 | 干膜下限 |
| --- | --- | --- | ---: |
| `inland` | 内陆、一般大气 | C2、C3 | 240 μm |
| `industrial` | 工业、工业大气 | C4 | 280 μm |
| `coastal` | 沿海、海洋 | C5、C5-M、C5-I、C5M、C5I、CX | 320 μm |

```powershell
python -B -m IntelligentDesignEngine.deep_span.m4_facade.cli adjudicate-norms --corrosion-env C4
```

```python
from IntelligentDesignEngine.deep_span.v4_norms import normalize_corrosion_env

profile = normalize_corrosion_env("c5-m")
assert profile == {
    "corrosion_env": "coastal", "iso_class": "C5-M", "dft_min_um": 320,
    "coating_standard": "JT/T 722—2023", "coating_spec": "JT/T 722—2023 / coastal DFT 320 um",
}
```

显式等级保存在 `request.iso_class` 并参与摘要和重放。只输入环境名时，辅助函数返回 `iso_class=None`，契约沿用旧请求字段和摘要。业主加严后的生效下限应读取 `governing_limits.coating_dft_um.governing_value`。辅助函数的 `dft_min_um` 仅提供环境基线。

### 层级提案

| 优先级 | 提案字段 | 等价层名 |
| --- | --- | --- |
| 1 | `owner_overrides` | `owner_contract` |
| 2 | `enterprise_overrides` | `enterprise_internal` |
| 3 | `national_overrides` | `national_standard` |
| 4 | `historical_overrides` | `historical_case` |

每层传入限值键到数值或布尔值的映射。以已封存下限、上限、固定值和必备功能为起点，依次处理历史、标准、企业、业主提案。相同数值按优先级定主控来源。下限只升、上限只降。护笼起设梯高越低越严。预拉力设计表值和标准孔选型按等值核对。涉及项目选型、风压、驻车风速、膜厚和安装净空的筛查基线归入企业层，并保留目录来源。

- 提案削弱生效限制时保留原值，写入 `CONFLICT_ILLEGAL_RELAXATION`。区间无交集写入 `CONFLICT_EMPTY_INTERVAL`。任一冲突均令状态变为 `CONFLICT_BLOCKED`。未知提案、重复别名、非有限数和试图放行的输入抛出 `ValueError`。
- 历史记录可传 `historical_case={"case_id": "H-01", "headroom_mm": 2275}` 并显式设 `allow_historical_waiver=True`。平铺历史净高也可用该开关。只声明 `historical_compatibility=True` 不申请豁免，显式设为 `False` 会关闭豁免。原上限保持 2200 mm，超限记录要求 `requires_human_signoff: true`。没有其他冲突时为 `WAIVER_REQUIRED`。业主提案修改上限或在 `owner_overrides` 里申报超高均不能走此通道。
- `contract_sha256` 对去掉自身字段后的紧凑 JSON 按键排序，保留中文，以 UTF-8 计算。`verify_contract_sha256` 检查摘要与基础不变量。`verify_contract`、`from_dict` 和审计还会用当前封存规则重放请求。摘要可检查一致性，不能证明签署人身份。

## 审计结果的读法

[整车合成样例](example_design.json)演示字段和单位。它是测试输入，未对应任何真实设备或试验回执。基础审计有 56 个主控键，另按 JT/T 1430 的 5.1.4 独立比较驻车抗风能力和桥址设计基准风速。样例共 57 项，38 项来自本地摘录，19 项来自目录主题。

| 核查对象 | 数据与判定 |
| --- | --- |
| 净空与护栏 | 桁架 `headroom_mm` 和 `clear_width_mm` 同时核上下界。一般位置与出入口踢脚板分开输入。`guard_gap_mm` 取两处横梁间隔的最大值，须严格小于 550 mm。 |
| 直梯与护笼 | 以 `ladder_height_mm` 判断是否达到护笼触发值。低于触发值但已装护笼时仍核起高和直径。无梯须显式声明 `ladder_present=false`，梯笼尺寸不得与声明矛盾。 |
| 连接与焊接 | 距离除以实际孔径 `bolt_hole_diameter_mm` 得到 d0 倍数。M20 与 10.9 级共同限定 155 kN 表值。`weld_thickness_mm` 为按表注选定的计算板厚，结合 `weld_dynamic` 取最小焊脚，并服从更严提案。焊缝等级项用于一般动载疲劳角焊缝。特殊部位、等强对接、薄件、棱边与工艺评定另核。 |
| 运输与涂装 | `transport_segments` 按每节的 `length_mm`、`width_mm`、`height_mm` 取最不利值。也可提供三向最大外廓。`coating_dft_um` 按契约腐蚀环境检查。 |
| 安全模块 | `safety_modules_summary` 使用冻结制造包的四个模块名，核查正整数数量。另核独立制动、轨道制动、应急措施、每站急停及风速联锁。数量记录只能证明申报配置。 |
| 载荷与电气 | 分开检查额定载荷、集中载荷、动静载倍数、循环、持荷和残余变形声明。IP 代码按防尘和进水两位分别核查。单一浸水标志缺少喷水证据时为 `UNVERIFIED`，允许输入 `IP65/IP67` 双标志。 |
| 按选用项检查 | 声屏障排除标记、不锈钢等级、铝花纹板厚度、轨道截面、铝型材、钢格栅板和公差类别在提供时追加。偏离参考型材或公差组合需复核。 |

每行 `checks` 给出实际值、生效限值、单位、适用规则和判定原因。`violations` 汇集明确不符，`unverified` 汇集证据不足。`N_A` 须有不适用条件。显式跨度或轨数不一致列入 `request_mismatches` 并阻止通过。未纳入判定的顶层字段在 `unassessed_fields` 列出。冲突或待签署状态优先于参数检查结果。

`coverage.ratio` 是适用参数中已有通过或失败结论的比例。`clause_coverage` 按标准代号与条款或目录主题去重，同组任一适用项待核验即未覆盖。`coverage.by_provenance_tier` 将本地摘录和目录主题分开统计。样例的 30 组中有 18 组摘录、12 组目录主题。覆盖率分母仅限本次适用项，覆盖完整也可能存在违标。

## 完整性与离线验收

在仓库根目录用已装好依赖的 Python 环境运行下列命令。第一条重算基准并与两份文件比较。第二条运行 `IntelligentDesignEngine/tests/` 下的三组离线回归，覆盖腐蚀等级映射、检索与限值仲裁、命令行交付和 SHELL181 复核记录。

```powershell
python -B -m IntelligentDesignEngine.deep_span.v4_norms.benchmark --check
python -B -m pytest IntelligentDesignEngine/tests/test_v4_norms.py IntelligentDesignEngine/tests/test_m4_facade.py IntelligentDesignEngine/tests/test_l4_delivery.py -q
```

`load_baseline()` 通过只读路径视图调用原 `KnowledgeBase.load(root=...)`，校验回执、11 个输入和六库摘要，并额外逐一校验 54 份摘录。此隔离副本直接无参加载会因行尾差异触发 `Wave 4B receipt mismatch`。只有整文件 LF 与 CRLF 转换后重新命中原 SHA-256 才允许在内存恢复封存字节。`registry.restored_line_endings` 列出涉及路径。混排行尾、改字或改空格均会导致校验失败。视图不修改磁盘、全局加载器或 Git 设置。

新增 JSON 以 UTF-8、LF 文件字节计算摘要，快照摘要固定于 `registry.py`。换版时需先核对依据、适用条件与扩展所属包，按快照的 `source` 和 `extension.source` 更新文件摘要与计数，最后更新快照摘要并重跑测试。运行时无回写、自动换版或外部服务依赖。

```powershell
$env:OPENBLAS_NUM_THREADS='1'
$env:MKL_NUM_THREADS='1'
$env:OMP_NUM_THREADS='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_ADDOPTS='-p no:cacheprovider'
$env:TEMP='E:\SolidWorks_CAD_Workspace\tmp'
$env:TMP=$env:TEMP
uv run --offline --python E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe --with pytest -m pytest IntelligentDesignEngine/tests/test_v4_norms.py IntelligentDesignEngine/tests/test_m1_governance.py -q --basetemp="E:\SolidWorks_CAD_Workspace\tmp\v4_t1_pytest"
```
