"""Transfer only directional observations from paired, independently rechecked trials."""
from collections import defaultdict

from . import skeleton_model as sm
from .step3b_physics import review_v3b, replay_ansys_v3b

ROOTS = frozenset(("frequency","adhesion","wheel","kq","clearance","stress",
                   "guard_height_mm","buckling","joint"))
ALIASES = {"min_kq":"kq", "wheel_limit_kn":"wheel", "min_clearance_mm":"clearance",
           "stress_utilization":"stress", "stability_utilization":"buckling",
           "shoulder_portal_clearance":"clearance", "bridge_crossing_clearance":"clearance",
           "portal_passage_width_exceeded":"clearance", "tower_width_exceeded":"clearance"}


def dominant(observation):
    def root(code):
        if code.startswith("kq_"):
            return "kq"
        return ALIASES.get(code, code)
    errors = observation.get("violations", [])
    active = [root(e["code"]) for e in errors if root(e["code"]) in ROOTS]
    controlling = root(observation.get("governing", ""))
    return controlling if controlling in active else next(iter(active), None)


def _changes(before, after):
    for family in ("sections", "materials"):
        for g, old in before[family].items():
            new = after[family][g]
            if old == new:
                continue
            if family == "sections":
                for a, b, dim in zip(old, new, ("宽度","高度","壁厚")):
                    if a != b:
                        yield sm.GROUP_NAMES[g]+dim+("增加" if b > a else "减小")
            else:
                yield sm.GROUP_NAMES[g]+("改为铝材" if not new.startswith("Q") else "改为钢材")
    for k, name in (("plate_mm","板厚"),("wheel_count","轮数"),("angle_deg","倾角")):
        if before[k] != after[k]:
            yield name+("增加" if after[k] > before[k] else "减小")
    for k, name in (("dual_drive","双侧驱动"),("tower_backstay","塔架背撑"),("sway_bracing","侧向支撑")):
        if before.get(k) != after.get(k):
            yield name+("启用" if after.get(k) else "撤除")
    if before["counterweight"] != after["counterweight"]:
        yield "重新分配配重"


class CausalMemory:
    def __init__(self):
        self._index = defaultdict(list)

    def learn(self, tools, before, after, *, batch=None):
        """Ignore externally asserted pass flags. Distinguish 3D screens from RST replay."""
        initial, _, problem = tools.evaluate(before)
        final, report, checked = tools.evaluate(after)
        tag = dominant(problem)
        if not tag or not checked["passed"] or initial is None:
            return False
        if batch is not None:
            report = replay_ansys_v3b(final, tools.contract, batch)
            if not review_v3b(final, report, tools.contract, tools.receipt, tools.local)["passed"]:
                return False
        actions = list(_changes(initial.design, final.design))
        if not actions:
            return False
        note = dict(root=tag, evidence="native_replay" if batch is not None else "3D_11_case_screen",
                    prescription="联合调整"+"、".join(actions)+"后该项通过，迁移时须重验全部工况",
                    engineering_release=False)
        if note not in self._index[tag]:
            self._index[tag].append(note)
        return True

    def retrieve(self, observation):
        return [dict(r) for r in self._index.get(dominant(observation), ())]

