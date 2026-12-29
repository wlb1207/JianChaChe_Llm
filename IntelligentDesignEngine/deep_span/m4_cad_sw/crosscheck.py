"""Read-only decomposition of native mode discrepancies. Never modify or rescale RST results."""
from __future__ import annotations

import numpy as np

from ..m1_physics import results
from .r2_physics import (ac, prepare, RUN, DOCS, mechanics, dsl, require, save, screen,
                         check_idle, lock_temp)
from .session import exclusive_session


def compare(key):
    spec,data = prepare(key)
    g=data[3]
    K,M,*_,dofs = dsl.h.bind(mechanics.md.frame,REG=spec.registry())(g)
    support = np.arange(1,len(g["nodes"])+1)
    # Slave kinematics are already in M and K. Recover only independent DOFs.
    independent = sorted(set(support)-{slave for slave,_ in g["rigid"]})
    indices = np.asarray(independent)-1
    if g["spring"]:
        from scipy.sparse import diags
        spring = np.zeros(K.shape[0])
        spring[dofs[np.array(g["supports"])-1,1]]=g["spring"]
        K=K+diags(spring)
    n=len(support)
    rows={}
    for stage in ("native","paired","integrated"):
        if key=="custom" and stage=="paired":
            continue
        record=ac.read(DOCS/(key+"_"+stage+".json"))
        require(record["physics_sha256"]==data[4],"cross-check model mismatch")
        folder=RUN/record["folder"].split("\\")[-1]
        require(str(folder)==record["folder"] and
                ac.sha(folder/"modal.rst")==record["files_sha256"]["modal.rst"],"modal provenance")
        rst=results.reader.read_binary(str(folder/"modal.rst"))
        u=np.stack([ac._dof(rst,j,n) for j in range(36)],2)
        hz=rst.time_values
        v=u[indices,:6,:3].reshape(-1,3)
        mass=np.diag(v.T@(M@v))
        stiffness=np.diag(v.T@(K@v))
        ratio=stiffness/(2*np.pi*hz[:3])**2
        row=dict(hz=hz[:3],modal_mass_in_m2=mass,modal_stiffness_ratio=ratio,
                 rayleigh_hz=np.sqrt(stiffness/mass)/(2*np.pi),
                 nat18=screen.widened(g,hz[:18],u[:,:,:18]),
                 nat36=screen.widened(g,hz,u),modal_sha256=record["files_sha256"]["modal.rst"],
                 engineering_release=False)
        if stage=="integrated":
            require(abs(ratio-1).max()<.001,"section integrals or constraints differ from M2")
            raw=ac.read(folder/"audit.json")
            linear=raw["summary"]["stress_mpa"]
            derived=record["section_force_check"]["peak"]["stress_mpa"]
            row.update(linearized_smisc_peak_mpa=linear,section_force_peak_mpa=derived)
            require(abs(linear-derived)<.001 and
                    record["section_force_check"]["max_linearized_difference_mpa"]<.001,
                    "SMISC linearized stress check")
        rows[stage]=row
    return dict(vehicle=spec.name,physics_sha256=data[4],studies=rows,
                method="Project unmodified native unit-mass RST modes onto the independent M2 DOFs. "
                       "Use the original native frequencies for every FRF. Rayleigh values are diagnostics only.",
                engineering_release=False)


if __name__=="__main__":
    lock_temp()
    with exclusive_session():
        check_idle()
        for key in ("fish","custom"):
            record=compare(key)
            save(DOCS/(key+"_projections.json"),record)
            print(key,[(k,v["modal_stiffness_ratio"]) for k,v in record["studies"].items()])
