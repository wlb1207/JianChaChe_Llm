"""Append-only, bridge-local physics accounting and read-only replay."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from time import perf_counter

from .. import l4_causal as causal
from ..m2_core.envelope_and_schemes import graph_sha256
from .blind24_generator import CAP, IDS, prepare, verify_spec
from .causal_adapter import SubgraphActionGrammar as Grammar, to_failure_diagnosis
from .measurements import measure, verdict


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def require(check, message):
    if not check:
        raise ValueError(message)


def checked(obj):
    """Fail closed on any embedded release flag, including false-like integers."""
    if isinstance(obj, dict):
        causal.enforce_non_release(obj.get("engineering_release", False))
        for v in obj.values():
            checked(v)
    elif isinstance(obj, (tuple, list)):
        for v in obj:
            checked(v)


def seal(payload):
    data = causal.canonical_normalize(payload)
    checked(data)
    return {**data, "sha256": causal.sha256_canonical(data)}


def unseal(payload):
    data = dict(payload)
    digest = data.pop("sha256")
    require(digest == causal.sha256_canonical(data), "Artifact seal mismatch")
    checked(data)
    return data


def validate_measurement(r):
    checked(r)
    require(r["engineering_release"] is False and r["kg_method"] == "full_dof_signed_kg",
            "Missing non-release flag or signed buckling")
    require(r["lambda_cr"] == r["kg_by_state"][r["kg_state"]]
            == min(r["kg_by_state"].values()) and len(r["kg_by_state"]) == r["states"],
            "Partial or inconsistent load book")
    require(r["states"] == 216 and r["clearance_states"] == r["states"] + 1,
            "Missing proof, settlement or clearance state")
    require(r["last_mode_hz"] > 3.30 and r["mass_kg"] > 0 and r["measurement_seconds"] > 0,
            "Incomplete modal inventory or physical measurement")
    for pct in (1, 2):
        for axis in "ZY":
            peak = r[f"peak_{pct}pct"][axis]
            name = "acc_" + axis.lower() + ("_1pct" if pct == 1 else "")
            require(peak["damping_pct"] == pct and 1.35 <= peak["drive"] <= 3.30
                    and r[name] == peak["acc"], "Incorrect broadband audit")
    for k, v in verdict(r).items():
        require(v == r[k], f"Inconsistent gate {k}")
    diag = to_failure_diagnosis(r, r["mse_6zone_pct"], r["lambda_cr"])
    require(diag.to_dict() == r["diagnosis"] and abs(sum(r["mse_6zone_pct"].values()) - 100) < 1e-7,
            "Inconsistent diagnosis")


def request_id(case, keys):
    return causal.sha256_canonical([case.envelope.envelope_sha256, keys])


class PhysicalBudgetExhausted(RuntimeError):
    """A distinct transfer would require another physical evaluation."""


class EvaluationBook:
    """Return only a previously requested exact physical identity, never a nearest neighbor.

    Each new FE call is reserved on disk before factorization. An interrupted
    reservation is charged and stops the run, never silently rerun or forgotten.
    """
    def __init__(self, spec, *, journal=None, entries=None):
        self.repair = verify_spec(spec).get("continuation")
        self.lost = self.repair["interrupted"] if self.repair else None
        self.spec = spec
        self.journal = journal
        self.prefix = spec.preregistration_sha256
        self.entries = []
        self.responses = {}
        self._lookup = {}
        self._seen = set()
        self._counts = Counter()
        if self.lost:
            self._counts[self.lost["bridge_id"]] += 1
        self._checked_cohort = set()
        if entries is not None:
            require(journal is None, "Cannot mix replay and solve modes")
            for entry in entries:
                self._accept(entry)
        elif journal is not None and journal.exists():
            for line in journal.read_bytes().splitlines():
                self._accept(json.loads(line))
        if self.repair:
            n = self.repair["prior_event_count"]
            prefix = self.entries[:n]
            digest = sha256(b"".join(causal.canonical_bytes(e) + b"\n" for e in prefix)).hexdigest()
            require(len(prefix) == n and digest == self.repair["previous_ledger_sha256"]
                    and prefix[-1]["sha256"] == self.lost["previous"]
                    and sum("reading" in e for e in prefix) == self.repair["persisted_responses"],
                    "Incorrect pre-interruption ledger")
            if journal is not None:
                require(unseal(json.loads(journal.with_suffix(".pending").read_bytes())) == self.lost,
                        "Changed original reservation")
        if journal is not None and (self._pending_path().exists() or self._raw_path().exists()):
            raise RuntimeError("Unresolved solver reservation. Automatic duplication refused.")

    def _pending_path(self):
        return self.journal.with_suffix(".resume.pending" if self.repair else ".pending")

    def _raw_path(self):
        return self.journal.with_suffix(".unvalidated")

    def _check_continuation(self, item):
        if not self.repair or len(self.entries) < self.repair["prior_event_count"]:
            require("continuation_sha256" not in item, "Premature continuation")
            return
        require(item["continuation_sha256"] == self.repair["preregistration_sha256"]
                and datetime.fromisoformat(item["started_utc"]) >= datetime.fromisoformat(
                    self.repair["sealed_utc"]), "Unsealed continuation")
        if len(self.entries) == self.repair["prior_event_count"]:
            require(all(item[k] == self.lost[k] for k in (
                "first_request", "request", "bridge_id", "graph_sha256", "physics_sha256", "recipe")),
                "Interrupted candidate must be repeated exactly once")

    def _accept(self, event):
        item = unseal(event)
        require(item["previous"] == self.prefix and item["request"] not in self._lookup,
                "Broken evaluation chain or duplicate request")
        self._check_continuation(item)
        site = item["bridge_id"]
        require(site in IDS, "Unknown site")
        physical = item["physics_sha256"]
        if "reading" in item:
            require(physical not in self.responses, "Duplicate physical charge")
            self._counts[site] += 1
            require(self._counts[site] <= CAP and self._counts.total() <= self.spec.total_budget_cap,
                    "Physical cap exceeded")
            reading = item["reading"]
            validate_measurement(reading)
            require(reading["physics_sha256"] == physical and reading["bridge_id"] == site
                    and reading["structural_graph_sha256"] == item["graph_sha256"],
                    "Measurement origin mismatch")
            require(datetime.fromisoformat(item["started_utc"]) >= datetime.fromisoformat(self.spec.sealed_utc),
                    "Unregistered solve")
            self.responses[physical] = reading
        elif physical:
            require(self.responses[physical]["bridge_id"] == site, "Foreign physics alias")
        elif "capacity_refusal" in item:
            require(self._counts[site] == CAP and item["capacity_refusal"] not in self.responses,
                    "Spurious capacity refusal")
        else:
            require(item.get("geometry_rejection"), "Missing compile rejection")
        self._lookup[item["request"]] = item
        self.prefix = event["sha256"]
        self.entries.append(event)

    def _append(self, item):
        event = seal(dict(item, previous=self.prefix, engineering_release=False))
        # Preserve a returned field even if strict replay validation raises.
        if "reading" in event:
            with self._raw_path().open("xb") as stream:
                stream.write(causal.canonical_bytes(event))
                stream.flush()
                os.fsync(stream.fileno())
        self._accept(event)
        with self.journal.open("ab") as stream:
            stream.write(causal.canonical_bytes(event) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        if "reading" in event:
            self._raw_path().unlink()

    def _evaluate(self, case, keys, trial, key):
        name = case.spec.name
        item = dict(bridge_id=name, request=key, recipe=keys, first_request=trial,
                    physics_sha256="", started_utc=utc())
        if self.repair:
            item["continuation_sha256"] = self.repair["preregistration_sha256"]
        start = perf_counter()
        try:
            design = Grammar.compile(case.spec, keys)
            data = prepare(case, design)
        except (ValueError, StopIteration, IndexError, AssertionError) as exc:
            if not keys:
                raise
            item["geometry_rejection"] = f"{type(exc).__name__} {str(exc)[:140]}"
            self._append(item)
            return
        physical = data[4]
        item.update(physics_sha256=physical, graph_sha256=graph_sha256(design))
        self._check_continuation(causal.canonical_normalize(item))
        if physical not in self.responses:
            if self._counts[name] >= self.spec.budget_cap_per_bridge:
                item.update(physics_sha256="", capacity_refusal=physical)
                self._append(item)
                return
            require(self._counts.total() < self.spec.total_budget_cap, "Real FEA budget exhausted")
            with self._pending_path().open("xb") as handle:
                handle.write(causal.canonical_bytes(seal(dict(item, previous=self.prefix))))
                handle.flush()
                os.fsync(handle.fileno())
            reading = measure(design, data)
            reading["measurement_seconds"] = perf_counter() - start
            item["reading"] = reading
            self._append(item)
            self._pending_path().unlink()
            print(f"FEA {self._counts.total():03}  {name} {self._counts[name]}/{CAP}  "
                  f"{reading['measurement_seconds']:.2f}s", flush=True)
        else:
            self._append(item)

    def request(self, case, keys, trial):
        key = request_id(case, keys)
        if key not in self._lookup:
            require(self.journal is not None, "Missing evidence for requested candidate")
            self._evaluate(case, keys, trial, key)
        item = self._lookup[key]
        if key not in self._seen:
            require(item["first_request"] == trial and item["recipe"] == list(keys)
                    and item["bridge_id"] == case.spec.name, "Out-of-order or foreign observation")
            require(self.entries[len(self._seen)]["request"] == key, "Evaluation history reordered")
            self._seen.add(key)
        physical = item["physics_sha256"]
        if "capacity_refusal" in item:
            raise PhysicalBudgetExhausted("No additional physical call permitted")
        if not physical:
            return None
        if not keys:
            require(physical == case.mesh["physics_sha256"], "Seed compilation changed")
            self._checked_cohort.add(case.spec.name)
        return self.responses[physical]

    def accounting(self):
        require(len(self._seen) == len(self.entries) and self._checked_cohort == set(IDS),
                "Unused lookahead evidence or incomplete initial mesh audit")
        require(set(self._counts) == set(IDS) and max(self._counts.values()) <= CAP,
                "Bad site-level accounting")
        require(self._counts.total() == len(self.responses) + int(bool(self.lost)),
                "Omitted physical call")
        return dict(real_evaluations=self._counts.total(), per_bridge=dict(self._counts),
                    validated_evaluations=len(self.responses), lost_readings=int(bool(self.lost)),
                    max_per_bridge=max(self._counts.values()), measurement_chain_sha256=self.prefix,
                    geometry_rejections=sum("geometry_rejection" in e for e in self.entries),
                    capacity_refusals=sum("capacity_refusal" in e for e in self.entries),
                    all_state_pencils=sum(r["states"] for r in self.responses.values()),
                    total_measured_s=sum(r["measurement_seconds"] for r in self.responses.values()),
                    engineering_release=False)
