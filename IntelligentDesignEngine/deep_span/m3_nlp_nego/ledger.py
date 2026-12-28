"""Single-attempt public SSE evidence. No credentials on replay."""
import base64
import io
import time
from pathlib import Path
from urllib.error import HTTPError
from IntelligentDesignEngine import ROOT, live_llm_provider as ll

RUN = Path(r"E:\ANSYS_APDL_Workspace\runs\deep_span_m2_m3_a3_20261225")
DOC = ROOT / "docs"
VISION = DOC / "m2_vision"
NLP = DOC / "m3_nlp_nego"


def require(value, msg):
    if not value:
        raise ValueError(msg)


def freeze(path, data):
    with path.open("xb") as out:
        out.write(data)
    path.chmod(0o444)


def request(system, turns, png=None):
    messages = [dict(role="system", content=system)]
    messages.extend(dict(role="user", content=t) for t in turns)
    if png:
        messages[-1]["content"] = [dict(type="text", text=turns[-1]),
            dict(type="image_url", image_url=dict(url="data:image/png;base64," +
                                                  base64.b64encode(png).decode()))]
    payload = dict(model=ll.MODEL, stream=True, stream_options={"include_usage": True},
                   temperature=0, max_tokens=4096, messages=messages)
    ll.check_public(ll.encode(payload))
    return payload


def call(label, payload, live=False):
    loc = RUN / label
    require(loc.parent == RUN and loc.resolve() == loc.absolute(), "bad path")
    path = loc / "record.json"
    wire = loc / "stream.sse"
    error = loc / "error.json"

    def stream(body, timeout, token):
        req = ll.Request(ll.BASE + "/chat/completions", body, {
            "Content-Type": "application/json", "Accept": "text/event-stream",
            "Authorization": "Bearer " + token}, method="POST")
        try:
            with ll.build_opener(ll._NoRedirect()).open(req, timeout=timeout) as res:
                data = res.read()
        except HTTPError as exc:
            data = exc.read()
            ll.check_public(data, token)
            freeze(loc / "http_error.txt", data)
            raise
        ll.check_public(data, token)
        freeze(wire, data)
        return ll.parse_sse(io.BytesIO(data))

    if live and not loc.exists():
        loc.mkdir()
        start = time.monotonic()
        try:
            ll.transmit(payload, label, path, transport=stream, retries=0)
            path.chmod(0o444)
        except ll.LiveError as exc:
            err = dict(error=str(exc), request=payload, call_id=label,
                       latency_ms=round(1000*(time.monotonic()-start), 3),
                       engineering_release=False)
            freeze(error, ll.encode(dict(err, seal=ll.digest(err))))
    if error.exists():
        row = ll.strict_loads(error.read_text("utf8"))
        seal = row.pop("seal")
        require(row["request"] == payload and seal == ll.digest(row), "error seal")
        return None, dict(row, seal=seal)
    row = ll.read_record(path, label, payload)
    parsed = ll.parse_sse(io.BytesIO(wire.read_bytes()))
    require(all(row[k] == v for k, v in parsed.items()), "wire mismatch")
    try:
        out = ll.strict_loads(ll.strip_fence(row["raw"]))
    except ValueError:
        out = None
    return out, row


def smoke(live=False):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (240, 100), "white")
    pen = ImageDraw.Draw(img)
    pen.ellipse((10, 15, 80, 85), fill="blue")
    pen.polygon([(120, 12), (88, 85), (152, 85)], fill="red")
    pen.rectangle((164, 18, 228, 82), fill="green")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    out, row = call("smoke", request("Return JSON only.",
        ['Read the picture left to right. Return {"items":[[color,shape],...]} in lowercase English.'],
        buf.getvalue()), live)
    passed = out == {"items": [["blue", "circle"], ["red", "triangle"], ["green", "square"]]}
    return dict(vision_mode="native_vlm" if passed else "cv_grounded_llm",
                diagnostic=row.get("error", row.get("raw")), seal=row["seal"], usage=row.get("usage"))


if __name__ == "__main__":
    print(smoke(True))
