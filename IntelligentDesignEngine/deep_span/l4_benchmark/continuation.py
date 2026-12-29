"""Bind the original protocol, interrupted reservation and technical continuation.

The archived bytes are checked against the first seal. The running implementation
is checked separately against a second commitment made before the next solve.
Neither the solve CLI nor offline verification can create a new commitment.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

from .. import l4_causal as causal
from . import blind24_generator as gen

ORIGINAL = "fe57e04d2c66c9854ded822403730b77426de77657ff94e1e8361f3a868f3fd4"
RECEIPT = "3c7db04d3d1321d0946a17f159f5d21e3cfa8336f57272e111451885fdc21c7d"
CONTINUATION = gen.OUTPUT / "l4_c_continuation.json"
SCRIPT = {"continuation.py": Path(__file__)}
TERMS = dict(
    cause="Inconsistent gate violation during exact replay validation before append. "
          "Mixed array and native sums reproduced a final-bit discrepancy in isolation. "
          "The rejected reading itself is unavailable.",
    numerical_change="Convert scalar types before verdict. Keep all ratios, comparisons, "
                     "rank formula, thresholds and strict replay equality.",
    accounting="Charge one lost call. Remeasure exactly that recipe and physical identity once. "
               "Exclude the lost call from timings, validated pencils and candidate outcomes.",
    capacity="If a new prefix transfer would exceed the shared cap, record the refusal and "
             "use the unchanged local rule step. Do not sample other donors on refusal.",
    fixed="No changes to cohort, grammar, orders, endpoints, inference or budgets.",
    engineering_release=False,
)


def _registration(parent, receipt, when):
    binding = causal.sha256_canonical([parent.preregistration_sha256, receipt, TERMS])
    return causal.seal_preregistration(
        spec_id=parent.spec_id + "-continuation-" + binding, protocol_version=parent.protocol_version,
        arrival_orders=parent.arrival_orders, arms=parent.arms, hypothesis_family=parent.hypothesis_family,
        budget_cap_per_bridge=parent.budget_cap_per_bridge, total_budget_cap=parent.total_budget_cap,
        code_files=gen.code_files(), action_grammar=gen.Grammar.to_dict(),
        bridge_generator_spec=gen.generator_spec(), continuation_scripts=SCRIPT,
        sealed_utc=when, alpha_fwer=parent.alpha_fwer)


def make_commitment(parent, receipt, when):
    """Construct a prospective, single-incident amendment. No file is written here."""
    from .evaluation_book import require, seal, unseal
    require(parent.preregistration_sha256 == ORIGINAL and receipt["sha256"] == RECEIPT,
            "Unexpected continuation parent")
    unseal(receipt)
    return seal(dict(before_repair=receipt, terms=TERMS, engineering_release=False,
                     continuation_spec=_registration(parent, receipt, when)))


def verify_continuation(parent, trials=None, *, document=None):
    from .evaluation_book import require, unseal
    if document is None:
        document = json.loads(CONTINUATION.read_bytes())
    data = unseal(document)
    receipt = data["before_repair"]
    prior = unseal(receipt)
    lost = unseal(prior["incomplete_reservation"])
    require(receipt["sha256"] == RECEIPT and data["terms"] == TERMS
            and prior["preregistration_sha256"] == parent.preregistration_sha256 == ORIGINAL
            and prior["original_plan_file_sha256"] == causal.sha256_file(
                gen.OUTPUT / "l4_c_preregistration.json")
            and lost["previous"] == prior["predecessor_sha256"], "Invalid interruption receipt")
    old = {k: sha256(v.encode("utf-8")).hexdigest() for k, v in prior["original_sources"].items()}
    old.update({k: causal.sha256_file(p) for k, p in gen.code_files().items()
                if not k.startswith("l4_benchmark/")})
    checks = dict(action_grammar=gen.Grammar.to_dict(), bridge_generator_spec=gen.generator_spec(),
                  trials=trials)
    original = causal.verify_preregistration_integrity(parent, current_code_hashes=old, **checks)
    regenerated = gen.seal_preregistration(parent.sealed_utc)
    require(replace(regenerated, code_hashes=old, preregistration_sha256=ORIGINAL) == parent,
            "Original protocol drift")
    active = causal.PreregistrationSpec(**data["continuation_spec"])
    current = causal.verify_preregistration_integrity(
        active, code_files=gen.code_files(), executed_continuation_scripts=SCRIPT, **checks)
    require(active == _registration(parent, receipt, active.sealed_utc),
            "Continuation protocol drift")
    times = [datetime.fromisoformat(t) for t in (parent.sealed_utc, lost["started_utc"],
                                               prior["receipt_utc"], active.sealed_utc)]
    require(all(a < b for a, b in zip(times, times[1:])), "Invalid continuation timeline")
    current.update(sealed_utc=active.sealed_utc, receipt_sha256=RECEIPT,
                   changed_code=sorted(k for k, v in active.code_hashes.items() if old.get(k) != v),
                   interrupted=lost, **{k: prior[k] for k in ("prior_event_count", "persisted_responses",
                                                            "previous_ledger_sha256")})
    return dict(original, original_code_source="archived benchmark bytes and live dependencies",
                continuation=current)
