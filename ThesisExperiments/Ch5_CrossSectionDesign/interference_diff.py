"""Compare two *complete* SolidWorks interference reports without losing repeated solids.

One observation is a region returned by the checker. A component pair can
have several disjoint regions. Preserve both counts and the full paths.
"""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import unicodedata

DEFAULT_BASELINE = Path(r"E:\SolidWorks_CAD_Workspace\exports\oem_span_v1\BI_STUDY_HOST_73cabefcc69e_audit.json")
STATES = ("added", "removed", "changed", "retained")


def _instance(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Expected nonempty component path")
    return "/".join(unicodedata.normalize("NFC", s.strip())
                    for s in name.replace("\\", "/").strip().split("/"))


def component_family(name):
    """Remove only the occurrence index from each path segment, never a part number prefix."""
    return "/".join(re.sub(r"-\d+$", "", s) for s in _instance(name).split("/"))


def _members(source):
    if isinstance(source, dict):
        data = source.get("interference_top", source)
        if not isinstance(data, dict) or "all_pairs_vol" not in data:
            raise ValueError("Need complete all_pairs_vol, not top20")
        rows = data["all_pairs_vol"]
        if data.get("count", len(rows)) != len(rows):
            raise ValueError("Truncated interference evidence")
    else:
        rows, data = source, {}
    if not isinstance(rows, list):
        raise ValueError("List of interference regions required")
    result = defaultdict(list)
    for row in rows:
        pair = row["pair"]
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("Expected a component pair")
        if "vol_mm3" in row and "volume_mm3" in row and row["vol_mm3"]!=row["volume_mm3"]:
            raise ValueError("Conflicting overlap values")
        value = Decimal(str(row["vol_mm3"] if "vol_mm3" in row else row["volume_mm3"]))
        if not value.is_finite() or value < 0:
            raise ValueError("Invalid overlap volume")
        result[tuple(sorted(map(_instance, pair)))].append(value)
    total = sum((sum(v) for v in result.values()), Decimal(0))
    declared = Decimal(str(data.get("total_vol_mm3",total)))
    if not declared.is_finite() or abs(declared-total)>Decimal(".01"):
        raise ValueError("Source overlap total not reproduced")
    return result, total


def _family(pair):
    return tuple(sorted(map(component_family, pair)))


def _parts(pair):
    result = []
    for name in pair:
        leaf = name.split("/")[-1]
        code = leaf.split("-")[0]
        if "门架" in name:
            role = "portal7" if code == "7" else "portal_interface"
        elif "法兰" in leaf:
            role = "flange"
        elif "筋板" in leaf or "加强" in leaf:
            role = "gusset"
        elif "连接板" in leaf:
            role = "connection"
        elif "花纹板" in leaf:
            role = "plate"
        elif "护栏" in leaf or "30×30" in leaf or ("桁架1" in name and code in ("24","25")):
            role = "guard"
        elif "桁架1" in name and code=="27":
            role = "plate"
        elif "1280" in leaf or "1200" in leaf:
            role = "crossmember"
        elif "桁架1" in name and code in ("2","3","4","33","34") or "桁架2" in name and code in ("1","2","5","10"):
            role = "chord"
        elif "50×50" in leaf:
            role = "web"
        else:
            role = "other"
        result.append(role)
    return result


def _pair_regions(old, new, tol):
    # Match equal regions before pairing changed regions, including multiple
    # regions on one pair. Do not silently reassign across different instances.
    a, b = sorted(old), sorted(new)
    remaining = []
    for v in a:
        i = next((k for k, u in enumerate(b) if abs(u-v) <= tol), None)
        if i is None:
            remaining.append(v)
        else:
            yield "retained", v, b.pop(i)
    n = min(len(remaining), len(b))
    for v, u in zip(remaining, b):
        yield "changed", v, u
    for v in remaining[n:]:
        yield "removed", v, Decimal(0)
    for u in b[n:]:
        yield "added", Decimal(0), u


def diff(before, after, *, tolerance_mm3=0.01):
    tol = Decimal(str(tolerance_mm3))
    if not tol.is_finite() or tol < 0:
        raise ValueError("Invalid comparison tolerance")
    a, total_a = _members(before)
    b, total_b = _members(after)
    signatures = defaultdict(list)
    for pair, volumes in a.items():
        signatures[_family(pair)].extend(volumes)
    events, groups = [], {}
    counts, causes, pair_counts = Counter(), Counter(), Counter()
    volumes = {k:[Decimal(0),Decimal(0)] for k in STATES}
    for pair in sorted(a.keys() | b.keys()):
        family = _family(pair)
        roles = _parts(family)
        group = groups.setdefault(family, dict(family=list(family), roles=roles,
            counts=dict.fromkeys(STATES, 0), before_mm3=Decimal(0), after_mm3=Decimal(0)))
        states = []
        for state, old, new in _pair_regions(a.get(pair, []), b.get(pair, []), tol):
            if state == "added":
                if not signatures.get(family):
                    cause = "new_component_family_contact"
                elif any(abs(v-new) <= tol for v in signatures[family]):
                    cause = "repeated_interface_same_volume"
                else:
                    cause = "existing_family_new_volume"
            else:
                cause = dict(changed="same_instance_volume_change", retained="unchanged",
                             removed="prior_region_absent")[state]
            states.append(state)
            counts[state] += 1
            volumes[state][0]+=old
            volumes[state][1]+=new
            causes[cause] += 1
            group["counts"][state] += 1
            group["before_mm3"] += old
            group["after_mm3"] += new
            events.append(dict(pair=list(pair), family=list(family), state=state, classification=cause,
                               roles=roles, before_mm3=float(old), after_mm3=float(new), delta_mm3=float(new-old)))
        status = ("added" if pair not in a else "removed" if pair not in b else
                  "retained" if set(states) == {"retained"} else "changed")
        pair_counts[status] += 1
    if (sum(group["before_mm3"] for group in groups.values()) != total_a or
            sum(group["after_mm3"] for group in groups.values()) != total_b or
            sum(map(len, a.values()))+counts["added"]-counts["removed"] != sum(map(len, b.values()))):
        raise ArithmeticError("Interference conservation failure")
    for group in groups.values():
        group["delta_mm3"] = float(group["after_mm3"]-group["before_mm3"])
        for key in ("before_mm3", "after_mm3"):
            group[key] = float(group[key])
    totals = {k:dict(before_mm3=float(v),after_mm3=float(u),delta_mm3=float(u-v))
              for k,(v,u) in volumes.items()}
    return dict(schema=2, unit="SW interference region", tolerance_mm3=float(tol),by_state=totals,
                baseline_count=sum(map(len, a.values())), variant_count=sum(map(len, b.values())),
                distinct_baseline_pairs=len(a), distinct_variant_pairs=len(b),
                counts={k: counts[k] for k in STATES}, distinct_pair_counts={k: pair_counts[k] for k in STATES},
                before_mm3=float(total_a), after_mm3=float(total_b), delta_mm3=float(total_b-total_a),
                causes=dict(causes), groups=list(groups.values()), regions=events,
                inference="Same family and overlap volume support recurrence, not joint acceptance. Check new locations.",
                engineering_release=False)


def align_occurrences(source, replacements):
    """Map full saved occurrence paths to proven predecessors. Never infer from equal volumes.

    The caller must supply the insertion trace. Appending new instances with
    old occurrence numbers is ambiguous, so these need unique replacement IDs too.
    """
    from copy import deepcopy
    mapping = {_instance(k):_instance(v) for k,v in replacements.items()}
    if len(mapping)!=len(replacements) or len(set(mapping.values()))!=len(mapping):
        raise ValueError("Occurrence mapping must be one to one")
    aligned = deepcopy(source)
    data = aligned.get("interference_top",aligned) if isinstance(aligned,dict) else aligned
    rows = data["all_pairs_vol"] if isinstance(data,dict) else data
    _members(source)
    seen = {}
    for row in rows:
        pair = []
        for name in row["pair"]:
            key = _instance(name)
            target = mapping.get(key,key)
            if seen.setdefault(target,key)!=key:
                raise ValueError("Two occurrences would merge")
            pair.append(target)
        row["pair"] = pair
    return aligned


def compare_files(baseline, variant, output=None, *, occurrences=None):
    inputs = {}
    for key, path in (("baseline", baseline), ("variant", variant)):
        path = Path(path)
        value = path.read_bytes()
        inputs[key] = dict(path=str(path.resolve()), sha256=hashlib.sha256(value).hexdigest(), data=json.loads(value))
    after = inputs["variant"].pop("data")
    if occurrences is not None:
        after = align_occurrences(after,occurrences)
    result = diff(inputs["baseline"].pop("data"), after)
    if occurrences is not None:
        result["occurrences"] = occurrences
    result["sources"] = inputs
    if output:
        with Path(output).open("x", encoding="utf8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    args = parser.parse_args()
    print(compare_files(args.baseline, args.variant, args.output)["counts"])
