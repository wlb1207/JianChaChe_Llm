"""Streaming-only chat transport and immutable, content-checked experiment transcripts."""
from __future__ import annotations

import ctypes
import hashlib
import http.client
import json
import os
import re
import socket
import ssl
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

from IntelligentDesignEngine.llm_adapter import (
    ModelAgnosticLlmAdapter, sanitize_outbound_text, strict_loads,
)

ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs\wave5_step3_live_bench_20261223")
BASE = "https://api.kgnas.top/v1"
MODEL = "gpt-6.1-sol"
ENV = "OPENAI_API_KEY"
ENTROPY = b"SanliuBridgeCar.LlmApiKey.DPAPI.v1"
SMOKE = {"messages": [{"role": "user", "content": 'Return only the JSON object {"ok":true}.'}],
         "model": MODEL, "temperature": 0.2, "stream": True, "max_tokens": 1024}


class LiveError(RuntimeError):
    """Only fixed reason codes and numeric statuses may cross this boundary."""


class IntegrityError(RuntimeError):
    pass


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha(encode(value))


class _Blob(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("ptr", ctypes.c_void_p)]


def _dpapi(data):
    def blob(b):
        return _Blob(len(b), ctypes.cast(ctypes.c_char_p(b), ctypes.c_void_p))

    inp, entropy, out = blob(data), blob(ENTROPY), _Blob()
    crypt = ctypes.windll.crypt32.CryptUnprotectData
    if not crypt(ctypes.byref(inp), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(out)):
        raise LiveError("CryptUnprotectData failed (CurrentUser)")
    try:
        return ctypes.string_at(out.ptr, out.length).decode("utf-8").strip()
    finally:
        ctypes.memset(out.ptr, 0, out.length)
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.ptr))


def _registry(user):
    import winreg
    hive, path = ((winreg.HKEY_CURRENT_USER, "Environment") if user else
                  (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"))
    try:
        with winreg.OpenKey(hive, path) as handle:
            value, kind = winreg.QueryValueEx(handle, ENV)
            return value.strip() if isinstance(value, str) else ""
    except OSError:
        return ""


def resolve_credential():
    try:
        token = os.getenv(ENV, "").strip() or _registry(True) or _registry(False)
        if not token:
            path = Path(os.environ["LOCALAPPDATA"]) / "SanliuBridgeCar" / f"llm_key_{ENV}.dpapi"
            if not path.is_file():
                raise LiveError("no configured credential")
            token = _dpapi(path.read_bytes())
        if token and token.isascii() and token.isprintable() and not any(c.isspace() for c in token):
            return token
    except LiveError:
        raise
    except Exception:
        pass
    raise LiveError("credential unavailable or invalid")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def parse_sse(lines):
    parts, count, model, finish, usage = [], 0, None, None, None
    for line in lines:
        if not line.startswith(b"data:"):
            continue
        event = line[5:].strip()
        if event == b"[DONE]":
            return {"raw": "".join(parts), "chunk_count": count, "response_model": model,
                    "finish_reason": finish, "usage": usage}
        if not event:
            continue
        obj = strict_loads(event.decode("utf-8"))
        if obj.get("error"):
            raise LiveError("stream reported an error")
        count += 1
        model = obj.get("model") or model
        usage = obj.get("usage") or usage
        if obj.get("choices"):
            first = obj["choices"][0]
            parts.append((first.get("delta") or {}).get("content") or "")
            finish = first.get("finish_reason") or finish
    raise LiveError("stream ended before [DONE]")


_SENSITIVE = re.compile(r"(?i)\bbearer\s+[^\s\"']+|(?<![\w])sk-[a-z0-9_-]{6,}|"
                        r"(?:api[_-]?key|access[_-]?token|authorization)[\"']?\s*[:=]\s*[\"']?[^\s\"']+")


def check_public(data, token=None):
    if (token and token.encode() in data) or _SENSITIVE.search(data.decode("utf-8")):
        raise IntegrityError("protected content blocked")


def _post(body, timeout, token):
    req = Request(BASE + "/chat/completions", body, {
        "Content-Type": "application/json", "Accept": "text/event-stream",
        "Authorization": "Bearer " + token}, method="POST")
    with build_opener(_NoRedirect()).open(req, timeout=timeout) as response:
        return parse_sse(response)


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name("." + path.name + "." + uuid.uuid4().hex + ".tmp")
    with temp.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def transmit(payload, call_id, path, timeout=180.0, retries=3, transport=None):
    token = resolve_credential()
    body = encode(payload)
    check_public(body, token)
    start = time.perf_counter()
    stamp = datetime.now(timezone.utc).isoformat()
    failed = []
    for attempt in range(retries + 1):
        retry = False
        try:
            result = (transport or _post)(body, timeout, token)
            break
        except HTTPError as exc:
            code = f"HTTP {exc.code}"
            retry = exc.code in (408, 429) or 500 <= exc.code < 600
            exc.close()
        except (OSError, URLError, http.client.HTTPException) as exc:
            err = getattr(exc, "reason", exc)
            retry = isinstance(err, (TimeoutError, socket.timeout, http.client.IncompleteRead,
                                     ConnectionResetError, http.client.RemoteDisconnected))
            code = type(err).__name__ + " errno=" + str(getattr(err, "errno", None))
            if isinstance(err, ssl.SSLCertVerificationError):
                code += " verify_code=" + str(err.verify_code)
        except LiveError as exc:
            code = str(exc)
            retry = code == "stream ended before [DONE]"
        except Exception:
            code = "invalid SSE response"
        failed.append(code)
        if not retry or attempt == retries:
            raise LiveError(f"{code} after {attempt+1} attempt(s)")
        time.sleep(2 ** (attempt + 1))
    record = dict(result, request=payload, call_id=call_id, url=BASE + "/chat/completions",
                  timestamp_utc=stamp, request_sha256=sha(body), raw_sha256=sha(result["raw"].encode()),
                  latency_ms=round(1000 * (time.perf_counter()-start), 3),
                  previous_errors=failed, engineering_release=False)
    check_public(encode(record), token)
    record["seal"] = digest(record)
    write_atomic(path, encode(record))
    return record


def read_record(path, call_id, request):
    if not path.is_file() or path.is_symlink() or path.resolve() != path.absolute():
        raise IntegrityError("missing or redirected transcript")
    raw = path.read_bytes()
    check_public(raw)
    row = strict_loads(raw.decode())
    seal = row.pop("seal")
    if (digest(row) != seal or row["call_id"] != call_id or row["engineering_release"] is not False
            or row["url"] != BASE + "/chat/completions" or row["request"] != request
            or digest(request) != row["request_sha256"] or sha(row["raw"].encode()) != row["raw_sha256"]
            or row["response_model"] != MODEL or not row["chunk_count"] or row["latency_ms"] <= 0
            or len(row["previous_errors"]) > 3 or raw != encode(dict(row, seal=seal))):
        raise IntegrityError("transcript mismatch " + call_id)
    return dict(row, seal=seal)


def strip_fence(text):
    match = re.fullmatch(r"\s*\x60{3}(?:json)?\s*(.*?)\s*\x60{3}\s*", text, re.S | re.I)
    return match[1].strip() if match else text.strip()


def outbound(request):
    def clean(value):
        if isinstance(value, str):
            return sanitize_outbound_text(value)
        if isinstance(value, list):
            return [clean(i) for i in value]
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        return value
    payload = {k: request[k] for k in ("max_tokens", "max_completion_tokens", "temperature",
                                       "reasoning_effort") if k in request}
    payload.update(model=request.get("model", MODEL), stream=True, messages=clean(request["messages"]))
    check_public(encode(payload))
    return payload


def smoke(*, live, root=ROOT):
    path = root/"transcripts"/"smoke.json"
    if live and not path.exists():
        transmit(outbound(SMOKE), "smoke", path, retries=0)
    row = read_record(path, "smoke", outbound(SMOKE))
    if row["finish_reason"] != "stop" or strict_loads(strip_fence(row["raw"])) != {"ok": True}:
        raise LiveError("unsuccessful smoke")
    return row


class StreamingOpenAICompatibleProvider:
    """One provider per independent trial. Offline has no credential lookup or HTTP path."""

    def __init__(self, prefix=None, *, live=True, root=ROOT, transport=None):
        self.prefix = prefix or "adhoc_" + uuid.uuid4().hex
        if not re.fullmatch(r"[A-Za-z0-9_]{1,100}", self.prefix):
            raise ValueError("invalid call prefix")
        self.live = live
        self.root = Path(root)
        self.transport = transport
        self.records = []

    def complete(self, request, *, base_url=BASE, api_key_env=ENV, timeout_s=180.0):
        if (base_url.rstrip("/") != BASE or api_key_env not in (ENV, None)
                or request.get("model", MODEL) != MODEL):
            raise LiveError("unexpected endpoint or model")
        payload = outbound(request)
        call_id = f"{self.prefix}_{len(self.records)+1:02d}"
        path = self.root/"transcripts"/(call_id + ".json")
        if self.live and not os.path.lexists(path):
            if path.parent.resolve() != path.parent.absolute():
                raise IntegrityError("redirected transcript path")
            transmit(payload, call_id, path, timeout=timeout_s, transport=self.transport)
        row = read_record(path, call_id, payload)
        self.records.append(row)
        return {"choices": [{"finish_reason": row["finish_reason"],
                             "message": {"content": strip_fence(row["raw"])}}]}

    def adapter(self, cls=ModelAgnosticLlmAdapter):
        return cls(model=MODEL, base_url=BASE, provider=self, api_key_env=ENV, timeout_s=180.0,
                   token_parameter="max_tokens", max_tokens=4096, temperature=0.2,
                   output_mode="prompt", max_retries=0)

