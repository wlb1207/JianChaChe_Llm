"""Write-ahead call accounting and sealed, replayable trial checkpoints.

The Chapter 5 JSON wrapper retries internally and its exception can contain
response text. Use its configuration resolver and JSON extractor, with one
non-redirecting transport attempt per durable reservation instead.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
from time import perf_counter

from ..l4_delivery.schema import find_vendor_markers

DEFAULT_MODEL = "gpt-6-astra"
ZERO = "0" * 64
_SECRET = re.compile(r"(?i)(?:api[-_ ]?key|(?<!PENDING_HUMAN_)authorization|bearer\s|"
                     r"(?:sk|rk)-[a-z0-9_-]{8,}|secret|password)")
_TOKEN = re.compile(r"[A-Za-z_]+|[0-9]{1,3}|[^\s]")


class BudgetExhaustedError(RuntimeError):
    """Raised before dispatch. Completed calls and trials remain replayable."""


class LedgerError(ValueError):
    """The current protocol cannot safely continue from the journal."""


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def count_tokens(text):
    """Deterministic protocol tokenizer. Provider usage is accounted separately."""
    return len(_TOKEN.findall(text))


def implementation_digest():
    """Bind resumes to the code for the experiment and local V4 evaluators."""
    root = Path(__file__).resolve().parents[1]
    packages = ("l4_benchmark", "l4_steering", "l4_causal", "l4_physics", "l4_surrogate",
                "m1_physics", "m1_governance", "m2_core", "m3_blind", "m4_facade",
                "elevation_v1", "v4_norms")
    return digest({path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                   for package in packages for path in (root / package).rglob("*.py")
                   if not any(part.startswith(".") for part in path.relative_to(root).parts)})


def implementation_digest_lf(extra_packages: tuple[str, ...] = ("v5_unified",)) -> str:
    """Bind new protocols to source content independently of checkout line endings.

    Keep the legacy package set and path framing. Only CRLF pairs are folded,
    so a BOM, trailing spaces or a missing final newline still change the seal.
    """
    root = Path(__file__).resolve().parents[1]
    packages = ("l4_benchmark", "l4_steering", "l4_causal", "l4_physics", "l4_surrogate",
                "m1_physics", "m1_governance", "m2_core", "m3_blind", "m4_facade",
                "elevation_v1", "v4_norms") + extra_packages
    return digest({
        path.relative_to(root).as_posix(): hashlib.sha256(
            path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for package in packages for path in (root / package).rglob("*.py")
        if not any(part.startswith(".") for part in path.relative_to(root).parts)
    })


def _validate(value):
    if isinstance(value, dict):
        if value.get("engineering_release", False) is not False:
            raise ValueError("Non-release invariant violated")
        for key, item in value.items():
            if not isinstance(key, str) or _SECRET.search(key):
                raise ValueError("Disallowed checkpoint field")
            _validate(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _validate(item)
    elif isinstance(value, str) and _SECRET.search(value):
        raise ValueError("Disallowed checkpoint value")


def checked_json(value):
    _validate(value)
    text = canonical(value)
    if find_vendor_markers(text):
        raise ValueError("Non-neutral output")
    return text


def _replace_text(path, text):
    """Keep a failed write from replacing the previous complete snapshot."""
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False,
                                     newline="\n") as stream:
        temporary = Path(stream.name)
        try:
            stream.write(text.rstrip() + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_report(path, value):
    """Replace only a completed report. Never replace the append-only ledger."""
    if isinstance(value, str):
        if _SECRET.search(value) or find_vendor_markers(value):
            raise ValueError("Disallowed report content")
        text = value
    else:
        checked_json(value)
        text = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)
    _replace_text(path, text)


def common_parser(description, limit):
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            # Unknown arguments and malformed values may contain private input.
            self.print_usage(sys.stderr)
            self.exit(2, "Invalid experiment arguments. See --help.\n")
    parser = Parser(description=description, allow_abbrev=False)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--max-api-calls", type=int, default=limit)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock-llm", action="store_true", help="Deterministic offline proposals")
    mode.add_argument("--live-llm", dest="mock_llm", action="store_false",
                      help="Explicitly enable the configured HTTP endpoint")
    return parser


def _request_once(system, user, model):
    """Keep all transport imports out of mock runs and the passive benchmark package."""
    from .v42.transport import request_once
    return request_once(system, user, model)


@contextmanager
def _exclusive(path):
    """One writer per experiment directory. OS releases the lock on process exit."""
    with path.open("a+b") as file:
        file.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise LedgerError("Output ledger is already in use") from None
        yield


def _usage(raw):
    def number(k):
        n = raw.get(k) if isinstance(raw, dict) else None
        return n if type(n) is int and 0 <= n <= 10**9 else 0
    a, b = number("prompt_tokens"), number("completion_tokens")
    return dict(prompt_tokens=a, completion_tokens=b, total_tokens=max(a + b, number("total_tokens")))


class BudgetGuard:
    """A cap applies cumulatively across restarts, including failed and interrupted calls.

    All HTTP and offline model operations go through call(). The response normalizer
    must construct a new record from a bounded allowlist. No prompt, provider body,
    endpoint, traceback, headers or arbitrary model text is persisted.
    """
    def __init__(self, output_dir, *, max_api_calls, mock_llm=True, model=DEFAULT_MODEL,
                 study="experiment", protocol=None):
        if type(max_api_calls) is not int or max_api_calls < 0:
            raise ValueError("max_api_calls must be a non-negative integer")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", model) or _SECRET.search(model):
            raise ValueError("Invalid model identifier")
        if type(mock_llm) is not bool or not re.fullmatch(r"[a-z0-9_]+", study):
            raise ValueError("Invalid mode or study")
        self.directory = Path(output_dir)
        self.path = self.directory / (study + ".jsonl")
        self.head_path = self.path.with_suffix(".head")
        self.max_api_calls, self.mock_llm, self.model = max_api_calls, mock_llm, model
        self.config = dict(schema="v42.2", study=study, model=model, mock_llm=mock_llm,
                           protocol_sha256=digest(protocol or {}))
        self._mutex = threading.RLock()
        self._lock = None

    def __enter__(self):
        if self._lock:
            raise LedgerError("Guard is already open")
        self.directory.mkdir(parents=True, exist_ok=True)
        lock = _exclusive(self.path.with_suffix(".lock"))
        lock.__enter__()
        self._lock = lock
        try:
            self.calls, self.tokens, self.trials, self.measurements = {}, Counter(), {}, {}
            self._head, self._seq = ZERO, 0
            self._failed = False
            marker = None
            if self.head_path.exists():
                try:
                    marker = json.loads(self.head_path.read_bytes())
                    if (type(marker["lines"]) is not int or marker["lines"] < 1
                            or marker["engineering_release"] is not False or not self.path.is_file()):
                        raise ValueError
                except (KeyError, TypeError, ValueError):
                    raise LedgerError("Invalid high-water mark or missing ledger") from None
            if self.path.exists():
                with self.path.open("rb") as stream:
                    for line in stream:
                        try:
                            record = json.loads(line)
                            if line != (checked_json(record) + "\n").encode():
                                raise LedgerError("Noncanonical or incomplete ledger record")
                            self._accept(record)
                            if marker and marker["lines"] == self._seq and marker != self._marker():
                                raise LedgerError("Ledger differs from recorded head")
                        except (ValueError, KeyError, TypeError, AttributeError):
                            raise LedgerError(f"Invalid ledger at line {self._seq + 1}") from None
                if not self._seq or (marker and marker["lines"] > self._seq):
                    raise LedgerError("Truncated ledger")
                # A crash can leave a valid, fsynced suffix beyond the last marker.
                if marker != self._marker():
                    self._save_head()
            else:
                self._append("protocol", config=self.config)
            # A crash between send and response is charged. Never repeat it.
            for key, item in list(self.calls.items()):
                if item["event"] == "reserve":
                    self._finish(key, item, None, {}, 0.0, "interrupted")
            return self
        except BaseException:
            self.__exit__(*sys.exc_info())
            raise

    def __exit__(self, *exc):
        self._lock.__exit__(*exc)
        self._lock = None

    def _marker(self):
        return dict(lines=self._seq, sha256=self._head, engineering_release=False)

    def _save_head(self):
        _replace_text(self.head_path, checked_json(self._marker()))

    def _accept(self, record):
        data = dict(record)
        h = data.pop("sha256")
        if (h != digest(data) or record["previous"] != self._head or record["seq"] != self._seq
                or record["engineering_release"] is not False or record["model"] != self.model):
            raise LedgerError("Broken hash chain")
        event = record["event"]
        trial = (record["arm"], record["case_id"])
        if self._seq == 0:
            if event != "protocol" or record["config"] != self.config:
                raise LedgerError("Changed experiment or missing protocol")
        elif event in ("reserve", "response"):
            key = (*trial, record["turn"])
            prev = self.calls.get(key)
            if trial in self.trials or (event == "reserve" and prev is not None):
                raise LedgerError("Duplicate request")
            if event == "response":
                if (not prev or prev["event"] != "reserve"
                        or prev["prompt_sha256"] != record["prompt_sha256"]
                        or prev.get("protocol_prompt_tokens") != record.get("protocol_prompt_tokens")):
                    raise LedgerError("Unreserved response")
                self.tokens.update(record["usage"])
            self.calls[key] = record
        elif event == "trial":
            if trial in self.trials:
                raise LedgerError("Duplicate trial")
            self.trials[trial] = record["result"]
        elif event == "measurement":
            key = record["identity"]
            if key in self.measurements:
                raise LedgerError("Duplicate physics measurement")
            self.measurements[key] = record["result"]
        else:
            raise LedgerError("Unknown event")
        self._head, self._seq = h, self._seq + 1

    def _append(self, event, **fields):
        if not self._lock or self._failed:
            raise LedgerError("Guard is closed or needs to be reopened")
        record = dict(seq=self._seq, previous=self._head, event=event, model=self.model,
                      arm="", case_id="", prompt_sha256=ZERO, latency_s=0.0,
                      usage=_usage({}), engineering_release=False)
        record.update(fields)
        # Reject private fields and release flags before even serializing for a hash.
        record["sha256"] = hashlib.sha256(checked_json(record).encode("utf-8")).hexdigest()
        raw = (canonical(record) + "\n").encode("utf-8")
        # Check state transitions before writing. A failed I/O invalidates the
        # in-memory state and prevents subsequent dispatch until a verified reload.
        self._accept(record)
        try:
            with self.path.open("ab") as output:
                output.write(raw)
                output.flush()
                os.fsync(output.fileno())
            self._save_head()
        except BaseException:
            self._failed = True
            raise
        return record

    @property
    def calls_used(self):
        return len(self.calls)

    def _finish(self, key, reservation, output, usage, seconds, status):
        arm, case_id, turn = key
        return self._append("response", arm=arm, case_id=case_id, turn=turn, status=status,
                            protocol_prompt_tokens=reservation.get("protocol_prompt_tokens"),
                            prompt_sha256=reservation["prompt_sha256"], latency_s=round(seconds, 6),
                            usage=_usage(usage), output=output)

    def call(self, arm, case_id, turn, *, system, prompt, mock, normalize):
        """Replay the exact normalized result, or charge one attempt before any I/O."""
        with self._mutex:
            if not self._lock or self._failed:
                raise LedgerError("Guard is closed or needs to be reopened")
            key = arm, case_id, turn
            checked_json(system)
            user = checked_json(prompt)
            signature = digest([system, user])
            if key in self.calls:
                response = self.calls[key]
                if signature != response["prompt_sha256"] or response["event"] != "response":
                    raise LedgerError("Prompt drift or unfinished request")
                return response["output"]
            if (arm, case_id) in self.trials:
                raise LedgerError("Completed trial cannot request more calls")
            if self.calls_used >= self.max_api_calls:
                raise BudgetExhaustedError("Call budget exhausted")
            pending = self._append("reserve", arm=arm, case_id=case_id, turn=turn,
                                   prompt_sha256=signature,
                                   protocol_prompt_tokens=count_tokens(system) + count_tokens(user))
            start = perf_counter()
            usage, output, status = {}, None, "transport_error"
            try:
                if self.mock_llm:
                    raw = mock(prompt)
                else:
                    raw, usage = _request_once(system, user, self.model)
                status = "invalid_action"
                _validate(raw)
                if self.mock_llm:
                    usage = dict(prompt_tokens=pending["protocol_prompt_tokens"],
                                 completion_tokens=count_tokens(canonical(raw)))
                clean = normalize(raw)
                if clean is not None:
                    output = json.loads(checked_json(clean))
                    status = "ok"
            except Exception:
                # Provider errors and rejected content may contain credentials.
                # Invalid proposals consume a turn and are never retried.
                pass
            return self._finish(key, pending, output, usage, perf_counter() - start, status)["output"]

    def save_measurement(self, identity, result):
        with self._mutex:
            if identity in self.measurements:
                raise LedgerError("Repeated physical evaluation")
            self._append("measurement", identity=identity, case_id=result["bridge_id"], result=result,
                         latency_s=result["measurement_seconds"])

    def complete(self, arm, case_id, result):
        with self._mutex:
            if (arm, case_id) in self.trials:
                raise LedgerError("Duplicate trial")
            records = [r for key, r in self.calls.items() if key[:2] == (arm, case_id)]
            if any(r["event"] != "response" for r in records):
                raise LedgerError("Trial contains an unfinished request")
            prompts = [r["prompt_sha256"] for r in records]
            usage = Counter()
            for r in records:
                usage.update(r["usage"])
            self._append("trial", arm=arm, case_id=case_id, result=result, calls=len(records),
                         prompt_sha256=digest(prompts) if len(prompts) != 1 else prompts[0],
                         prompt_hashes=prompts, usage=_usage(usage),
                         latency_s=round(math.fsum(r["latency_s"] for r in records), 6))

    def prompt_counts(self, arm, case_id):
        """Per-turn prompt accounting with local and provider counts kept distinct."""
        return [dict(turn=turn, protocol_tokens=r.get("protocol_prompt_tokens"),
                     reported_tokens=None if self.mock_llm else r["usage"]["prompt_tokens"] or None)
                for (a, case, turn), r in self.calls.items() if (a, case) == (arm, case_id)]

    def summary(self):
        return dict(max_api_calls=self.max_api_calls, calls_used=self.calls_used,
                    http_attempts=0 if self.mock_llm else self.calls_used, mock_llm=self.mock_llm,
                    model=self.model, usage=_usage(self.tokens),
                    token_source="protocol_tokenizer" if self.mock_llm else "reported_only",
                    missing_usage=sum(r["usage"]["total_tokens"] == 0 for r in self.calls.values()),
                    statuses=dict(Counter(r["status"] for r in self.calls.values())),
                    completed_trials=len(self.trials), physical_measurements=len(self.measurements),
                    protocol_sha256=self.config["protocol_sha256"], ledger_sha256=self._head,
                    engineering_release=False)
