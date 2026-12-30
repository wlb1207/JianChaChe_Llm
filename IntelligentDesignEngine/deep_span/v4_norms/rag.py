"""Offline BM25F over verified rule fields. No segmenter, embeddings or remote fallback."""

from __future__ import annotations

from collections import Counter
from math import log1p
import re
import unicodedata

from .registry import NormativeRegistry, load_registry, require

_CODE = re.compile(
    r"(?<![a-z0-9])((?:jtg|gb|jt|yb)(?:\s*/?\s*t)?)\s*"
    r"([a-z]?\s*\d+(?:\.\d+)*(?:-\d{2}(?!\d))?)(?:\s*-\s*(\d{4}))?(?![\d.])"
)
_TOKEN = re.compile(r"[\u3400-\u9fff]+|[a-z0-9μ]+(?:[._/-][a-z0-9μ]+)*")
_CLAUSE = re.compile(r"(?<![a-z0-9.])(?:[a-z]|\d+)(?:\.\d+){2,}(?![a-z0-9.])")
_DASHES = str.maketrans({**dict.fromkeys("‑‐–—−", "-"), "×": "x", "*": "x"})
_WEIGHTS = (5.0, 4.0, 3.5, 3.0, 2.0, 1.0, 0.7)
_TERMS = {
    "work_wind_m_s": "工作风速 作业风速 工作抗风",
    "park_wind_m_s_baseline": "park_wind_m_s 停车抗风",
    "dynamic_load_factor": "动载试验 dynamic_test_factor",
    "static_load_factor": "静载试验 static_test_factor",
    "headroom_max_mm": "headroom_mm 净高",
    "clear_width_min_mm": "clear_width_mm 净宽",
    "anti_derail_required": "anti_derail_hooks",
    "parking_lock_required": "wind_lock_clamps",
    "independent_brake_required": "drive_motor_mounts",
    "end_limits_required": "end_buffers_and_limits",
}


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().translate(_DASHES)
    text = re.sub(r"([表图])\s+(?=\d)", r"\1", text)
    text = re.sub(r"(?<=\d)\s*[x倍]\s*(?=[动静]载)", "倍", text)
    return re.sub(r"(?<=\d)\s+(?=s\b|mm\b|kn\b|μm\b)", "", text)


def _codes(text: str) -> set[tuple[str, str]]:
    return {(re.sub(r"[\s/]", "", prefix + number), year)
            for prefix, number, year in _CODE.findall(text)}


def _tokens(text: str):
    for word in _TOKEN.findall(text):
        yield word
        if "\u3400" <= word[0] <= "\u9fff":
            # Bigrams tolerate segmentation differences. Trigrams retain short technical terms.
            for size in (2, 3):
                if len(word) > size:
                    for i in range(len(word) - size + 1):
                        yield word[i:i + size]
        elif "_" in word:
            yield from word.split("_")


def _fields(rule, title):
    params = [*rule["numeric_limits"], *rule.get("requirements", {})]
    aliases = [_TERMS[k] for k in params if k in _TERMS]
    return tuple(map(_normalize, (
        " ".join([rule["id"], *params]), rule["clause"], rule["topic"],
        " ".join([*rule["keywords"], *aliases]), " ".join(rule["key_limits"]), rule["summary"], title,
    )))


class OfflineRAG:
    """A reusable index with field-length normalization and deterministic ID tie breaks."""

    def __init__(self, registry: NormativeRegistry | None = None):
        self.registry = registry or load_registry()
        titles = {p["code"]: p["title"] for p in self.registry.standard_packs}
        for pack in self.registry.catalog["standard_packs"]:
            for item in pack.get("standards", ()):
                titles[item["code"]] = item["title"]
        primary_codes = {code for title_code in titles for code, _ in _codes(_normalize(title_code))}
        self._documents = []
        df = Counter()
        lengths = Counter()
        for rule in self.registry.rules:
            fields = _fields(rule, titles[rule["standard_code"]])
            counts = [Counter(_tokens(field)) for field in fields]
            sizes = [counter.total() for counter in counts]
            lengths.update(dict(enumerate(sizes)))
            df.update(set().union(*counts))
            codes = _codes(_normalize(rule["standard_code"]))
            if rule["pack_id"] == "GB_T_DRAWING_SPEC":
                # Drawing rules cite vehicle and welding standards. A cross-reference
                # must not take ownership of an independently indexed standard number.
                codes = {(code, year) for code, year in _codes(fields[1]) if code not in primary_codes}
            self._documents.append((rule, codes, fields, counts, sizes))
        n = len(self._documents)
        self._avg = [max(lengths[i] / n, 1) for i in range(len(_WEIGHTS))]
        self._idf = {word: log1p((n - freq + 0.5) / (freq + 0.5)) for word, freq in df.items()}

    def search(self, query: str, top_k: int = 8, *, pack_id: str | None = None) -> list[dict]:
        require(isinstance(query, str), "query must be text")
        require(type(top_k) is int and top_k >= 0, "invalid top_k")
        text = _normalize(query.strip())
        rule_id = text.upper() if text.upper() in self.registry.by_id else None
        codes = set() if rule_id else _codes(text)
        body = text if rule_id else _CODE.sub(" ", text)
        clauses = set(_CLAUSE.findall(body))
        words = sorted(set(_tokens(body)) & self._idf.keys())
        if not top_k or (not words and not codes):
            return []
        phrases = sorted({p for p in body.split() if len(p) > 1})
        hits = []
        for rule, doc_codes, fields, counts, sizes in self._documents:
            if rule_id and rule_id != rule["id"]:
                continue
            if pack_id is not None and rule["pack_id"] != pack_id:
                continue
            if codes and not any(c == d and (not y or y == dy)
                                 for c, y in codes for d, dy in doc_codes):
                continue
            if clauses and clauses.isdisjoint(_CLAUSE.findall(fields[1])):
                continue
            score = 0.0
            for word in words:
                tf = sum(w * counter[word] / (0.35 + 0.65 * size / avg)
                         for w, counter, size, avg in zip(_WEIGHTS, counts, sizes, self._avg))
                score += self._idf[word] * (2.2 * tf) / (1.2 + tf)
            for phrase in phrases:
                score += max((w for w, field in zip(_WEIGHTS, fields) if phrase in field), default=0)
                # A duplicate table number in the keyword list is not additional evidence.
                if not _CLAUSE.search(phrase) and phrase in fields[3].split():
                    score += 6.0
            if score > 0 or (codes and not body.strip()):
                score += 12.0 if codes else 0.0
                hits.append({
                    "rule_id": rule["id"], "pack_id": rule["pack_id"],
                    "standard_code": rule["standard_code"], "clause_ref": rule["clause"],
                    "topic": rule["topic"], "score": round(score, 6),
                    "provenance_tier": rule["provenance_tier"], "snippet": rule["summary"],
                })
        return sorted(hits, key=lambda h: (-h["score"], h["rule_id"]))[:top_k]


def search_rules(query: str, top_k: int = 8, *, registry: NormativeRegistry | None = None,
                 pack_id: str | None = None) -> list[dict]:
    return OfflineRAG(registry).search(query, top_k, pack_id=pack_id)
