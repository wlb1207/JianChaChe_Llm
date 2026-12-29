"""Seal and execute the deterministic study, or independently replay its evidence."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sys
from time import perf_counter

THREAD_KEYS = ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS")
if __name__ == "__main__":
    for _key in THREAD_KEYS:
        os.environ[_key] = "1"

from .. import l4_causal as causal
from .analysis import analyze, coverage, summarize
from .blind24_generator import (ARMS, CAP, FUTURE, OUTPUT, VERSION, generate_blind24,
                                generator_spec, seal_preregistration, stress_orders, verify_spec)
from .deterministic_baselines import campaign
from .continuation import CONTINUATION, ORIGINAL
from .evaluation_book import EvaluationBook, require, seal, unseal, utc

PLAN = OUTPUT / "l4_c_preregistration.json"
COHORT = OUTPUT / "l4_c_blind24_cohort.json"
STRESS = OUTPUT / "l4_c_steering_stress_orders.json"
CSV = OUTPUT / "l4_c_deterministic_baselines.csv"
EVIDENCE = OUTPUT / "l4_c_deterministic_evidence.json"
REPORT = OUTPUT / "l4_c_prep_report.md"
JOURNAL = OUTPUT / ".tmp" / "measurements.jsonl"
_GUARD = {"installed": False, "network_attempts": 0, "launch_attempts": 0}


def _isolate():
    """CLI-only guard. Imports and tests never install a global audit hook."""
    if OUTPUT.resolve() != OUTPUT or (os.name == "nt" and OUTPUT.drive.upper() != "E:"):
        raise ValueError("Unexpected output redirection")
    for p in (PLAN, COHORT, STRESS, CSV, EVIDENCE, REPORT, JOURNAL, CONTINUATION):
        require(p.resolve() == p, "Unexpected linked artifact")
    for key in ("TEMP", "TMP", "TMPDIR"):
        os.environ[key] = str(JOURNAL.parent)

    def guard(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.sendmsg"):
            _GUARD["network_attempts"] += 1
            raise PermissionError("Network access is disabled during this study")
        if event in ("subprocess.Popen", "os.system", "os.spawn", "os.exec", "os.startfile"):
            _GUARD["launch_attempts"] += 1
            raise PermissionError("External processes are disabled during this study")
        if event == "open" and isinstance(args[0], (str, bytes)):
            if args[2] & (os.O_RDWR | os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                path = Path(os.fsdecode(args[0])).resolve()
                if not path.is_relative_to(OUTPUT):
                    raise PermissionError("Write outside benchmark output")
    sys.addaudithook(guard)
    _GUARD["installed"] = True


def _json(obj):
    return (json.dumps(causal.canonical_normalize(obj), sort_keys=True, ensure_ascii=False,
                       allow_nan=False, indent=2) + "\n").encode("utf-8")


def _csv(rows):
    out = io.StringIO(newline="")
    w = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    for row in rows:
        w.writerow({k: str(v).lower() if type(v) is bool else v for k, v in row.items()})
    return out.getvalue().encode("utf-8")


def _write_once(path, content):
    if path.exists():
        require(path.read_bytes() == content, f"Refusing to replace changed {path.name}")
        return
    temp = JOURNAL.parent / (path.name + ".writing")
    with temp.open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    temp.rename(path)


def _plan(live):
    if live:
        JOURNAL.parent.mkdir(exist_ok=True, parents=True)
        if not PLAN.exists():
            require(not any(p.exists() for p in (COHORT, STRESS, CSV, EVIDENCE, REPORT, JOURNAL, CONTINUATION)),
                    "Unsealed previous results")
            _write_once(PLAN, _json(seal_preregistration()))
    spec = causal.PreregistrationSpec(**json.loads(PLAN.read_bytes()))
    verify_spec(spec)
    require(_json(spec) == PLAN.read_bytes(), "Non-canonical preregistration")
    print(f"Verified preregistration {spec.preregistration_sha256} at {spec.sealed_utc}", flush=True)
    return spec


def _digests(spec):
    files = [PLAN, COHORT, STRESS, CSV, REPORT]
    if spec.preregistration_sha256 == ORIGINAL:
        files.append(CONTINUATION)
    return {p.name: causal.sha256_file(p) for p in files}


def _inputs(spec, live):
    cohort = generate_blind24(spec)
    header = dict(preregistration_sha256=spec.preregistration_sha256, engineering_release=False)
    for path, payload in (
        (COHORT, dict(schema="Blind24-L4", generator_spec=generator_spec(),
                      bridges=[c.record() for c in cohort], **header)),
        (STRESS, dict(schema="Blind24-L4-steering", scope="future_stress_only",
                      orders=stress_orders(), **header)),
    ):
        body = _json(seal(payload))
        if live:
            _write_once(path, body)
        require(path.read_bytes() == body, f"Input or initial mesh mismatch in {path.name}")
    print("Validated 24 initial meshes and 8 steering contracts", flush=True)
    return cohort


def _report(payload):
    a = payload["accounting"]
    m = payload["memory"]
    lines = [
        "# Blind24-L4 deterministic preparation",
        "",
        f"Protocol `{VERSION}` was sealed at {payload['sealed_utc']} before mesh qualification and any trial.",
        f"The preregistration SHA-256 is `{payload['preregistration_sha256']}`.",
        "Research only. `engineering_release: false`. No online model, external solver or engineering approval.",
        "",
        "## Geometry and accounting",
        "",
        "| Section | Sites | 2 rails | 3 rails | 4 rails | Span range (m) | Custom with underside ducts |",
        "|---|---:|---:|---:|---:|---:|---:|"]
    for row in payload["coverage"]:
        lines.append("| {section_kind} | {n} | {rails_2} | {rails_3} | {rails_4} | "
                     "{min_m:.3f}–{max_m:.3f} | {custom_underside} |".format(**row))
    lines += [
        "",
        "Each site has a distinct span outside the 14 historical spans. Only geometry and connected mesh "
        "compilation could reject a draw. Custom profiles use explicit closed edges and obstacle prisms. "
        "Slope enters the paired load cases. The eight steering orders are sealed for later stress trials.",
        "",
        f"The physical ledger charges **{a['real_evaluations']} / {CAP * 24}** evaluations. "
        f"The {a['validated_evaluations']} validated readings contain "
        f"{a['all_state_pencils']:,} full-DOF signed buckling pencils. The maximum per bridge across "
        f"all nine streams was {a['max_per_bridge']} / {CAP}. There were {a['geometry_rejections']} "
        "compile-only rejections. No solution was inferred from a neighboring design.",
        "",
        "Each trial queried six distinct designs. All methods started from the same three fixed designs. "
        "The rule searched three measured repair steps. The evolutionary arm used three steady-state "
        "offspring with constrained fronts, crowding, tournaments, crossover and mutation. The causal arm "
        "shared the first two rule steps and could replace the last with one prefix transfer per order. "
        "A previously evaluated design was available only after an identical site and physical design request.",
        "",
    ]
    if a["lost_readings"]:
        repair = payload["integrity"]["continuation"]
        lines += [
            "### Interruption and prospective technical amendment",
            "",
            f"After {repair['persisted_responses']} stored readings, the fifth call on B18 returned but "
            "failed exact score validation before persistence. This call counts against B18. Its response "
            "and duration are unavailable. Mixed array and native summation reproduced a final-bit "
            "difference on an independent fixture. The continuation converts to the serialized scalar "
            "types before scoring and keeps exact replay equality. The thresholds, controller scoring, "
            "sampling and hypotheses stayed fixed.",
            "",
            f"The second seal `{repair['preregistration_sha256']}` at {repair['sealed_utc']} binds the "
            "original source snapshot, ledger prefix and pending reservation. The first new solve repeated "
            "the identical physical design and was charged separately. The cap contingency stops transfer "
            f"and uses the original local sixth step. It triggered {a['capacity_refusals']} times. "
            f"Elapsed time from the first request through analysis was {payload['elapsed_s']:.2f} s, "
            "including the interruption. The two invocations were sequential.",
            "",
        ]
    lines += [
        "## Strict results",
        "",
        "| Method | Passed cells / 72 | A / B / C out of 24 | All orders / 24 | Selected kg | Passing kg | "
        "Queries | Charged FEAs | Cold s/trial | 1% margin mean / worst | Strict and 1% passes |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for arm in ARMS:
        r = payload["summary"][arm]
        orders = " / ".join(str(r["by_order"].get("Order_" + k, 0)) for k in "ABC")
        mass = f"{r['pass_only_mass_kg']:.1f}" if r["pass_only_mass_kg"] is not None else "—"
        lines.append(f"| {arm} | {r['passed']} ({r['pass_rate']:.2%}) | {orders} | {r['all_three_pass']} "
                     f"| {r['mean_mass_kg']:.1f} | {mass} | {r['trial_evals']} | {r['new_fea']} "
                     f"| {r['mean_cold_measured_s']:.2f} | {r['mean_margin_1pct']:+.3f} / "
                     f"{r['min_margin_1pct']:+.3f} | {r['strict_and_low_pass']} |")
    lines += [
        "",
        "Selected kg and 1% margins include the least-violating design on failed trials. Passing kg is a "
        "descriptive subset. First-use charges depend on execution order. Cold seconds sum the measured "
        "compile and evaluation times for six distinct designs per trial, counting reused timings at full "
        f"cost. Validated measurements took {a['total_measured_s']:.2f} s. The campaign loop took "
        f"{payload['campaign_seconds']:.2f} s including replay and control overhead in this invocation.",
        "",
        "The primary gate requires stress ≤250 MPa, strength utilization ≤0.90, both deflection ratios ≤1, "
        "both 2% peaks ≤6.0 mm/s²/N across 1.35–3.30 Hz and minimum full-state signed buckling factor ≥2.2. "
        "Seat reaction must be positive and minimum rail reaction ≥6 kN, with the site wheel limit and "
        "nominal, proof and parked overturning factors ≥1.50, 1.50 and 1.25. Other gates cover walking "
        "frequency, stiffness, portal, interface, deck plate, fabrication and zero internal penetration. "
        "Unloaded and loaded clearance require ≥150 mm for the structure and positive truck clearance "
        "against all site prisms, using certified bounds or exact distance. The separate 1% audit is "
        "6.0 minus the worse peak in mm/s²/N. Negative margins are exceedances.",
        "",
        "### Failure counts for selected designs",
        "",
    ]
    for arm in ARMS:
        failures = payload["summary"][arm]["gate_failures"]
        detail = ", ".join(f"{k} {v}" for k, v in sorted(failures.items())) or "none"
        lines.append(f"- {arm} recorded {detail}.")
    lines += [
        "",
        "A cell may fail several gates. The modal ledger groups the controlling mode into six channels "
        "and preserves zero independent splice energy. Governing peak and diagnosis are retained per design.",
        "",
        "## Preregistered paired contrasts",
        "",
        "The three orders were averaged within each bridge. Every contrast has **24 bridge clusters**. "
        "Differences are A minus B. Positive pass differences and negative mass differences favor A on "
        "that individual metric. Intervals are paired percentile bootstrap intervals with 20,000 resamples. "
        "Two-sided exact sign flips count all 16,777,216 assignments including ties. Holm adjusts the six "
        "deterministic tests jointly at 0.05. The library's Monte Carlo audit is retained separately.",
        "",
        "| A | B | Endpoint | Δ | Paired 95% CI | Raw p | Holm p | Higher / tie / lower | Holm decision |",
        "|---|---|---|---:|---:|---:|---:|---:|---|"]
    for c in payload["statistics"]["contrasts"]:
        scale = 100 if c["metric"] == "solved" else 1
        unit = "pass (pp)" if scale == 100 else "mass (kg)"
        decision = "reject" if c["significant_holm"] else "retain"
        lines.append(f"| {c['arm_a']} | {c['arm_b']} | {unit} | {scale*c['mean_delta']:+.3f} | "
                     f"[{scale*c['ci_95_low']:+.3f}, {scale*c['ci_95_high']:+.3f}] | "
                     f"{c['p_value_raw']:.10g} | {c['p_value_holm']:.10g} | {c['wins']} / "
                     f"{c['ties']} / {c['losses']} | {decision} |")
    lines += [
        "",
        "A retained null does not establish equivalence. These are synthetic, stratified sites. "
        "Within-stream learning couples later sites to earlier ones, so the paired sign-flip analysis "
        "is a protocol check conditional on exchangeability, with no independent population validation.",
        "",
        "## Causal transfer audit",
        "",
        f"The scheduler replayed {payload['schedule']['n_streams']} isolated streams and "
        f"{payload['schedule']['n_records']} records. The three causal graphs started empty. "
        f"They promoted {m['promotions']} zero-clash, measured improvements and applied "
        f"{m['applied']} transfers. {m['selected_transfers']} became selected designs. "
        f"The diagnosis score improved {m['improved']} times, tied {m['unchanged']} times and "
        f"worsened {m['worsened']} times. The breaker flagged {m['negative_transfer_events']} "
        f"negative events including {m['induced_clashes']} induced clashes. A card may describe "
        "partial progress on a failed site. Only the complete strict gate counts toward pass rate.",
        "",
        "The four preregistered future arms " + ", ".join(f"`{arm}`" for arm in FUTURE)
        + " have no observations or p-values. No conclusion about model performance follows.",
        "",
        "Use `--offline` to recompile the initial meshes, replay all decisions and prefixes, recompute "
        "the statistics, and compare the sealed files without another response solve.",
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def _derive(spec, cohort, book):
    records, logs, schedule = campaign(spec, cohort, book)
    accounting = book.accounting()
    integrity = verify_spec(spec, records)
    stats = analyze(spec, records)
    rows, summary, memory = summarize(logs, book)
    require(sum(r["new_fea"] for r in rows) == accounting["real_evaluations"], "Charge mismatch")
    return dict(accounting=accounting, integrity=integrity, statistics=stats, coverage=coverage(cohort),
                summary=summary, memory=memory, schedule=schedule, trials=logs), _csv(rows)


def execute(live=False):
    # A second --run verifies the existing commitment and never reruns the cohort.
    live = live and not EVIDENCE.exists()
    if live:
        require(_GUARD["installed"] and all(os.environ.get(k) == "1" for k in THREAD_KEYS),
                "The campaign requires the guarded single-thread CLI")
    spec = _plan(live)
    cohort = _inputs(spec, live)
    if live:
        book = EvaluationBook(spec, journal=JOURNAL)
        start = perf_counter()
        results, table = _derive(spec, cohort, book)
        seconds = perf_counter() - start
        require(_GUARD["network_attempts"] == _GUARD["launch_attempts"] == 0, "Isolation violation")
        completed = utc()
        elapsed = (datetime.fromisoformat(completed) -
                   datetime.fromisoformat(book.entries[0]["started_utc"])).total_seconds()
        doc = dict(schema=VERSION, sealed_utc=spec.sealed_utc, completed_utc=completed, elapsed_s=elapsed,
                   preregistration_sha256=spec.preregistration_sha256, campaign_seconds=seconds,
                   execution=dict(threads={key: os.environ[key] for key in THREAD_KEYS}, process_count=1,
                                  online_calls=_GUARD["network_attempts"],
                                  external_launches=_GUARD["launch_attempts"], paid_tokens=0,
                                  sequential_invocations=1 + int(bool(book.lost)),
                                  audit_guard_enabled=_GUARD["installed"],
                                  future_arms_executed=[], engineering_release=False),
                   evaluation_ledger=book.entries, **results, engineering_release=False)
        report = _report(doc)
        _write_once(CSV, table)
        _write_once(REPORT, report)
        doc["file_hashes"] = _digests(spec)
        _write_once(EVIDENCE, _json(seal(doc)))
    else:
        doc = unseal(json.loads(EVIDENCE.read_bytes()))
        require(doc["preregistration_sha256"] == spec.preregistration_sha256
                and doc["sealed_utc"] == spec.sealed_utc and doc["schema"] == VERSION,
                "Unbound evidence")
        require(doc["file_hashes"] == _digests(spec), "File hash mismatch")
        audit = doc["execution"]
        require(audit["threads"] == {k: "1" for k in THREAD_KEYS} and audit["process_count"] == 1
                and audit["online_calls"] == audit["external_launches"] == audit["paid_tokens"] == 0
                and audit["audit_guard_enabled"] and not audit["future_arms_executed"],
                "Execution boundary violation")
        book = EvaluationBook(spec, entries=doc["evaluation_ledger"])
        require(audit["sequential_invocations"] == 1 + int(bool(book.lost))
                and doc["elapsed_s"] == (datetime.fromisoformat(doc["completed_utc"]) -
                    datetime.fromisoformat(book.entries[0]["started_utc"])).total_seconds(),
                "Invalid elapsed time or invocation count")
        results, table = _derive(spec, cohort, book)
        for key, value in results.items():
            require(causal.canonical_normalize(value) == doc[key], f"Offline mismatch in {key}")
        require(CSV.read_bytes() == table and REPORT.read_bytes() == _report(doc), "Presentation mismatch")
    print(f"PASS {'run' if live else 'offline'} | 24 clusters | 216 trials | "
          f"{doc['accounting']['real_evaluations']} physical charges | {len(book.responses)} validated "
          f"| release=false | "
          f"evidence SHA-256 {sha256(EVIDENCE.read_bytes()).hexdigest()}", flush=True)
    return doc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--run", action="store_true", help="seal first, then run in memory")
    modes.add_argument("--offline", action="store_true", help="verify without a response solve")
    args = parser.parse_args(argv)
    _isolate()
    execute(args.run)


if __name__ == "__main__":
    main()
