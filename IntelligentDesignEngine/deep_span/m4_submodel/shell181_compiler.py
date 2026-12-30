"""Deterministic SHELL181 decks for v180. Compilation never invokes a solver."""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path

from .apdl_lint import _JOBNAME_RE, lint_apdl_script
from .joints import SPLICE, extract_innovative_joints
from .schema import (
    DEFAULT_ANSYS_RUNS_DIR, DEFAULT_ANSYS_TMP_DIR, BoundaryDisplacementTransfer,
    SubmodelJointSpec, require_non_c_drive_path,
)
from .shell_geometry import TOE_FRACTIONS, geometry_for
from .transfer import default_boundary_transfer

__all__ = [
    "compile_shell181_apdl", "lint_apdl_script", "default_boundary_transfer", "extract_innovative_joints",
]


def _fmt(x):
    # Match canonical_json even on reflected axes where IEEE -0.0 occurs.
    # Otherwise replaying the same station from its JSON changes the deck.
    value = float(x)
    if not math.isfinite(value):
        raise ValueError("nonfinite APDL scalar")
    return "0" if value == 0. else f"{value:.15g}".upper()


def _write(key, *values):
    """Keep the command, Fortran format and printed record within 80 columns."""
    fields = ",',',".join(["E16.9" if len(values) == 3 else "E19.12"] * len(values))
    line = f"('{key} = ',{fields})"
    command = "*VWRITE," + ",".join(values)
    if max(len(line), len(command), len(key) + 2 + (17 if len(values) == 3 else 20) * len(values)) > 80:
        raise ValueError(f"oversized record {key}")
    return [command, line]


def _loc(entity, mode, xyz):
    return [
        f"{entity}SEL,{mode if i == 0 else 'R'},LOC,{axis},{_fmt(x)}"
        for i, (axis, x) in enumerate(zip("XYZ", xyz))
    ]


def _parameters(m):
    s = m.spec
    yield from [
        "/PREP7", "ET,1,SHELL181", "KEYOPT,1,3,2", "KEYOPT,1,8,2",
        "ENG_REL=0", "SELTOL,1E-5", f"T_CHORD={_fmt(m.t)}",
        f"WELD_LEG={_fmt(s.weld_leg_mm)}", f"MESH_TOE={_fmt(m.pitch)}",
    ]
    materials = {p.grade: i for i, p in enumerate(s.detail_materials, 1)}
    for i, props in enumerate(s.detail_materials, 1):
        yield from [
            f"MP,EX,{i},{_fmt(props.E_mpa)}", f"MP,PRXY,{i},{_fmt(props.nu)}",
            f"MP,DENS,{i},{_fmt(props.rho_t_mm3)}",
        ]
    for i, sec in enumerate(m.sections, 1):
        # SECTYPE Name is limited to 8 characters. Keep full labels in comments.
        var = "T_CHORD" if sec.name == "CHORD" else f"T_SEC{i}"
        if var != "T_CHORD":
            yield f"{var}={_fmt(sec.thickness)}"
        yield from [
            f"! Section {i} {sec.name} thickness={_fmt(sec.thickness)} mm",
            f"SECTYPE,{i},SHELL,,SH{i}",
            f"SECDATA,{var},{materials[sec.material]},0,5",
            f"SECOFFSET,{sec.offset_mode}" if sec.offset_mode else (
                f"SECOFFSET,USER,{_fmt(sec.offset)}" if sec.offset else "SECOFFSET,MID"
            ),
        ]


def _mesh(m):
    """IDs occur only in construction records. Select loads by geometric components."""
    yield "TYPE,1"
    yield "/NOPR"
    for i, (x, y, z) in enumerate(m.nodes.tolist(), 1):
        yield f"N,{i},{_fmt(x)},{_fmt(y)},{_fmt(z)}"
    materials = {p.grade: i for i, p in enumerate(m.spec.detail_materials, 1)}
    prior = False
    for face in m.faces:
        if prior:
            yield "CM,GE_PREV,ELEM"
        yield f"! Mapped exterior {face}"
        for (name, sec), sl in m.groups.items():
            if name != face:
                continue
            yield f"MAT,{materials[sec.material]}"
            yield f"SECNUM,{m.sections.index(sec)+1}"
            for a, b, c, d in (m.connectivity[sl] + 1).tolist():
                yield f"E,{a},{b},{c},{d}"
        yield "ALLSEL,ALL"
        if prior:
            yield "CMSEL,U,GE_PREV"
        yield f"CM,GE_{face},ELEM"
        yield "ALLSEL,ALL"
        prior = True
    yield from [
        "/GOPR", "CM,GE_SHELL,ELEM", "CM,GN_SHELL,NODE",
        "*GET,NE_MESH,ELEM,0,COUNT", "*GET,NN_MESH,NODE,0,COUNT",
        "*GET,FIRST_EL,ELEM,0,NUM,MIN", "*DIM,AR_TAB,ARRAY,NE_MESH",
        "*VGET,AR_TAB(1),ELEM,FIRST_EL,SHPAR,ASPE", "*VSCFUN,AR_MAX,MAX,AR_TAB(1)",
    ]
    for i in range(1, len(m.sections) + 1):
        yield from [
            f"ESEL,S,SEC,,{i}", f"*GET,NE_S{i},ELEM,0,COUNT",
            "*GET,CUR_EL,ELEM,0,NUM,MIN", f"*GET,SID{i},ELEM,CUR_EL,ATTR,SECN", "ALLSEL,ALL",
        ]


def _union(names):
    for i, name in enumerate(names):
        yield f"CMSEL,{'S' if i==0 else 'A'},{name}"


def _flange_contact(m):
    """Deformable pair on the two inward (BOT) faces, with real thickness.

    Normal Lagrange multipliers require nodal detection. Tangential penalty
    permits frictional slip. Separate force-distributed MPC surfaces on TOP
    transmit washer loads to independent beam ends, including finite rotations.
    """
    s = m.spec
    yield from [
        "! Friction pair on BOT mating faces (SECOFFSET,BOT), augmented Lagrangian, no bonded interface",
        f"T_FLANGE={_fmt(s.flange_thickness_mm)}", f"D_BORE={_fmt(s.bore_diameter_mm)}",
        f"D_BOLT={_fmt(s.bolt_diameter_mm)}", f"D_WASH={_fmt(s.washer_outer_diameter_mm)}",
        f"PRE_N={_fmt(s.bolt_preload_n)}", "ET,2,TARGE170", "ET,3,CONTA174",
        "KEYOPT,3,2,0", "KEYOPT,3,4,2", "KEYOPT,3,5,0", "KEYOPT,3,11,0", "KEYOPT,3,12,0",
        f"MP,MU,90,{s.friction_coefficient:.2f}", "R,1", "RMODIF,1,3,10", "RMODIF,1,4,0.001",
        "RMODIF,1,10,2E-4", "RMODIF,1,6,-2*T_FLANGE", "REAL,1", "MAT,90",
    ]
    for side, etype in (("L", 2), ("R", 3)):
        yield from _union([f"GE_FL_{side}", *(f"GE_W_{side}{k}" for k in range(1, 5))])
        yield from [
            f"CM,GE_PLATE_{side},ELEM", f"CMSEL,S,GE_PLATE_{side}", "NSLE,S",
            f"TYPE,{etype}", "ESURF,,BOTTOM", "ALLSEL,ALL", f"ESEL,S,TYPE,,{etype}",
            f"*GET,N_PAIR_{side},ELEM,0,COUNT", "ALLSEL,ALL",
        ]
    yield from [
        "ET,4,BEAM188", "KEYOPT,4,3,3", "SECTYPE,90,BEAM,CSOLID,SHANK", "SECDATA,D_BOLT/2,16,3",
        "ET,5,PRETS179", "ET,6,TARGE170", "KEYOPT,6,2,1", "ET,7,CONTA174",
        "KEYOPT,7,2,2", "KEYOPT,7,4,1", "KEYOPT,7,12,5",
    ]
    # Bolt elastic constants come from the shank material in the R1 inventory.
    bolt_mid = next(i for i, p in enumerate(s.detail_materials, 1) if p.grade == s.bolt_material)
    for i, (y, z) in enumerate(m.bolts, 1):
        yield f"! M20 {i} with independent head and nut pilots"
        for name, x in (("BH", "-T_FLANGE"), ("BM", "0"), ("BN", "T_FLANGE")):
            yield from ["*GET,LAST_N,NODE,0,NUM,MAX", f"{name}{i}=LAST_N+1",
                        f"N,{name}{i},{x},{_fmt(y)},{_fmt(z)}"]
        yield from [
            "TYPE,4", f"MAT,{bolt_mid}", "SECNUM,90", "REAL,90",
            f"E,BH{i},BM{i}", f"E,BM{i},BN{i}", "ALLSEL,ALL",
            "ESEL,S,TYPE,,4", f"ESEL,R,CENT,Y,{_fmt(y)}", f"ESEL,R,CENT,Z,{_fmt(z)}",
            f"CM,GE_BOLT{i},ELEM", f"*GET,BE{i},ELEM,0,NUM,MIN",
            f"*GET,N_BE{i},ELEM,0,COUNT",
            # Cut the two-element shank only. Never slice a plate or another bolt.
            f"PSMESH,{100+i},BOLT{i},,ALL,,0,X,0,,1E-5,5", "ALLSEL,ALL",
            f"SLOAD,{100+i},PL01,TINY,FORC,PRE_N,1,2",
        ]
        for side, pilot, real in (("L", "BH", 10 + i), ("R", "BN", 20 + i)):
            yield from [
                f"R,{real}", f"REAL,{real}", "TYPE,6", "TSHAP,PILO", f"E,{pilot}{i}",
                f"CMSEL,S,GE_W_{side}{i}", "NSLE,S", f"*GET,N_W{side}{i},NODE,0,COUNT",
                "TYPE,7", "ESURF,,TOP", "ALLSEL,ALL",
            ]
    for key, etype in (("PRE", 5), ("PIL", 6), ("MPC", 7)):
        yield from [f"ESEL,S,TYPE,,{etype}", f"*GET,NE_{key},ELEM,0,COUNT", "ALLSEL,ALL"]


def _components(m):
    for cut in m.cuts:
        yield from _union(f"GE_{f}" for f in m.faces if f.startswith(cut.group + "_"))
        yield "NSLE,S"
        if cut.name == "CM_CUT_STAY_Z":
            _, y, z = cut.center
            yield from [
                f"LOCAL,11,0,0,{_fmt(y)},{_fmt(z)},0,{_fmt(m.spec.stay_angle_deg)},0",
                "NSEL,R,LOC,Z,0", "CSYS,0",
            ]
        else:
            coord = cut.center["XYZ".index(cut.axis)]
            yield f"NSEL,R,LOC,{cut.axis},{_fmt(coord)}"
        yield from [f"CM,{cut.name},NODE", f"*GET,N_{cut.name},NODE,0,COUNT", "ALLSEL,ALL"]
    yield from _union(c.name for c in m.cuts)
    yield from ["CM,CM_CUT_ALL,NODE", "*GET,N_CM_CUT_ALL,NODE,0,COUNT", "ALLSEL,ALL"]
    for path in m.paths:
        yield f"! {path.name} on {path.face} t={_fmt(path.thickness_mm)}"
        for tag in TOE_FRACTIONS:
            key = path.component(tag)
            yield from _loc("N", "S", path.sample(tag))
            yield from [f"CM,{key},NODE", f"*GET,N_{key},NODE,0,COUNT", "ALLSEL,ALL"]


DOFS = ("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ")


def _solution(transfer, step, nonlinear):
    yield f"TIME,{step}"
    if nonlinear:
        yield from ["KBC,0", "NSUBST,5,100,2"]
    else:
        yield from ["KBC,1", "NSUBST,1,1,1"]
    if transfer is None:
        yield from ["! Step 1. Clamp without external displacements. Lock extension at step 2.",
                    "CMSEL,S,CM_CUT_ALL", "D,ALL,ALL,0", "ALLSEL,ALL"]
        yield "SOLVE"
        return
    yield f"! Matched external state {transfer.load_case_id}"
    for station in transfer.stations:
        x, y, z = station.center_mm
        values = (
            station.ux_mm,
            station.uy_mm,
            station.uz_mm,
            station.rotx_rad,
            station.roty_rad,
            station.rotz_rad,
        )
        for key, value in zip(DOFS, values):
            yield f"B_{key}={_fmt(value)}"
        yield from [
            f"CMSEL,S,{station.station_name}",
            "*GET,CUR_N,NODE,0,NUM,MIN",
            f"*DO,I_ND,1,N_{station.station_name}",
            f"DX_LOC=NX(CUR_N)-({_fmt(x)})",
            f"DY_LOC=NY(CUR_N)-({_fmt(y)})",
            f"DZ_LOC=NZ(CUR_N)-({_fmt(z)})",
            "D,CUR_N,UX,B_UX+B_ROTY*DZ_LOC-B_ROTZ*DY_LOC",
            "D,CUR_N,UY,B_UY+B_ROTZ*DX_LOC-B_ROTX*DZ_LOC",
            "D,CUR_N,UZ,B_UZ+B_ROTX*DY_LOC-B_ROTY*DX_LOC",
            "D,CUR_N,ROTX,B_ROTX",
            "D,CUR_N,ROTY,B_ROTY",
            "D,CUR_N,ROTZ,B_ROTZ",
            "CUR_N=NDNEXT(CUR_N)",
            "*ENDDO",
            "ALLSEL,ALL",
        ]
    yield "SOLVE"


def _inventory(m):
    for key, var in (("ENGINEERING_RELEASE", "ENG_REL"), ("N_ELEMENTS", "NE_MESH"),
                    ("N_NODES", "NN_MESH"), ("MAX_ASPECT_RATIO", "AR_MAX")):
        yield from _write(key, var)
    for i in range(1, len(m.sections) + 1):
        yield from _write(f"SECTION_{i}", f"NE_S{i}", f"SID{i}")
    if m.bolts:
        yield from _write("PAIR_COUNT", "N_PAIR_L", "N_PAIR_R")
        yield from _write("PRE_PIL_MPC", "NE_PRE", "NE_PIL", "NE_MPC")
        for i in range(1, 5):
            yield from _write(f"BOLT_{i}", f"N_BE{i}", f"N_WL{i}", f"N_WR{i}")
    for key in [*(c.name for c in m.cuts), "CM_CUT_ALL", *m.samples]:
        yield from _write(key + "_COUNT", f"N_{key}")


def _deformed_reactions(name):
    # FSUM's large-rotation moment summation is not a support moment.
    # Sum RF directly about the origin at the deformed positions, with
    # opposite sign to retain the existing internal-force convention.
    yield from [f"R_{k}=0" for k in ("X", "Y", "Z", "MX", "MY", "MZ")]
    yield from ["*GET,CUR_N,NODE,0,NUM,MIN", f"*DO,I_RF,1,N_{name}"]
    for k in ("FX", "FY", "FZ", "MX", "MY", "MZ"):
        yield f"*GET,R_{k}N,NODE,CUR_N,RF,{k}" if k[0] == "M" else f"*GET,R_{k},NODE,CUR_N,RF,{k}"
    for axis in "XYZ":
        yield f"Q_{axis}=N{axis}(CUR_N)+U{axis}(CUR_N)"
        yield f"R_{axis}=R_{axis}-R_F{axis}"
    for a, b, c in ("XYZ", "YZX", "ZXY"):
        yield f"R_M{a}=R_M{a}-R_M{a}N-Q_{b}*R_F{c}+Q_{c}*R_F{b}"
    yield from ["CUR_N=NDNEXT(CUR_N)", "*ENDDO"]


def _resultants(m):
    for name in ["CM_CUT_ALL"] + [c.name for c in m.cuts]:
        suffix = "TOTAL" if name == "CM_CUT_ALL" else name[7:]
        yield f"CMSEL,S,{name}"
        yield "FSUM"
        for kind, unit in (("F", "N"), ("M", "NMM")):
            for axis in "XYZ":
                yield f"*GET,R_{axis},FSUM,0,ITEM,{kind}{axis}"
            yield from _write(f"FSUM_{suffix}_{kind}_{unit}", "R_X", "R_Y", "R_Z")
        if name != "CM_CUT_ALL":
            yield "*GET,CUR_N,NODE,0,NUM,MIN"
            for label, item in (("XYZ", "LOC"), ("U", "U"), ("ROT", "ROT")):
                for axis in "XYZ":
                    yield f"*GET,Q_{axis},NODE,CUR_N,{item},{axis}"
                yield from _write(f"BC_{suffix}_{label}", "Q_X", "Q_Y", "Q_Z")
        yield "ALLSEL,ALL"


def _contact_readout():
    """Peak contact pressure, worst corner penetration and actual axial force per shank."""
    # The element value SMISC,13 can hide a higher nodal pressure.
    yield from ["ESEL,S,TYPE,,3", "GAP_MAX=0"]
    for label, item, start, variable in (("CPRES", "SMISC", 1, "P_MAX"),
                                         ("CPEN", "NMISC", 9, "PEN_MAX")):
        yield f"{variable}=0"
        for i in range(4):
            yield from [f"ETABLE,{label}{i},{item},{i+start}", f"ESORT,ETAB,{label}{i},0",
                        "*GET,C_EXT,SORT,0,MAX"]
            if label == "CPEN":
                yield from ["*GET,C_MIN,SORT,0,MIN", "C_GAP=-C_MIN", "*IF,C_GAP,GT,GAP_MAX,THEN",
                            "GAP_MAX=C_GAP", "*ENDIF"]
            yield from ["EUSORT", f"*IF,C_EXT,GT,{variable},THEN",
                        f"{variable}=C_EXT", "*ENDIF"]
    yield from ["ETABLE,ERAS", "ALLSEL,ALL", "ESEL,S,TYPE,,4", "ETABLE,BAX,SMISC,1"]
    for i in range(1, 5):
        yield f"*GET,BF{i},ELEM,BE{i},ETAB,BAX"
    yield from ["ETABLE,ERAS", "ALLSEL,ALL"]


def _bolt_write(prefix):
    yield from _write(prefix + "CONTACT", "P_MAX", "PEN_MAX")
    yield from _write(prefix + "GAP_MM", "GAP_MAX")
    for i in range(1, 5):
        yield from _write(f"{prefix}AXIAL_{i}_N", f"BF{i}")


def _toe_readout(path):
    # Select the contributing wall independently of the node at each corner.
    # Project S onto the local tangent for oblique modules and onto Y for legs.
    dx, dy, dz = path.direction
    if abs(dz) > 1e-8:
        raise ValueError("unsupported out-of-plane stress direction")
    yield f"CMSEL,S,GE_{path.face}"
    for tag in TOE_FRACTIONS:
        key = path.component(tag)
        stem = key[3:]
        yield from [f"CMSEL,S,{key}", "*GET,PT_A,NODE,0,NUM,MIN",
                    "P_X=NX(PT_A)", "P_Y=NY(PT_A)", "P_Z=NZ(PT_A)"]
        yield from _write(stem + "_XYZ", "P_X", "P_Y", "P_Z")
        for k in ("X", "Y", "XY", "1", "3", "EQV"):
            yield f"*GET,T_S{k},NODE,PT_A,S,{k}"
        yield f"T_SN={_fmt(dx*dx)}*T_SX+{_fmt(dy*dy)}*T_SY+({_fmt(2*dx*dy)})*T_SXY"
        yield from _write(stem + "_S", "T_SX", "T_SY", "T_SXY")
        yield from _write(stem + "_N_VM", "T_SN", "T_SEQV")
        yield from _write(stem + "_S1_S3", "T_S1", "T_S3")
    yield "ALLSEL,ALL"


def _post(m, step):
    yield from [f"SET,{step},LAST", "RSYS,0", "SHELL,TOP", "*GET,LS_READ,ACTIVE,0,SET,LSTP",
                "*GET,T_READ,ACTIVE,0,SET,TIME"]
    yield from _write("LOAD_STEP", "LS_READ")
    yield from _write("TIME_END", "T_READ")
    if m.bolts:
        yield from _contact_readout()
        yield from _bolt_write("")
    yield from _resultants(m)
    yield from ["CMSEL,S,GE_SHELL", "CMSEL,S,GN_SHELL",
                "NSORT,U,SUM,0,0", "*GET,U_MAX,SORT,0,MAX", "NUSORT"]
    yield from _write("MAX_USUM_MM", "U_MAX")
    for face in ("BOT", "TOP"):
        yield from [
            f"SHELL,{face}", "NSORT,S,EQV,0,0", "*GET,S_MAX,SORT,0,MAX", "*GET,N_PEAK,SORT,0,IMAX",
            "NUSORT", "P_X=NX(N_PEAK)", "P_Y=NY(N_PEAK)", "P_Z=NZ(N_PEAK)",
        ]
        yield from _write(f"{face}_SEQV_MPA", "S_MAX")
        yield from _write(f"{face}_XYZ_MM", "P_X", "P_Y", "P_Z")
    yield from ["ALLSEL,ALL", "SHELL,TOP"]
    for path in m.paths:
        yield from _toe_readout(path)


def _check_transfer(m, transfer):
    if transfer.design_id != m.spec.design_id:
        raise ValueError("design_id mismatch")
    if transfer.structural_graph_sha256 != m.spec.structural_graph_sha256:
        raise ValueError("structural_graph_sha256 mismatch")
    if len(m.cuts) != len(transfer.stations):
        raise ValueError("incomplete cut transfer")
    if not any(
        any((s.ux_mm, s.uy_mm, s.uz_mm, s.rotx_rad, s.roty_rad, s.rotz_rad)) for s in transfer.stations
    ):
        raise ValueError("empty displacement field cannot drive the submodel")
    for cut, station in zip(m.cuts, transfer.stations):
        if (
            cut.name != station.station_name
            or cut.axis != station.cut_axis
            or math.dist(cut.center, station.center_mm) > 1e-6
            or abs(station.cut_coord_mm - cut.center["XYZ".index(cut.axis)]) > 1e-6
        ):
            raise ValueError(f"transfer does not match physical cut {cut.name}")


def compile_shell181_apdl(
    joint_spec: SubmodelJointSpec,
    boundary_transfer: BoundaryDisplacementTransfer,
    *,
    jobname: str,
    min_boundary_transfer: BoundaryDisplacementTransfer | None = None,
    workdir: str | Path | None = None,
    tmpdir: str | Path | None = None,
) -> str:
    """Compile one static step for inspection, or a peak/tare pair for assessment."""
    if not _JOBNAME_RE.fullmatch(jobname):
        raise ValueError(f"invalid jobname {jobname!r}")
    workdir = require_non_c_drive_path(
        workdir or Path(DEFAULT_ANSYS_RUNS_DIR) / ("wave2_submodel_" + jobname), "workdir"
    )
    tmpdir = require_non_c_drive_path(tmpdir or DEFAULT_ANSYS_TMP_DIR, "tmpdir")
    base = Path(DEFAULT_ANSYS_RUNS_DIR)
    if (
        base not in workdir.parents
        or not workdir.relative_to(base).parts[0].startswith("wave2_submodel_")
        or tmpdir != Path(DEFAULT_ANSYS_TMP_DIR)
    ):
        raise ValueError("requires E-drive wave2_submodel_* run and registered tmp directory")
    m = geometry_for(joint_spec)
    external = [boundary_transfer]
    if min_boundary_transfer is not None:
        if (boundary_transfer.load_case_id == min_boundary_transfer.load_case_id
                or boundary_transfer.stations == min_boundary_transfer.stations):
            raise ValueError("distinct peak and tare fields required")
        external.append(min_boundary_transfer)
    for transfer in external:
        _check_transfer(m, transfer)
        if not re.fullmatch(r"[A-Za-z0-9_+./-]{1,100}", transfer.load_case_id):
            raise ValueError("invalid case label")
    mesh = list(_mesh(m))
    digest = hashlib.sha256("\n".join(l for l in mesh if l.startswith(("N,", "E,"))).encode()).hexdigest()
    nonlinear = joint_spec.joint_kind == SPLICE
    steps = [None, *external] if nonlinear else external
    lines = [
        "! SHELL181 | mm - N - MPa - tonne - s | engineering_release: false",
        f"! Graph SHA-256 {joint_spec.structural_graph_sha256}",
        f"! Fabrication SHA256 {joint_spec.fabrication_sha256}",
        f"! Connectivity SHA256 {digest}",
        f"! Joint {joint_spec.joint_kind}", f"! Workdir {workdir}", f"! Scratch {tmpdir}",
        "! reference_screening_only: true", "FINISH", "/CLEAR,NOSTART", f"/FILNAME,{jobname},0",
        f"/TITLE,{jobname} engineering_release: false", *_parameters(m), *mesh, *_components(m),
    ]
    if nonlinear:
        lines.extend(_flange_contact(m))
    lines.extend(["FINISH", "/SOLU", "ANTYPE,STATIC", "EQSLV,SPARSE", "OUTRES,ALL,LAST"])
    if nonlinear:
        lines.extend(["NLGEOM,OFF", "NROPT,UNSYM", "AUTOTS,ON", "NEQIT,60", "LNSRCH,ON",
                      "CNVTOL,F,,0.005,2,1.0", "CNVTOL,M,,0.005,2,1.0", "CNVTOL,U,,0.01,0"])
    else:
        lines.append("NLGEOM,OFF")
    for i, transfer in enumerate(steps, 1):
        lines.extend(_solution(transfer, i, nonlinear))
    lines.extend(["FINISH", "/POST1", "/GRAPHICS,FULL", "*CFOPEN,results_summary,txt", *_inventory(m)])
    if nonlinear:
        lines.extend(["SET,1,LAST", "*GET,T_PRE,ACTIVE,0,SET,TIME", *_write("PRE_TIME", "T_PRE"),
                      *_contact_readout(), *_bolt_write("PRE_")])
    for i in range(1 + int(nonlinear), len(steps) + 1):
        lines.extend(_post(m, i))
    lines.extend(["*CFCLOS", "FINISH", "/EXIT,NOSAVE", ""])
    return "\n".join(lines)
