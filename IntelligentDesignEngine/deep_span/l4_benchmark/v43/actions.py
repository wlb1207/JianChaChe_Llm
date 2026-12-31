"""One public, response-independent engineering menu for all six arms."""
from __future__ import annotations

from dataclasses import dataclass

from ...m2_core.active_mf_agent import T3_ACTIONS


@dataclass(frozen=True)
class Action:
    mechanism: str
    recipe: tuple[str, ...]

    def changes(self):
        """Exact stock values, relative to the initial graph, never to the preceding edit."""
        edits = {T3_ACTIONS[k][1]: T3_ACTIONS[k][2] for k in self.recipe}
        if len(edits) != len(self.recipe):
            raise ValueError("One edit per locus required")
        return edits


TRANSVERSE = ("portal_stays_transverse_x", "stay_section_40x40x4")
LATERAL = ("sway_zones_all", "bottom_zones_all", "bottom_all", "sway_12")
CROSS = ("web_topology_x_brace", *TRANSVERSE, "root_140", "tie_80")
BALANCED = ("mid_120", "outer_120", "leg_120")
HEAVY = ("root_160", "mid_120", "outer_100_5", "leg_120", "tie_100", "web_8")
HAUNCH = ("framing_haunched_root", "root_depth_delta_180")

# IDs are indivisible designs, not individually composable member edits.
ACTIONS = {
    "A01": Action("soften_equalizers", ("seat_10",)),
    "A02": Action("brace_sway_and_portal", (*TRANSVERSE, *LATERAL)),
    "A03": Action("cross_brace_root", CROSS),
    "A04": Action("cross_brace_and_balance", (*CROSS, "leg_120", "seat_25")),
    "A05": Action("stiffen_k_web_and_seats", ("web_topology_k_brace", *TRANSVERSE,
                                               "root_140", "tie_80", "leg_120", "seat_50")),
    "A06": Action("increase_member_inertia", HEAVY),
    "A07": Action("brace_all_and_soften", (*CROSS, *BALANCED, *LATERAL, "seat_10")),
    "A08": Action("retune_web_and_seats", ("seat_25", "root_140_5", "mid_120", "leg_120",
                                            "tie_80", "web_8", *TRANSVERSE)),
    "A09": Action("shift_outer_stiffness", (*CROSS, "outer_120", "seat_10")),
    "A10": Action("haunch_braced_root", (*CROSS, *LATERAL, *HAUNCH, "outer_120", "seat_10")),
    "A11": Action("redistribute_chord_stiffness", ("root_160", "mid_140", "leg_140", "web_8",
                                                   "outer_120", "tie_100", "seat_25", "web_topology_w_x_k")),
    "A12": Action("rebalance_warren_web", ("root_140", "mid_120", "leg_120", "tie_80",
                                           "seat_25", *TRANSVERSE)),
}
ANCHOR = "BASE"
RECIPES = {ANCHOR: (), **{k: a.recipe for k, a in ACTIONS.items()}}


def menu():
    return {k: dict(mechanism=a.mechanism, set_from_baseline=a.changes()) for k, a in ACTIONS.items()}


def normalize(reply, legal):
    """Copy just a permitted ID. Extra fields, repeats and coercions consume a turn."""
    if (type(reply) is dict and set(reply) == {"action_id"} and type(reply["action_id"]) is str
            and reply["action_id"] in ACTIONS and reply["action_id"] in legal):
        return reply["action_id"]
    return None
