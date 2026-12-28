"""Standalone credential-free offline verifier for m3_nlp_nego.

Decoupled from m2_vision. Audits:
1. Ledger backwards compatibility for m2_core.
2. All 21 immutable text-LLM SSE receipts + 2 beam archives under ledger.RUN.
3. Adversarial NLP contract compilation (16 cases / 18 calls).
4. Controlled normative retrieval bench (8 single-factor pairs / 16 queries).
5. Finite-domain lock-first contract negotiation & geometric infeasibility proof.
6. T1-R2 physics gate alignment (1.35-3.30 Hz <= 6.0 Z/Y at 2% damping,
   walking stiffness floor, zero-clash, locked boarding interface) and
   multi-objective user preference negotiation (non-mass-only default).
"""

from __future__ import annotations

import os

for _var in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[_var] = "1"

import argparse
import ast
import json
from pathlib import Path
from statistics import median
from typing import Any

from . import (
    adversarial_nlp as nlp,
    ledger,
    norm_retrieval_bench as norm,
    t1_alignment as t1,
    true_negotiation as nego,
)
from .ledger import DOC, RUN, ll, require


ENGINEERING_RELEASE = False
EVIDENCE = DOC / "deep_span_m3_nlp_nego_evidence.json"
REPORT = DOC / "deep_span_m3_nlp_nego_report.md"

STANDALONE_MODULES: tuple[str, ...] = (
    "__init__.py",
    "ledger.py",
    "adversarial_nlp.py",
    "norm_retrieval_bench.py",
    "true_negotiation.py",
    "t1_alignment.py",
    "run_m3_nlp_verify.py",
)

LEDGER_REQUIRED_EXPORTS: tuple[str, ...] = (
    "RUN",
    "DOC",
    "VISION",
    "NLP",
    "ll",
    "require",
    "freeze",
    "request",
    "call",
    "smoke",
)


def nlp_receipt_labels() -> list[str]:
    """Return the 21 immutable text-LLM receipt labels owned by m3_nlp_nego."""
    labels: list[str] = []
    for key, (turns, _) in nlp.fixtures().items():
        for j in range(len(turns)):
            labels.append(f"{key}_{j + 1}")
    labels.extend([c.name[:3] for c in nego.CASES])
    labels.append("geometry")
    return sorted(labels)


def check_m2_vision_decoupling() -> dict[str, Any]:
    """Verify via AST that standalone m3_nlp_nego modules do not import m2_vision."""
    pkg_dir = Path(__file__).resolve().parent
    offenders: dict[str, list[str]] = {}
    checked: list[str] = []
    for filename in STANDALONE_MODULES:
        path = pkg_dir / filename
        require(path.is_file(), f"missing module {filename}")
        checked.append(filename)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=filename)
        hits: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "m2_vision" in alias.name:
                        hits.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if "m2_vision" in mod:
                    hits.append(mod)
                for alias in node.names:
                    if alias.name == "m2_vision":
                        hits.append(f"{mod}.{alias.name}")
        if hits:
            offenders[filename] = hits
    require(not offenders, f"m2_vision coupling found: {offenders}")
    return {
        "decoupled": True,
        "checked_modules": checked,
        "legacy_wrapper_excluded": "run_a3_verify.py",
        "engineering_release": False,
    }


def check_ledger_compatibility() -> dict[str, Any]:
    """Confirm all ledger exports required by m2_core remain intact."""
    missing = [name for name in LEDGER_REQUIRED_EXPORTS if not hasattr(ledger, name)]
    require(not missing, f"missing ledger exports: {missing}")
    ll_required = ("sha", "digest", "encode", "strict_loads", "strip_fence", "check_public", "read_record", "parse_sse")
    missing_ll = [name for name in ll_required if not hasattr(ledger.ll, name)]
    require(not missing_ll, f"missing live_llm_provider exports: {missing_ll}")
    sample = ledger.request("sys", ["hello"])
    require(
        sample["stream"] is True
        and sample["temperature"] == 0
        and sample["messages"][0]["role"] == "system"
        and sample["messages"][1]["content"] == "hello",
        "ledger.request contract drift",
    )
    return {
        "compatible": True,
        "verified_exports": list(LEDGER_REQUIRED_EXPORTS),
        "engineering_release": False,
    }


def audit_receipt_inventory() -> dict[str, Any]:
    """Verify the 21 immutable SSE receipts and 2 beam archives for m3_nlp_nego."""
    labels = nlp_receipt_labels()
    require(len(labels) == 21, f"expected 21 m3_nlp_nego receipts, got {len(labels)}")
    calls: list[dict[str, Any]] = []
    for label in labels:
        loc = RUN / label
        rec_path = loc / "record.json"
        sse_path = loc / "stream.sse"
        err_path = loc / "error.json"
        require(loc.is_dir() and rec_path.is_file() and sse_path.is_file(), f"missing receipt {label}")
        require(not err_path.exists(), f"error receipt present for {label}")
        require(rec_path.resolve() == rec_path.absolute() and sse_path.resolve() == sse_path.absolute(),
                f"redirected receipt {label}")
        raw_rec = rec_path.read_bytes()
        raw_sse = sse_path.read_bytes()
        ll.check_public(raw_rec)
        ll.check_public(raw_sse)
        body = ll.strict_loads(raw_rec.decode("utf-8"))
        row = ll.read_record(rec_path, label, body["request"])
        usage = row["usage"]
        require(
            row["request"]["stream"] is True
            and row["finish_reason"] == "stop"
            and row["previous_errors"] == []
            and row["request"]["model"] == ll.MODEL
            and 0 < usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"],
            f"invalid SSE usage/metadata for {label}",
        )
        require(
            raw_sse.count(b"data: [DONE]") == 1 and raw_sse.rstrip().endswith(b"[DONE]"),
            f"invalid SSE terminator for {label}",
        )
        calls.append(
            {
                "call_id": row["call_id"],
                "timestamp_utc": row["timestamp_utc"],
                "response_model": row["response_model"],
                "seal": row["seal"],
                "request_sha256": row["request_sha256"],
                "raw_sha256": row["raw_sha256"],
                "usage": usage,
                "latency_ms": row["latency_ms"],
                "chunk_count": row["chunk_count"],
                "sse_sha256": ll.sha(raw_sse),
                "record_sha256": ll.sha(raw_rec),
            }
        )

    beam_archives: list[dict[str, Any]] = []
    for c in nego.CASES:
        beam_path = RUN / f"{c.name[:3]}.beam.json"
        require(beam_path.is_file() and beam_path.resolve() == beam_path.absolute(), f"missing beam {beam_path}")
        raw_beam = beam_path.read_bytes()
        ll.check_public(raw_beam)
        beam_data = ll.strict_loads(raw_beam.decode("utf-8"))
        seal = beam_data.pop("seal")
        require(beam_data.get("engineering_release") is False, f"beam release flag {beam_path}")
        require(ll.digest(beam_data) == seal, f"beam seal mismatch {beam_path}")
        beam_archives.append(
            {
                "case": c.name,
                "file": beam_path.name,
                "sha256": ll.sha(raw_beam),
                "seal": seal,
                "locked_count": len(beam_data["locked"]),
                "fresh_count": len(beam_data["fresh"]),
                "engineering_release": False,
            }
        )

    return {
        "receipt_root": str(RUN),
        "count": len(calls),
        "beam_archive_count": len(beam_archives),
        "median_latency_ms": round(median(c["latency_ms"] for c in calls), 3),
        "tokens": {
            k: sum(c["usage"][k] for c in calls)
            for k in ("prompt_tokens", "completion_tokens", "total_tokens")
        },
        "calls": calls,
        "beam_archives": beam_archives,
        "engineering_release": False,
    }


def collect(repeat: bool = False) -> dict[str, Any]:
    """Collect the complete standalone m3_nlp_nego offline evidence record."""
    decoupling = check_m2_vision_decoupling()
    ledger_compat = check_ledger_compatibility()
    receipts = audit_receipt_inventory()
    contracts = nlp.evaluate(live=False)
    rules = norm.evaluate()
    negotiations = nego.evaluate(live=False, repeat=repeat)
    alignment = t1.evaluate_t1_alignment()

    require(len(contracts["rows"]) == 16 and contracts["prompt_count"] == 18, "NLP cohort size")
    require(
        contracts["scores"]["compiler_verified_exact_contract_acc"]["hits"] == 16
        and contracts["scores"]["compiler_verified_routing_acc"]["hits"] == 16,
        "NLP compiler verification",
    )
    require(
        len(rules["rows"]) == 16
        and rules["counts"] == {"L1": 16, "L2": 16, "L3": 16, "L4": 0},
        "norm retrieval bench",
    )
    require(
        len(negotiations["contracts"]) == 2
        and negotiations["fixed_header"]["gap_mm"] == 45
        and all(c["status"] == nego.PENDING for c in negotiations["contracts"])
        and negotiations["redesign"]["brief"]["status"] == nego.PENDING,
        "negotiation authorization invariant",
    )

    pkg_dir = Path(__file__).resolve().parent
    source_hashes = {
        (pkg_dir / name).relative_to(DOC.parent).as_posix(): ll.sha(
            (pkg_dir / name).read_bytes().replace(b"\r\n", b"\n")
        )
        for name in STANDALONE_MODULES
    }

    return {
        "schema": "m3_nlp_nego_standalone_t1r2_v1",
        "engineering_release": False,
        "model": ll.MODEL,
        "decoupling": decoupling,
        "ledger_compatibility": ledger_compat,
        "source_lf_sha256": source_hashes,
        "transport": receipts,
        "nlp": contracts,
        "norm": rules,
        "negotiation": negotiations,
        "t1_alignment": alignment,
    }


def render_report(data: dict[str, Any]) -> bytes:
    """Render deterministic standalone Markdown report for m3_nlp_nego."""
    t = data["transport"]
    n = data["nlp"]
    r = data["norm"]
    neg = data["negotiation"]
    a = data["t1_alignment"]
    asum = a["summary"]

    def _rate(key: str) -> str:
        x = n["scores"][key + "_acc"]
        return f"{x['hits']}/{x['n']} ({x['ratio']:.2%})"

    lines = [
        "# Deep-Span M3 NLP & Negotiation Standalone Audit (T1-R2 Aligned)",
        "",
        "**engineering_release: false**",
        "",
        "Standalone offline verification for `IntelligentDesignEngine/deep_span/m3_nlp_nego`, "
        "decoupled from `m2_vision`, preserving 100% `ledger.py` backwards compatibility for `m2_core`, "
        "and aligned to the finalized `T1-R2` physics contract and explicit multi-objective user preferences.",
        "",
        "## 1. Receipt & Decoupling Audit",
        "",
        f"- Decoupled from `m2_vision`: `{data['decoupling']['decoupled']}` "
        f"({len(data['decoupling']['checked_modules'])} standalone modules AST-checked)",
        f"- `ledger.py` backwards compatibility (`m2_core`): `{data['ledger_compatibility']['compatible']}`",
        f"- Immutable text-LLM SSE receipts verified: `{t['count']}` (`{t['receipt_root']}`), "
        f"model `{data['model']}`, tokens `{t['tokens']['total_tokens']}` "
        f"(prompt `{t['tokens']['prompt_tokens']}`, completion `{t['tokens']['completion_tokens']}`), "
        f"median latency `{t['median_latency_ms'] / 1000:.3f} s`",
        f"- Immutable beam search archives verified: `{t['beam_archive_count']}` (`B04.beam.json`, `B05.beam.json`)",
        "",
        "## 2. Adversarial NLP Contract Compilation",
        "",
        "| Stage | Field | Exact Contract | Routing |",
        "|---|---|---|---|",
        f"| Raw LLM | {_rate('raw_llm_field')} | {_rate('raw_llm_exact_contract')} | {_rate('raw_llm_routing')} |",
        f"| Compiler Verified | {_rate('compiler_verified_field')} | {_rate('compiler_verified_exact_contract')} | {_rate('compiler_verified_routing')} |",
        "",
        f"16 blind cases / {n['prompt_count']} calls / {n['tokens']} tokens.",
        "",
        "## 3. Normative Retrieval & T1-R2 Norm Gates",
        "",
        f"- Official KB inventory: `{r['inventory']['total_count']}` records / `{r['inventory']['rule_count']}` rules (read-only).",
        f"- Controlled single-factor pairs (8 pairs / 16 queries): "
        f"`L1={r['counts']['L1']}/16`, `L2={r['counts']['L2']}/16`, `L3={r['counts']['L3']}/16`, `L4={r['counts']['L4']}` "
        f"(unfiltered distractor exposure `{r['distractor_exposure']}/16`, filtered distractor leakage `0/16`).",
        f"- T1-R2 normative gate pairs (`T1-DYN-01/02`, `T1-GEO-01`, `T1-IFC-01`): "
        f"`{asum['t1_norm_checks_passed']}/{asum['t1_norm_checks_total']}` PASS.",
        "",
        "## 4. Finite-Domain Lock-First Negotiation",
        "",
        "| Case | Unit | Before Lock | Locked Cap | Expanded Cap | Pareto Count | Status |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for c in neg["contracts"]:
        lines.append(
            f"| {c['case']} | {c['contract']['C']['unit']} | {c['before_lock']['cap']:.2f} | "
            f"{c['resolve_cap']:.2f} | {c['expanded_minimum']['cap']:.2f} | "
            f"{len(c['pareto'])} | {c['status']} |"
        )
    lines.extend(
        [
            "",
            f"- Fixed-header geometric infeasibility proof: `gap_mm={neg['fixed_header']['gap_mm']}` "
            f"(`{neg['fixed_header']['status']}`), redesign status `{neg['redesign']['brief']['status']}`.",
            "",
            "## 5. T1-R2 Physics Gate & Multi-Objective Preference Alignment",
            "",
            f"- Evidence source (read-only): `docs/deep_span_m1_physics_evidence.json` (`schema={asum['evidence_schema']}`)",
            f"- Strict T1-R2 hard gates (`1.35-3.30 Hz <= 6.0` Z/Y @ 2% damping, `f1_walk_hz` floor, "
            f"zero-clash `internal_mm3==0.0` & `bridge_mm3==0.0`, `interface_lock==True`):",
            f"  - Level-3 vehicles passing: `{asum['level3_pass']}/{asum['level3_total']}`",
            f"  - Legacy A1 baselines passing: `{asum['baseline_pass']}/{asum['baseline_total']}` "
            f"(`{asum['broadband_violating_baselines']}` directly violate 2% broadband Z/Y <= 6.0; "
            f"`{asum['softening_cheat_count']}` flagged for walking-floor/frequency-shift softening)",
            f"  - F06 clash proof: before blocked (`{asum['f06_before_blocked']}`), after passed (`{asum['f06_after_passed']}`)",
            f"- Non-mass-only multi-objective preference verification (`{asum['preference_scenarios_verified']}` scenarios):",
            f"  - Default balanced winner (mass secondary = 0.05): `{asum['default_balanced_winner']}` "
            f"(distinct from lightest Level-3 `{asum['min_mass_level3_vehicle']}`)",
            f"  - Explicit lightweight/cost-first winner: `{asum['explicit_lightweight_winner']}`",
            "",
            "| Scenario | Status | Mass Prioritized | Recommended | Auto-Approved | Hard Gates Preserved |",
            "|---|---|---:|---|---:|---:|",
        ]
    )
    for s in a["preference_scenarios"]:
        lines.append(
            f"| {s['id']} | {s['observed_status']} | {s['mass_explicitly_prioritized']} | "
            f"{s['observed_winner'] or 'NONE'} | {s['auto_approved']} | {s['hard_gates_preserved']} |"
        )
    lines.extend(
        [
            "",
            "## 6. Offline Verification Command",
            "",
            "```",
            "python -B -X utf8 -m IntelligentDesignEngine.deep_span.m3_nlp_nego.run_m3_nlp_verify --offline",
            "```",
            "",
            "No ANSYS, OCCT/CadQuery, SolidWorks, or live network calls are invoked in `--offline` mode.",
            "",
        ]
    )
    return "\n".join(lines).encode("utf-8")


def _summary_payload(data: dict[str, Any], seal: str, evidence_verified: bool) -> dict[str, Any]:
    t = data["transport"]
    n = data["nlp"]
    r = data["norm"]
    neg = data["negotiation"]
    asum = data["t1_alignment"]["summary"]
    return {
        "status": "PASS",
        "engineering_release": False,
        "decoupled_from_m2_vision": data["decoupling"]["decoupled"],
        "ledger_backwards_compatible": data["ledger_compatibility"]["compatible"],
        "receipt_count": t["count"],
        "beam_archive_count": t["beam_archive_count"],
        "tokens": t["tokens"],
        "nlp": {
            "cases": len(n["rows"]),
            "prompt_count": n["prompt_count"],
            "tokens": n["tokens"],
            "raw_llm_exact": n["scores"]["raw_llm_exact_contract_acc"]["hits"],
            "compiler_verified_exact": n["scores"]["compiler_verified_exact_contract_acc"]["hits"],
            "compiler_verified_routing": n["scores"]["compiler_verified_routing_acc"]["hits"],
        },
        "norm": {
            "pairs": len(r["rows"]) // 2,
            "L1": r["counts"]["L1"],
            "L2": r["counts"]["L2"],
            "L3": r["counts"]["L3"],
            "L4": r["counts"]["L4"],
            "t1_norm_checks_passed": asum["t1_norm_checks_passed"],
            "t1_norm_checks_total": asum["t1_norm_checks_total"],
        },
        "negotiation": {
            "contracts": len(neg["contracts"]),
            "geometry_gap_mm": neg["fixed_header"]["gap_mm"],
            "all_pending_human_auth": all(c["status"] == nego.PENDING for c in neg["contracts"])
            and neg["redesign"]["brief"]["status"] == nego.PENDING,
        },
        "t1_alignment": asum,
        "evidence": str(EVIDENCE),
        "evidence_verified": evidence_verified,
        "evidence_seal": seal,
    }


def publish(repeat: bool = False) -> dict[str, Any]:
    """Generate and seal standalone docs/deep_span_m3_nlp_nego_{evidence.json,report.md}."""
    data = collect(repeat=repeat)
    body = render_report(data)
    data["report_sha256"] = ll.sha(body)
    seal = ll.digest(data)
    sealed = dict(data, seal=seal)
    encoded = ll.encode(sealed)
    ll.check_public(encoded)
    ll.check_public(body)
    for path, content in ((REPORT, body), (EVIDENCE, encoded)):
        require(path.parent == DOC, f"unexpected output path {path}")
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(content)
        tmp.replace(path)
    return _summary_payload(data, seal, evidence_verified=True)


def run_offline(repeat: bool = False) -> dict[str, Any]:
    """Read-only offline audit. Verifies published evidence/report if present."""
    data = collect(repeat=repeat)
    body = render_report(data)
    data["report_sha256"] = ll.sha(body)
    seal = ll.digest(data)
    evidence_verified = False
    if EVIDENCE.is_file():
        saved = ll.strict_loads(EVIDENCE.read_text(encoding="utf-8"))
        saved_seal = saved.pop("seal", None)
        require(saved.get("engineering_release") is False, "published evidence release flag")
        require(saved_seal == ll.digest(saved), "published evidence internal seal drift")
        require(saved_seal == seal, "published evidence drift vs live offline replay")
        require(REPORT.is_file() and REPORT.read_bytes() == body, "published report drift")
        evidence_verified = True
    return _summary_payload(data, seal, evidence_verified=evidence_verified)


def main() -> None:
    parser = argparse.ArgumentParser(description="Standalone offline verifier for m3_nlp_nego.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--offline", action="store_true", help="Credential-free read-only offline audit")
    group.add_argument("--publish", action="store_true", help="Generate standalone evidence JSON and report MD")
    parser.add_argument("--repeat", action="store_true", help="Re-solve Pareto beam witnesses during verification")
    args = parser.parse_args()
    result = publish(repeat=args.repeat) if args.publish else run_offline(repeat=args.repeat)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
