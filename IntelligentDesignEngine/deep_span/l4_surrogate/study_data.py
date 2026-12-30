"""Lightweight Wave 1B record and provenance checks. No solver imports here."""
from __future__ import annotations

import base64
from collections import Counter
import hashlib
import json
import lzma
import math
from pathlib import Path
import zlib

import numpy as np

from .lobo_benchmark import observations_from_l4_physics_records
from .schema import (BASE_RESPONSE_CHANNELS, DAMPING_RATIOS, DEFAULT_SAFETY_LIMITS, SUPPORT_CHANNELS,
                     canonical_sha256, channel_passes, require, validate_sha256, verify_seal)
from .spectral_prior import DESCRIPTOR_NAMES, exact_harmonic_transfer_peaks

DOCS = Path(__file__).resolve().parents[3] / "docs" / "l4_wave1"
BRIDGES = tuple(f"F{i:02}" for i in range(1, 13)) + ("C01_ASYM_DUCT_26M", "C02_DEEP_TWIN_OBS_38M")
FRAMES = ("uniform", "haunched_root", "fish_belly")
WEBS = ("pratt", "warren", "k_brace", "x_brace")
STAYS = ("none", "transverse_x", "spatial_xz")
DOE_NAME = "l4_b_doe_observations.json"
N_SLOTS = 12
N_WALKING = 18
HEAD = "ab7689bea1c8d5bff0a200677f107174157f8ae9"


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def json_bytes(payload) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, allow_nan=False, sort_keys=True,
                       separators=(",", ":")) + "\n").encode("utf-8")


# Fresh calls share a prescription and a physical identity with their DOE
# counterpart. Keep every run-dependent field, including the 24 roots and
# both signed landing histories, so each new seal is independently checkable.
_SHARED_INPUTS = ("spec", "recipe", "descriptors", "physical_design_zlib_b64")


def pack_repeat(record):
    dynamic = {k: v for k, v in record.items() if k not in _SHARED_INPUTS}
    return base64.b64encode(zlib.compress(json_bytes(dynamic))).decode("ascii")


def unpack_repeat(encoded, original):
    dynamic = json.loads(zlib.decompress(base64.b64decode(encoded, validate=True)))
    require(set(dynamic) == set(original)-set(_SHARED_INPUTS), "repeat solver record schema")
    return dict(dynamic, **{k: original[k] for k in _SHARED_INPUTS})


def pack_load_book(encoded, expected):
    """Keep the exact M2 serialization, including vector order and signed moments."""
    require(digest(encoded) == expected, "load book does not match solved design")
    return base64.b64encode(lzma.compress(encoded, preset=1)).decode("ascii")


def verify_load_books(payload):
    require(canonical_sha256(payload["recipe_plan"]) == payload["recipe_plan_sha256"],
            "prescription plan SHA-256")
    books = payload["load_books_xz_b64"]
    require(set(books) == {r["observation_id"] for r in payload["records"]}, "load book inventory")
    # Process one design at a time and never expand the floating-point arrays
    # into Python objects. A book includes every nodal load, metadata and settlement.
    for row in payload["records"]:
        encoded = books[row["observation_id"]]
        decoder = lzma.LZMADecompressor(memlimit=16*1024**2)
        raw = decoder.decompress(base64.b64decode(encoded, validate=True), max_length=32*1024**2)
        require(decoder.eof and not decoder.unused_data and digest(raw) == row["load_sha256"],
                "load book SHA-256")


def publish(path: Path, raw: bytes) -> None:
    """Only publish complete files, preserving a previous run until replacement."""
    require(path.name.startswith("l4_b_"), "invalid Wave 1B destination")
    working = path.with_name(path.name + ".writing")
    require(not working.is_symlink(), "unexpected staging link")
    working.write_bytes(raw)
    working.replace(path)


def ingest(records):
    """The entire walking spectrum is retained, including out-of-band tails."""
    return observations_from_l4_physics_records(
        records, n_modes=N_WALKING, strict=True, allow_prior_fallback=False, admissible_only=False)


def check_transfer(observation):
    peaks = exact_harmonic_transfer_peaks(*observation.transfer_coordinates())
    errors = {}
    for damping in DAMPING_RATIOS:
        key = f"{100*damping:.1f}"
        for axis, calculated in zip("zy", peaks[damping], strict=True):
            ref = getattr(observation, "broadband_" + axis + "_by_damping")[key]
            rel = abs(float(calculated[0]) - ref) / max(1e-12, ref)
            require(rel < 1e-10, f"{observation.observation_id} {axis} {key}% transfer mismatch")
            errors[axis.upper() + key] = rel
    return errors


def _verify_geometry(rec, raw):
    """Bind the stored M2 identity to the recipe, inventory and geometric gate."""
    design = json.loads(raw)
    spec, rx, stable = rec["spec"], rec["recipe"], rec["stability"]
    require(all(spec["bridge"][k] == v for k, v in design["bridge_profile"].items())
            and len(design["members"]) == stable["beams"] == rec["modal_state"]["consistent_kg_audit"]["beams"]
            and len(design["nodes"]) == stable["nodes"]
            and len(design["rigid_links"]) == stable["rigid_links"]
            and sorted({m["material_grade"] for m in design["members"]}) == rec["beam_grades"],
            "physical design inventory")
    require((rx["frame"], rx["web"], rx["stay"], rx["depth"], rx["delta"])
            == (spec["framing_mode"], spec["web_topology"], spec["portal_stays"],
                spec["depth"], spec["root_depth_delta_mm"]), "unmatched prescription")
    # M2 gives three families conventional names that coarsen the actual
    # web/stay topology. Always count distinct designs from the graph above.
    family = "/".join((rx["frame"], rx["stay"], "+".join(rx["web"])))
    if rx["frame"] == "fish_belly":
        family = "fishbelly_lower_tie_hybrid"
    elif rx["frame"] == "haunched_root" and rx["stay"] == "spatial_xz":
        family = "haunched_aframe_spatial_stay"
    elif rx["frame"] == "uniform" and rx["stay"] == "none" and set(rx["web"]) == {"warren"}:
        family = "vertical_portal_warren"
    require(rec["topology_family"] == family, "topology label")
    validate_sha256(rec["load_sha256"], "load_sha256")
    require(set(rec["geometry_flags"]) == {"clash_guard", "deck_plate", "interface_lock",
                                         "loaded_clearance", "portal"}
            and rec["clearance"]["clearance_pass"] is True
            and rec["clearance"]["cases"] == rec["states"]+1, "unloaded or loaded clearance missing")
    d, span, rails = rec["descriptors"], spec["bridge"]["span"], spec["rails"]["positions"]
    cross_checks = dict(span_scale=span/40000, mass_ratio=rec["mass_kg"]/(0.4*span),
                        span_to_depth_ratio=span/(d["depth_profile_factor"]*spec["depth"]),
                        rail_count=len(rails), gauge_ratio=(max(rails)-min(rails))/span,
                        load_intensity_ratio=spec["rated_capacity_kn"]/15,
                        splice_rotational_compliance=0.)
    require(all(math.isclose(d[k], v, rel_tol=1e-12) for k, v in cross_checks.items()),
            "physical descriptor inconsistency")


def recorded_gate(obs):
    """Replay the recorded five-channel label only for unextended Wave 1B rows.

    This is a provenance check. Live screening always requires all eight gates.
    """
    if obs.unobserved_channels == SUPPORT_CHANNELS:
        limits = DEFAULT_SAFETY_LIMITS.as_channel_dict(obs.stress_limit_mpa)
        return all(channel_passes(k, getattr(obs, k), limits[k]) for k in BASE_RESPONSE_CHANNELS)
    return obs.is_mechanically_safe()


def verify_record(rec, obs, *, transfer=True):
    require(verify_seal(rec), "DOE record seal")
    require(rec["engineering_release"] is False and rec["solver_converged"] is True
            and rec["zero_clash_verified"] is True and obs.is_admissible_for_training(), "ineligible record")
    require(rec["bridge_id"] == rec["spec"]["name"] == obs.bridge_id in BRIDGES, "bridge mismatch")
    require(digest(json_bytes(rec["spec"])[:-1]) == rec["structural_graph_sha256"], "Level3Graph seal")
    raw = zlib.decompress(base64.b64decode(rec["physical_design_zlib_b64"], validate=True))
    require(digest(raw) == rec["physics_sha256"] == rec["modal_state"]["physics_sha256"]
            == obs.physics_sha256, "M2 physical design hash")
    _verify_geometry(rec, raw)
    guard = rec["clash_guard"]
    require(guard["zero_clash"] is True and guard["internal_mm3"] == guard["bridge_mm3"] == 0.0
            and not guard["clashes"] and guard["clash_count"] == 0, "clashing design")
    require(all(x is True for x in rec["geometry_flags"].values())
            and rec["geometry_flags"]["loaded_clearance"] and rec["stability"]["passed"] is True
            and rec["stability"]["minimum_eigenvalue"] > 0, "geometry or stability failed")
    require(set(rec["descriptors"]) == set(DESCRIPTOR_NAMES)
            and obs.descriptors == rec["descriptors"], "descriptor mismatch or fallback")
    state = rec["modal_state"]
    require(len(state["hz"]) == len(obs.hz) == N_WALKING and obs.hz[-1] > 3.30
            and all(x <= y for x, y in zip(obs.hz, obs.hz[1:]))
            and obs.side_participation_y is not None and obs.side_participation_z is not None,
            "missing or truncated walking spectrum")
    audit = state["consistent_kg_audit"]
    labels, roots = audit["evaluated_state_labels"], audit["evaluated_lambda_cr"]
    require(audit["method"] == "full_dof_signed_kg" and audit["screened"] is True
            and len(labels) == len(set(labels)) == len(roots) == 24
            and len(set(audit["evaluated_state_indices"])) == len(audit["evaluated_state_indices"]) == 24
            and all(0 <= j < rec["states"] for j in audit["evaluated_state_indices"])
            and all(math.isfinite(v) and v > 0 for v in roots)
            and audit["all_state_count"] == rec["states"] >= 24
            and min(roots) == state["lambda_cr"] == obs.lambda_cr
            and labels[roots.index(min(roots))] == state["governing_state"], "consistent K_G minimum")
    require(rec["stress_limit_mpa"] == obs.stress_limit_mpa == 250.
            and obs.live_deflection_ratio == max(state["static_deflection"].values())
            and obs.stress_mpa == state["static_stress_mpa"]
            and recorded_gate(obs) is rec["mechanically_safe"], "mechanical gate")
    require(rec["t3_verified"] == (not rec["t3_failures"]) == (max(rec["t3_ratios"].values()) <= 1)
            and set(rec["t3_failures"]) == {k for k,v in rec["t3_ratios"].items() if v > 1},
            "T3 verdict")
    require(set(rec["damping"]) == {"1.0", "2.0", "3.0"}
            and obs.broadband_z_acc == rec["damping"]["2.0"]["Z"]["acc"]
            and obs.broadband_y_acc == rec["damping"]["2.0"]["Y"]["acc"], "nominal damping")
    require(rec["solve_seconds"] > 0 and math.isfinite(rec["solve_seconds"]), "solver clock")
    if transfer:
        return check_transfer(obs)


def verify_doe(payload, *, transfer=True):
    require(payload["engineering_release"] is False and payload["head"] == HEAD
            and payload["schema"] == "L4-B-DOE-1", "invalid DOE provenance")
    records = payload["records"]
    validate_sha256(payload["recipe_plan_sha256"], "recipe_plan_sha256")
    for entry in payload["exclusions"]:
        require(entry["reason"].startswith(("fabrication:", "geometry:", "convergence/geometry:",
                                           "K_G convergence:", "web clash:", "duplicate physical identity"))
                and entry["engineering_release"] is False, "non-geometric exclusion")
    require(payload["ledger_sha256"] == canonical_sha256(
        [[r["payload_sha256"] for r in records], payload["exclusions"]]), "DOE ledger hash")
    verify_load_books(payload)
    obs = ingest(records)
    require(140 <= len(records) == len(obs) <= 168, "DOE size")
    for key in ("physics_sha256", "observation_id", "structural_graph_sha256"):
        require(len({r[key] for r in records}) == len(records), "duplicate " + key)
    counts = Counter(o.bridge_id for o in obs)
    require(set(counts) == set(BRIDGES) and all(10 <= n <= 12 for n in counts.values()), "bridge coverage")
    for bridge in BRIDGES:
        specs = [r["spec"] for r in records if r["bridge_id"] == bridge]
        require([r["observation_id"] for r in records if r["bridge_id"] == bridge] ==
                [f"{bridge}-D{i+1:02d}" for i in range(len(specs))], "observation sequence")
        require(len({(s["framing_mode"], tuple(s["web_topology"]), s["portal_stays"]) for s in specs})
                == len(specs), "repeated topology within bridge")
    require({r["spec"]["framing_mode"] for r in records} == set(FRAMES)
            and {w for r in records for w in r["spec"]["web_topology"]} == set(WEBS)
            and {r["spec"]["portal_stays"] for r in records} == set(STAYS)
            and {"Q355B", "Q460C", "6082-T6"} <= {g for r in records for g in r["beam_grades"]},
            "missing material or topology")
    require({recorded_gate(o) for o in obs} == {True, False}, "missing safety class")
    require(all(len({tuple(r["spec"][k]) for r in records}) > 1 for k in ("root", "mid", "outer", "leg"))
            and len({r["spec"]["rails"]["kn_mm"] for r in records}) > 1
            and len({r["spec"]["depth"] for r in records}) > 1, "missing section or support variation")
    worst = {}
    for r, o in zip(records, obs, strict=True):
        for k, v in (verify_record(r, o, transfer=transfer) or {}).items():
            worst[k] = max(worst.get(k, 0.0), v)
    return obs, worst
