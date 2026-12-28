"""Rebuild A2 evidence from pinned, local inputs. No native solve or release."""

import argparse
import json
import os
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .data_audit import CSV, DIAG, P35, REPORT, ROOT, audit_dataset, sha
from .identities import digest, plain, require
from .local_regression import replay
from .surrogate_gate import (
    BANK_SHA,
    ESCALATE,
    FALLBACK,
    FILE,
    Domain,
    SurrogateGatekeeper,
)
from .verdict_engine import Check, aggregate
from .verdict_engine import VerdictState as V
from .verification_cases import (
    STEP1,
    STEP1_SEAL,
    historical_receipt,
    multi_turn,
    norm_example,
    plan_examples,
    sabotage,
)

HERE = Path(__file__).resolve().parent
DOC = ROOT / "docs"
LEDGER = DOC / "m1_governance/wave4c_audit_ledger.json"
MANIFEST = LEDGER.with_name("wave4c_quarantine_manifest.csv")
EVIDENCE = DOC / "deep_span_m1_governance_evidence.json"
SUMMARY = DOC / "deep_span_m1_governance_report.md"


def encoded(d):
    return (
        json.dumps(plain(d), ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n"
    ).encode()


def publish(path, data):
    require(
        path in {LEDGER, MANIFEST, EVIDENCE, SUMMARY}
        and path.resolve() == path
        and not path.is_symlink(),
        "redirected output",
    )
    path.parent.mkdir(exist_ok=True)
    if path.exists() and path.read_bytes() == data:
        return
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    require(path.read_bytes() == data, "readback " + path.name)


def verify_policy():
    gate = SurrogateGatekeeper()
    matrix = gate.benchmark()
    channels = gate.grouped["channels"]
    require(
        [k for k, c in channels.items() if c["policy"] == FALLBACK] == ["mid_mm"]
        and 4 < channels["mid_mm"]["inflation"] < 4.01,
        "fallback",
    )
    require(
        {k for k, c in channels.items() if c["review"] == ESCALATE} == {"stress_mpa", "mid_mm", "f1_hz"}
        and all(c["covered"] == (6 if c["review"] == ESCALATE else 8) for c in channels.values()),
        "coverage",
    )
    require(
        matrix["in_domain_accept"] == matrix["ood_abstain_recall"] == 1
        and matrix["false_pass_rate"] == 0,
        "challenge suite",
    )
    sample = gate.assess(
        gate.x[0], Domain(("steel",), 2, "symmetric_truss", False, 16.41), 0.60, gate.raw[0]
    )
    require(sample["channels"]["mid_mm"]["value"] == gate.raw[0, 2], "runtime fallback")
    return {
        "anchor_sha256": BANK_SHA,
        "point": gate.point,
        "grouped": gate.grouped,
        "benchmark": matrix,
        "selection_example": sample,
        "noise_variance": 0.12**2,
        "channel_order": list(channels),
        "features": gate.x,
        "raw": gate.raw,
        "native": gate.truth,
        "method": "Matérn 3/2 log(native/raw), train-fold amplitude, observation intervals, pooled held-out RMSE",
    }


def verify_identities(q, p, c, r):
    key = Ed25519PrivateKey.generate()
    signed = q.signed("offline-test", "approve", "2026-12-25T00:00Z", key)
    trusted = {"offline-test": key.public_key()}
    require(
        signed.verify_log(trusted)
        and not replace(signed, entries={"wheel_kn": q.entries["wheel_kn"]}).verify_log(trusted)
        and signed.normalized_constraints_sha256 == q.normalized_constraints_sha256
        and signed.requirement_sha256 != q.requirement_sha256,
        "approval",
    )
    for a in V:
        for b in V:
            checks = [Check("a", a, reason="fixture"), Check("b", b, reason="fixture")]
            require(
                aggregate(checks)
                == next(s for s in (V.FAIL, V.UNVERIFIED, V.PASS, V.N_A) if s in (a, b)),
                "aggregation",
            )
    return {
        "requirement": q,
        "normalized_constraints_sha256": q.normalized_constraints_sha256,
        "computation": c,
        "receipt": r,
        "receipt_seal_verified": r.valid_seal,
        "original_step1_seal": STEP1_SEAL,
        "member_count": len(p.members),
        "node_count": len(p.nodes),
        "approval_chain_self_test": True,
        "physical_source": "Pinned Step1 graph.json, frame.inp and launch.json on E. RST hashes inherited only.",
    }


def report(data):
    lines = [
        "# Wave 1 A2 治理与代理模型离线复核",
        "",
        "`engineering_release: false`",
        "",
        "## 身份与判定",
        "",
        (
            "按 Step 1 封存图、输入和启动记录追溯构造 16.4 m 母型回执。650 个 BEAM188 单元按 L1 梁理想化归类，求解器为历史 ANSYS 18.0。"
            "未重读归档二进制，未取得人工签发。内容摘要用于识别变更，审批链的 Ed25519 测试使用临时密钥。"
        ),
        "本次未启动求解、CAD 内核或在线模型。",
        "",
        "|破坏|结果|定位|",
        "|---|---|---|",
    ]
    for name, r in data["sabotage"].items():
        f = r["findings"][0]
        lines.append(
            f"|{name}|{r['action']} / {r['verdict']}|{f['code']} {f.get('member_id', '')} {f.get('panel', '')}|"
        )
    lines += [
        "",
        (
            "双规范使用同一物理图上的合成有符号节点位移。钢桁净活载悬臂与跨中比值分别为 1.12 和 1.12，"
            "旧总挠度分别为 0.75 和 0.64，差为 +0.37 和 +0.48。取消额定试验后，旧规范总判定降为 UNVERIFIED。"
            "这些数值只验证判定逻辑。"
        ),
        "",
        "|编辑|命中 / 失效|CAD / FEA 重算|",
        "|---|---:|---:|",
    ]
    for name, r in data["plans"].items():
        lines.append(
            f"|{name}|{r['hits']} / {r['misses']}|{r['cad_recomputes']} / {r['fea_recomputes']}|"
        )
    lines += [
        "",
        "各编辑相对同一基线，统计解析后的九阶段键。CAD 缓存仅指中心线布局，截面实体和下料数据随 mass_bom 失效。未计时或执行真实重算。",
        "另按冷启动、改写、限值、换材、制动、规范、恢复原方案连续更新。在无淘汰且前序均成功的假设下，"
        "失效数依次为 "
        + "、".join(str(t["misses"]) for t in data["multi_turn"])
        + "。恢复原方案命中全部九阶段。",
        "",
        "## Wave 4C 台账",
        "",
        "56 行中 Q355B、6061-T6、Q460C 分别为 47、5、4 行。全部为 20 kN、125 Pa，46 行 n1=4，56 行未经 CAD 域验证。",
        (
            "lc2_peak_stress_mpa 与 combo_b_peak_mpa 完全相等。lc2_global_uymin_mm 与 governing_down_mm 互为相反数，"
            "原值最大差 137.0512 mm，统一方向后最大差 0.0 mm。剩余五列的统计独立性未获证明。"
        ),
        (
            "按逐例诊断筛出 42 行。A、B 在表内，C 为外部 MPP 角点。历史 39 应更正为 **40**。"
            "见 [逐行台账](m1_governance/wave4c_audit_ledger.json) 和 [隔离清单](m1_governance/wave4c_quarantine_manifest.csv)。"
            "本次未改动旧数据或训练入口。"
        ),
        "",
        "## 分桥留一",
        "",
        "9 个锚点按 7 座桥留出。34 m 名义与 MPP 同组，35.4 m 修复前后同组。RMSE 按 9 条留出预测汇总，区间为名义 95% 观测区间。",
        "",
        "|响应|快速 RMSE|GP RMSE|覆盖|策略|复核|",
        "|---|---:|---:|---:|---|---|",
    ]
    for k, c in data["gp"]["grouped"]["channels"].items():
        lines.append(
            f"|{k}|{c['raw_rmse']:.9f}|{c['gp_rmse']:.9f}|{c['covered']}/9|{c['policy']}|{c['review']}|"
        )
    lines += [
        "",
        (
            "GP 未改善 RMSE 时回退。覆盖少于 8/9 时升级复核，复核范围纳入留出最大绝对误差。全部通道低于 95%，扩大范围没有新的覆盖保证。"
            "选择和评价共用小样本，缺少独立外测。"
        ),
        "",
        (
            "保守筛查仅接受 16.41–35.4 m 双轨对称钢桁。标准化最近邻距离上限 1.0，归一化预测标准差上限 0.40，利用率达到 0.88 即弃权。"
            "这些是策略参数。构造挑战中域内接受 3/3，域外弃权 9/9，临界弃权 2/2，误接受 0/11。该比例不能估计现场失效概率。"
        ),
        "",
        "## 复核边界",
        "",
        (
            "完整旧入口受 WLB 隔离及工作树 CRLF 差异限制。补充检查只在内存中采用原摘要验证过的文本换行，"
            "重建 5 份全局输入，复核 4 份壳模型记录、7 个 Origin 工程及 Elevation 的 57 份记录和 48 次运行。"
            "未执行 WLB 回读或完整原生回放，不能据此声称三项原命令全部通过。"
        ),
        "",
        (
            "复现命令为 `python -B -X utf8 -m IntelligentDesignEngine.deep_span.m1_governance.run_m1_governance_verify --offline`。"
            "需保留本机 E 盘历史元数据和原项目依赖。"
        ),
    ]
    return ("\n".join(lines) + "\n").encode()


def verify():
    q, p, c, r = historical_receipt()
    ledger, manifest = audit_dataset()
    data = {
        "schema": "M1.A2.1",
        "engineering_release": False,
        "identities": verify_identities(q, p, c, r),
        "sabotage": sabotage(q, p, c, r),
        "plans": plan_examples(q, p, c),
        "multi_turn": multi_turn(q, p, c),
        "dual_norm": norm_example(q, p),
        "audit": {k: v for k, v in ledger.items() if k != "rows"},
        "gp": verify_policy(),
        "local_regression": replay(),
        "legacy_cli_limits": {
            "run_step1_verify": "WLB status subprocess prohibited. No archive readback.",
            "verify_origin_figures": "CRLF mismatch in unmodified worktree. Hash-checked LF replay only.",
            "run_elevation_v1_verify": "CRLF mismatch. Hash-checked LF offline(full=False) only.",
        },
    }
    summary = report(data)
    outputs = {LEDGER: encoded(ledger), MANIFEST: manifest, SUMMARY: summary}
    inputs = [
        *HERE.glob("*.py"),
        ROOT / "IntelligentDesignEngine/tests/test_m1_governance.py",
        *(ROOT / f for f in (CSV, DIAG, P35, REPORT, FILE, STEP1)),
        HERE.parent / "unified/genome.py",
        HERE.parent / "elevation_v1/norm_compiler.py",
    ]
    data["input_sha256"] = {f.relative_to(ROOT).as_posix(): sha(f.read_bytes()) for f in inputs}
    data["output_sha256"] = {f.relative_to(ROOT).as_posix(): sha(b) for f, b in outputs.items()}
    data["sha256"] = digest(data)
    for path, buf in outputs.items():
        publish(path, buf)
    publish(EVIDENCE, encoded(data))
    check = json.loads(EVIDENCE.read_bytes())
    claimed = check.pop("sha256")
    require(
        claimed == digest(check)
        and all(
            sha((ROOT / n).read_bytes()) == h
            for n, h in {**check["input_sha256"], **check["output_sha256"]}.items()
        ),
        "seal readback",
    )
    return {
        "status": "PASS",
        "engineering_release": False,
        "sha256": claimed,
        "interceptions": len(data["sabotage"]),
        "drift": ledger["drift_count"],
        "quarantine": ledger["quarantine_count"],
        "grouped_folds": len(data["gp"]["grouped"]["folds"]),
        "binary_replay": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", required=True, action="store_true")
    parser.parse_args()
    print(json.dumps(verify()))
