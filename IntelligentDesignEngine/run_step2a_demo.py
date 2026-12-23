"""Offline demonstration and reproducible Chapter 4 evidence. No postprocessing by hand."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from IntelligentDesignEngine import CH5, EXAMPLES, ROOT
from IntelligentDesignEngine._figure import render_figure
from IntelligentDesignEngine._physics import SPECS
from IntelligentDesignEngine.bridgecar_bench_spec import BENCHMARKS, PROBES
from IntelligentDesignEngine.contract_and_negotiation import NEGOTIATE, READY, DesignContract, offline_adapter
from IntelligentDesignEngine.llm_adapter import DeterministicMockProvider, ModelAgnosticLlmAdapter
from IntelligentDesignEngine.normative_hierarchy import ILLEGAL, Clause, KnowledgeBase, NormativeHierarchy, Tier
from IntelligentDesignEngine.section_geometry_parser import INCOMPLETE, parse_section

Json = dict[str, Any]
DOCS = ROOT / "docs"
EVIDENCE = "wave5_step2a_cognition_evidence.json"
REPORT = "wave5_step2a_cognition_report.md"
FIGURE = "fig_wave5_step2a_cognition_architecture"


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _hierarchy(kb: KnowledgeBase) -> Json:
    engine = NormativeHierarchy(kb)
    key = "cantilever_divisor"
    receipt = engine.adjudicate((
        Clause(key, 500, Tier.OWNER, "demo.owner", "裁决试验的业主严条"),
        Clause(key, 450, Tier.ENTERPRISE, "demo.enterprise", "裁决试验的企业内控值", request=False),
        Clause(key, 350, Tier.HISTORY, "demo.history", "反例请求用历史值替换受保护条款")))
    _check(receipt.status == ILLEGAL and receipt.limit(key) == 500, "越权拦截失败")
    winner = receipt.decisions[key]
    values = {winner.governing_tier: winner.governing_value}
    values.update({str(row["tier"]): row["value"] for row in winner.overridden_clauses})
    return {"status": receipt.status, "clauses_by_tier": values, "decision": asdict(winner),
            "conflicts": receipt.conflicts, "engineering_release": False}


def _profiles() -> Json:
    files = ("t_girder.dxf", "t_girder.csv", "double_box.csv", "streamlined.json")
    profiles = {name: parse_section(EXAMPLES/name) for name in files}
    _check(all(s.status == "OK" for s in profiles.values()), "断面回读未通过")
    dxf, csv = profiles["t_girder.dxf"], profiles["t_girder.csv"]
    _check((dxf.contours, dxf.obstacles, dxf.support_edges) == (csv.contours, csv.obstacles, csv.support_edges),
           "五肋 T 梁双格式不一致")
    raw = json.loads((EXAMPLES/"streamlined.json").read_bytes())["confirmation"]
    image = {**raw, "unit": "px", "source_kind": "image"}
    image["scale_mm_per_px"] = image.pop("scale")
    traps = {key: parse_section({**image, **change}) for key, change in (
        ("unconfirmed", {"confirmed": False}), ("no_scale", {"scale_mm_per_px": None}),
        ("conflicting_gauge", {"rail_gauge_mm": 4300}), ("no_soffit", {"soffit_y": None}))}
    _check(all(v.status == INCOMPLETE for v in traps.values()), "缺项图片被误接纳")
    return {"profiles": {k: s.to_dict() for k, s in profiles.items()}, "t_girder_exact_parity": True,
            "image_interlocks": {k: {"status": s.status, "reason": s.reasons, "engineering_release": False}
                                 for k, s in traps.items()}}


def _protocol() -> Json:
    schema = {"type": "object", "additionalProperties": False, "required": ["ok"],
              "properties": {"ok": {"type": "boolean"}}}
    checks = []
    for parameter in ("max_tokens", "max_completion_tokens"):
        provider = DeterministicMockProvider([{"ok": "true"}, {"ok": True}])
        adapter = ModelAgnosticLlmAdapter(provider=provider, base_url="mock://local", model="offline-replay",
                                          token_parameter=parameter, max_retries=1)
        result = adapter.extract("协议回放", schema)
        _check(result["ok"] is True and len(provider.requests) == 2, "Schema 重试不符预期")
        checks.append({"token_parameter": parameter, "attempts": len(provider.requests),
                       "strict": provider.requests[0]["response_format"]["json_schema"]["strict"]})
    return {"protocol": "OpenAI-compatible chat", "provider": "DeterministicMockProvider",
            "replays": checks, "http_requests": 0, "engineering_release": False}


def build_evidence() -> Json:
    kb = KnowledgeBase.load()
    adapter = offline_adapter()
    results: Json = {}
    locks: Json = {}
    for case in BENCHMARKS+PROBES:
        run = case.run(knowledge=kb, adapter=adapter)
        tier = run.section and run.section.applicability_tier
        _check((run.status, tier) == (case.expected_status, case.expected_tier), case.case_id+" 路由偏差")
        _check(len(run.clarification_questions) <= 2, "追问过多")
        if case in BENCHMARKS:
            _check(run.contract is not None and run.screen is not None, "契约缺失")
        if run.status == NEGOTIATE:
            _check(bool(run.conflicting_constraints and run.quantified_gaps)
                   and 2 <= len(run.compromise_options) <= 3, "冲突证据缺失")
            for option in run.compromise_options:
                _check(option["requires_engineer_approval"] and not option["approval_applied"]
                       and not option["candidate"]["screening_failures"]
                       and set(option["changed_keys"]) <= {"material_lock", "rail_gauge", "wheel_count"},
                       "出现不合法的妥协方案")
        if case.lock_and_resolve_mm:
            rerun = case.run(knowledge=kb, adapter=adapter, lock_and_resolve=True)
            _check(rerun.status == READY and rerun.screen is not None and rerun.contract is not None
                   and rerun.screen["reference"]["chord_mm"] == case.lock_and_resolve_mm,
                   "人工截面锁未保留")
            locks[case.case_id] = {"requested_chord_mm": case.lock_and_resolve_mm,
                                   "status": rerun.status, "reference": rerun.screen["reference"],
                                   "contract_sha256": rerun.contract.sha256, "engineering_release": False}
        results[case.case_id] = {"title": case.title, "task": case.task, "level": case.level, **run.to_dict()}
    benchmarks = {c.case_id: results[c.case_id] for c in BENCHMARKS}
    files = [*sorted(Path(__file__).resolve().parent.glob("*.py")), CH5/"pigp_calibrated_v4.py",
             CH5/"v2_1/requirement_contract.py", Path(__file__).resolve().with_name("wave4b_knowledge_supplement.json")]
    return {"schema": "BridgeCar-Bench/Step2A.1", "engineering_release": False, "whole_vehicle_verified": False,
            "online_llm_called": False, "solver_calls": 0, "cad_calls": 0, "protocol": _protocol(),
            "knowledge": kb.audit(), "hierarchy_demo": _hierarchy(kb), "design_contract_schema": DesignContract.json_schema(),
            "benchmarks": benchmarks, "benchmark_status_counts": dict(Counter(r["status"] for r in benchmarks.values())),
            "probes": {c.case_id: results[c.case_id] for c in PROBES}, "lock_and_resolve": locks,
            "search_chord_specs_mm": SPECS, "code_and_prior_sha256": {
                p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
            **_profiles()}


def main() -> int:
    from IntelligentDesignEngine._report import write_report

    data = build_evidence()
    with tempfile.TemporaryDirectory(prefix=".step2a-", dir=DOCS) as temp:
        stage = Path(temp)
        data["figure"] = render_figure(data, stage/(FIGURE+".svg"), stage/(FIGURE+".png"))
        (stage/REPORT).write_text(write_report(data), encoding="utf-8", newline="\n")
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2)+"\n"
        (stage/EVIDENCE).write_text(payload, encoding="utf-8", newline="\n")
        for name in (FIGURE+".svg", FIGURE+".png", REPORT, EVIDENCE):
            target = DOCS/name
            content = (stage/name).read_bytes()
            if not target.exists() or target.read_bytes() != content:
                (stage/name).replace(target)
            _check(target.read_bytes() == content, "交付文件回读不一致")
    for key in ("benchmarks", "probes"):
        for case, row in data[key].items():
            print(case, row["status"], row["applicability_tier"] or "—",
                  f"offers={len(row['compromise_options'])} questions={len(row['clarification_questions'])}")
    print(json.dumps({"ok": True, "engineering_release": False, "knowledge": data["knowledge"]["total_count"],
                      "protocol": data["protocol"]["provider"], "http_requests": 0,
                      "evidence_sha256": hashlib.sha256(payload.encode()).hexdigest()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
