"""Zero-leakage preregistration, prefix-stream scheduler, and anti-pseudoreplication statistics.

Implements the Blind-24 causal benchmark governance & evaluation engine:
- ``seal_preregistration`` & ``verify_preregistration_integrity``
- ``generate_counterbalanced_orders`` & ``PrefixStreamScheduler``
- ``holm_bonferroni``, ``paired_sign_flip_test``, ``paired_bootstrap_ci``
- ``analyze_bridge_clustered_contrasts`` (strictly bridge-clustered, anti-pseudoreplication)
- ``summarize_cross_backbone_lift`` (multi-backbone generalization comparator)
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
import random
from typing import Any, Mapping, Sequence

import numpy as np

from .schema import (
    BridgeClusterContrast,
    CounterfactualStatsReport,
    CrossBackboneSummary,
    PreregistrationSpec,
    TrialOutcomeRecord,
    enforce_non_release,
    sha256_canonical,
    sha256_file,
)


class PreregistrationIntegrityError(ValueError):
    """Raised when preregistration seal, code hashes, budget caps, or continuation scripts fail audit."""


class PrefixLeakageError(ValueError):
    """Raised on any future-bridge, same-bridge, cross-arm, cross-order, or prefix-digest violation."""


class PseudoreplicationError(ValueError):
    """Raised if statistical aggregation violates independent bridge-cluster accounting."""


def _is_sha256_hex(value: str) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value.lower())


def _resolve_hash_map(
    files: Mapping[str, str | Path] | None,
    raw_hashes: Mapping[str, str] | None,
    label: str,
) -> dict[str, str]:
    resolved: dict[str, str] = {}
    if raw_hashes:
        for key, digest in sorted(raw_hashes.items()):
            d = str(digest).lower()
            if not _is_sha256_hex(d):
                raise ValueError(f"{label}[{key!r}] is not a valid 64-hex SHA-256 digest: {digest!r}.")
            resolved[str(key)] = d
    if files:
        for key, path in sorted(files.items()):
            resolved[str(key)] = sha256_file(path)
    return resolved


def _resolve_single_hash(obj: Any | None, raw_hash: str | None, label: str) -> str:
    if obj is not None and raw_hash is not None:
        computed = sha256_canonical(obj)
        if computed != str(raw_hash).lower():
            raise ValueError(f"{label} object hash ({computed}) disagrees with explicit hash ({raw_hash}).")
        return computed
    if raw_hash is not None:
        d = str(raw_hash).lower()
        if not _is_sha256_hex(d):
            raise ValueError(f"{label}_hash must be a 64-hex SHA-256 string, got {raw_hash!r}.")
        return d
    if obj is not None:
        return sha256_canonical(obj)
    raise ValueError(f"Must supply either {label} or {label}_hash.")


def generate_counterbalanced_orders(
    bridge_ids: Sequence[str],
    *,
    order_names: Sequence[str] = ("Order_A", "Order_B", "Order_C"),
    seed: int = 20261228,
) -> dict[str, tuple[str, ...]]:
    """Generate deterministic counterbalanced arrival orders (e.g., Order_A / Order_B / Order_C)."""
    ids = [str(b) for b in bridge_ids]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("bridge_ids must be a non-empty sequence of unique IDs.")
    names = [str(n) for n in order_names]
    if not names or len(set(names)) != len(names):
        raise ValueError("order_names must be non-empty unique strings.")

    rng = random.Random(seed)
    order_a = list(ids)
    rng.shuffle(order_a)

    n = len(order_a)
    orders: dict[str, tuple[str, ...]] = {}
    for idx, name in enumerate(names):
        if idx == 0:
            seq = list(order_a)
        elif idx == 1:
            # Exact reversal counterbalances early vs late learning positions.
            seq = list(reversed(order_a))
        elif idx == 2:
            # Half-shifted interleaved permutation moves middle bridges to early/late positions.
            half = n // 2
            left = order_a[:half]
            right = order_a[half:]
            seq = []
            for k in range(max(len(left), len(right))):
                if k < len(right):
                    seq.append(right[k])
                if k < len(left):
                    seq.append(left[len(left) - 1 - k])
        else:
            local_rng = random.Random(seed + 1009 * idx)
            seq = list(order_a)
            local_rng.shuffle(seq)
        orders[name] = tuple(seq)
    return orders


def seal_preregistration(
    *,
    spec_id: str,
    arrival_orders: Mapping[str, Sequence[str]],
    arms: Sequence[str],
    hypothesis_family: Sequence[Mapping[str, Any]],
    budget_cap_per_bridge: int,
    total_budget_cap: int,
    code_files: Mapping[str, str | Path] | None = None,
    code_hashes: Mapping[str, str] | None = None,
    action_grammar: Any | None = None,
    action_grammar_hash: str | None = None,
    bridge_generator_spec: Any | None = None,
    bridge_generator_spec_hash: str | None = None,
    continuation_scripts: Mapping[str, str | Path] | None = None,
    continuation_script_hashes: Mapping[str, str] | None = None,
    alpha_fwer: float = 0.05,
    protocol_version: str = "L4-BLIND24-v1",
    sealed_utc: str | None = None,
) -> PreregistrationSpec:
    """Cryptographically seal preregistration before any blind test bridge generation or execution."""
    resolved_code = _resolve_hash_map(code_files, code_hashes, "code_hashes")
    if not resolved_code:
        raise ValueError("Preregistration requires at least one sealed code hash/file.")
    resolved_grammar = _resolve_single_hash(action_grammar, action_grammar_hash, "action_grammar")
    resolved_gen = _resolve_single_hash(bridge_generator_spec, bridge_generator_spec_hash, "bridge_generator_spec")
    resolved_cont = _resolve_hash_map(continuation_scripts, continuation_script_hashes, "continuation_script_hashes")

    if not arrival_orders:
        raise ValueError("arrival_orders must be non-empty.")
    order_dict = {str(k): tuple(str(b) for b in v) for k, v in sorted(arrival_orders.items())}
    first_order = next(iter(order_dict.values()))
    bridge_set = set(first_order)
    n_bridges = len(first_order)
    if n_bridges == 0 or len(bridge_set) != n_bridges:
        raise ValueError("Arrival orders must contain unique non-empty bridge IDs.")
    for oid, seq in order_dict.items():
        if len(seq) != n_bridges or set(seq) != bridge_set:
            raise ValueError(f"Order {oid!r} does not match the exact bridge set of other orders.")
    if len(order_dict) > 1 and n_bridges > 1 and len(set(order_dict.values())) == 1:
        raise ValueError("Counterbalanced arrival_orders cannot all be identical permutations.")

    arms_tuple = tuple(str(a) for a in arms)
    arm_set = set(arms_tuple)
    seen_cids: set[str] = set()
    normalized_hyps: list[dict[str, Any]] = []
    for raw_h in hypothesis_family:
        cid = str(raw_h.get("contrast_id", "")).strip()
        arm_a = str(raw_h.get("arm_a", "")).strip()
        arm_b = str(raw_h.get("arm_b", "")).strip()
        metric = str(raw_h.get("metric", "")).strip()
        direction = str(raw_h.get("direction", "two_sided")).strip()
        family_group = str(raw_h.get("family_group", "primary")).strip()
        if not cid or cid in seen_cids:
            raise ValueError(f"Invalid or duplicate contrast_id in hypothesis_family: {cid!r}.")
        if arm_a not in arm_set or arm_b not in arm_set or arm_a == arm_b:
            raise ValueError(f"Invalid contrast arms ({arm_a!r} vs {arm_b!r}) for preregistered arms {arms_tuple!r}.")
        if not metric:
            raise ValueError(f"Hypothesis {cid!r} missing metric.")
        if direction not in ("two_sided", "greater", "less"):
            raise ValueError(f"Invalid hypothesis direction {direction!r}.")
        seen_cids.add(cid)
        normalized_hyps.append(
            {
                "contrast_id": cid,
                "arm_a": arm_a,
                "arm_b": arm_b,
                "metric": metric,
                "direction": direction,
                "family_group": family_group,
            }
        )

    timestamp = sealed_utc or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    provisional = PreregistrationSpec(
        spec_id=spec_id,
        protocol_version=protocol_version,
        sealed_utc=timestamp,
        code_hashes=resolved_code,
        action_grammar_hash=resolved_grammar,
        bridge_generator_spec_hash=resolved_gen,
        continuation_script_hashes=resolved_cont,
        budget_cap_per_bridge=int(budget_cap_per_bridge),
        total_budget_cap=int(total_budget_cap),
        n_bridges_planned=n_bridges,
        arrival_orders=order_dict,
        arms=arms_tuple,
        hypothesis_family=tuple(normalized_hyps),
        alpha_fwer=float(alpha_fwer),
        preregistration_sha256="0" * 64,
        engineering_release=False,
    )
    seal = sha256_canonical(provisional.payload_without_seal())
    return replace(provisional, preregistration_sha256=seal)


def verify_preregistration_integrity(
    spec: PreregistrationSpec,
    *,
    code_files: Mapping[str, str | Path] | None = None,
    current_code_hashes: Mapping[str, str] | None = None,
    action_grammar: Any | None = None,
    action_grammar_hash: str | None = None,
    bridge_generator_spec: Any | None = None,
    bridge_generator_spec_hash: str | None = None,
    executed_continuation_scripts: Mapping[str, str | Path] | None = None,
    executed_continuation_hashes: Mapping[str, str] | None = None,
    trials: Sequence[TrialOutcomeRecord] | None = None,
    strict: bool = True,
) -> dict[str, Any]:
    """Audit sealed preregistration against live hashes, budget caps, and continuation scripts."""
    violations: list[str] = []
    enforce_non_release(spec.engineering_release, "verify_preregistration_integrity")

    # 1. Verify internal cryptographic self-seal (catches any field tampering).
    expected_seal = sha256_canonical(spec.payload_without_seal())
    if expected_seal != spec.preregistration_sha256:
        violations.append(
            f"Preregistration seal mismatch: expected {spec.preregistration_sha256}, "
            f"recomputed {expected_seal}."
        )

    # 2. Verify code hashes if provided.
    if code_files is not None or current_code_hashes is not None:
        live_code = _resolve_hash_map(code_files, current_code_hashes, "current_code_hashes")
        sealed_keys = set(spec.code_hashes.keys())
        live_keys = set(live_code.keys())
        for missing in sorted(sealed_keys - live_keys):
            violations.append(f"Missing sealed code file in integrity check: {missing!r}.")
        for extra in sorted(live_keys - sealed_keys):
            violations.append(f"Unsealed extra code file detected: {extra!r}.")
        for k in sorted(sealed_keys & live_keys):
            if live_code[k] != spec.code_hashes[k]:
                violations.append(
                    f"Tampered code hash for {k!r}: sealed={spec.code_hashes[k]}, live={live_code[k]}."
                )

    # 3. Verify action grammar hash.
    if action_grammar is not None or action_grammar_hash is not None:
        live_grammar = _resolve_single_hash(action_grammar, action_grammar_hash, "action_grammar")
        if live_grammar != spec.action_grammar_hash:
            violations.append(
                f"Action grammar hash mismatch: sealed={spec.action_grammar_hash}, live={live_grammar}."
            )

    # 4. Verify bridge generator specification hash.
    if bridge_generator_spec is not None or bridge_generator_spec_hash is not None:
        live_gen = _resolve_single_hash(bridge_generator_spec, bridge_generator_spec_hash, "bridge_generator_spec")
        if live_gen != spec.bridge_generator_spec_hash:
            violations.append(
                f"Bridge generator spec hash mismatch: sealed={spec.bridge_generator_spec_hash}, live={live_gen}."
            )

    # 5. Verify executed continuation scripts against authorized sealed registry.
    if executed_continuation_scripts is not None or executed_continuation_hashes is not None:
        exec_cont = _resolve_hash_map(
            executed_continuation_scripts, executed_continuation_hashes, "executed_continuation_hashes"
        )
        for name, digest in sorted(exec_cont.items()):
            if name not in spec.continuation_script_hashes:
                violations.append(f"Unauthorized undocumented continuation script executed: {name!r}.")
            elif spec.continuation_script_hashes[name] != digest:
                violations.append(
                    f"Modified continuation script {name!r}: sealed={spec.continuation_script_hashes[name]}, "
                    f"executed={digest}."
                )

    # 6. Verify trial records for budget caps, arm/order validity, and continuation script seals.
    if trials is not None:
        allowed_cont_digests = set(spec.continuation_script_hashes.values())
        stream_budgets: dict[tuple[str, str, int, str], int] = defaultdict(int)
        for tr in trials:
            if tr.engineering_release is not False:
                violations.append(f"Trial {tr.trial_id!r} violated engineering_release=False.")
            if tr.arm_id not in spec.arms:
                violations.append(f"Trial {tr.trial_id!r} uses unpreregistered arm {tr.arm_id!r}.")
            if tr.order_id not in spec.arrival_orders:
                violations.append(f"Trial {tr.trial_id!r} uses unpreregistered order {tr.order_id!r}.")
            else:
                order_seq = spec.arrival_orders[tr.order_id]
                if not (0 <= tr.arrival_index < len(order_seq)) or order_seq[tr.arrival_index] != tr.bridge_id:
                    violations.append(
                        f"Trial {tr.trial_id!r} bridge/arrival mismatch: order={tr.order_id}, "
                        f"idx={tr.arrival_index}, bridge={tr.bridge_id}."
                    )
            if tr.budget_used > spec.budget_cap_per_bridge:
                violations.append(
                    f"Per-bridge budget overrun in trial {tr.trial_id!r}: "
                    f"budget_used={tr.budget_used} > cap={spec.budget_cap_per_bridge}."
                )
            if tr.continuation_script_sha256:
                if tr.continuation_script_sha256.lower() not in allowed_cont_digests:
                    violations.append(
                        f"Trial {tr.trial_id!r} ran under unauthorized continuation script hash "
                        f"{tr.continuation_script_sha256!r}."
                    )
            stream_key = (tr.arm_id, tr.order_id, tr.seed, tr.backbone_id)
            stream_budgets[stream_key] += tr.budget_used

        for stream_key, total_used in sorted(stream_budgets.items()):
            if total_used > spec.total_budget_cap:
                violations.append(
                    f"Total budget cap overrun for stream {stream_key}: "
                    f"used={total_used} > total_budget_cap={spec.total_budget_cap}."
                )

    report = {
        "passed": len(violations) == 0,
        "violations": violations,
        "preregistration_sha256": spec.preregistration_sha256,
        "engineering_release": False,
    }
    if strict and violations:
        raise PreregistrationIntegrityError("; ".join(violations))
    return report


class PrefixStreamScheduler:
    """Counterbalanced arrival-order scheduler enforcing cryptographic prefix & arm isolation.

    Proves that bridge ``t`` in arrival order ``o`` for ``(arm_id, seed, backbone_id)``
    ONLY observes completed prefix bridges ``< t`` from the EXACT SAME arm, order, seed,
    and backbone (zero future leakage, zero cross-arm contamination).
    """

    def __init__(
        self,
        arrival_orders: Mapping[str, Sequence[str]],
        *,
        allowed_arms: Sequence[str] | None = None,
    ) -> None:
        if not arrival_orders:
            raise ValueError("arrival_orders must be non-empty.")
        self._orders: dict[str, tuple[str, ...]] = {
            str(oid): tuple(str(b) for b in seq) for oid, seq in sorted(arrival_orders.items())
        }
        first_set = set(next(iter(self._orders.values())))
        for oid, seq in self._orders.items():
            if len(seq) != len(first_set) or set(seq) != first_set:
                raise ValueError(f"Order {oid!r} must contain the same unique bridge set.")
        self._allowed_arms: frozenset[str] | None = (
            frozenset(str(a) for a in allowed_arms) if allowed_arms is not None else None
        )
        # Stream key: (arm_id, order_id, seed, backbone_id) -> list of completed TrialOutcomeRecord
        self._streams: dict[tuple[str, str, int, str], list[TrialOutcomeRecord]] = defaultdict(list)

    @property
    def arrival_orders(self) -> Mapping[str, tuple[str, ...]]:
        return dict(self._orders)

    def _validate_arm_order(self, arm_id: str, order_id: str) -> tuple[str, ...]:
        if self._allowed_arms is not None and arm_id not in self._allowed_arms:
            raise PrefixLeakageError(f"Unknown or unpermitted arm_id: {arm_id!r}.")
        if order_id not in self._orders:
            raise PrefixLeakageError(f"Unknown order_id: {order_id!r}.")
        return self._orders[order_id]

    def completed_records(
        self,
        arm_id: str,
        order_id: str,
        *,
        seed: int = 0,
        backbone_id: str = "default",
    ) -> tuple[TrialOutcomeRecord, ...]:
        self._validate_arm_order(arm_id, order_id)
        return tuple(self._streams[(arm_id, order_id, int(seed), str(backbone_id))])

    def next_bridge(
        self,
        arm_id: str,
        order_id: str,
        *,
        seed: int = 0,
        backbone_id: str = "default",
    ) -> tuple[int, str] | None:
        order = self._validate_arm_order(arm_id, order_id)
        done = len(self._streams[(arm_id, order_id, int(seed), str(backbone_id))])
        if done >= len(order):
            return None
        return done, order[done]

    def allowed_prefix(
        self,
        arm_id: str,
        order_id: str,
        arrival_index: int,
        *,
        seed: int = 0,
        backbone_id: str = "default",
    ) -> tuple[str, ...]:
        order = self._validate_arm_order(arm_id, order_id)
        if not (0 <= arrival_index < len(order)):
            raise PrefixLeakageError(f"arrival_index {arrival_index} out of range [0, {len(order)}).")
        completed = self._streams[(arm_id, order_id, int(seed), str(backbone_id))]
        if len(completed) < arrival_index:
            raise PrefixLeakageError(
                f"Cannot query prefix for arrival_index={arrival_index} when only "
                f"{len(completed)} prefix bridges have completed in stream ({arm_id}, {order_id}, {seed})."
            )
        expected = order[:arrival_index]
        actual = tuple(r.bridge_id for r in completed[:arrival_index])
        if actual != expected:
            raise PrefixLeakageError(f"Stream ledger corruption: expected {expected}, found {actual}.")
        return expected

    def prefix_digest(
        self,
        arm_id: str,
        order_id: str,
        arrival_index: int,
        *,
        seed: int = 0,
        backbone_id: str = "default",
    ) -> str:
        """Compute cryptographic SHA-256 prefix digest bound to (arm, order, seed, backbone, prefix < t)."""
        order = self._validate_arm_order(arm_id, order_id)
        prefix_ids = self.allowed_prefix(arm_id, order_id, arrival_index, seed=seed, backbone_id=backbone_id)
        completed = self._streams[(arm_id, order_id, int(seed), str(backbone_id))][:arrival_index]
        payload = {
            "arm_id": arm_id,
            "order_id": order_id,
            "seed": int(seed),
            "backbone_id": str(backbone_id),
            "arrival_index": arrival_index,
            "target_bridge_id": order[arrival_index],
            "prefix_bridge_ids": list(prefix_ids),
            "prefix_record_sha256": [r.content_sha256() for r in completed],
            "engineering_release": False,
        }
        return sha256_canonical(payload)

    def assert_prefix_isolation(
        self,
        *,
        arm_id: str,
        order_id: str,
        target_bridge_id: str,
        arrival_index: int,
        observed_records: Sequence[TrialOutcomeRecord],
        seed: int = 0,
        backbone_id: str = "default",
        expected_digest: str | None = None,
        require_complete_prefix: bool = True,
    ) -> str:
        """Hard assertion proving observed prefix contains ONLY bridges < t from the exact same arm/order."""
        order = self._validate_arm_order(arm_id, order_id)
        if not (0 <= arrival_index < len(order)):
            raise PrefixLeakageError(f"arrival_index {arrival_index} out of range for order {order_id!r}.")
        if order[arrival_index] != target_bridge_id:
            raise PrefixLeakageError(
                f"Target bridge mismatch at {order_id}[{arrival_index}]: "
                f"expected {order[arrival_index]!r}, got {target_bridge_id!r}."
            )

        allowed = self.allowed_prefix(arm_id, order_id, arrival_index, seed=seed, backbone_id=backbone_id)
        allowed_set = set(allowed)
        stream_completed = self._streams[(arm_id, order_id, int(seed), str(backbone_id))][:arrival_index]
        completed_by_bridge = {r.bridge_id: r for r in stream_completed}

        seen_bridges: set[str] = set()
        for rec in observed_records:
            if not isinstance(rec, TrialOutcomeRecord):
                raise TypeError(f"observed_records must contain TrialOutcomeRecord, got {type(rec).__name__}.")
            if rec.arm_id != arm_id:
                raise PrefixLeakageError(
                    f"Cross-arm contamination detected: target arm={arm_id!r}, observed record arm={rec.arm_id!r} "
                    f"(bridge={rec.bridge_id!r})."
                )
            if rec.order_id != order_id:
                raise PrefixLeakageError(
                    f"Cross-order contamination detected: target order={order_id!r}, observed order={rec.order_id!r}."
                )
            if rec.seed != int(seed):
                raise PrefixLeakageError(
                    f"Cross-seed contamination detected: target seed={seed}, observed seed={rec.seed}."
                )
            if rec.backbone_id != str(backbone_id):
                raise PrefixLeakageError(
                    f"Cross-backbone contamination detected: target backbone={backbone_id!r}, "
                    f"observed backbone={rec.backbone_id!r}."
                )
            if rec.bridge_id == target_bridge_id:
                raise PrefixLeakageError(
                    f"Same-bridge leakage detected: target bridge {target_bridge_id!r} appeared in observed prefix."
                )
            if rec.arrival_index >= arrival_index or rec.bridge_id not in allowed_set:
                raise PrefixLeakageError(
                    f"Future-bridge leakage detected: bridge {rec.bridge_id!r} (idx={rec.arrival_index}) "
                    f"is not in strict prefix < {arrival_index} of {order_id!r}."
                )
            if rec.bridge_id in seen_bridges:
                raise PrefixLeakageError(f"Duplicate bridge {rec.bridge_id!r} in observed prefix.")
            if rec.bridge_id not in completed_by_bridge:
                raise PrefixLeakageError(
                    f"Uncompleted bridge {rec.bridge_id!r} leaked into observed prefix."
                )
            if rec.content_sha256() != completed_by_bridge[rec.bridge_id].content_sha256():
                raise PrefixLeakageError(
                    f"Tampered prefix record detected for bridge {rec.bridge_id!r}."
                )
            seen_bridges.add(rec.bridge_id)

        if require_complete_prefix and tuple(r.bridge_id for r in observed_records) != allowed:
            raise PrefixLeakageError(
                f"Observed prefix order/completeness mismatch: expected {allowed}, "
                f"got {tuple(r.bridge_id for r in observed_records)}."
            )

        digest = self.prefix_digest(arm_id, order_id, arrival_index, seed=seed, backbone_id=backbone_id)
        if expected_digest is not None and digest != expected_digest:
            raise PrefixLeakageError(
                f"Prefix digest mismatch at ({arm_id}, {order_id}, idx={arrival_index}): "
                f"expected={expected_digest}, computed={digest}."
            )
        return digest

    def record_completion(self, record: TrialOutcomeRecord) -> str:
        """Validate sequential prefix integrity and commit completed bridge record to stream ledger."""
        enforce_non_release(record.engineering_release, "PrefixStreamScheduler.record_completion")
        order = self._validate_arm_order(record.arm_id, record.order_id)
        key = (record.arm_id, record.order_id, record.seed, record.backbone_id)
        completed = self._streams[key]
        expected_idx = len(completed)
        if record.arrival_index != expected_idx:
            raise PrefixLeakageError(
                f"Non-sequential completion in stream {key}: expected arrival_index={expected_idx}, "
                f"got {record.arrival_index}."
            )
        if expected_idx >= len(order):
            raise PrefixLeakageError(f"Stream {key} already completed all {len(order)} bridges.")
        if record.bridge_id != order[expected_idx]:
            raise PrefixLeakageError(
                f"Bridge mismatch at {record.order_id}[{expected_idx}]: "
                f"expected {order[expected_idx]!r}, got {record.bridge_id!r}."
            )

        expected_prefix = order[:expected_idx]
        if tuple(record.observed_prefix_bridge_ids) != expected_prefix:
            raise PrefixLeakageError(
                f"Recorded observed_prefix_bridge_ids {record.observed_prefix_bridge_ids} != "
                f"strict prefix {expected_prefix}."
            )
        expected_digest = self.prefix_digest(
            record.arm_id,
            record.order_id,
            expected_idx,
            seed=record.seed,
            backbone_id=record.backbone_id,
        )
        if record.prefix_digest_sha256 != expected_digest:
            raise PrefixLeakageError(
                f"Invalid prefix_digest_sha256 on record {record.trial_id!r}: "
                f"expected {expected_digest}, got {record.prefix_digest_sha256}."
            )
        completed.append(record)
        return record.content_sha256()

    def audit_schedule_integrity(self) -> dict[str, Any]:
        """Re-verify prefix isolation across every committed trial in every stream."""
        total_records = 0
        stream_digests: dict[str, str] = {}
        for key, records in sorted(self._streams.items()):
            arm_id, order_id, seed, backbone_id = key
            order = self._orders[order_id]
            for idx, rec in enumerate(records):
                if rec.arrival_index != idx or rec.bridge_id != order[idx]:
                    raise PrefixLeakageError(f"Corrupted stream {key} at position {idx}.")
                if tuple(rec.observed_prefix_bridge_ids) != order[:idx]:
                    raise PrefixLeakageError(f"Corrupted prefix record in stream {key} at position {idx}.")
                total_records += 1
            stream_digests[f"{arm_id}|{order_id}|{seed}|{backbone_id}"] = sha256_canonical(
                [r.content_sha256() for r in records]
            )
        return {
            "passed": True,
            "n_streams": len(self._streams),
            "n_records": total_records,
            "stream_digests": stream_digests,
            "engineering_release": False,
        }


def holm_bonferroni(p_values: Sequence[float]) -> list[float]:
    """Step-down Holm-Bonferroni family-wise error rate (FWER) p-value adjustment."""
    m = len(p_values)
    if m == 0:
        return []
    cleaned: list[float] = []
    for p in p_values:
        pf = float(p)
        if not math.isfinite(pf) or pf < 0.0 or pf > 1.0:
            raise ValueError(f"Invalid p-value for Holm-Bonferroni: {p!r}.")
        cleaned.append(pf)

    ranked_indices = sorted(range(m), key=lambda idx: (cleaned[idx], idx))
    adjusted = [0.0] * m
    running_max = 0.0
    for rank_pos, orig_idx in enumerate(ranked_indices):
        raw_adj = min(1.0, (m - rank_pos) * cleaned[orig_idx])
        running_max = max(running_max, raw_adj)
        adjusted[orig_idx] = running_max
    return adjusted


def _derived_rng_seed(base_seed: int, tag: str) -> int:
    digest = hashlib.sha256(f"{base_seed}|{tag}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "little")


def paired_sign_flip_test(
    deltas: Sequence[float],
    *,
    direction: str = "two_sided",
    exact_max_n: int = 14,
    n_mc_permutations: int = 25000,
    rng_seed: int = 20261228,
) -> dict[str, Any]:
    """Paired sign-flip permutation test: exact 2^N for N <= 14, deterministic MC >= 20,000 for N > 14."""
    if direction not in ("two_sided", "greater", "less"):
        raise ValueError(f"Unsupported direction: {direction!r}.")
    x = np.asarray(deltas, dtype=np.float64)
    n = int(x.size)
    if n == 0 or not np.isfinite(x).all():
        raise ValueError("deltas must be a non-empty sequence of finite floats.")

    obs = float(np.mean(x))
    tol = 1e-12

    if n <= exact_max_n:
        n_perm = 1 << n
        ints = np.arange(n_perm, dtype=np.uint32)[:, None]
        bits = (ints >> np.arange(n, dtype=np.uint32)) & 1
        signs = np.where(bits == 1, 1.0, -1.0)
        perm_means = (signs @ x) / float(n)
        if direction == "two_sided":
            extreme = int(np.count_nonzero(np.abs(perm_means) >= abs(obs) - tol))
        elif direction == "greater":
            extreme = int(np.count_nonzero(perm_means >= obs - tol))
        else:
            extreme = int(np.count_nonzero(perm_means <= obs + tol))
        p_val = float(extreme / n_perm)
        return {
            "p_value": p_val,
            "extreme_count": extreme,
            "n_permutations": n_perm,
            "method": "exact_sign_flip",
            "observed_mean": obs,
            "engineering_release": False,
        }

    if n_mc_permutations < 20000:
        raise ValueError(
            f"For N={n} > {exact_max_n}, n_mc_permutations must be >= 20,000, got {n_mc_permutations}."
        )
    if np.allclose(x, 0.0, atol=tol):
        return {
            "p_value": 1.0,
            "extreme_count": n_mc_permutations,
            "n_permutations": n_mc_permutations,
            "method": "monte_carlo_sign_flip",
            "observed_mean": 0.0,
            "engineering_release": False,
        }

    rng = np.random.default_rng(rng_seed)
    chunk_size = 5000
    remaining = int(n_mc_permutations)
    extreme = 0
    while remaining > 0:
        batch = min(chunk_size, remaining)
        signs = np.where(rng.integers(0, 2, size=(batch, n), dtype=np.int8) == 1, 1.0, -1.0)
        perm_means = (signs @ x) / float(n)
        if direction == "two_sided":
            extreme += int(np.count_nonzero(np.abs(perm_means) >= abs(obs) - tol))
        elif direction == "greater":
            extreme += int(np.count_nonzero(perm_means >= obs - tol))
        else:
            extreme += int(np.count_nonzero(perm_means <= obs + tol))
        remaining -= batch

    # Phipson-Smyth (2010) valid Monte Carlo permutation p-value (exact Type I error control).
    p_val = float((1 + extreme) / (1 + n_mc_permutations))
    return {
        "p_value": min(1.0, p_val),
        "extreme_count": extreme,
        "n_permutations": int(n_mc_permutations),
        "method": "monte_carlo_sign_flip",
        "observed_mean": obs,
        "engineering_release": False,
    }


def paired_bootstrap_ci(
    deltas: Sequence[float],
    *,
    n_bootstrap: int = 20000,
    alpha: float = 0.05,
    rng_seed: int = 20261228,
) -> tuple[float, float]:
    """Deterministic paired bootstrap (1 - alpha) confidence interval over independent bridges."""
    x = np.asarray(deltas, dtype=np.float64)
    n = int(x.size)
    if n == 0 or not np.isfinite(x).all():
        raise ValueError("deltas must be a non-empty sequence of finite floats.")
    if n_bootstrap < 1000:
        raise ValueError(f"n_bootstrap must be >= 1000, got {n_bootstrap}.")
    rng = np.random.default_rng(rng_seed)
    boot_means = np.empty(n_bootstrap, dtype=np.float64)
    chunk_size = 5000
    pos = 0
    while pos < n_bootstrap:
        batch = min(chunk_size, n_bootstrap - pos)
        idx = rng.integers(0, n, size=(batch, n))
        boot_means[pos : pos + batch] = x[idx].mean(axis=1)
        pos += batch
    lo, hi = np.quantile(boot_means, [alpha / 2.0, 1.0 - alpha / 2.0])
    return float(lo), float(hi)


def _extract_metric(record: TrialOutcomeRecord, metric: str) -> float:
    if metric == "primary_metric":
        return float(record.primary_metric)
    if metric == "solved":
        return 1.0 if record.solved else 0.0
    if metric in record.metrics:
        return float(record.metrics[metric])
    raise KeyError(f"Metric {metric!r} not found in trial {record.trial_id!r}.")


def _cluster_arm_by_bridge(
    records: Sequence[TrialOutcomeRecord],
    metric: str,
) -> tuple[dict[str, float], dict[str, int]]:
    """Aggregate repeated seeds -> arrival orders -> backbones strictly within each independent bridge."""
    nested: dict[str, dict[tuple[str, str], list[float]]] = defaultdict(lambda: defaultdict(list))
    raw_counts: dict[str, int] = defaultdict(int)
    for rec in records:
        val = _extract_metric(rec, metric)
        nested[rec.bridge_id][(rec.backbone_id, rec.order_id)].append(val)
        raw_counts[rec.bridge_id] += 1

    clustered: dict[str, float] = {}
    for bridge_id, subcells in sorted(nested.items()):
        # Equal weight across arrival orders/backbones after averaging paired seeds within each cell.
        cell_means = [float(np.mean(vals)) for vals in subcells.values()]
        clustered[bridge_id] = float(np.mean(cell_means))
    return clustered, dict(raw_counts)


def _evaluate_single_bridge_contrast(
    *,
    trials: Sequence[TrialOutcomeRecord],
    contrast_id: str,
    arm_a: str,
    arm_b: str,
    metric: str,
    family_group: str = "primary",
    direction: str = "two_sided",
    n_mc_permutations: int = 25000,
    n_bootstrap: int = 20000,
    rng_seed: int = 20261228,
) -> dict[str, Any]:
    recs_a = [r for r in trials if r.arm_id == arm_a]
    recs_b = [r for r in trials if r.arm_id == arm_b]
    if not recs_a or not recs_b:
        raise ValueError(f"Contrast {contrast_id!r}: missing trials for arm_a={arm_a!r} or arm_b={arm_b!r}.")

    by_bridge_a, counts_a = _cluster_arm_by_bridge(recs_a, metric)
    by_bridge_b, counts_b = _cluster_arm_by_bridge(recs_b, metric)
    common_bridges = sorted(set(by_bridge_a.keys()) & set(by_bridge_b.keys()))
    if not common_bridges:
        raise ValueError(f"Contrast {contrast_id!r}: no matched bridges between {arm_a!r} and {arm_b!r}.")

    unique_check = len(set(common_bridges))
    if unique_check != len(common_bridges):
        raise PseudoreplicationError("Non-unique bridge identifiers detected after clustering.")

    deltas = [float(by_bridge_a[b] - by_bridge_b[b]) for b in common_bridges]
    raw_pairs = int(sum(min(counts_a[b], counts_b[b]) for b in common_bridges))
    arr = np.asarray(deltas, dtype=np.float64)

    perm_seed = _derived_rng_seed(rng_seed, f"perm|{contrast_id}|{arm_a}|{arm_b}|{metric}")
    boot_seed = _derived_rng_seed(rng_seed, f"boot|{contrast_id}|{arm_a}|{arm_b}|{metric}")
    perm = paired_sign_flip_test(
        deltas,
        direction=direction,
        n_mc_permutations=n_mc_permutations,
        rng_seed=perm_seed,
    )
    ci_lo, ci_hi = paired_bootstrap_ci(deltas, n_bootstrap=n_bootstrap, rng_seed=boot_seed)

    tol = 1e-12
    wins = int(np.count_nonzero(arr > tol))
    ties = int(np.count_nonzero(np.abs(arr) <= tol))
    losses = int(np.count_nonzero(arr < -tol))
    std_delta = float(np.std(arr, ddof=1)) if arr.size > 1 else 0.0

    return {
        "contrast_id": contrast_id,
        "arm_a": arm_a,
        "arm_b": arm_b,
        "metric": metric,
        "family_group": family_group,
        "n_independent_bridges": unique_check,
        "n_raw_trial_pairs": raw_pairs,
        "bridge_ids": tuple(common_bridges),
        "bridge_deltas": tuple(deltas),
        "mean_delta": float(np.mean(arr)),
        "median_delta": float(np.median(arr)),
        "std_delta": std_delta,
        "ci_95_low": ci_lo,
        "ci_95_high": ci_hi,
        "p_value_raw": float(perm["p_value"]),
        "permutation_method": str(perm["method"]),
        "n_permutations": int(perm["n_permutations"]),
        "wins": wins,
        "ties": ties,
        "losses": losses,
        "baseline_mean": float(np.mean([by_bridge_b[b] for b in common_bridges])),
    }


def analyze_bridge_clustered_contrasts(
    trials: Sequence[TrialOutcomeRecord],
    contrasts: Sequence[Mapping[str, Any]],
    *,
    alpha_fwer: float = 0.05,
    holm_scope: str = "all",
    n_mc_permutations: int = 25000,
    n_bootstrap: int = 20000,
    rng_seed: int = 20261228,
    protocol_version: str = "L4-BLIND24-v1",
    report_id: str | None = None,
) -> CounterfactualStatsReport:
    """Anti-pseudoreplication bridge-clustered statistics engine with Holm-Bonferroni FWER control.

    Aggregates repeated arrival orders and paired seeds WITHIN each independent bridge FIRST,
    enforcing ``n_independent_bridges == len(unique_bridges)`` so ``24 bridges x 3 orders``
    ALWAYS yields ``N = 24`` (NEVER ``N = 72``).
    """
    if not trials:
        raise ValueError("trials must be non-empty.")
    if not contrasts:
        raise ValueError("contrasts must be non-empty.")
    if holm_scope not in ("all", "family_group"):
        raise ValueError(f"holm_scope must be 'all' or 'family_group', got {holm_scope!r}.")
    for tr in trials:
        enforce_non_release(tr.engineering_release, f"trial {tr.trial_id}")

    unique_bridges = sorted({t.bridge_id for t in trials})
    unique_orders = sorted({t.order_id for t in trials})
    unique_seeds = sorted({t.seed for t in trials})
    n_unique_bridges = len(unique_bridges)

    raw_results: list[dict[str, Any]] = []
    for spec in contrasts:
        res = _evaluate_single_bridge_contrast(
            trials=trials,
            contrast_id=str(spec["contrast_id"]),
            arm_a=str(spec["arm_a"]),
            arm_b=str(spec["arm_b"]),
            metric=str(spec["metric"]),
            family_group=str(spec.get("family_group", "primary")),
            direction=str(spec.get("direction", "two_sided")),
            n_mc_permutations=n_mc_permutations,
            n_bootstrap=n_bootstrap,
            rng_seed=rng_seed,
        )
        # Hard anti-pseudoreplication guard.
        if res["n_independent_bridges"] > n_unique_bridges:
            raise PseudoreplicationError(
                f"Pseudoreplication detected: contrast {res['contrast_id']!r} reported "
                f"N={res['n_independent_bridges']} > unique_bridges={n_unique_bridges}."
            )
        raw_results.append(res)

    # Apply Holm-Bonferroni correction across the preregistered contrast family.
    holm_p = [0.0] * len(raw_results)
    if holm_scope == "all":
        adj = holm_bonferroni([r["p_value_raw"] for r in raw_results])
        for idx, p_adj in enumerate(adj):
            holm_p[idx] = p_adj
    else:
        grouped_indices: dict[str, list[int]] = defaultdict(list)
        for idx, r in enumerate(raw_results):
            grouped_indices[r["family_group"]].append(idx)
        for idxs in grouped_indices.values():
            adj = holm_bonferroni([raw_results[i]["p_value_raw"] for i in idxs])
            for i, p_adj in zip(idxs, adj):
                holm_p[i] = p_adj

    contrast_objs: list[BridgeClusterContrast] = []
    for r, p_adj in zip(raw_results, holm_p):
        contrast_objs.append(
            BridgeClusterContrast(
                contrast_id=r["contrast_id"],
                arm_a=r["arm_a"],
                arm_b=r["arm_b"],
                metric=r["metric"],
                family_group=r["family_group"],
                n_independent_bridges=r["n_independent_bridges"],
                n_raw_trial_pairs=r["n_raw_trial_pairs"],
                bridge_ids=r["bridge_ids"],
                bridge_deltas=r["bridge_deltas"],
                mean_delta=r["mean_delta"],
                median_delta=r["median_delta"],
                std_delta=r["std_delta"],
                ci_95_low=r["ci_95_low"],
                ci_95_high=r["ci_95_high"],
                p_value_raw=r["p_value_raw"],
                p_value_holm=p_adj,
                permutation_method=r["permutation_method"],
                n_permutations=r["n_permutations"],
                wins=r["wins"],
                ties=r["ties"],
                losses=r["losses"],
                significant_holm=(p_adj <= alpha_fwer),
                engineering_release=False,
            )
        )

    # Bridge-clustered arm summaries (strictly 1 aggregated value per independent bridge).
    arm_summaries: dict[str, dict[str, float]] = {}
    all_arms = sorted({t.arm_id for t in trials})
    all_metrics = sorted({str(c["metric"]) for c in contrasts} | {"primary_metric", "solved"})
    for arm in all_arms:
        arm_recs = [t for t in trials if t.arm_id == arm]
        summary: dict[str, float] = {"n_independent_bridges": float(len({t.bridge_id for t in arm_recs}))}
        for m in all_metrics:
            if all(m in ("primary_metric", "solved") or m in t.metrics for t in arm_recs):
                clustered, _ = _cluster_arm_by_bridge(arm_recs, m)
                vals = np.asarray(list(clustered.values()), dtype=np.float64)
                summary[f"{m}_mean"] = float(np.mean(vals))
                summary[f"{m}_median"] = float(np.median(vals))
        arm_summaries[arm] = summary

    rid = report_id or (
        "CSR_"
        + sha256_canonical(
            {
                "protocol_version": protocol_version,
                "n_bridges": n_unique_bridges,
                "contrasts": [c.contrast_id for c in contrast_objs],
                "n_raw": len(trials),
            }
        )[:16]
    )
    provisional_payload = {
        "report_id": rid,
        "protocol_version": protocol_version,
        "alpha_fwer": float(alpha_fwer),
        "n_independent_bridges": n_unique_bridges,
        "n_orders_observed": len(unique_orders),
        "n_seeds_observed": len(unique_seeds),
        "n_raw_records": len(trials),
        "pseudoreplication_guard_verified": True,
        "arm_summaries": arm_summaries,
        "contrasts": [c.to_dict() for c in contrast_objs],
        "engineering_release": False,
    }
    report_sha = sha256_canonical(provisional_payload)
    return CounterfactualStatsReport(
        report_id=rid,
        protocol_version=protocol_version,
        alpha_fwer=float(alpha_fwer),
        n_independent_bridges=n_unique_bridges,
        n_orders_observed=len(unique_orders),
        n_seeds_observed=len(unique_seeds),
        n_raw_records=len(trials),
        pseudoreplication_guard_verified=True,
        arm_summaries=arm_summaries,
        contrasts=tuple(contrast_objs),
        report_sha256=report_sha,
        engineering_release=False,
    )


def summarize_cross_backbone_lift(
    trials: Sequence[TrialOutcomeRecord],
    *,
    metric: str = "primary_metric",
    treatment_arm: str = "Chief+CausalSkill",
    baseline_arm: str = "BlindLLM",
    backbones: Sequence[str] | None = None,
    direction: str = "two_sided",
    alpha_fwer: float = 0.05,
    n_mc_permutations: int = 25000,
    n_bootstrap: int = 20000,
    rng_seed: int = 20261228,
    summary_id: str | None = None,
) -> CrossBackboneSummary:
    """Quantify multi-backbone generalization lift of Chief+CausalSkill vs BlindLLM.

    Evaluates each backbone with bridge-clustered paired sign-flip + Holm-Bonferroni correction
    across backbones, plus a strictly bridge-clustered pooled contrast (never inflating N).
    """
    if not trials:
        raise ValueError("trials must be non-empty.")
    for tr in trials:
        enforce_non_release(tr.engineering_release, f"trial {tr.trial_id}")

    relevant = [t for t in trials if t.arm_id in (treatment_arm, baseline_arm)]
    if backbones is None:
        bbs_treat = {t.backbone_id for t in relevant if t.arm_id == treatment_arm}
        bbs_base = {t.backbone_id for t in relevant if t.arm_id == baseline_arm}
        target_bbs = tuple(sorted(bbs_treat & bbs_base))
    else:
        target_bbs = tuple(str(b) for b in backbones)

    if not target_bbs:
        raise ValueError(
            f"No shared backbones found for treatment_arm={treatment_arm!r} and baseline_arm={baseline_arm!r}."
        )

    raw_per_bb: list[tuple[str, dict[str, Any]]] = []
    for bb in target_bbs:
        bb_trials = [t for t in relevant if t.backbone_id == bb]
        res = _evaluate_single_bridge_contrast(
            trials=bb_trials,
            contrast_id=f"{bb}:{treatment_arm}_vs_{baseline_arm}:{metric}",
            arm_a=treatment_arm,
            arm_b=baseline_arm,
            metric=metric,
            family_group="cross_backbone",
            direction=direction,
            n_mc_permutations=n_mc_permutations,
            n_bootstrap=n_bootstrap,
            rng_seed=rng_seed,
        )
        raw_per_bb.append((bb, res))

    holm_adj = holm_bonferroni([r["p_value_raw"] for _, r in raw_per_bb])

    per_bb_contrasts: dict[str, BridgeClusterContrast] = {}
    per_bb_lift: dict[str, float] = {}
    per_bb_rel_pct: dict[str, float] = {}
    for (bb, r), p_adj in zip(raw_per_bb, holm_adj):
        contrast = BridgeClusterContrast(
            contrast_id=r["contrast_id"],
            arm_a=r["arm_a"],
            arm_b=r["arm_b"],
            metric=r["metric"],
            family_group=r["family_group"],
            n_independent_bridges=r["n_independent_bridges"],
            n_raw_trial_pairs=r["n_raw_trial_pairs"],
            bridge_ids=r["bridge_ids"],
            bridge_deltas=r["bridge_deltas"],
            mean_delta=r["mean_delta"],
            median_delta=r["median_delta"],
            std_delta=r["std_delta"],
            ci_95_low=r["ci_95_low"],
            ci_95_high=r["ci_95_high"],
            p_value_raw=r["p_value_raw"],
            p_value_holm=p_adj,
            permutation_method=r["permutation_method"],
            n_permutations=r["n_permutations"],
            wins=r["wins"],
            ties=r["ties"],
            losses=r["losses"],
            significant_holm=(p_adj <= alpha_fwer),
            engineering_release=False,
        )
        per_bb_contrasts[bb] = contrast
        per_bb_lift[bb] = contrast.mean_delta
        base_mean = float(r["baseline_mean"])
        per_bb_rel_pct[bb] = float(100.0 * contrast.mean_delta / abs(base_mean)) if abs(base_mean) > 1e-12 else 0.0

    # Strictly bridge-clustered pooled contrast across the requested backbones (N == unique bridges).
    pooled_trials = [t for t in relevant if t.backbone_id in set(target_bbs)]
    pooled_raw = _evaluate_single_bridge_contrast(
        trials=pooled_trials,
        contrast_id=f"pooled:{treatment_arm}_vs_{baseline_arm}:{metric}",
        arm_a=treatment_arm,
        arm_b=baseline_arm,
        metric=metric,
        family_group="cross_backbone_pooled",
        direction=direction,
        n_mc_permutations=n_mc_permutations,
        n_bootstrap=n_bootstrap,
        rng_seed=rng_seed,
    )
    pooled_contrast = BridgeClusterContrast(
        contrast_id=pooled_raw["contrast_id"],
        arm_a=pooled_raw["arm_a"],
        arm_b=pooled_raw["arm_b"],
        metric=pooled_raw["metric"],
        family_group=pooled_raw["family_group"],
        n_independent_bridges=pooled_raw["n_independent_bridges"],
        n_raw_trial_pairs=pooled_raw["n_raw_trial_pairs"],
        bridge_ids=pooled_raw["bridge_ids"],
        bridge_deltas=pooled_raw["bridge_deltas"],
        mean_delta=pooled_raw["mean_delta"],
        median_delta=pooled_raw["median_delta"],
        std_delta=pooled_raw["std_delta"],
        ci_95_low=pooled_raw["ci_95_low"],
        ci_95_high=pooled_raw["ci_95_high"],
        p_value_raw=pooled_raw["p_value_raw"],
        p_value_holm=pooled_raw["p_value_raw"],
        permutation_method=pooled_raw["permutation_method"],
        n_permutations=pooled_raw["n_permutations"],
        wins=pooled_raw["wins"],
        ties=pooled_raw["ties"],
        losses=pooled_raw["losses"],
        significant_holm=(pooled_raw["p_value_raw"] <= alpha_fwer),
        engineering_release=False,
    )

    lifts = list(per_bb_lift.values())
    min_lift = float(min(lifts))
    max_lift = float(max(lifts))
    retention = float(min_lift / max_lift) if max_lift > 1e-12 else 0.0
    sid = summary_id or (
        "XBB_"
        + sha256_canonical(
            {
                "treatment": treatment_arm,
                "baseline": baseline_arm,
                "metric": metric,
                "backbones": list(target_bbs),
                "n_bridges": pooled_contrast.n_independent_bridges,
            }
        )[:16]
    )
    payload = {
        "summary_id": sid,
        "treatment_arm": treatment_arm,
        "baseline_arm": baseline_arm,
        "metric": metric,
        "backbones": list(target_bbs),
        "per_backbone_contrasts": {k: v.to_dict() for k, v in per_bb_contrasts.items()},
        "per_backbone_lift": per_bb_lift,
        "per_backbone_relative_lift_pct": per_bb_rel_pct,
        "consistent_positive_lift": all(v > 0.0 for v in lifts),
        "all_significant_holm": all(c.significant_holm for c in per_bb_contrasts.values()),
        "min_backbone_lift": min_lift,
        "max_backbone_lift": max_lift,
        "cross_backbone_retention_ratio": retention,
        "pooled_bridge_contrast": pooled_contrast.to_dict(),
        "engineering_release": False,
    }
    return CrossBackboneSummary(
        summary_id=sid,
        treatment_arm=treatment_arm,
        baseline_arm=baseline_arm,
        metric=metric,
        backbones=target_bbs,
        per_backbone_contrasts=per_bb_contrasts,
        per_backbone_lift=per_bb_lift,
        per_backbone_relative_lift_pct=per_bb_rel_pct,
        consistent_positive_lift=all(v > 0.0 for v in lifts),
        all_significant_holm=all(c.significant_holm for c in per_bb_contrasts.values()),
        min_backbone_lift=min_lift,
        max_backbone_lift=max_lift,
        cross_backbone_retention_ratio=retention,
        pooled_bridge_contrast=pooled_contrast,
        summary_sha256=sha256_canonical(payload),
        engineering_release=False,
    )
