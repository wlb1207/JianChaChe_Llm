"""Supplementary local checks only. Never invoke the archive CLI or binary replay."""

import io
import json
from pathlib import Path
from unittest.mock import patch

from .data_audit import ROOT, sealed, sha
from .identities import require
from .verification_cases import STEP1, STEP1_SEAL, legacy_hash


def step1():
    from ..unified import ansys_verifier as av
    from ..unified import validation as val

    d = json.loads((ROOT / STEP1).read_bytes())
    require(d.pop("sha256") == legacy_hash(d) == STEP1_SEAL, "step1")
    for filename, h in d["bindings"].items():
        sealed(filename, h)
    anchors = []
    for b in d["global_batches"]:
        r = b["native"]
        name = next(n for n in av.BRIEFS if r["batch"].startswith(n.upper()))
        case = av.read(av.EVIDENCE)["cases"][name]
        step, bom, _ = av.paths(name)
        raw = av.read(bom)
        require(
            r["step"] == case["cad"]["step_sha256"] == raw["step_sha256"]
            and r["bom"] == sha(bom.read_bytes()),
            "bom",
        )
        sealed(step.relative_to(ROOT), r["step"])
        mpp = r["batch"].endswith("MPP")
        items = raw["items"]
        layout = case["layout"]
        model = av.mesh(items, layout["rails"], mpp)
        g = av.build(
            model, av.VehicleDesign(**case["stock"]), layout, items, r["batch"], mpp, r["step"], r["bom"]
        )
        val.validate(g, r)
        require(sha(av.deck(g)) == r["files_sha256"]["frame.inp"], "deck")
        anchors.append(val.anchor(g, r, b["fast"]))
    require(av.seal(val.calibration(anchors)) == av.seal(d["gp"]), "five-anchor calibration")
    shells = [[x["result"] for x in pair] for pair in d["shells"]]
    comparison = val.compare(shells, av.read(av.paths(list(av.BRIEFS)[2])[1])["items"])
    require(av.seal(comparison) == av.seal(d["comparison"]), "shell comparison")
    return {"global_decks": len(anchors), "shell_records": sum(map(len, shells)), "source": STEP1_SEAL}


def replay():
    """Run in a standalone process. Only LF bytes verified against original hashes are substituted."""
    from ..elevation_v1 import run_elevation_v1_verify as elevation
    from ..origin_plots import verify_origin_figures as origin

    expected = {origin.DOCS / n: v for n, v in origin.SHA.items()}
    expected[origin.REPORT] = json.loads(origin.EVIDENCE.read_bytes())["report"]
    expected.update(
        {ROOT / n: h for n, h in json.loads(elevation.EVIDENCE.read_bytes())["files"].items()}
    )
    lf = {}
    for path, h in expected.items():
        raw = path.read_bytes()
        if sha(raw) != h:
            lf[path] = raw.replace(b"\r\n", b"\n")
            require(sha(lf[path]) == h, "non-EOL change " + str(path))
    original = Path.open

    def local(self, mode="r", *args, **kwargs):
        if mode == "rb" and self in lf:
            return io.BytesIO(lf[self])
        return original(self, mode, *args, **kwargs)

    with patch.object(Path, "open", local):
        figures = origin.verify()
        partial = elevation.offline(full=False)
    return {
        "offline_binary_replay": False,
        "lf_inputs": len(lf),
        "origin": figures,
        "elevation_without_binaries": partial,
        "step1_local": step1(),
        "engineering_release": False,
    }


if __name__ == "__main__":
    print(json.dumps(replay()))
