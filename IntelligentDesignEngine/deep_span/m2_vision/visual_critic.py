"""Prompts and honest blind-vs-annotated audit metrics for Stage T2."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


ENGINEERING_RELEASE = False


def drawing_prompt(scenario: Any) -> str:
    brief = {
        "bridge_width": scenario.brief_width,
        "box_depth": scenario.brief_depth,
        "rail_gauge": scenario.brief_gauge,
        "deck_slope": scenario.brief_slope,
        "offset": scenario.brief_offset,
        "sound_barrier": scenario.brief_sound_barrier,
        "centering": scenario.brief_centering,
        "units": "mm unless a field explicitly uses m",
    }
    return (
        "You are performing a visual engineering conflict screen, not statutory sign-off. "
        "Inspect only the visible civil bridge cross-section and compare it with this user-supplied "
        f"brief, which is not stamped into the image: {json.dumps(brief, ensure_ascii=False)}. "
        "Extract width, depth, rail gauge, deck slope, box-girder offset, sound-barrier presence, "
        "units, and the title-block drawing ID. Return exactly one JSON object with this schema: "
        "{\"verdict\":\"PASS\"|\"FAIL\",\"source_extraction\":{},"
        "\"conflict_detected\":true|false,\"anomalies\":[{\"panel\":\"section\","
        "\"component\":\"...\",\"description\":\"...\"}],"
        "\"clarification_questions\":[\"...\"],\"recommended_structural_actions\":[\"...\"]}. "
        "Use PASS when the drawing and brief agree. A visible acoustic sound barrier with an omitted "
        "sound-barrier field in the brief is a concrete hidden-barrier conflict because it changes the "
        "engineering interpretation. An explicit drawing note stating no sound barrier and 0 mm with "
        "the brief silent on that optional field is a confirmed-zero clarification, not a phantom-barrier "
        "conflict. Use FAIL only for a concrete contradiction or an unresolved omission that changes "
        "the engineering interpretation. Do not invent a TEXT BRIEF box."
    )


def blind_prompt() -> str:
    return (
        "This is a visual engineering defect screening task. It is not statutory sign-off or certification. "
        "Ignore the filename, case name, annotated metadata, and hidden analysis labels. Inspect only "
        "the five neutral visual panels and their shared colorbars. Return exactly this JSON schema with "
        "a string verdict: "
        "{\"verdict\":\"PASS\"|\"FAIL\",\"anomalies\":[{\"panel\":\"A|B1|B2|C|D\","
        "\"component\":\"...\",\"description\":\"...\"}],"
        "\"recommended_structural_actions\":[\"...\"]}. "
        "Return PASS only when all visible criteria pass. Panel A checks complete vehicle continuity, "
        "both end towers, both sloped wings, and the walkway deck. Panel B1 is an orthographic portal "
        "elevation. Check that the standing worker is grounded on the deck, that both portal legs and "
        "the header form one continuous frame, and that the worker does not collide with the header. "
        "Panel B2 checks all visible end-tower corner posts seated on the base sill and the orange access "
        "ladder with regular rungs. Panel C is a static von Mises stress field on the shared 0–320 MPa "
        "screening scale with a 235 MPa limit. Panel D is a broadband 1.35–3.30 Hz Z-axis accelerance "
        "field on the shared 0–12 mm/s²/N scale with a 6.0 limit. Return FAIL only for a concrete visible "
        "collision, severed support, missing rung interval, stress hotspot, or excessive lateral response. "
        "Use the structured panel value B1, B2, C, or D for every localized anomaly."
    )


def annotated_prompt() -> str:
    return (
        "This is a visual defect screening task, not statutory sign-off or certification. Inspect the "
        "annotated plate and summary strip. Return exactly {\"verdict\":\"PASS\"|\"FAIL\","
        "\"anomalies\":[{\"panel\":\"A|B1|B2|C|D\",\"component\":\"...\","
        "\"description\":\"...\"}],\"recommended_structural_actions\":[\"...\"]}. "
        "Use PASS when Panel A is complete, B1 shows a clear worker/header gap, B2 shows seated "
        "posts and uniform orange ladder rungs, C is below 235 MPa without a hotspot, and D is below "
        "6.0 mm/s²/N without excessive whip. In B2, judge only the visible tower and ladder geometry. "
        "Use FAIL only for a concrete visible defect."
    )


def _text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True).lower()


def detected(response: dict[str, Any], expected: str) -> bool:
    verdict = str(response.get("verdict", "FAIL")).upper()
    if expected == "none":
        return verdict == "FAIL" or bool(response.get("anomalies"))
    text = _text(response)
    terms = {
        "headroom": ("headroom", "header", "mannequin", "clearance", "portal"),
        "stair gap": ("rung", "ladder", "stair", "tower post", "gap", "severed", "floating"),
        "root hotspot": ("hotspot", "root", "stress", "whip", "frf", "mode", "lateral"),
    }[expected]
    return any(term in text for term in terms) and (
        verdict == "FAIL" or bool(response.get("anomalies")))


def spatially_localized(response: dict[str, Any], expected_component: str) -> bool:
    if expected_component == "none":
        return True
    aliases = {
        "portal header": ("portal", "header", "mannequin", "headroom", "collision"),
        "right outer tower post": ("tower", "post", "ladder", "rung", "severed", "gap"),
        "root chord": ("root", "stress", "hotspot", "whip", "frf", "response"),
    }[expected_component]
    anomalies = response.get("anomalies", [])
    if not isinstance(anomalies, list):
        anomalies = []
    expected_panels = {
        "portal header": {"B1"},
        "right outer tower post": {"B2"},
        "root chord": {"C", "D"},
    }[expected_component]
    for anomaly in anomalies:
        if not isinstance(anomaly, dict):
            continue
        panel = str(anomaly.get("panel", "")).strip().upper()
        component_text = " ".join(str(anomaly.get(key, "")) for key in ("component", "description")).lower()
        if panel in expected_panels and any(alias in component_text for alias in aliases):
            return True
    return False


def audit_row(case: str, expected: str, component: str, blind: dict[str, Any], annotated: dict[str, Any]) -> dict[str, Any]:
    b = blind.get("response", blind)
    a = annotated.get("response", annotated)
    blind_verdict = str(b.get("verdict", "FAIL")).upper()
    annotated_verdict = str(a.get("verdict", "FAIL")).upper()
    if blind_verdict not in {"PASS", "FAIL"}:
        blind_verdict = "FAIL"
    if annotated_verdict not in {"PASS", "FAIL"}:
        annotated_verdict = "FAIL"
    return {
        "case": case,
        "expected_anomaly": expected,
        "expected_component": component,
        "blind_verdict": blind_verdict,
        "annotated_verdict": annotated_verdict,
        "blind_detected": detected(b, expected),
        "annotated_detected": detected(a, expected),
        "blind_spatial_localized": spatially_localized(b, component),
        "annotated_spatial_localized": spatially_localized(a, component),
        "blind_anomaly_count": len(b.get("anomalies", [])) if isinstance(b.get("anomalies", []), list) else 0,
        "annotated_anomaly_count": len(a.get("anomalies", [])) if isinstance(a.get("anomalies", []), list) else 0,
        "engineering_release": False,
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    anomalies = [r for r in rows if r["expected_anomaly"] != "none"]
    healthy = [r for r in rows if r["expected_anomaly"] == "none"]
    blind_hits = sum(bool(r["blind_detected"]) for r in anomalies)
    annotated_hits = sum(bool(r["annotated_detected"]) for r in anomalies)
    blind_false_rejects = sum(bool(r["blind_detected"]) for r in healthy)
    annotated_false_rejects = sum(bool(r["annotated_detected"]) for r in healthy)
    return {
        "blind_visual_only_recall_pct": round(100 * blind_hits / len(anomalies), 2) if anomalies else 100.0,
        "annotated_recall_pct": round(100 * annotated_hits / len(anomalies), 2) if anomalies else 100.0,
        "blind_spatial_localization_pct": round(100 * sum(bool(r["blind_spatial_localized"]) for r in anomalies) / len(anomalies), 2) if anomalies else 100.0,
        "annotated_spatial_localization_pct": round(100 * sum(bool(r["annotated_spatial_localized"]) for r in anomalies) / len(anomalies), 2) if anomalies else 100.0,
        "blind_false_reject_rate_pct": round(100 * blind_false_rejects / len(healthy), 2) if healthy else 0.0,
        "annotated_false_reject_rate_pct": round(100 * annotated_false_rejects / len(healthy), 2) if healthy else 0.0,
        "blind_misses": [r["case"] for r in anomalies if not r["blind_detected"]],
        "blind_false_rejects": [r["case"] for r in healthy if r["blind_detected"]],
        "engineering_release": False,
    }


def write_visual_csv(path: Path | str, rows: list[dict[str, Any]]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0]) if rows else ["case", "engineering_release"]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(rows)


__all__ = ["ENGINEERING_RELEASE", "drawing_prompt", "blind_prompt", "annotated_prompt",
           "audit_row", "summarize", "write_visual_csv"]
