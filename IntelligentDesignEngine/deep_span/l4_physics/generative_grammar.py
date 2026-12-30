"""Real 3-D graph grammar adapter for the existing M1--M3 gates."""
from __future__ import annotations

from dataclasses import asdict, replace
import numpy as np
from scipy.sparse.linalg import eigsh

from ..m1_physics import graph_dsl as dsl
from ..m1_physics import clash_guard
from ..m2_core import mechanics
from ..m3_blind import screen, t3_physics
from ..m2_core import active_mf_agent as agent
from . import consistent_buckling as cb
from .custom_envelope import Envelope, stock_custom_profile
from .dfm_logistics import audit_dfm


class MechanismRejected(ValueError):
    pass


L4_CONTINUOUS_DEPTH_ACTIONS = {
    "depth_1700": 1700,
    "depth_1800": 1800,
    "depth_1850": 1850,
    "depth_1900": 1900,
}


def _stability_gate(g, basis):
    K = cb._effective_stiffness(g, basis)
    free = np.asarray(basis["walking"][0], dtype=int)
    Kff = (K[free][:, free] + K[free][:, free].T) / 2.0
    try:
        value = float(eigsh(Kff, k=1, sigma=0.0, which="LM",
                            return_eigenvectors=False, tol=1e-8)[0])
    except Exception as exc:
        raise MechanismRejected(f"full 3-D K_ff factorization failed: {exc}") from exc
    if not np.isfinite(value) or value <= 0.0:
        raise MechanismRejected(f"full 3-D K_ff minimum eigenvalue {value}")
    # Connectivity is checked from the assembled graph, with rigid links
    # contracted exactly as md.frame contracts them.
    parent = {}
    def root(node):
        while node in parent:
            node = parent[node]
        return node
    for edge in g["beams"]:
        a, b = int(edge["i"]), int(edge["j"])
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[ra] = rb
    for link in g["rigid"]:
        a, b = int(link[0]), int(link[1])
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[ra] = rb
    for splice in g.get("splices", ()):
        a, b = int(splice["i"]), int(splice["j"])
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[ra] = rb
    roots = {root(i) for i in range(1, len(g["nodes"]) + 1)}
    if len(roots) != 1:
        raise MechanismRejected(f"disconnected structural graph components={len(roots)}")
    return dict(passed=True, minimum_eigenvalue=value, free_dofs=int(len(free)),
                nodes=int(len(g["nodes"])), beams=int(len(g["beams"])),
                rigid_links=int(len(g["rigid"])), engineering_release=False)


class GenerativeGraphGrammar:
    """Compile only candidates accepted by the real Level-3 constructor."""

    def __init__(self, base_spec, cap_kg=None, envelope: Envelope | None = None):
        self.base_spec = base_spec
        self.cap_kg = float(cap_kg) if cap_kg is not None else None
        self.envelope = envelope

    def generate(self, recipe=(), *, spec=None):
        candidate = self.base_spec if spec is None else spec
        menu_recipe = []
        depth_action = None
        for key in recipe:
            if key in L4_CONTINUOUS_DEPTH_ACTIONS:
                if depth_action is not None:
                    raise ValueError("duplicate continuous depth action")
                depth_action = key
            else:
                menu_recipe.append(key)
        candidate = agent.apply_t3(candidate, menu_recipe)
        if depth_action is not None:
            candidate = replace(candidate, depth=L4_CONTINUOUS_DEPTH_ACTIONS[depth_action])
        dsl.grammar(candidate)
        return candidate

    def compile_real(self, candidate):
        context = stock_custom_profile(self.envelope) if self.envelope else _null_context()
        with context:
            data = screen.prepare(candidate)
            parts = data[1]["parts"]
            basis = mechanics.factor(candidate, data[3])
        return data, basis, parts

    def gate(self, candidate, *, exact_gap=True):
        data, basis, parts = self.compile_real(candidate)
        g = data[3]
        stability = _stability_gate(g, basis)
        guard = clash_guard.clash_guard(parts)
        geometry = t3_physics.geometry(candidate, data)
        cap = self.cap_kg if self.cap_kg is not None else float("inf")
        row, context = t3_physics.evaluate(candidate, data, cap, basis=basis,
                                            adjoint=False, exact_gap=exact_gap)
        _, field, _ = mechanics.analyze(candidate, g, basis=basis,
                                        adjoint=False)
        dfm, dfm_field = audit_dfm(g, basis, field, candidate)
        damping = {str(pct): screen.widened(g, row["metrics"]["hz"],
                                             context["modal"]["modes"], pct)
                   for pct in (1.0, 2.0, 3.0)}
        return dict(engineering_release=False, candidate=candidate, data=data,
                    basis=basis, parts=parts, row=row, stability=stability,
                    clash_guard=guard, geometry=geometry,
                    dfm=dfm, dfm_field=dfm_field,
                    strict_broadband=row["metrics"]["strict_broadband"],
                    damping=damping,
                    passed=bool(row["verified"] and stability["passed"] and
                                guard["zero_clash"] and
                                row["metrics"]["strict_broadband"]["passed"] and
                                dfm.passed))

    def search(self, recipes, *, exact_gap=True):
        """Evaluate a deterministic real-physics candidate set.

        Every recipe is compiled through the stock Level3Graph constructor,
        full 3-D mechanics, stock clash guard, T3 assessment, and DFM audit.
        The returned winner is simply the best measured candidate.  A failed
        winner remains failed in the ledger and cannot be promoted to ANSYS.
        """
        records = []
        for index, recipe in enumerate(recipes):
            recipe = tuple(recipe)
            try:
                candidate = self.generate(recipe)
                result = self.gate(candidate, exact_gap=exact_gap)
                row = result["row"]
                strict = row.get("metrics", {}).get("strict_broadband", {})
                failures = tuple(row.get("failures", ()))
                records.append({
                    "index": index, "recipe": list(recipe),
                    "candidate": candidate, "result": result,
                    "passed": bool(result["passed"]),
                    "failures": failures,
                    "score": (
                        0 if result["passed"] else 1,
                        len(failures),
                        0 if result["clash_guard"].get("zero_clash") else 1,
                        0 if result["dfm"].passed else 1,
                        max(float(strict.get("Z", float("inf"))),
                            float(strict.get("Y", float("inf")))),
                        float(row.get("metrics", {}).get("mass_t", float("inf"))),
                    ),
                    "engineering_release": False,
                })
            except Exception as exc:
                records.append({"index": index, "recipe": list(recipe),
                                "passed": False, "error": repr(exc),
                                "score": (2, 999, 999, 999, float("inf"), float("inf")),
                                "engineering_release": False})
        valid = [record for record in records if "candidate" in record]
        winner = min(valid, key=lambda record: record["score"]) if valid else None
        return winner, records

    def compile_subgraph(self, candidate, network):
        """Compile a legal real Subgraph into a Composition before gating."""
        composition = dsl.Composition(**asdict(candidate), network=network)
        dsl.grammar(composition)
        return self.gate(composition)


class _null_context:
    def __enter__(self):
        return self
    def __exit__(self, exc_type, exc, tb):
        return False


def generated_topologies(base_spec):
    """Return three legal recipes from the existing T3 action vocabulary."""
    return (
        ("uniform_pratt", ("framing_portal_straight", "web_topology_warren",
                           "portal_stays_none", "tower_clash_clearance_on")),
        ("haunched_warren", ("framing_haunched_root", "web_topology_warren",
                             "portal_stays_spatial_xz", "root_depth_delta_350",
                             "tower_clash_clearance_on")),
        ("fishbelly_xbrace", ("framing_fish_belly", "web_topology_x_brace",
                              "portal_stays_transverse_x", "root_depth_delta_180",
                              "tower_clash_clearance_on")),
    )

