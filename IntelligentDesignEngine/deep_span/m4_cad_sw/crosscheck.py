"""Read-only decomposition of native mode discrepancies. Never modify or rescale RST results."""
from __future__ import annotations

import numpy as np

from ..m1_physics import results
from .r2_physics import (ac, prepare, RUN, DOCS, mechanics, dsl, require, save, screen,
                         check_idle, lock_temp)
from .session import exclusive_session


def response_grid(g,hz,phi):
    """Plotting samples only. Pass/fail uses the denser native peak grids."""
    require(len(hz)==phi.shape[2]==36 and hz[-1]>3.50,"modal plot range")
    grid=np.linspace(1.20,3.50,921)
    w=grid[:,None]
    P=np.array([phi[ids,axis].mean(0) for axis in (1,2) for ids in mechanics.md.platform(g)])
    curves=[]
    for pct in (1,2,3):
        H=-w*w/(hz**2-w*w+.02j*pct*w*hz)
        curves.append(abs(H@(P*P).T).max(1))
    return np.round(np.column_stack([grid,*curves]),10).tolist()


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
        record=ac.read(DOCS/(key+"_"+stage+".json"))
        require(record["physics_sha256"]==data[4],"cross-check model mismatch")
        folder=RUN/record["folder"].split("\\")[-1]
        require(str(folder)==record["folder"] and
                ac.sha(folder/"modal.rst")==record["files_sha256"]["modal.rst"],"modal provenance")
        rst=results.reader.read_binary(str(folder/"modal.rst"))
        u=np.stack([ac._dof(rst,j,n) for j in range(36)],2)
        hz=rst.time_values
        v=np.full((K.shape[0],3),np.nan)
        v[dofs[indices]]=u[indices,:6,:3]
        require(np.isfinite(v).all() and np.allclose(v[dofs[indices]],u[indices,:6,:3],
                atol=1.e-7,rtol=1.e-7),"coupled end-plate modal DOFs")
        mass=np.diag(v.T@(M@v))
        stiffness=np.diag(v.T@(K@v))
        ratio=stiffness/(2*np.pi*hz[:3])**2
        row=dict(hz=hz[:3],modal_mass_in_m2=mass,modal_stiffness_ratio=ratio,
                 rayleigh_hz=np.sqrt(stiffness/mass)/(2*np.pi),
                 nat18=screen.widened(g,hz[:18],u[:,:,:18]),
                 nat36=screen.widened(g,hz,u),modal_sha256=record["files_sha256"]["modal.rst"],
                 response=response_grid(g,hz,u),engineering_release=False)
        require(row["nat18"]==record["native_on_m2_grid"]["18"] and
                row["nat36"]==record["native_on_m2_grid"]["36"] and
                dict(results._frf_band(g,u,hz,1.20,3.50),band_hz=[1.20,3.50])==record["extended_frf"]
                and results.frf_broadband(g,u,hz)==record["frf"],"binary modal projection replay")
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
