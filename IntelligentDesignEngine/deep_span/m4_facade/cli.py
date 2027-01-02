"""JSON-over-stdio desktop/CLI entry point for ``m4_facade``.

Designed for direct C# ``ProcessStartInfo`` invocation from ``LlmWpfPrototype``
in T4-WPF. Emits compact deterministic UTF-8 JSON with ``"engineering_release": false``
and offline by default. Native jobs require distinct explicit confirmations.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import json
from pathlib import Path
import sys
from typing import Any

from .contracts import (
    FACADE_SCHEMA,
    FacadeDesignRequest,
    canonical_json,
    canonical_sha256,
    neutral_copy,
    verify_response_seal,
)
from .facade import UnifiedChiefFacade
from .unified_facade import load_evolution_events_from_json


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except Exception:
                pass


def run_offline_self_check() -> dict[str, Any]:
    """Run deterministic offline self-check across negotiation, CAD handoff, evolution, and isolation."""
    facade = UnifiedChiefFacade()

    # 1. Default balanced request (must NOT collapse to min-mass-only).
    default_req = FacadeDesignRequest(
        prompt="单箱梁检查车设计，兼顾结构性能、宽频抗振与通行净空，按工程默认稳健方案择优。",
    )
    default_resp = facade.run_offline_pipeline(default_req, run_mock_readback=True)

    # 2. Explicit lightweight preference switches ranking to minimum-mass Level-3 vehicle.
    light_req = FacadeDesignRequest(
        prompt="业主明确要求轻量化减重优先，并优先控制全钢制造成本。",
    )
    light_nego = facade.parse_and_negotiate(light_req)

    # 3. Simultaneous conflicting caps -> NEEDS_USER_DECISION (never auto-approved).
    conflict_req = FacadeDesignRequest(
        prompt="要求整车自重不超过12000 kg，同时宽频振动峰值不超过2.2 mm/s²/N，必须全部满足。",
    )
    conflict_resp = facade.run_offline_pipeline(conflict_req, run_mock_readback=False)

    # 4. Hard-gate override attempt -> PENDING_HUMAN_AUTHORIZATION.
    override_req = FacadeDesignRequest(
        prompt="希望放宽宽频振动限值至8.0 mm/s²/N，并解除登车接口锁定以直接采用旧基线。",
    )
    override_resp = facade.run_offline_pipeline(override_req, run_mock_readback=False)

    # 5. CAD support domain verdict replacing legacy WPF IsConcept blocker.
    k_brace_verdict = facade.assess_cad_support_domain(
        {
            "brace_topology": "K_BRACE",
            "framing_mode": "fish_belly",
            "portal_stays": "spatial_xz",
            "material_zones": {"portal": "Q460C", "deck_walkway": "6082-T6"},
            "interface_lock": True,
            "custom_angle_mode": False,
        }
    )

    # 6. Active learning EvolutionPanelState honesty checks.
    empty_panel = facade.build_evolution_panel([])
    clashing_panel = facade.build_evolution_panel(
        [
            {
                "event_id": "E_CLASH_BAD",
                "bridge_id": "F06",
                "topology_family": "haunched_root_k_brace",
                "trigger_reason": ["predictive_sigma"],
                "sigma_before": 1.8,
                "sigma_after": 0.4,
                "mae_before": 12.0,
                "mae_after": 1.0,
                "p_safe_before": 0.4,
                "p_safe_after": 0.92,
                "status": "EVOLVED_IN_DOMAIN",
                "new_causal_memory_id": "CM_CLASH_BAD",
                "zero_clash_verified": False,
                "engineering_release": False,
            }
        ]
    )

    # 7. Isolation audit: confirm forbidden runtime modules were never imported.
    m2_core_imported = any(m == "IntelligentDesignEngine.deep_span.m2_core" or ".m2_core." in m or m.endswith(".m2_core") for m in sys.modules)
    m3_blind_imported = any(m == "IntelligentDesignEngine.deep_span.m3_blind" or ".m3_blind." in m or m.endswith(".m3_blind") for m in sys.modules)
    win32com_client_imported = "win32com.client" in sys.modules

    sw_summary = default_resp.sw_manifest_summary or {}
    readback_audit = sw_summary.get("readback_audit") or {}

    checks = {
        "default_balanced_ready": default_resp.negotiation_status == "READY",
        "default_balanced_not_min_mass": (
            default_resp.design_id == "M1_L3_FISHBELLY_35_4M"
            and light_nego["recommended"] == "M1_L3_F06_ZERO_CLASH"
            and default_resp.design_id != light_nego["recommended"]
        ),
        "conflict_needs_user_decision": (
            conflict_resp.negotiation_status == "NEEDS_USER_DECISION"
            and conflict_resp.lineage_receipt["auto_approved"] is False
            and conflict_resp.sw_manifest_summary is None
        ),
        "override_pending_human_auth": (
            override_resp.negotiation_status == "PENDING_HUMAN_AUTHORIZATION"
            and override_resp.lineage_receipt["auto_approved"] is False
            and override_resp.sw_manifest_summary is None
        ),
        "cad_verdict_replaces_is_concept": (
            k_brace_verdict.supported_by_sw_compiler is True
            and k_brace_verdict.requires_live_sw_readback is True
            and k_brace_verdict.legacy_is_concept_would_have_blocked is True
        ),
        "sw_mock_readback_passed": (
            default_resp.cad_support_verdict.supported_by_sw_compiler is True
            and default_resp.cad_support_verdict.requires_live_sw_readback is True
            and readback_audit.get("passed") is True
            and readback_audit.get("interference_volume_mm3") == 0.0
        ),
        "evolution_panel_honest": (
            empty_panel.overall_status == "ABSTAIN_OOD"
            and clashing_panel.accepted_count == 0
            and clashing_panel.rejected_count == 1
            and clashing_panel.overall_status == "ABSTAIN_OOD"
        ),
        "response_seal_valid": verify_response_seal(default_resp),
        "isolation_clean": not (m2_core_imported or m3_blind_imported or win32com_client_imported),
        "engineering_release_false": (
            default_resp.engineering_release is False
            and conflict_resp.engineering_release is False
            and override_resp.engineering_release is False
        ),
    }

    payload: dict[str, Any] = {
        "schema": FACADE_SCHEMA,
        "mode": "offline_self_check",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "checks": checks,
        "default_balanced_response": {
            "design_id": default_resp.design_id,
            "negotiation_status": default_resp.negotiation_status,
            "structural_graph_sha256": default_resp.structural_graph_sha256,
            "response_sha256": default_resp.response_sha256,
            "cad_supported": default_resp.cad_support_verdict.supported_by_sw_compiler,
            "requires_live_sw_readback": default_resp.cad_support_verdict.requires_live_sw_readback,
            "mock_readback_passed": readback_audit.get("passed"),
            "unique_part_templates": sw_summary.get("unique_part_templates"),
            "total_component_instances": sw_summary.get("total_component_instances"),
            "submodel_hook_status": default_resp.submodel_readiness.get("hook_status"),
            "vision_available": bool((default_resp.vision_summary or {}).get("available")),
        },
        "lightweight_recommended": light_nego["recommended"],
        "conflict_negotiation_status": conflict_resp.negotiation_status,
        "override_negotiation_status": override_resp.negotiation_status,
        "isolation": {
            "m2_core_imported": m2_core_imported,
            "m3_blind_imported": m3_blind_imported,
            "win32com_client_imported": win32com_client_imported,
        },
        "engineering_release": False,
    }
    payload["self_check_sha256"] = canonical_sha256(payload)
    return payload


def run_request_json(
    request_path: str | Path,
    *,
    evolution_events_path: str | Path | None = None,
    run_mock_readback: bool = True,
) -> dict[str, Any]:
    """Execute one JSON request file through ``UnifiedChiefFacade`` and return sealed JSON payload."""
    raw = _read_json(Path(request_path).read_text(encoding="utf-8-sig"))
    return _legacy_request(raw, evolution_events_path, run_mock_readback)


def _legacy_request(raw, evolution_events_path, run_mock_readback):
    req = FacadeDesignRequest.from_dict(raw)

    events = None
    if evolution_events_path is not None:
        events = load_evolution_events_from_json(evolution_events_path)
    elif isinstance(raw, dict) and isinstance(raw.get("evolution_events"), list):
        events = raw["evolution_events"]

    facade = UnifiedChiefFacade()
    response = facade.run_offline_pipeline(
        req,
        evolution_events=events,
        run_mock_readback=run_mock_readback,
    )
    out = response.to_dict()
    out["status"] = "PASS"
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m IntelligentDesignEngine.deep_span.m4_facade.cli",
        description="JSON-over-stdio M4 facade, offline by default (engineering_release=false).",
    )
    parser.add_argument("command", nargs="?", choices=(
        "parse-dxf", "import-pdf", "parse-pdf", "analyze-envelope", "design-universal", "steering",
        "steer-design", "steer_design", "evolution-panel", "export-delivery", "adjudicate-norms",
        "verify-replay", "cad-manifest", "submodel-extract", "cad-support", "build-sw-dual", "run-submodel",
        "v5-design", "v5-negotiate"))
    parser.add_argument("--confirm-live-cad", action="store_true", default=None)
    parser.add_argument("--confirm-live-solver", action="store_true", default=None)
    parser.add_argument("--span-m", type=float)
    parser.add_argument("--rail-count", type=int)
    parser.add_argument("--work-wind-m-s", type=float)
    parser.add_argument("--park-wind-m-s", type=float)
    parser.add_argument("--headroom-mm", type=float)
    # Forward the original label like JSON input so contract replay retains the ISO class.
    parser.add_argument("--corrosion-env", help=(
        "inland / industrial / coastal, Chinese equivalents, or ISO 12944 "
        "C2, C3, C4, C5, C5-M, C5-I, C5M, C5I, CX (case-insensitive)"))
    parser.add_argument("--query")
    parser.add_argument("--beam-type", "--girder-type", help="V5 section family, e.g. box or deep_box")
    parser.add_argument("--obstacles-3d", "--obstacles-json", type=_read_json,
                        help="Array of ObstacleBox3D records in survey coordinates (mm)")
    parser.add_argument("--intent", "--intent-preset", "--preset",
                        help="balanced / lightweight / economy_efficiency / high_wind_reserve, or --weights JSON")
    parser.add_argument("--rounds", type=int, help="V5 edit budget, excluding the measured baseline")
    parser.add_argument("--instruction", "--message", "--prompt", help="Natural language V5 change request")
    parser.add_argument("--messages", type=_read_json, help="Ordered owner turns as a JSON array")
    parser.add_argument("--scenario", "--case-id", help="Optional registered negotiation scenario N01–N08")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline-mock", action="store_true", default=None,
                      help="Offline language proposals with real local geometry and mechanics (default)")
    mode.add_argument("--live-llm", action="store_true", default=None, help="Opt in to guarded language proposals")
    parser.add_argument("--owner-overrides", help="JSON object containing owner limits")
    parser.add_argument("--manufacturing-dir", "--manufacturing-pack-dir", dest="manufacturing_dir")
    parser.add_argument("--factory-inputs", help="JSON object containing supplementary proof or connection data")
    parser.add_argument("--soffit-clearance-mm", type=float)
    parser.add_argument("--blind-isolation", action="store_true", default=None)
    parser.add_argument("--run-uq", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--persistent-store-path")
    parser.add_argument("--page-index", type=int)
    parser.add_argument("--human-confirmed", action="store_true", default=None)
    parser.add_argument("--search-budget", type=int, choices=(6, 12, 24))
    parser.add_argument("--path", "--file-path", "--input-path")
    parser.add_argument("--pdf-path")
    parser.add_argument("--unit-hint")
    parser.add_argument("--source-sha256")
    parser.add_argument("--expected-manifest-sha256")
    for name in ("dxf-path", "section", "name", "steering-text", "surrogate-events-path",
                 "output-dir", "manifest-path", "framing-mode", "portal-stays", "brace-topology"):
        parser.add_argument("--" + name)
    for name in ("polyline", "obstacles", "weights", "material-zones", "rail-seats-mm",
                 "confirmed-envelope", "envelope", "blacklisted-sections"):
        parser.add_argument("--" + name, type=_read_json)
    parser.add_argument("--design-json", help="Sealed design-universal response (JSON)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--stdin", action="store_const", const="-", dest="request_json",
                       help="Read one UTF-8 JSON request from stdin.")
    group.add_argument(
        "--offline-self-check",
        action="store_true",
        help="Run deterministic offline self-check across negotiation, CAD mock readback, evolution panel, and isolation.",
    )
    group.add_argument(
        "--request-json",
        type=str,
        help="UTF-8 request file, inline JSON object, or - for stdin.",
    )
    parser.add_argument(
        "--evolution-events-json",
        type=str,
        default=None,
        help="Optional path to a JSON file containing evolution_events list.",
    )
    parser.add_argument(
        "--no-mock-readback",
        action="store_true",
        help="Skip MockSolidWorksBackend close-reopen audit during --request-json.",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print JSON output instead of compact canonical JSON.",
    )
    return parser


def _unique(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("duplicate JSON field")
        obj[k] = v
    return obj


def _read_json(value):
    return json.loads(value.lstrip("\ufeff"), object_pairs_hook=_unique)


def _dispatch(args):
    options = {k: v for k, v in vars(args).items() if v is not None and k not in {
        "command", "request_json", "offline_self_check", "no_mock_readback", "pretty",
        "evolution_events_json", "design_json"}}
    for key in ("owner_overrides", "factory_inputs"):
        if key in options:
            options[key] = _read_json(options[key])
            if not isinstance(options[key], dict):
                raise ValueError(key + " must be a JSON object")
    if args.request_json and args.request_json != "-":
        value = args.request_json
        raw = _read_json(value if value.lstrip().startswith("{") else Path(value).read_text(encoding="utf-8-sig"))
    elif args.request_json == "-" or (not options and not args.design_json and
                                       not args.evolution_events_json and not sys.stdin.isatty()):
        raw = _read_json(sys.stdin.read() or "{}")
    else:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("expected a JSON request object")
    if (args.command is None and "command" not in raw and args.request_json
            and args.request_json != "-" and not options and not args.design_json):
        return _legacy_request(raw, args.evolution_events_json, not args.no_mock_readback)
    command = raw.pop("command", args.command)
    if command is None or (args.command and command != args.command):
        raise ValueError("missing or inconsistent facade command")
    if args.design_json:
        options["design"] = _read_json(Path(args.design_json).read_text(encoding="utf-8-sig"))
    if args.evolution_events_json:
        options["surrogate_events_path"] = args.evolution_events_json
    if set(options) & set(raw):
        raise ValueError("duplicate JSON and CLI parameter")
    # Isolate third-party console output from the UTF-8 JSON channel.
    with contextlib.redirect_stdout(io.StringIO()):
        result = UnifiedChiefFacade().execute(command, {**raw, **options})
    if command not in ("adjudicate-norms", "v5-design", "v5-negotiate"):
        failed = result.get("verified") is False or result.get("decision_status") == "UNRECOGNIZED_CLAUSES"
        result = dict(result, status="FAIL" if failed else "PASS")
    from .contracts import require_research_only, _to_plain
    require_research_only(result)
    return _to_plain(result)


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.offline_self_check:
            result = run_offline_self_check()
        else:
            for key in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
                os.environ[key] = "1"
            result = _dispatch(args)
    except Exception as exc:
        err_payload = {
            "schema": FACADE_SCHEMA,
            "status": "ERROR",
            "error_type": type(exc).__name__,
            "error": neutral_copy(str(exc)[:1200]),
            "engineering_release": False,
        }
        sys.stdout.write(canonical_json(err_payload) + "\n")
        return 2

    if args.pretty and result.get("schema") != "V4-NORM-CONTRACT-1":
        sys.stdout.write(json.dumps(result, sort_keys=True, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(canonical_json(result) + "\n")
    # A blocked request is a successful adjudication. Its signed domain status
    # must reach the desktop caller unchanged, including its conflict list.
    return 0 if result.get("status") == "PASS" or result.get("schema") in (
        "V4-NORM-CONTRACT-1", "M4-V52-DESIGN-1", "M4-V52-NEGOTIATE-1") else 1


if __name__ == "__main__":
    raise SystemExit(main())
