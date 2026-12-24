"""Bounded, model-independent tool loop. 'thought' is a short public action label."""
from copy import deepcopy

from jsonschema import Draft202012Validator, ValidationError
from .llm_adapter import StructuredOutputError

from . import live_llm_provider as ll, skeleton_model as sm, triad_closed_loop as triad
from .contract_schema import array, closed, STR
from .section_geometry_parser import TIER_1
from .step3b_causal_reflexion import CausalMemory
from .step3b_runner import check_safe
from .step3b_tools import TOOLS
from .step3b_visual_critic import geometric_review

EVENTS = ("thinking","tool_call","tool_result","conflict_probe","version_card",
          "visual_critic","credibility_badge","delivery_ready")
SPEC = deepcopy(sm.SPEC_SCHEMA)
for k in ("sections", "materials"):
    SPEC["properties"][k]["required"] = []
    SPEC["properties"][k]["minProperties"] = 1
SPEC["required"] = []
KEY = {"enum": ["rail_gauge", "wheel_count", "material"]}
VALUE = {"oneOf": [{"type":"number","exclusiveMinimum":0}, {"enum":["Q355B","6061-T6","Q460C"]}]}
VALUES = {"oneOf":[VALUE, dict(array(VALUE), minItems=1, maxItems=3)]}
ARGS = {
    "query_catalog": closed(dict(material=sm.GRADE, group={"enum":[*sm.GROUPS,"plate"]})),
    "check_geometry_clearance": closed(dict(spec=SPEC)),
    "run_fast_diagnosis": closed(dict(spec=SPEC)),
    "probe_relaxation": closed(dict(
        constraint_key={"oneOf":[KEY, dict(array(KEY), minItems=1, maxItems=3, uniqueItems=True)]},
        candidate_value={"oneOf":[VALUES, closed(dict(value=VALUES, spec=SPEC))]})),
    "submit_verified_proposal": closed(dict(spec=SPEC, rationale=STR, targets=dict(array(STR), minItems=1)))}
SCHEMA = {"oneOf":[closed(dict(thought=dict(STR, maxLength=160), action={"const":k}, arguments=ARGS[k]))
                   for k in TOOLS]}
Draft202012Validator.check_schema(SCHEMA)
VALIDATOR = Draft202012Validator(SCHEMA)


def delivery_route(sk):
    d, layout = sk.design, sk.layout
    sec, mats = d["sections"], d["materials"]
    base = dict(engineering_release=False, skeleton_sha256=sk.skeleton_sha256,
                contract_sha256=sk.contract_sha256, design=deepcopy(d), cad_verified=False)
    if layout["tier"] != TIER_1:
        return dict(base, tier="TIER_2_CADQUERY_STEP", format=".STEP", color="#C2CDD8",
                    assembly=sk.to_dict(), groups=sorted({m.group for m in sk.members}|{"plate"}),
                    include_bridge=True, isolation="uv", require_occ_check=True)

    def tube(g):
        b, h, t = sec[g]
        return dict(B=b,H=h,t=t,material=mats[g],inner_B=b-2*t,inner_H=h-2*t)
    chords = {g:tube(g) for g in ("upper_chord","lower_chord")}
    for v in chords.values():
        v.update(red_length_mm=1350-v["B"], cavity={"D2@草图2":v["inner_B"],"D4@草图2":v["inner_H"]})
    domains = {
        "G1_G2_EXISTING": chords,
        "G1G2_END_COLUMNS": dict(B=70,H=70,t=5,source="mother_default"),
        "G3_MAIN_TRUSS_WEBS": {k:tube(k) for k in (*sm.WEB_GROUPS,"transverse_tie")},
        "G4_END_TOWER": tube("tower"),
        "G5_PORTAL_HBEAM": dict(section="H150",tf=7,tw=10,source="mother_default",
                                 frame_equivalent=tube("portal_frame"),trim_stiffeners=True),
        "G6_WALKWAY_PLATES": dict(mid=d["plate_mm"],incline=d["plate_mm"],kick=d["plate_mm"],
                                  platform=sm._p16_t(d),material=mats["plate"]),
        "G7_SAFETY_GUARDRAILS": dict(tube("guardrail"),compensate_end_distance=True),
        "G8_SPLICE_FLANGES": dict(thickness_mm=20,exclude_part_29=True,source="mother_default")}
    return dict(base, tier="TIER_1_SW_8DOMAIN", domains=domains, drawings=14, word_calculation=True,
                requires_whitelist_review=True, geometry=dict(n1=layout["n1"],n2=layout["n2_left"],
                gauge_mm=sk.bridge_section_envelope["rail_gauge_mm"],arm_mm=layout["left_arm_mm"]))


class ToolAgent:
    def __init__(self, adapter, tools, memory: CausalMemory | None=None, callback=None):
        self.adapter, self.tools, self.memory, self.callback = adapter, tools, memory, callback

    def _emit(self, event, step, payload):
        if event not in EVENTS:
            raise ValueError("unknown event")
        row = dict(event=event, step=step, payload=payload, engineering_release=False)
        check_safe(row)
        if self.callback:
            self.callback(ll.encode(row).decode()+"\n")

    def resolve(self, locks, previous):
        tools = self.tools.with_locks(locks)
        current = triad._apply(sm.design_spec(tools.contract, previous), tools.locks)
        return ToolAgent(self.adapter, tools, self.memory, self.callback).run(current)

    def resume_approved(self, probe_command, approved_changes):
        """User approval must cover the exact change set. Re-evaluate without trusting saved flags."""
        VALIDATOR.validate(probe_command)
        if probe_command["action"] != "probe_relaxation":
            raise ValueError("expected a negotiation probe")
        args = probe_command["arguments"]
        outcome = self.tools.probe_relaxation(**args)
        if not outcome["passed"] or outcome["changes"] != approved_changes:
            raise ValueError("no matching feasible approval")
        context = self.tools.proposed_context(approved_changes)
        candidate = args["candidate_value"]
        spec = candidate.get("spec", {}) if isinstance(candidate, dict) else {}
        return ToolAgent(self.adapter, context, self.memory, self.callback).run(spec)

    def run_negotiation(self):
        if self.tools.compiled.status != "CONFLICT_NEGOTIATION_REQUIRED":
            raise ValueError("expected unresolved negotiation")
        return self.run(negotiation=True)

    def run(self, initial=None, *, negotiation=False):
        from .step3_baselines import public_contract
        from .step3b_tools import TUBES
        schema = {"oneOf": [s for s in SCHEMA["oneOf"] if s["properties"]["action"]["const"] in
                  ("query_catalog", "check_geometry_clearance", "probe_relaxation")]} if negotiation else SCHEMA
        validator = Draft202012Validator(schema)
        instruction = ("只通过probe_relaxation探寻可行变更，首步直接探测。candidate_value必须为"
                       '{"value":与constraint_key同序的值或数组,"spec":完整试算方案}。'
                       "仅可改许可项。换材硬锁约束全部组含板与护栏，移轨单位mm。"
                       "轮数变更须列入key。自重及Kq双边界可试配重，配重坐标在两轨之间。"
                       "一次通过即结束等待审批。" if negotiation else
                       "优先直接用run_fast_diagnosis试算完整方案，按缺口迭代，过关立即原样submit_verified_proposal，"
                       "最迟末步必须提交。不可变更合同，重复调用也消耗预算。")
        pending = None
        context = self.tools
        seed = triad._apply(sm.design_spec(context.contract, initial), context.locks)
        failed_specs = []
        trace, submissions, route, advice = [], 0, None, []
        accepted, visual = False, None
        brief = dict(contract=public_contract(context.compiled), locks=context.locks,
                     start=seed, engineering_release=False)
        brief["catalog_B_H_t"] = TUBES
        brief["contract"].pop("evidence",None)
        brief["contract"]["section"].update({k:context.data["section"][k] for k in ("contours","obstacles")})
        if context.data["objective_weights"] and len(set(context.data["objective_weights"].values()))>1:
            brief["priority"] = "以objective_weights为准，软目标加权和越小越好，所有硬约束优先。"
        for step in range(1, 9):
            prompt = ("你是结构设计师。每步仅发一个JSON工具调用，thought只给公开动作摘要。"
                      "最多8步、3次提交。spec为独立方案，省略字段回到合同初值，不继承上步。"
                      "严格使用目录整数管。门架B<160且端塔B小于全车最大管宽(至少150)。护栏有效高度=1150+上弦H/2。"
                      "钢板须复核局部踏载。双侧驱动影响黏着，增轮减压。频率落入避让带需考虑门架侧向支撑、塔顶减重等，"
                      "combined/portal_knees的肩部净距约为走道净高减1847，cross_frames无肩部顶盖。"
                      "铝型材最小壁厚4，钢铝弦腹直接相焊不允许。对照locks，非默认锁须在spec显式给出。"+instruction+
                      "谈判用并列key与同序value，可附试算spec。试探不代表批准。"
                      +ll.encode(dict(**brief, remaining_steps=9-step, remaining_submissions=3-submissions,
                                      history=trace, causal_advice=advice)).decode())
            try:
                command = self.adapter.extract(prompt, schema, name="structural_action")
                validator.validate(command)
            except (StructuredOutputError, ValidationError):
                obs = dict(code="schema_error", passed=False, engineering_release=False)
                trace.append(dict(action="schema_error", observation=obs))
                self._emit("tool_result", step, obs)
                continue
            check_safe(command)
            action, args = command["action"], command["arguments"]
            self._emit("thinking", step, command["thought"])
            self._emit("tool_call", step, dict(action=action, arguments=args))
            if action == "submit_verified_proposal":
                submissions += 1
            try:
                obs = getattr(context, action)(**args)
            except (ValueError, KeyError, TypeError, OverflowError, ValidationError):
                obs = dict(passed=False, violations=[dict(code="invalid_candidate")], engineering_release=False)
            self._emit("tool_result", step, obs)
            if action == "probe_relaxation":
                self._emit("conflict_probe", step, obs)
            trace.append(dict(**command, observation=obs, injected=deepcopy(advice)))
            if negotiation and action == "probe_relaxation" and obs["passed"]:
                pending = dict(command=command, changes=obs["changes"], status="PENDING_APPROVAL")
                accepted = True
                break
            if self.memory is not None and action in ("run_fast_diagnosis","submit_verified_proposal"):
                advice = self.memory.retrieve(obs)
                if not obs["passed"] and "metrics" in obs:
                    failed_specs.append(args["spec"])
            if action == "submit_verified_proposal":
                self._emit("version_card", step, dict(version=submissions, spec=args["spec"], result=obs))
                if obs["passed"]:
                    sk = sm.build_skeleton(context.contract, args["spec"])
                    visual = geometric_review(sk)
                    self._emit("visual_critic", step, visual)
                    self._emit("credibility_badge", step, obs["badge"])
                    route = delivery_route(sk)
                    accepted = visual["passed"]
                    if accepted:
                        self._emit("delivery_ready", step, route)
                        if self.memory is not None:
                            for previous in failed_specs:
                                self.memory.learn(context, previous, args["spec"])
                    break
                if submissions == 3:
                    break
        return dict(agent="B4-ToolAgent", attribution="B4-PureAgent", passed=accepted, steps=len(trace),
                    submissions=submissions, agent_trace=trace, delivery_route=route, visual=visual, pending=pending,
                    engineering_release=False)

