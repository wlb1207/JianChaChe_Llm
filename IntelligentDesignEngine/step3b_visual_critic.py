"""Image challenge and exit review. Geometric fallback never claims visual inference."""
import base64
import io
from pathlib import Path

from jsonschema import Draft202012Validator
from PIL import Image

from . import ROOT
from . import live_llm_provider as live
from .contract_schema import closed, STR
from .step3b_physics import width_errors, audit_clearance_v3b

COLORS = ("blue", "red", "green", "yellow")
FEATURES = ("lower_deck", "portal_within_shoulder", "towers_complete", "passage_clear")
SCHEMA = closed({**{k: {"enum": ["pass", "fail", "uncertain"]} for k in FEATURES}, "basis": STR})


def _url(data):
    return {"type": "image_url", "image_url": {"url": "data:image/png;base64,"+
                                               base64.b64encode(data).decode("ascii")}}


def vision_payload():
    # Only pixels encode the order. A bare acknowledgement cannot pass.
    img = Image.new("RGB", (128, 32))
    for i, color in enumerate(COLORS):
        img.paste(color, (32*i, 0, 32*(i+1), 32))
    data = io.BytesIO()
    img.save(data, format="PNG", optimize=True)
    task = 'Read four color bands from left to right. Return only JSON {"colors":["name","name","name","name"]} using lowercase English basic colors. If invisible return {"colors":[]}.'
    return live.outbound(dict(model=live.MODEL, temperature=0., max_tokens=1024,
        messages=[dict(role="user", content=[dict(type="text", text=task), _url(data.getvalue())])]))


def vision_status(record):
    try:
        result = live.strict_loads(live.strip_fence(record["raw"]))
        return bool(record["finish_reason"] == "stop" and result == {"colors": list(COLORS)})
    except (KeyError, ValueError):
        return False


def reference_images():
    return (Path.home()/".gemini"/"antigravity"/"brain"/"01ef015c-d202-4915-9478-b7dcb737d2c4"/
            ".user_uploaded"/"media_1797991053511_02def11b.png", ROOT/"docs/fig_wave5_step2c_step_and_p16.png")


def geometric_review(sk):
    deck = sk.layout["walkway_y_mm"]
    lower = [sk.node(m.ni).y_mm for m in sk.members if m.group == "lower_chord" and m.zone == "mid"]
    upper = [sk.node(m.ni).y_mm for m in sk.members if m.group == "upper_chord" and m.zone == "mid"]
    half = sk.bridge_section_envelope["rail_gauge_mm"]/2
    portals = [sk.node(i) for m in sk.members if m.group == "portal_frame" for i in (m.ni,m.nj)]
    towers = []
    for side in ("left", "right"):
        posts = [sk.node(i).y_mm for m in sk.members if m.zone == "tower_post_"+side for i in (m.ni,m.nj)]
        roof = next((p for p in sk.plates if p.zone == "p16_"+side), None)
        frame = [m for m in sk.members if m.zone == "p16_frame_"+side]
        ends = {m.nj for m in sk.members if m.zone == "tower_post_"+side}
        towers.append(bool(roof and set(roof.bearing_node_ids) <= ends and len(frame)==4) and bool(posts) and max(posts) >= sk.layout["tower_top_mm"]-150 and
                      min(posts) <= sk.node(sk.layout[side+"_tip"][0]).y_mm and
                      any(p.zone == "p16_"+side for p in sk.plates))
    surfaces = [sk.node(i).y_mm for p in sk.plates if p.zone=="mid" for i in p.corner_node_ids]
    checks = dict(lower_deck=bool(surfaces and max(abs(y-deck) for y in surfaces)<1.e-4 and lower and upper and max(lower) < deck < min(upper)
                                  and deck-max(lower) < min(upper)-deck),
                  portal_within_shoulder=bool(portals) and all(
                      abs(p.x_mm) <= half+sk.layout["shoulder_mm"]+.01 and
                      p.y_mm >= deck-500 for p in portals),
                  towers_complete=all(towers),
                  passage_clear=not width_errors(sk.design) and sk.layout["portal_headroom_mm"] >= 1800
                                and not audit_clearance_v3b(sk)["violations"])
    return dict(mode="geometric_topology", views=["XY","XZ","YZ"], checks=checks,
                passed=all(checks.values()), engineering_release=False)


def visual_review(sk, provider=None, images=(), *, supported=False):
    geometry = geometric_review(sk) if sk is not None else None
    if not supported:
        if geometry is None:
            raise ValueError("fallback requires a real skeleton")
        return geometry
    if not images or provider is None:
        raise ValueError("missing image input or provider")
    task = ("检查下承式、门架外伸、端塔完整性和通行遮挡。不可见处用uncertain。仅返回JSON，模式"+
            live.encode(SCHEMA).decode())
    content = [dict(type="text", text=task)]
    for path in images:
        with Image.open(path) as img:
            pixels = img.convert("RGB")
            pixels.thumbnail((1536, 1536))
            pixels.info.clear()
            png = io.BytesIO()
            pixels.save(png, format="PNG")
            content.append(_url(png.getvalue()))
    response = provider.complete(dict(model=live.MODEL, max_tokens=2048, temperature=0.,
                                      messages=[dict(role="user", content=content)]))
    choice, = response["choices"]
    if choice["finish_reason"] != "stop":
        raise ValueError("unfinished visual review")
    result = live.strict_loads(choice["message"]["content"])
    Draft202012Validator(SCHEMA).validate(result)
    live.check_public(live.encode(result))
    return dict(mode="image_url", checks=result, geometry=geometry, engineering_release=False,
                passed=all(result[k] == "pass" for k in FEATURES) and (geometry is None or geometry["passed"]))


def compare_references(provider, *, supported):
    if not supported:
        return dict(mode="geometric_topology", reference_comparison="unavailable", engineering_release=False)
    return {label: visual_review(None, provider, [image], supported=True)
            for label, image in zip(("historical", "corrected"), reference_images())}


def negative_control(sk):
    """Reconstruction of three observed defects. Never reuse parent mechanical metrics."""
    from dataclasses import replace
    delta = sk.layout["upper_y_mm"]-sk.layout["walkway_y_mm"]+sk.design["sections"]["upper_chord"][1]/2
    plates = tuple(p for p in sk.plates if not p.zone.startswith("p16_"))
    surface = {i for p in plates for i in p.corner_node_ids}
    nodes = [replace(n,y_mm=n.y_mm+delta) if n.id in surface else n for n in sk.nodes]
    members = [m for m in sk.members if m.group!="tower" and not m.zone.startswith("p16_")]
    for pin in sk.supports:
        n = sk.node(pin.node_id)
        nodes.append(replace(n,id=len(nodes)+1,x_mm=n.x_mm+(2950 if n.x_mm>0 else -2950),zone="extension"))
        template = next(m for m in members if m.group=="portal_frame")
        members.append(replace(template,ni=n.id,nj=len(nodes),zone="extension"))
    layout = dict(sk.layout,walkway_y_mm=sk.layout["walkway_y_mm"]+delta,
                  portal_headroom_mm=sk.layout["portal_headroom_mm"]-delta)
    return replace(sk, nodes=tuple(nodes), members=tuple(replace(m,id=k) for k,m in enumerate(members,1)),
                   plates=plates, layout=layout)

