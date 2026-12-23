"""OpenAI-compatible chat JSON protocol. A transport must be explicitly injected."""
from __future__ import annotations

import json
import math
import os
import re
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Callable, Literal, Protocol, Sequence
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from jsonschema import Draft202012Validator, ValidationError

Json = dict[str, Any]
Response = str | Json


class StructuredOutputError(ValueError):
    """Sanitised failure; never includes a provider response or authorization header."""


def _unique(pairs: list[tuple[str, Any]]) -> Json:
    data: Json = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("duplicate JSON key")
        data[key] = value
    return data


def strict_loads(text: str) -> Json:
    data = json.loads(text, object_pairs_hook=_unique)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    json.dumps(data, allow_nan=False)  # also catches overflow such as 1e999
    return data


def _local_schema(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"$ref", "$dynamicRef", "$recursiveRef"} and not str(item).startswith("#"):
                raise ValueError("external schema references are disabled")
            _local_schema(item)
    elif isinstance(value, list):
        for child in value:
            _local_schema(child)


# Match local paths before project words. A project word in a path must never
# leave the surrounding user name or file name in the outbound payload.
_PROJECTS = ("三六重工", "反力架")
_PLACEHOLDER = re.compile(r"\[REDACTED_(?:PATH|SECRET|EMAIL|PROJECT)\]")
_SECRET = re.compile(r"(?i)(?<![a-z0-9_])(?:bearer\s+[a-z0-9._~+/-]+=*|sk-[a-z0-9_-]+)")
_EMAIL = re.compile(r"(?i)(?<![\w.+%-])[\w.+%-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+")
_ROOT = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]+|\\{2,}(?:[?.]\\)?|/(?:Users|home)/")
# In free text allow spaces in every path segment. Treat the next field,
# engineering quantity or code as a boundary even without a comma.
_NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?"
_QUANTITY = (rf"{_NUMBER}(?:\s*(?:[-–—~～至±])\s*{_NUMBER})?\s*"
             r"(?:[×x]\s*\d|mm|kN|MPa|Hz|kg|m(?![a-z])|°|%)")
_PATH_END = re.compile(
    r"(?<!\w)'|'(?!\w)|"
    r"""[\r\n"`<>|,;!?，。；！？、：”“‘’]|"""
    r"(?=(?:GB|JT)/T\s*\d)|[ \t]+(?=(?:[A-Za-z]:[\\/]|\\{2}|/(?:Users|home)/|(?:GB|JT)/T\b|"
    rf"(?:净高|净距|跨度|截面|载荷|应力|频率|质量|宽度|长度|重力|轮压|挠度|荷载)?{_QUANTITY}|"
    r"Q\d{3}[A-Z]?(?![\w./\\])|6061-T6(?![\w./\\])|"
    r"[A-Za-z_][\w.-]*\s*[:=]|Bearer\s|sk-|[\w.+%-]+@))", re.I)
# A single Windows separator in plain quoted prose can look like a JSON
# escape (e.g. \t). In encoded JSON the same separator is doubled.
_LITERAL_WINDOWS = re.compile(r'[A-Za-z]:\\(?!\\)|\\{2}[\w.-]+\\(?!\\)')
_FIELD_COLON = re.compile(r"\s*:")
_FILE_END = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,9}(?=\s|$|[()（）【】\[\]{}\u4e00-\u9fff])")
_JSON_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')


def _redact_paths(text: str, *, quoted: bool = False) -> str:
    result = []
    pos = 0
    while match := _ROOT.search(text, pos):
        result.append(text[pos:match.start()])
        stop = _PATH_END.search(text, match.end())
        end = stop.start() if stop else len(text)
        candidate = text[match.start():end].rstrip()
        # Quoted paths are delimited even when the final directory has spaces.
        starts_quoted = quoted if not match.start() else text[match.start()-1] in "\"'`“‘"
        if not starts_quoted:
            tail = max(candidate.rfind("/"), candidate.rfind("\\"))+1
            last = candidate[tail:]
            suffix = _FILE_END.search(last)
            if suffix:
                candidate = candidate[:tail+suffix.end()]
        result.append("[REDACTED_PATH]")
        pos = match.start()+len(candidate)
    return "".join(result)+text[pos:]


def _check_terms(terms: tuple[str, ...]) -> None:
    if not isinstance(terms, tuple) or any(not isinstance(t, str) or not t.strip() for t in terms):
        raise ValueError("sensitive_terms must be a tuple of nonempty strings")


def sanitize_outbound_text(text: str, sensitive_terms: tuple[str, ...] = ()) -> str:
    """Deterministic local filter. Preserve quoted JSON keys and numeric lexemes."""
    _check_terms(sensitive_terms)
    terms = sorted(set(_PROJECTS + sensitive_terms), key=lambda t: (-len(t), t))
    projects = re.compile(_PLACEHOLDER.pattern + "|" + "|".join(map(re.escape, terms)), re.I)

    def clean(value: str, *, quoted: bool = False) -> str:
        value = _redact_paths(value, quoted=quoted)
        value = _EMAIL.sub("[REDACTED_EMAIL]", value)
        value = _SECRET.sub("[REDACTED_SECRET]", value)
        return projects.sub(lambda m: m[0] if _PLACEHOLDER.fullmatch(m[0]) else "[REDACTED_PROJECT]", value)

    # Treat JSON string literals as units, including escaped Windows paths and
    # Unicode escapes. Leave all unrelated bytes and schema property names alone.
    chunks = []
    pos = 0
    for m in _JSON_STRING.finditer(text):
        chunks.append(clean(text[pos:m.start()]))
        token = m[0]
        if not _FIELD_COLON.match(text, m.end()):
            try:
                value = json.loads(token)
            except ValueError:  # ordinary quotes with non-JSON backslashes
                token = clean(token)
            else:
                # Decode Unicode and escaped paths before finding boundaries.
                # Literal Windows separators in prose must not turn into tabs.
                if _LITERAL_WINDOWS.search(token) and not _ROOT.search(value):
                    token = clean(token)
                else:
                    filtered = clean(value, quoted=True)
                    if filtered != value:
                        token = json.dumps(filtered, ensure_ascii=False)
        chunks.append(token)
        pos = m.end()
    return "".join(chunks)+clean(text[pos:])


def _redact_payload(request: Json, terms: tuple[str, ...] = ()) -> None:
    """Filter a private payload in place, including multipart text. Never touch headers."""
    def redact(value: Any) -> Any:
        if isinstance(value, str):
            return sanitize_outbound_text(value, terms)
        if isinstance(value, (list, tuple)):
            return [redact(v) for v in value]
        if isinstance(value, dict):
            return {k: redact(v) for k, v in value.items()}
        return value

    for message in request.get("messages", ()):
        if "content" in message:
            message["content"] = redact(message["content"])
        # Tool arguments can be serialized JSON in an assistant message.
        for call in message.get("tool_calls") or ():
            fn = call.get("function", {})
            if "arguments" in fn:
                fn["arguments"] = redact(fn["arguments"])
    # Schema annotations can contain local examples. Structural keys, model
    # options and the original local validation schema remain intact.
    fmt = request.get("response_format") or {}
    if fmt.get("type") == "json_schema":
        fmt["json_schema"]["schema"] = redact(fmt["json_schema"]["schema"])


class ChatProvider(Protocol):
    def complete(self, request: Json, *, base_url: str, api_key_env: str | None,
                 timeout_s: float) -> Json: ...


class DeterministicMockProvider:
    """Replay independent transcripts or inject a deterministic local interpreter."""

    def __init__(self, responses: Sequence[Response] | Callable[[Json], Response]) -> None:
        self.responses = responses
        self.requests: list[Json] = []

    def complete(self, request: Json, *, base_url: str, api_key_env: str | None,
                 timeout_s: float) -> Json:
        self.requests.append(deepcopy(request))
        if callable(self.responses):
            response = self.responses(deepcopy(request))
        else:
            index = len(self.requests) - 1
            if index >= len(self.responses):
                raise StructuredOutputError("offline transcript exhausted")
            response = self.responses[index]
        if isinstance(response, dict) and "choices" in response:
            return deepcopy(response)
        content = response if isinstance(response, str) else json.dumps(response, ensure_ascii=False)
        return {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class OpenAICompatibleProvider:
    """Opt-in transport. No discovery, environment access or I/O on import or replay."""

    def complete(self, request: Json, *, base_url: str, api_key_env: str | None,
                 timeout_s: float) -> Json:
        url = urlsplit(base_url)
        if (not url.hostname or url.username is not None or url.password is not None
                or url.query or url.fragment or url.scheme not in {"https", "http"}
                or (url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1", "::1"})):
            raise ValueError("expected an HTTPS or loopback API root")
        headers = {"Content-Type": "application/json"}
        if api_key_env:
            token = os.environ.get(api_key_env)
            if not token:
                raise StructuredOutputError("missing configured credential")
            headers["Authorization"] = "Bearer " + token
        request = deepcopy(request)
        _redact_payload(request)
        req = Request(base_url.rstrip("/") + "/chat/completions",
                      json.dumps(request, allow_nan=False).encode(), headers, method="POST")
        try:
            with build_opener(_NoRedirect()).open(req, timeout=timeout_s) as response:
                return strict_loads(response.read().decode("utf-8"))
        except (OSError, ValueError):
            raise StructuredOutputError("chat transport failed") from None


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelAgnosticLlmAdapter:
    model: str
    base_url: str
    provider: ChatProvider
    api_key_env: str | None = None
    timeout_s: float = 30.0
    token_parameter: Literal["max_tokens", "max_completion_tokens"] = "max_completion_tokens"
    max_tokens: int = 1024
    temperature: float | None = None
    reasoning_effort: str | None = None
    output_mode: Literal["json_schema", "json_object", "prompt"] = "json_schema"
    max_retries: int = 1
    # Opt-out is for local providers. HTTP always applies the built-in floor.
    redact_outbound: bool = True
    sensitive_terms: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _check_terms(self.sensitive_terms)
        if type(self.redact_outbound) is not bool:
            raise ValueError("redact_outbound must be boolean")
        if (not self.model.strip() or not self.base_url.strip()
                or self.token_parameter not in {"max_tokens", "max_completion_tokens"}
                or self.output_mode not in {"json_schema", "json_object", "prompt"}
                or type(self.max_tokens) is not int or self.max_tokens <= 0
                or type(self.max_retries) is not int or not 0 <= self.max_retries <= 5
                or type(self.timeout_s) not in {float, int} or not math.isfinite(self.timeout_s)
                or self.timeout_s <= 0
                or (self.temperature is not None and not 0 <= self.temperature <= 2)
                or (self.api_key_env is not None
                    and not re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", self.api_key_env))):
            raise ValueError("invalid protocol configuration")

    def extract(self, prompt: str, schema: Json, *, name: str = "requirements") -> Json:
        """Validate after extraction even for providers claiming strict mode."""
        _local_schema(schema)
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        instructions = "请只输出一个符合指定 JSON Schema 的 JSON 对象，缺失值按模式表示，不补造尺寸。"
        if self.output_mode != "json_schema":
            instructions += json.dumps(schema, ensure_ascii=False, sort_keys=True)
        messages = [{"role": "system", "content": instructions}, {"role": "user", "content": prompt}]
        payload: Json = {"model": self.model, self.token_parameter: self.max_tokens, "messages": messages}
        if self.output_mode == "json_schema":
            payload["response_format"] = {"type": "json_schema", "json_schema": {
                "name": name, "strict": True, "schema": deepcopy(schema)}}
        elif self.output_mode == "json_object":
            payload["response_format"] = {"type": "json_object"}
        for key in ("temperature", "reasoning_effort"):
            if getattr(self, key) is not None:
                payload[key] = getattr(self, key)
        for attempt in range(self.max_retries + 1):
            try:
                if self.redact_outbound:
                    _redact_payload(payload, self.sensitive_terms)
                response = self.provider.complete(deepcopy(payload), base_url=self.base_url,
                                                  api_key_env=self.api_key_env, timeout_s=self.timeout_s)
                choice, = response["choices"]
                message = choice["message"]
                if choice.get("finish_reason", "stop") != "stop" or message.get("refusal"):
                    raise ValueError("unfinished response")
                result = strict_loads(message["content"])
                validator.validate(result)
                return result
            except (ValueError, KeyError, TypeError, AttributeError, ValidationError, TimeoutError):
                if attempt < self.max_retries:
                    messages.append({"role": "user", "content": "上次结果未通过校验。请按原模式重新输出完整 JSON。"})
        raise StructuredOutputError(f"no valid structured response after {self.max_retries + 1} attempts")
