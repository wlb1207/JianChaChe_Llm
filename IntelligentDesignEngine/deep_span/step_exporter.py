"""CadQuery process boundary and offline STEP/OCCT receipt checks."""
import os
from pathlib import Path
import subprocess

from ..step_generator import UV,environment
from .ansys_compiler import ROOT,DOCS,put,read,sha,require

WORKER = Path(__file__).with_name("_cadquery_deep_worker.py")


def step_name(name):
    return "deep_span_p1_"+name+".step"


def check_step(path,g,receipt):
    data = path.read_bytes()
    require(receipt["engineering_release"] is False and receipt["graph_sha256"]==g.sha256
            and receipt["step_sha256"]==sha(path) and receipt["common_mm3"]==0.
            and receipt["min_clearance_mm"]>=max(150.,g.bridge.min_clearance_mm)-1.e-5
            and receipt["interface_exclusions"]==0,"STEP binding or clearance")
    require(receipt["packages"]==[["cadquery","2.6.1"],["cadquery-ocp","7.8.1.1.post1"],
                                 ["manifold3d","3.3.2"]],"CAD dependency drift")
    require(data.startswith(b"ISO-10303-21;") and b"AUTOMOTIVE_DESIGN" in data[:1024] and
            data.rstrip().endswith(b"END-ISO-10303-21;") and data.count(b"MANIFOLD_SOLID_BREP")==
            receipt["solids"]==receipt["bridge_solids"]+receipt["vehicle_solids"]
            and receipt["vehicle_solids"]>=len(g.members)+len(g.plates),"STEP product mismatch")
    require(receipt["transition_nodes"]==[j.node_id for j in g.joints if j.kind=="bolted_insulated"],
            "missing mixed-material joint")
    require(all(p["xcaf_bodies"]==p["solids"] and p["xcaf_color"]==(
            "#E8EBEE" if p["name"]=="bridge" else "#C2CDD8") for p in receipt["groups"]),
            "invalid STEP palette")


def export_step(folder,g,live=False):
    name = folder.name
    require(folder.parent.parent==ROOT and folder.resolve()==folder,"CAD path")
    source = folder/step_name(name)
    target = DOCS/"cad_step"/source.name
    if live and not os.path.lexists(folder):
        folder.mkdir(parents=True)
        temp = folder/"tmp"
        temp.mkdir()
        put(folder/"graph.json",g.to_json().encode())
        cmd = [str(UV),"run","--offline","--no-project","--python",str(UV.parents[1]/"python.exe"),
               "--script",str(WORKER),str(folder)]
        proc = subprocess.run(cmd,cwd=folder,env=environment(temp),stdin=subprocess.DEVNULL,
                              capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        put(folder/"worker.log",proc.stdout+proc.stderr)
        require(proc.returncode==0,f"OCCT worker failed, see {name}/worker.log")
    receipt = read(folder/"occt.json")
    require(receipt["case"]==name and sha(folder/"graph.json")==g.sha256,"wrong OCCT graph")
    check_step(source,g,receipt)
    if live:
        put(target,source.read_bytes())
    check_step(target,g,receipt)
    return receipt

