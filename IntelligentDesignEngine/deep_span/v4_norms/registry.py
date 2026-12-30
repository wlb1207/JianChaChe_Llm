"""Digest-bound, read-only composition of the nine Wave 4B and nine V4 packs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

from IntelligentDesignEngine import ROOT
from IntelligentDesignEngine.normative_hierarchy import INDEXED_LIMITS, PACK_COUNTS, KnowledgeBase

# The standalone import also works with -S and deep_span on PYTHONPATH. It avoids
# the parent package's eager imports of numerical solvers in a search-only process.
if __package__ == "v4_norms":
    from l4_delivery.schema import find_vendor_markers, freeze_value, require, to_plain
else:
    from ..l4_delivery.schema import find_vendor_markers, freeze_value, require, to_plain

LOCAL = "VERIFIED_FROM_LOCAL_PDF"
PUBLIC = "VERIFIED_PUBLIC_CATALOG"
BASELINE = "baseline_v1_readonly"
INCREMENTAL = "v4_incremental"
CATALOG_PATH = "docs/v4_norms/v4_18_standards_catalog.json"
CATALOG_SHA256 = "595163e0d47c877e6d32aa35d70db4d1b1af060fdc71c20f89f14e5f4d4bc16e"
KB_PATH = "IntelligentDesignEngine/deep_span/v4_norms/kb_v4"
RECEIPT = "docs/wave4b_kb_evidence.json"
PACK_FIELDS = (
    "pack_id", "code", "title", "layer", "status", "effective_date",
    "superseded_by", "catalog_url", "provenance_tier", "rule_count",
)
Row = Mapping[str, Any]


def _checked_bytes(data: bytes, expected: str, name: str) -> bytes:
    """Only whole-file LF <-> CRLF is eligible, and only if the original seal matches."""
    if sha256(data).hexdigest() == expected:
        return data
    lf = data.replace(b"\r\n", b"\n")
    crlf = lf.replace(b"\n", b"\r\n")
    alternate = lf if data == crlf else crlf
    if b"\r" not in lf and data in (lf, crlf) and sha256(alternate).hexdigest() == expected:
        return alternate
    raise ValueError(f"SHA-256 mismatch: {name}")


def _read_json(root: Path, path: str, digest: str) -> dict:
    return json.loads(_checked_bytes((root / path).read_bytes(), digest, path))


def _baseline(root: Path, receipt_sha: str):
    """Pass the original loader a per-call pathlib view, never patch Path or change a file."""
    ledger = _read_json(root, RECEIPT, receipt_sha)
    expected = {RECEIPT: receipt_sha, **ledger["source_sha256"]}
    restored = set()

    class ReceiptPath(type(Path())):
        def read_bytes(self) -> bytes:
            path = self.relative_to(root).as_posix()
            raw = super().read_bytes()
            checked = _checked_bytes(raw, expected[path], path)
            if checked is not raw:
                restored.add(path)
            return checked

    view = ReceiptPath(root)
    knowledge = KnowledgeBase.load(root=view)
    require(knowledge.evidence_sha256 == receipt_sha, "Wave 4B evidence mismatch")
    require(len(knowledge.records) == 272 and len(knowledge.rule_ids) == 54, "Wave 4B counts")
    # KnowledgeBase verifies the rule indexes and stores. Also verify each backing excerpt.
    for source in knowledge.rule_ids.values():
        require("/verified/" in source, f"missing verified source: {source}")
        (view / source).read_bytes()
    return knowledge, tuple(sorted(restored))


def _catalog(root: Path) -> dict:
    catalog = _read_json(root, CATALOG_PATH, CATALOG_SHA256)
    require(catalog["engineering_release"] is False and catalog["pack_count"] == 18, "bad catalog")
    return catalog


def load_baseline(root: Path = ROOT) -> KnowledgeBase:
    """The unchanged KnowledgeBase.load result, including all six sealed stores."""
    return _baseline(root, _catalog(root)["wave4b_evidence_sha256"])[0]


def _load_overlay(root: Path, source: Row, pack: Row, extension: bool) -> list[dict]:
    data = _read_json(root, source["source"], source["sha256"])
    schema = "V4-NORM-EXTENSION-1" if extension else "V4-NORM-PACK-1"
    require(data["schema"] == schema and data["engineering_release"] is False, "bad overlay")
    require(data["pack_id"] == pack["pack_id"] and data["code"] == pack["code"], "pack mismatch")
    require(len(data["rules"]) == source["rule_count"], "rule count mismatch")
    require(not find_vendor_markers(json.dumps(data, ensure_ascii=False)), "non-neutral pack")
    codes = {pack["code"]} if extension else {s["code"] for s in data["standards"]}
    for rule in data["rules"]:
        require(rule["standard_code"] in codes, "foreign standard")
        require(rule["provenance_tier"] == (LOCAL if extension else PUBLIC), "unverified rule")
        require(all(rule.get(k) for k in ("id", "topic", "clause", "keywords", "summary", "key_limits")),
                "incomplete rule")
        require(isinstance(rule["numeric_limits"], dict), "missing numeric limits")
    return data["rules"]


@dataclass(frozen=True, slots=True)
class NormativeRegistry:
    """A frozen index. Extensions have their own IDs but belong to their parent pack."""

    knowledge: KnowledgeBase
    standard_packs: tuple[Row, ...]
    rules: tuple[Row, ...]
    by_id: Mapping[str, Row]
    catalog: Row
    restored_line_endings: tuple[str, ...]

    @classmethod
    def load(cls, root: Path = ROOT) -> NormativeRegistry:
        root = Path(root)
        catalog = _catalog(root)
        knowledge, restored = _baseline(root, catalog["wave4b_evidence_sha256"])
        packs = catalog["standard_packs"]
        layers = [p["layer"] for p in packs]
        require(layers == [BASELINE] * 9 + [INCREMENTAL] * 9, "expected exactly 9 + 9 packs")
        require(len({p["pack_id"] for p in packs}) == 18, "duplicate pack")
        require({p["pack_id"]: p["rule_count"] for p in packs[:9]} == PACK_COUNTS, "baseline changed")
        overlays = {p["source"] for p in packs[9:]}
        overlays.update(p["extension"]["source"] for p in packs[:9] if "extension" in p)
        folder = root / KB_PATH
        files = {*folder.glob("*.json"), *(folder / "extensions").glob("*.json")}
        require({p.relative_to(root).as_posix() for p in files} == overlays, "overlay inventory mismatch")

        indexed = {key: limits for key, _, limits in INDEXED_LIMITS}
        # The original hierarchy only indexed height. The same verified table also gives width.
        indexed["JT1430-01"] = dict(indexed["JT1430-01"], clear_width_min_mm=800, clear_width_max_mm=3000)
        rules = {}
        for pack in packs:
            pid = pack["pack_id"]
            if pack["layer"] == BASELINE:
                path = pack["source"]
                require(knowledge.source_sha256[path] == pack["sha256"], "different baseline receipt")
                rows = _read_json(root, path, pack["sha256"])["rules"]
                for rule in rows:
                    rule.update(standard_code=pack["code"], provenance_tier=LOCAL,
                                numeric_limits=indexed.get(rule["id"], {}))
                    rule.setdefault("key_limits", [])
                    rule["evidence_rule_id"] = rule["id"]
                if "extension" in pack:
                    rows.extend(_load_overlay(root, pack["extension"], pack, True))
            else:
                rows = _load_overlay(root, pack, pack, False)

            require(len(rows) == pack["indexed_rule_count"], "bad indexed count")
            for rule in rows:
                rid = rule["id"]
                require(rid not in rules, f"duplicate rule: {rid}")
                if rule["provenance_tier"] == LOCAL:
                    source = knowledge.rule_ids[rule["evidence_rule_id"]]
                    require(source.startswith(f"LlmWpfPrototype/KnowledgeBase/{pid}/verified/"),
                            f"wrong evidence for {rid}")
                    rule["source"] = source
                else:
                    rule["source"] = pack["source"]
                rules[rid] = freeze_value(dict(rule, pack_id=pid, layer=pack["layer"]))
        require(len(rules) == catalog["indexed_rule_count"], "incomplete index")
        public_packs = tuple(freeze_value({k: p[k] for k in PACK_FIELDS}) for p in packs)
        return cls(knowledge, public_packs, tuple(rules.values()), MappingProxyType(rules),
                   freeze_value(catalog), restored)

    def get(self, rule_id: str) -> Row:
        return self.by_id[rule_id]

    def to_catalog(self) -> dict:
        return to_plain(self.catalog)


def load_registry(root: Path = ROOT) -> NormativeRegistry:
    return NormativeRegistry.load(root)
