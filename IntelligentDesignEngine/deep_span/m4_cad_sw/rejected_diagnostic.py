"""Archive a rejected C02 conditioning trial. This path cannot issue an acceptance."""
from __future__ import annotations

import re
import sys

import numpy as np

from ..m1_physics import results
from .r2_physics import (CUSTOM, RUN, DOCS, ac, native, require, save, prepare,
                         check_idle, exclusive_session, lock_temp)


def archive_rejected():
    """Perform binary completeness, force and energy checks solely for storage.

    The stock zero-warning checker must have rejected this completed v180 run.
    Limit this reader to the single known diagnostic and record all warnings.
    """
    key = "custom"
    folder = RUN/(CUSTOM+"_cde2ec11084b")
    require(folder.resolve()==folder and not (folder/"frame.lock").exists(),"diagnostic folder")
    launch = ac.read(folder/"launch.json")
    require(launch["exit_code"]==0 and launch["engineering_release"] is False and
            launch["input_sha256"]==ac.sha(folder/"frame.inp") and
            launch["exe_sha256"]==ac.sha(ac.fem.EXE) and launch["command"][0]==str(ac.fem.EXE) and
            launch["workdir"]==str(folder),"launched executable")
    try:
        ac.fem.check_log(folder)
    except ValueError as exc:
        require(str(exc)=="non-zero MAPDL warning count","unexpected rejection")
    else:
        raise ValueError("clean study must use the strict native reader")
    out = (folder/"frame.out").read_text("ascii",errors="replace")
    err = (folder/"frame.err").read_text("ascii",errors="replace")
    counts = {k.lower()+"_count":max(map(int,re.findall(
        rf"NUMBER OF {k}\s+MESSAGES ENCOUNTERED\s*=\s*(\d+)",out,re.I))) for k in ("ERROR","WARNING")}
    messages = [s.strip() for s in re.findall(r"\*\*\*\s*WARNING\s*\*\*\*[^\n]*\n([^\n]+)",err,re.I)]
    require("ANSYS RUN COMPLETED" in out and re.search(r"Release:\s+Release 18\.0\s+Build:\s+18\.0",out)
            and not re.search(r"\*\*\*\s*(ERROR|FATAL)|negative pivot|zero pivot|solution has not converged|"
                              r"command is ignored|unconstrained model|rigid body motion",out+err,re.I)
            and counts["error_count"]==0 and counts["warning_count"]>0 and messages and
            set(messages)=={"Coefficient ratio exceeds 1.0e8 - Check results."},
            "diagnostic contains other faults, retain originals")
    bounds=re.search(r"Range of element maximum matrix coefficients in global coordinates\s+"
                     r"Maximum = ([0-9.E+\-]+) at element (\d+)\.\s+"
                     r"Minimum = ([0-9.E+\-]+) at element (\d+)\.",out)
    require(bounds and float(bounds[1])/float(bounds[3])>1.e8,"missing conditioning diagnostic")
    coefficients=dict(maximum=float(bounds[1]),maximum_element=int(bounds[2]),
                      minimum=float(bounds[3]),minimum_element=int(bounds[4]),
                      ratio=float(bounds[1])/float(bounds[3]))
    del out,bounds
    spec,data = prepare(key)
    m2 = ac.read(DOCS/"custom_m2.json")
    g = native.solver_graph(data[3])
    stored = ac.read(folder/"graph.json")
    require(stored["physics_sha256"]==m2["physics_sha256"]==data[4] and
            stored["run_id"]==m2["run_id"]=="r2r3" and "modal_basis" not in stored and
            "seat_segments" not in stored and stored["spring"]==7500. and
            native.deck(dict(g,**{k:stored[k] for k in ("spec","cut","step","physics_sha256",
                   "signed_order","run_id")}),spec)==(folder/"frame.inp").read_bytes(),
            "rejected diagnostic input changed")
    n = len(g["nodes"])
    cases = []
    mass = 1000*float(np.loadtxt(folder/"mass.txt"))
    hist = native.states(g)
    rst = results.reader.read_binary(str(folder/"static0.rst"))
    require(len(hist)==216 and np.array_equal(rst.time_values,np.arange(1,217)) and
            np.allclose(rst.mesh.nodes[:n],g["nodes"],atol=1e-6,rtol=0) and
            abs(mass/m2["metrics"]["kg"]-1)<1.e-6, "incomplete diagnostic")
    remap = dict(zip(native.anchors(g),g["supports"]))
    for k,(d,case) in enumerate(hist):
        u = ac._dof(rst,k,n)
        rf,ids,axes = rst.nodal_reaction_forces(k)
        F = g["cases"][case]
        net=F.copy()
        for i,j,val in zip(ids,axes,rf):
            net[remap.get(i,i)-1,j-1]+=val
        residual=np.r_[net[:,:3].sum(0),(net[:,3:]+np.cross(g["nodes"],net[:,:3])).sum(0)]
        require(abs(residual[:3]).max()<.1 and abs(residual[3:]).max()<50,"balance")
        work=(u*F).sum()
        if g["spring"]:
            delta=d*np.repeat((-1.)**np.arange(len(g["rails"])),2)
            reaction=(net-F)[np.array(g["supports"])-1,1]
            work+=reaction@delta
        buck=results.reader.read_binary(str(folder/f"static{k+1}.rst"))
        roots=buck.time_values
        require(len(roots)==2 and 0<roots[0]<=roots[1] and np.isfinite(roots).all() and
                np.isfinite(work) and work>0,"invalid binary set")
        cases.append(dict(case=f"{d}/{case}",set=k+1,residual=residual,sene_nmm=work/2,roots=roots))
    modal = {}
    for stem,total in (("modal",36),("modalpre",12)):
        r = results.reader.read_binary(str(folder/(stem+".rst")))
        require(len(r.time_values)==total and np.all(r.time_values>0),"modal inventory")
        modal[stem] = r.time_values
    del r,rst,buck
    files={p.name:ac.sha(p) for p in sorted(folder.iterdir()) if p.suffix==".rst" or
          p.name in ("frame.out","frame.err","frame.inp","mass.txt","launch.json","graph.json")}
    require(files["frame.rst"]==files["static216.rst"],"last set")
    report=dict(job=CUSTOM, **counts, exit_code=launch["exit_code"],cases=cases,modal=modal,
                graph_sha256=ac.seal(stored),mass_kg=mass,files_sha256=files,
                engineering_release=False,accepted=False,all_passed=False,physics_sha256=data[4],
                err_messages=len(messages),warning=messages[0],folder=str(folder),
                purpose="Rejected C02 single seat element conditioning trial, archive only",
                run_id=stored["run_id"],coefficients=coefficients)
    ticket = ac.archive(folder,report,True)
    after = ac.status()
    require(after["wlb"] and after["pending"]==ticket["pending"]==0 and
            all(f["readback"] for f in ticket["files"]),"diagnostic archival")
    save(DOCS/"custom_seat_rejected.json",dict(report,archive=ticket,wlb_after=after))
    print("Rejected study preserved",counts,".err messages",len(messages),
          "receipts",len(ticket["files"]),"pending",after["pending"],flush=True)


if __name__=="__main__":
    lock_temp()
    with exclusive_session():
        check_idle()
        require(str(ac.fem.PYTHON)==sys.executable, "unexpected interpreter")
        archive_rejected()
