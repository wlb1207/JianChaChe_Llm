"""Self-contained public native-VLM ledger for Stage T2.

Only public request/response bytes are persisted.  The credential is resolved
inside the committed provider and never enters a record, stream log, return
value, or console message.  Each call is single-attempt and has an immutable
``stream.sse`` plus sealed ``record.json`` receipt.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import uuid
from pathlib import Path
from typing import Any
from urllib.request import Request, build_opener, HTTPRedirectHandler

from IntelligentDesignEngine import live_llm_provider as provider


ENGINEERING_RELEASE = False
MODEL = "gpt-6.1-sol"
VISION_MODE = "native_vlm"
DEFAULT_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs\deep_span_m2_vision_t2_r4_20261226")
_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def encode(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _safe_name(value: str) -> str:
    result = _SAFE.sub("_", value).strip("._")
    if not result:
        raise ValueError("empty ledger name")
    return result[:100]


def _freeze(path: Path) -> None:
    """Make a receipt read-only on Windows and POSIX-compatible filesystems."""
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    except OSError:
        # The bytes have already been written atomically.  Windows ACLs may
        # ignore POSIX mode bits, so the verifier also checks the sealed bytes.
        pass


def _write_public(path: Path, data: bytes) -> None:
    provider.check_public(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise provider.IntegrityError(f"immutable receipt collision: {path.name}")
        _freeze(path)
        return
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    with temporary.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    _freeze(path)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any):
        return None


def _captured_transport(stream_path: Path):
    """Return a provider-compatible transport that also stores public SSE bytes."""

    def transport(body: bytes, timeout: float, token: str):
        provider.check_public(body, token)
        request = Request(
            provider.BASE + "/chat/completions",
            body,
            {
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
                "Authorization": "Bearer " + token,
            },
            method="POST",
        )
        with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            raw = response.read()
        provider.check_public(raw, token)
        _write_public(stream_path, raw)
        return provider.parse_sse(raw.splitlines())

    return transport


def _data_uri(image_path: Path) -> str:
    raw = image_path.read_bytes()
    encoded = base64.b64encode(raw).decode("ascii")
    # check_public is intentionally text-oriented.  Scan the base64 transport
    # representation so binary PNG headers are never passed to UTF-8 decoding.
    provider.check_public(encoded.encode("ascii"))
    return "data:image/png;base64," + encoded


def _json_response(raw: str) -> dict[str, Any]:
    clean = provider.strip_fence(raw)
    try:
        value = provider.strict_loads(clean)
    except Exception as exc:
        return {
            "verdict": "FAIL",
            "anomalies": [{"component": "response", "panel": "ledger", "finding": "invalid JSON"}],
            "recommended_structural_actions": [],
            "parse_error": type(exc).__name__,
            "raw_sha256": sha256_bytes(raw.encode("utf-8")),
        }
    if not isinstance(value, dict):
        return {
            "verdict": "FAIL",
            "anomalies": [{"component": "response", "panel": "ledger", "finding": "JSON root is not an object"}],
            "recommended_structural_actions": [],
            "raw_sha256": sha256_bytes(raw.encode("utf-8")),
        }
    value.setdefault("verdict", "FAIL")
    value.setdefault("anomalies", [])
    value.setdefault("recommended_structural_actions", [])
    return value


class NativeVlmLedger:
    """One independent, credential-safe native vision experiment ledger."""

    def __init__(self, root: Path | str = DEFAULT_ROOT, *, live: bool, prefix: str = "m2vT2"):
        self.root = Path(root)
        self.live = bool(live)
        self.prefix = _safe_name(prefix)
        self.calls: list[dict[str, Any]] = []
        if self.live:
            (self.root / "native_vlm").mkdir(parents=True, exist_ok=True)

    def _call(self, name: str, request: dict[str, Any]) -> dict[str, Any]:
        call_name = _safe_name(name)
        call_id = f"{self.prefix}_{call_name}"
        folder = self.root / "native_vlm" / call_id
        record_path = folder / "record.json"
        stream_path = folder / "stream.sse"
        if self.live and not record_path.exists():
            payload = dict(request)
            payload["model"] = MODEL
            payload["stream"] = True
            payload["stream_options"] = {"include_usage": True}
            payload["temperature"] = 0
            provider.transmit(
                payload,
                call_id,
                record_path,
                timeout=180.0,
                retries=0,
                transport=_captured_transport(stream_path),
            )
            _freeze(record_path)
        if not record_path.is_file() or not stream_path.is_file():
            raise provider.IntegrityError(f"missing native VLM receipt: {call_id}")
        raw_stream = stream_path.read_bytes()
        provider.check_public(raw_stream)
        record = provider.read_record(record_path, call_id, request | {
            "model": MODEL,
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": 0,
        })
        if record["engineering_release"] is not False:
            raise provider.IntegrityError("engineering_release must remain false")
        response = _json_response(record["raw"])
        result = {
            "call_id": call_id,
            "record": str(record_path),
            "stream": str(stream_path),
            "request_sha256": record["request_sha256"],
            "raw_sha256": record["raw_sha256"],
            "response_model": record["response_model"],
            "chunk_count": record["chunk_count"],
            "usage": record.get("usage"),
            "vision_mode": VISION_MODE,
            "engineering_release": False,
            "response": response,
        }
        self.calls.append(result)
        return result

    def ask(self, image_path: Path | str, prompt: str, name: str, *, max_tokens: int = 1400) -> dict[str, Any]:
        path = Path(image_path)
        if not path.is_file():
            raise FileNotFoundError(path)
        request = {
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": _data_uri(path)}},
            ]}],
            "max_tokens": int(max_tokens),
        }
        return self._call(name, request)

    def smoke(self, image_path: Path | str) -> dict[str, Any]:
        result = self.ask(
            image_path,
            "Inspect this engineering image through native vision. Return exactly "
            '{"ok":true,"vision_mode":"native_vlm"} and no other text.',
            "smoke",
            max_tokens=80,
        )
        result["smoke_ok"] = result["response"].get("ok") is True
        result["vision_mode"] = VISION_MODE
        if not result["smoke_ok"]:
            raise provider.LiveError("native VLM smoke did not return ok=true")
        return result


def verify_receipt(record_path: Path, stream_path: Path, request: dict[str, Any]) -> dict[str, Any]:
    """Credential-free receipt verification used by offline replay."""
    provider.check_public(stream_path.read_bytes())
    row = provider.read_record(record_path, record_path.parent.name, request)
    if row["engineering_release"] is not False:
        raise provider.IntegrityError("engineering_release")
    return {
        "record": str(record_path),
        "stream": str(stream_path),
        "record_sha256": sha256_file(record_path),
        "stream_sha256": sha256_file(stream_path),
        "engineering_release": False,
    }


__all__ = [
    "DEFAULT_ROOT", "ENGINEERING_RELEASE", "MODEL", "NativeVlmLedger", "VISION_MODE",
    "encode", "sha256_file", "sha256_bytes",
]
