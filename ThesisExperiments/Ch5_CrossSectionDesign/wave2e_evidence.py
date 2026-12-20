"""Generate or validate the Wave 2E machine evidence ledger.

Default mode writes the new 2E JSON and Markdown report from repository inputs.
``--offline`` only re-reads those files and validates their internal contract.
No mode starts CAD, MAPDL, archive submission, or an online LLM call.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from wave2e_cases import DOCS, assemble_offline


DOC = DOCS / "wave2_2e_asymmetric_topology_angle.json"
REPORT = DOC.with_suffix(".md")


def _sha(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf8")).hexdigest()


def markdown(data: dict) -> str:
    def number(value, digits=3):
        return "?" if value is None else f"{value:.{digits}f}"

    def run_state(run: dict) -> str:
        return "ARCHIVED / 11 steps / 0E-0W" if run.get("valid_11_step") else str(run.get("status", "NOT_FOUND"))

    def metrics(row: dict) -> dict:
        mapdl = row.get("mapdl", {})
        return (mapdl.get("run", {}).get("metrics", {})
                if isinstance(mapdl.get("run"), dict) else mapdl.get("metrics", {}))

    def case_line(name: str) -> str:
        row = data["cases"][name]
        m = metrics(row)
        run = row["mapdl"]["run"]
        return (f"| {name} | {row['design']['arm_angle_deg']:.3f} | "
                f"{m.get('mass_kg', 0):.3f} | {number(m.get('lc2_beam_uymin_mm'))} | "
                f"{number(m.get('lc2_global_uymin_mm'))} | {number(m.get('lc2_peak_stress_mpa'))} | "
                f"{number(m.get('min_support_rfy_n'))} | {number(m.get('lc7_max_mpa'))} | "
                f"{number(m.get('clearance_3d_min_mm'))} | {run_state(run)} |")

    screen = data["blindzone_reassessment"]["half_bay_asymmetric_angle_screen"]
    lines = [
        "# Wave 2 / Batch 2E precise repair evidence",
        "",
        "This report covers only wave 2 batch 2E. It does not promote an APDL concept candidate to native CAD verification or engineering release.",
        "",
        f"- Convention lock `{data['convention_version']}`",
        f"- Branch `{data['branch']}`",
        f"- Baseline `{data['baseline_head'][:7]}`",
        f"- `engineering_release={data['engineering_release']}` and `whole_vehicle_verified={data['whole_vehicle_verified']}`",
        "",
        "## 1. 2E geometry controls and the 60-row blind-zone reassessment",
        "",
        "The screen used independent left and right N2 counts, a 610 mm half-bay, and sampled arm angles from 30 deg to 45 deg. It evaluated the sealed 2B input snapshot through the continuous bridge geometry kernel. Native SolidWorks and same-candidate RST evidence remain separate.",
        "",
        f"- Rows evaluated `{screen['evaluated_rows']}`",
        f"- Candidate combinations evaluated `{screen['evaluated_candidate_combinations']}`",
        f"- Search-domain unlocks `{screen['search_domain']['unlock_count']}` with IDs `{', '.join(screen['search_domain']['unlock_ids']) or 'none'}`",
        f"- APDL-concept unlocks `{screen['apdl_concept_domain']['unlock_count']}` with IDs `{', '.join(screen['apdl_concept_domain']['unlock_ids']) or 'none'}`",
        f"- CAD-verified unlocks `{screen['cad_verified_domain']['unlock_count']}` with IDs `none`",
        f"- Remaining unresolved sections `{screen['unresolved']['count']}`",
        "",
        "| layer | unlock count | detail IDs |",
        "|---|---:|---|",
        f"| search_domain | {screen['search_domain']['unlock_count']} | {', '.join(screen['search_domain']['unlock_ids']) or 'none'} |",
        f"| apdl_concept_domain | {screen['apdl_concept_domain']['unlock_count']} | {', '.join(screen['apdl_concept_domain']['unlock_ids']) or 'none'} |",
        f"| cad_verified_domain | {screen['cad_verified_domain']['unlock_count']} | none |",
        "",
        "| unresolved primary reason | count |",
        "|---|---:|",
    ]
    for reason, count in screen["unresolved"]["reason_distribution"].items():
        lines.append(f"| {reason} | {count} |")
    lines.extend([
        "",
        "The only offline candidate is `G21_new`. Its search-domain representative uses N2 8/8 at 45 deg, with 184.640 mm minimum planar clearance and 3266.123 mm maximum reach. Its APDL-concept representative uses N2 7/7 with a 610 mm half-bay on both sides at 45 deg, with 184.640 mm clearance and 3266.147 mm reach. Both remain `MAPPING_REVIEW_REQUIRED` and neither is CAD-verified.",
        "",
        "## 2. Four topology comparison",
        "",
        "The table reports the saved 11-step RST readback. LC2 displacements use the beam tip and global vertical displacement fields. Stress is the raw LC2 EMS peak. The 3D clearance is the loaded rotated-trace minimum.",
        "",
        "| topology | mass kg | LC2 beam UY min mm | LC2 global UY min mm | LC2 peak stress MPa | 3D clearance mm |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for name in ("standard", "FRXFR", "K_BRACE", "X_BRACE"):
        m = metrics(data["topology"][name])
        lines.append(f"| {name} | {number(m.get('mass_kg'))} | {number(m.get('lc2_beam_uymin_mm'))} | {number(m.get('lc2_global_uymin_mm'))} | {number(m.get('lc2_peak_stress_mpa'))} | {number(m.get('clearance_3d_min_mm'))} |")
    lines.extend([
        "",
        "## 3. Repaired angle, asymmetric, half-bay, and wide-flat control cases",
        "",
        "Positive cases are listed with the repaired P11/P18 support coupling and P16 end-tower following behavior. The wide-flat case is a deliberate collision control. It retains a healthy structural response while its 3D clearance records the collision.",
        "",
        "| case | arm angle deg | mass kg | LC2 beam UY min mm | LC2 global UY min mm | LC2 peak stress MPa | min LC2 support RFY N | LC7 max MPa | 3D clearance mm | RST |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ])
    for name in ("asymmetric_half_x", "angle_36", "angle_42", "wide_flat_36_control"):
        lines.append(case_line(name))
    lines.extend([
        "",
        "| case | A MPa | B MPa | C MPa | limits A/B/C MPa |",
        "|---|---:|---:|---:|---|",
    ])
    for name in ("asymmetric_half_x", "angle_36", "angle_42", "wide_flat_36_control"):
        m = metrics(data["cases"][name])
        abc = m.get("lc2_stress_abc_mpa", {})
        lim = m.get("lc2_stress_abc_limits_mpa", {})
        lines.append(f"| {name} | {number(abc.get('A'))} | {number(abc.get('B'))} | {number(abc.get('C'))} | {number(lim.get('A'))} / {number(lim.get('B'))} / {number(lim.get('C'))} |")
    lines.extend([
        "",
        "### Retained obsolete diagnostic records",
        "",
        "The following directories remain on E: unchanged. They are evidence of the defect that motivated this repair and are excluded from positive-case acceptance.",
        "",
        "| directory | status | LC2 beam UY min mm | LC2 global UY min mm | LC2 peak stress MPa | 3D clearance mm |",
        "|---|---|---:|---:|---:|---:|",
    ])
    for case_id, row in data.get("deprecated_diagnostics", {}).items():
        m = row.get("metrics", {})
        lines.append(f"| `{case_id}` | DEPRECATED_DIAGNOSTIC | {number(m.get('lc2_beam_uymin_mm'))} | {number(m.get('lc2_global_uymin_mm'))} | {number(m.get('lc2_peak_stress_mpa'))} | {number(m.get('clearance_3d_min_mm'))} |")
    lines.extend([
        "",
        "## 4. Native CAD boundary and archive state",
        "",
        f"Saved-copy count is `{data['solidworks']['probe']['saved_copy_count']}`. Native verification remains `{data['solidworks']['probe']['native_success_claim']}`. The positive interactive mapping is `{data['solidworks']['positive_interactive']['mapping_status']}` and the negative mapping is `{data['solidworks']['negative_interactive']['mapping_status']}`.",
        "",
        f"The 2E archive ledger reports `{data['archive']['valid_2e_large_results']}` valid large result records and `pending={data['archive']['pending']}`. The wide-flat control is retained as a collision comparison and is not a positive clearance case.",
        "",
        "## 5. Acceptance boundary",
        "",
        "All positive 2E cases require the LC2 beam/global displacement difference to remain below 5 mm, positive four-support RFY, stress combinations below the Q355B A/B/C limits, LC7 in the normal range, and loaded 3D clearance of at least 150 mm. `engineering_release` remains false.",
        "",
        "```text",
        "python -B -X utf8 ThesisExperiments\\Ch5_CrossSectionDesign\\wave2e_evidence.py",
        "python -B -X utf8 ThesisExperiments\\Ch5_CrossSectionDesign\\wave2e_evidence.py --offline",
        "```",
        "",
    ])
    return "\n".join(lines)


def validate(data: dict) -> None:
    if data.get("convention_version") != "0A-2E":
        raise ValueError("2E convention version mismatch")
    if data.get("engineering_release") is not False or data.get("whole_vehicle_verified") is not False:
        raise ValueError("2E must remain unreleased")
    if len(data.get("boundary_audit", [])) != 2:
        raise ValueError("boundary audit is incomplete")
    if data["blindzone_reassessment"]["remaining_fixed_rail_blindzones"] != 60:
        raise ValueError("2B remaining fixed-rail blindzone count changed")
    screen = data["blindzone_reassessment"]["half_bay_asymmetric_angle_screen"]
    if not screen.get("evaluated"):
        raise ValueError("2E blind-zone screen was not evaluated")
    if screen["cad_verified_domain"]["unlock_count"] != 0:
        raise ValueError("CAD-verified domain must remain empty")
    if screen["unresolved"]["count"] + screen["search_domain"]["unlock_count"] != 60:
        raise ValueError("2E blind-zone partition is incomplete")
    for name in ("standard", "FRXFR", "K_BRACE", "X_BRACE"):
        row = data["topology"][name]
        if not row["connected"] or not row["brace_angle_ok"]:
            raise ValueError(f"topology audit failed: {name}")
        if not row.get("mapdl", {}).get("valid_11_step"):
            raise ValueError(f"real 11-step topology evidence missing: {name}")
    for name in ("angle_36", "angle_42", "wide_flat_36_control"):
        if not data["cases"][name]["mapdl"].get("real_solve") or data["cases"][name]["mapdl"]["step_count"] != 11:
            raise ValueError(f"step contract failed: {name}")
    if not data["cases"]["asymmetric_half_x"]["mapdl"].get("real_solve"):
        raise ValueError("real 11-step asymmetric half-bay evidence missing")
    if data["solidworks"]["positive_interactive"]["mapping_status"] != "MAPPED":
        raise ValueError("positive interactive mapping evidence missing")
    if data["solidworks"]["negative_interactive"]["mapping_status"] != "MAPPING_REVIEW_REQUIRED":
        raise ValueError("negative interactive refusal evidence missing")
    for name in ("asymmetric_half_x", "angle_36", "angle_42"):
        metrics = data["cases"][name]["mapdl"]["run"].get("metrics", {})
        beam = metrics.get("lc2_beam_uymin_mm")
        global_uy = metrics.get("lc2_global_uymin_mm")
        if beam is None or global_uy is None or abs(beam - global_uy) >= 5.0:
            raise ValueError(f"LC2 beam/global displacement contract failed: {name}")
        if metrics.get("min_support_rfy_n", -1.0) <= 0.0:
            raise ValueError(f"negative LC2 support reaction: {name}")
        if metrics.get("clearance_3d_min_mm", -1.0) < 150.0:
            raise ValueError(f"3D clearance contract failed: {name}")
        for key, value in metrics.get("lc2_stress_abc_mpa", {}).items():
            if value >= metrics.get("lc2_stress_abc_limits_mpa", {}).get(key, 0.0):
                raise ValueError(f"LC2 stress contract failed: {name}/{key}")
        if metrics.get("lc7_max_mpa", 1.0e9) >= 264.9:
            raise ValueError(f"LC7 stress contract failed: {name}")
    if set(data.get("deprecated_diagnostics", {})) != {
            "asym_half_x_36_p11beamnearest3_2e",
            "angle_36_p11beamnearest3_2e",
            "angle_42_p11beamnearest3_2e"}:
        raise ValueError("deprecated 2E diagnostic records are incomplete")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.offline:
        data = json.loads(DOC.read_text(encoding="utf8"))
        validate(data)
        if REPORT.read_text(encoding="utf8") != markdown(data):
            raise ValueError("2E report does not match JSON")
        print("OFFLINE wave2_2e OK", _sha(data))
        return 0
    data = assemble_offline()
    validate(data)
    DOC.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    REPORT.write_text(markdown(data), encoding="utf8")
    print("GENERATED", DOC, REPORT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

