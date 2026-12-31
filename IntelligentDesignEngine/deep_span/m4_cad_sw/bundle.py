"""Sealed R2 input, verified output paths and resumable evidence on E:."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .hierarchy import build_package, require, document_path
from .schema import (DEFAULT_MODELS_DIR, DEFAULT_EXPORTS_DIR, cad_path,
                     SwAssemblyManifest, canonical_json, canonical_sha256)


def digest(path):
    with Path(path).open("rb") as f:
        h = hashlib.sha256()
        for buf in iter(lambda:f.read(2**20), b""):
            h.update(buf)
    return h.hexdigest()


def matches_repo_text(path, expected):
    """Replay an LF source receipt in an autocrlf clone, never normalize native files."""
    path = Path(path)
    if digest(path) == expected:
        return True
    if (path.suffix.lower() not in {".py", ".json", ".csv", ".html", ".md"} or
            not path.resolve().is_relative_to(Path(__file__).resolve().parents[3])):
        return False
    raw = path.read_bytes()
    lf = raw.replace(b"\r\n", b"\n")
    return (lf.replace(b"\n", b"\r\n") == raw and b"\r" not in lf and
            hashlib.sha256(lf).hexdigest() == expected)


def read(path):
    return json.loads(Path(path).read_text("utf8"))


def write(path, value, immutable=False):
    path = cad_path(path, DEFAULT_EXPORTS_DIR, ".json")
    data = (canonical_json(value)+"\n").encode("utf8")
    if immutable and path.exists():
        require(data == path.read_bytes(), f"Different run already present at {path}")
        return
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".partial")
    tmp.write_bytes(data)
    tmp.replace(path)


def prepare(key, run_id=""):
    from . import campaign
    if key in ("smoke", "control", "compound"):
        m = {"smoke":campaign.smoke_manifest, "control":campaign.interference_control_manifest,
             "compound":campaign.compound_manifest}[key](run_id)
        r, tree = None, build_package(m)
    else:
        m, r, tree = campaign.r2_manifests(key, run_id)
    folder = Path(m.step_export_file).parent
    write(folder/"manifest.json", m, True)
    if r is not None:
        write(folder/"reference.json", r, True)
    write(folder/"package.json", tree, True)
    return Bundle(folder)


class Bundle:
    def __init__(self, folder):
        self.folder = folder = cad_path(folder, DEFAULT_EXPORTS_DIR)
        def manifest(file):
            path = cad_path(folder/file, DEFAULT_EXPORTS_DIR, ".json")
            return SwAssemblyManifest.from_json(path.read_text("utf8"))
        self.model = m = manifest("manifest.json")
        require(Path(m.step_export_file).parent == folder, "foreign manifest")
        self.package = pack = read(folder/"package.json")
        self.reference = r = manifest("reference.json") if "reference" in pack else None
        expected_pack = build_package(m, r)
        if expected_pack != pack and all("safety_pairs" not in n for n in pack.get("tree", ())):
            from .schema import canonical_sha256
            stripped = {k: v for k, v in expected_pack.items() if k != "sha256"}
            def _strip(nodes):
                out = []
                for n in nodes:
                    require(not n.get("safety_pairs"), "non-empty safety_pairs in legacy package")
                    out.append({k: v for k, v in n.items() if k != "safety_pairs"})
                return out
            stripped["tree"] = _strip(stripped["tree"])
            if "reference_tree" in stripped:
                stripped["reference_tree"] = _strip(stripped["reference_tree"])
            if "scene" in stripped:
                require(not stripped["scene"].get("safety_pairs"), "non-empty scene safety_pairs")
                stripped["scene"] = {k: v for k, v in stripped["scene"].items() if k != "safety_pairs"}
            stripped["sha256"] = canonical_sha256(stripped)
            expected_pack = stripped
        require(expected_pack == pack, "package structure or signatures changed")
        self.instances, self.parts, self.paths = {}, {}, {}
        self.nodes = list(pack["tree"])
        if r:
            self.nodes.extend(pack["reference_tree"]+[pack["scene"]])
        self.by_name = {node["name"]:node for node in self.nodes}
        self.root = cad_path(Path(m.assembly_file).parent, DEFAULT_MODELS_DIR)
        for model in (m, r):
            if model is None:
                continue
            for p in model.parts:
                path = cad_path(p.part_path, DEFAULT_MODELS_DIR, ".SLDPRT")
                require(path.is_relative_to(self.root) and p.part_key not in self.parts,
                        "invalid or duplicate part file")
                self.parts[p.part_key] = p
            for i in model.instances:
                self.instances[i.instance_id] = i
                self.paths[i.instance_id] = Path(self.parts[i.part_key].part_path)
        self.scene = pack["scene"]["name"] if r else None
        for node in self.nodes:
            name = node["name"]
            path = self.root/(name+".SLDASM") if name==self.scene else document_path(m, name)
            self.paths[name] = cad_path(path, DEFAULT_MODELS_DIR, ".SLDASM")

    def receipt(self, key):
        return self.folder/"receipts"/(key+".json")

    def seal(self, key, target, proof):
        value = dict(package_sha256=self.package["sha256"], path=str(target),
                     sha256=digest(target), evidence=proof, engineering_release=False)
        value["record_sha256"] = canonical_sha256(value)
        write(self.receipt(key), value, True)
        return value

    def load(self, key, target):
        value = read(self.receipt(key))
        body = {k:v for k,v in value.items() if k != "record_sha256"}
        require(value["record_sha256"]==canonical_sha256(body) and
                value["package_sha256"]==self.package["sha256"] and
                value["engineering_release"] is False and value["path"]==str(target) and
                digest(target)==value["sha256"], "Broken receipt "+key)
        return value

    def part_keys(self, nodes):
        return {self.instances[i].part_key for node in nodes for i in node["parts"]}

    def export_manufacturing_pack(self, output_dir=None):
        from .mfg_pack import export_manufacturing_pack
        return export_manufacturing_pack(self.model,output_dir or self.folder)


if __name__ == "__main__":
    import sys
    for arg in sys.argv[1:]:
        b = prepare(arg)
        print(b.folder, len(b.parts), len(b.instances), len(b.nodes), b.package["sha256"], flush=True)
