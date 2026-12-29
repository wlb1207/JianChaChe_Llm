"""Deterministic, mapped SHELL181 submodels. No solver calls during compilation."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from pathlib import Path

from .joints import ROOT, SPLICE, STAY, extract_innovative_joints
from .schema import (
    DEFAULT_ANSYS_RUNS_DIR,
    DEFAULT_ANSYS_TMP_DIR,
    ApdlLintReport,
    BoundaryDisplacementTransfer,
    SubmodelJointSpec,
    require_non_c_drive_path,
)
from .shell_geometry import TOE_FRACTIONS, ShellGeometry
from .transfer import default_boundary_transfer

__all__ = [
    "compile_shell181_apdl",
    "lint_apdl_script",
    "default_boundary_transfer",
    "extract_innovative_joints",
]

_JOBNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
_HARDCODED_BC_RE = re.compile(
    r"^\s*(?:D|DA|DK|DL|DSYM|F|FK|SF|SFA|SFE|SFL|BF|BFE|BFK|BFA|DDELE|FDELE|"
    r"CERIG)\s*,\s*[+-]?\d+\b",
    re.IGNORECASE,
)
_LEGACY_FATIGUE_RE = re.compile(r"^\s*(?:FTCALC|FP|FS|FSNODE|FSSECT|FTWRITE|FL|FE)\s*(?:,|$)", re.IGNORECASE)
_C_DRIVE_RE = re.compile(r"(?:^|[\s,'\"=(])(?:\\\\[?.]\\)?[Cc]:[/\\]")


def lint_apdl_script(
    apdl_text: str, *, jobname: str | None = None, require_cycle: bool = False
) -> ApdlLintReport:
    """Offline static APDL auditor enforcing ``ansys-apdl-structural`` standards."""
    if not isinstance(apdl_text, str) or not apdl_text.strip():
        return ApdlLintReport(
            passed=False,
            checks=(("non_empty", False),),
            errors=("APDL script is empty",),
            engineering_release=False,
        )

    raw_lines = apdl_text.splitlines()
    code_lines: list[tuple[int, str]] = []
    comment_lines: list[tuple[int, str]] = []
    for lineno, raw in enumerate(raw_lines, 1):
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("!"):
            comment_lines.append((lineno, stripped))
        else:
            # Strip trailing inline comment for command inspection
            cmd_part = stripped.split("!", 1)[0].strip()
            for part in cmd_part.split("$"):
                if part.strip():
                    code_lines.append((lineno, part.strip()))

    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, bool] = {}

    # 1. Explicit unit-system header declaration
    top_comments = "\n".join(text for _, text in comment_lines[:20])
    has_unit_header = bool(
        re.search(r"mm\s*-\s*N\s*-\s*MPa\s*-\s*tonne\s*-\s*s", top_comments, re.IGNORECASE)
    )
    checks["unit_header"] = has_unit_header
    if not has_unit_header:
        errors.append("Missing explicit unit-system header comment (mm - N - MPa - tonne - s)")

    # 2. Starts with FINISH and /CLEAR,NOSTART
    first_two = [cmd.upper() for _, cmd in code_lines[:2]]
    has_clear_nostart = (
        len(first_two) >= 2
        and first_two[0] == "FINISH"
        and bool(re.match(r"^/CLEAR\s*,\s*NOSTART\b", first_two[1]))
    )
    checks["clear_nostart"] = has_clear_nostart
    if not has_clear_nostart:
        errors.append("Script must start with FINISH followed by /CLEAR,NOSTART")

    # 3. /PREP7 -> /SOLU -> /POST1 stage ordering
    def _find_cmd(pattern: str) -> int:
        rx = re.compile(pattern, re.IGNORECASE)
        for idx, (_, cmd) in enumerate(code_lines):
            if rx.match(cmd):
                return idx
        return -1

    idx_prep = _find_cmd(r"^/PREP7\b")
    idx_solu = _find_cmd(r"^/SOLU\b")
    idx_post = _find_cmd(r"^/POST1\b")
    stages_ok = 0 <= idx_prep < idx_solu < idx_post
    checks["stages_order"] = stages_ok
    if not stages_ok:
        errors.append("Script must contain /PREP7, /SOLU, and /POST1 in order")

    # 4. SHELL181 element type
    has_shell181 = _find_cmd(r"^ET\s*,\s*\d+\s*,\s*SHELL181\b") >= 0
    checks["shell181_element"] = has_shell181
    if not has_shell181:
        errors.append("Missing ET,<n>,SHELL181 element definition")

    # 5. SECTYPE / SECDATA shell definitions
    has_sectype = _find_cmd(r"^SECTYPE\s*,\s*\d+\s*,\s*SHELL\b") >= 0
    has_secdata = _find_cmd(r"^SECDATA\s*,") >= 0
    checks["shell_section"] = has_sectype and has_secdata
    if not checks["shell_section"]:
        errors.append("Missing SHELL181 SECTYPE,<n>,SHELL and/or SECDATA definitions")

    # 6. Zero hardcoded entity/node/area IDs on BC/load commands
    hardcoded_hits: list[str] = []
    for lineno, cmd in code_lines:
        if _HARDCODED_BC_RE.match(cmd):
            hardcoded_hits.append(f"line {lineno}: {cmd}")
    checks["zero_hardcoded_bc_ids"] = len(hardcoded_hits) == 0
    if hardcoded_hits:
        errors.append(
            "Hardcoded entity/node/area IDs forbidden in BC/load commands: " + "; ".join(hardcoded_hits[:5])
        )

    # 7. Coordinate-based selection + CM + CMSEL + ALLSEL,ALL
    has_loc_sel = _find_cmd(r"^(?:NSEL|ASEL|LSEL)\s*,\s*[SRU]\s*,\s*LOC\s*,") >= 0
    has_cm = _find_cmd(r"^CM\s*,") >= 0
    has_cmsel = _find_cmd(r"^CMSEL\s*,") >= 0
    has_allsel = _find_cmd(r"^ALLSEL\s*,\s*ALL\b") >= 0
    checks["component_selection"] = has_loc_sel and has_cm and has_cmsel and has_allsel
    if not checks["component_selection"]:
        errors.append(
            "Must use coordinate-based selection (NSEL/ASEL/LSEL,LOC) with CM, CMSEL, and ALLSEL,ALL"
        )

    # 8. Static solve commands
    has_static = _find_cmd(r"^ANTYPE\s*,\s*STATIC\b") >= 0
    has_outres = _find_cmd(r"^OUTRES\s*,\s*ALL\s*,\s*ALL\b") >= 0
    has_solve = _find_cmd(r"^SOLVE\b") >= 0
    checks["static_solve"] = has_static and has_outres and has_solve
    if not checks["static_solve"]:
        errors.append("Missing ANTYPE,STATIC, OUTRES,ALL,ALL, or SOLVE")

    # 9. FSUM reaction equilibrium check in /POST1
    has_fsum_post1 = any(
        re.match(r"^FSUM\b", cmd, re.IGNORECASE)
        for idx, (_, cmd) in enumerate(code_lines)
        if idx_post >= 0 and idx > idx_post
    )
    checks["fsum_equilibrium"] = has_fsum_post1
    if not has_fsum_post1:
        errors.append("Missing FSUM reaction equilibrium check in /POST1")

    # 10. *CFOPEN,results_summary,txt + *VWRITE + *CFCLOS
    has_cfopen = _find_cmd(r"^\*CFOPEN\s*,\s*results_summary\s*,\s*txt\b") >= 0
    has_vwrite = _find_cmd(r"^\*VWRITE\b") >= 0
    has_cfclos = _find_cmd(r"^\*CFCLOS\b") >= 0
    checks["results_summary_export"] = has_cfopen and has_vwrite and has_cfclos
    if not checks["results_summary_export"]:
        errors.append("Missing *CFOPEN,results_summary,txt / *VWRITE / *CFCLOS automated export")

    # 11. Ends with FINISH and /EXIT,NOSAVE
    last_two = [cmd.upper() for _, cmd in code_lines[-2:]]
    has_exit_nosave = (
        len(last_two) >= 2
        and last_two[0] == "FINISH"
        and bool(re.match(r"^/EXIT\s*,\s*NOSAVE\b", last_two[1]))
    )
    checks["exit_nosave"] = has_exit_nosave
    if not has_exit_nosave:
        errors.append("Script must terminate with FINISH followed by /EXIT,NOSAVE")

    # 12. Zero legacy APDL fatigue commands (FTCALC / FP / FS)
    legacy_hits: list[str] = []
    for lineno, cmd in code_lines:
        if _LEGACY_FATIGUE_RE.match(cmd):
            legacy_hits.append(f"line {lineno}: {cmd}")
    checks["no_legacy_fatigue"] = len(legacy_hits) == 0
    if legacy_hits:
        errors.append(
            "Legacy APDL fatigue commands (FTCALC/FP/FS) are strictly forbidden: "
            + "; ".join(legacy_hits[:5])
        )

    # 13. Strict non-C-drive path check across entire script
    c_drive_hits: list[str] = []
    for lineno, raw in enumerate(raw_lines, 1):
        if _C_DRIVE_RE.search(raw):
            c_drive_hits.append(f"line {lineno}: {raw.strip()}")
    checks["no_c_drive_paths"] = len(c_drive_hits) == 0
    if c_drive_hits:
        errors.append("C: drive paths are strictly forbidden in APDL scripts: " + "; ".join(c_drive_hits[:5]))

    # 14. Engineering release safety check
    commands = [re.sub(r"\s+", "", cmd.upper()) for _, cmd in code_lines]
    release_labels = re.findall(r"engineering_release\s*[:=]\s*(\w+)", apdl_text, re.I)
    checks["engineering_release_false"] = (
        bool(release_labels)
        and all(label.lower() == "false" for label in release_labels)
        and [cmd for cmd in commands if cmd.startswith("ENG_REL=")] == ["ENG_REL=0"]
    )
    if not checks["engineering_release_false"]:
        errors.append("APDL must explicitly hold engineering_release false")
    filenames = [c.split(",")[1] for c in commands if c.startswith("/FILNAME,")]
    extra_checks = {
        "jobname": len(filenames) == 1 and (jobname is None or filenames == [jobname.upper()]),
        "mapped": "MSHKEY,1" in commands
        and "MSHAPE,0,2D" in commands
        and "MSHKEY,0" not in commands
        and any(c.startswith("LESIZE,ALL,,,") for c in commands),
        "no_id_selection": not any(
            re.search(
                r"^(?:[KNALE]SEL,[SRAU]?,(?!LOC,)|(?:AMESH|LESIZE|CERIG|CPINTF|EMODIF),[+-]?\d|"
                r"CERIG,[^,]+,[+-]?\d|\*V?GET,[^,]+,(?:NODE|ELEM|AREA|LINE|KP),[+-]?0*[1-9])|"
                r"\b(?:N[XYZ]|U[XYZ]|K[XYZ]|ELEM|NDNEXT|ELNEXT)\([1-9]",
                c,
            )
            for c in commands
        ),
        "quality_enabled": not any(c.startswith(("SHPP,OFF", "/NERR", "/UIS,MSGPOP")) for c in commands),
        "vwrite_width": all(
            len(line) <= 80 for line in raw_lines if line.strip().upper().startswith(("*VWRITE", "("))
        ),
        "top_surface": "SHELL,TOP" in commands and "RSYS,0" in commands,
        "cycle": not require_cycle
        or (
            commands.count("SOLVE") == 2
            and [c for c in commands if c.startswith("SET,")] == ["SET,1,1", "SET,2,1"]
        ),
    }
    checks.update(extra_checks)
    errors.extend(f"failed APDL check: {k}" for k, ok in extra_checks.items() if not ok)
    return ApdlLintReport(
        passed=len(errors) == 0,
        checks=tuple(checks.items()),
        errors=tuple(errors),
        warnings=tuple(warnings),
        engineering_release=False,
    )


def _fmt(x):
    return f"{float(x):.15g}".upper()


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


def _sections(m):
    s = m.spec
    definitions = {1: ("CHORD_WALL", "T_CHORD", m.t)}
    if s.joint_kind == STAY:
        definitions[2] = ("STAY_WALL", "T_STAY", s.branch_section_mm[2])
        definitions[3] = ("COLLAR", "T_COLLAR", s.collar_or_haunch_thickness_mm)
    elif s.joint_kind == ROOT:
        definitions[3] = ("HAUNCH", "T_HAUNCH", s.collar_or_haunch_thickness_mm)
    if s.joint_kind != SPLICE:
        definitions[4] = ("LEG_WALL", "T_LEG", m.t_leg)
    else:
        definitions[5] = ("FLANGE", "T_FLANGE", s.flange_thickness_mm)
    return definitions


def _parameters(m):
    spec = m.spec
    props = spec.material_props
    if props is None:
        raise ValueError("submodel requires elastic properties from the design registry")
    yield from [
        "/PREP7",
        "ET,1,SHELL181",
        "KEYOPT,1,3,2",
        "KEYOPT,1,8,2",
        f"MP,EX,1,{_fmt(props.E_mpa)}",
        f"MP,PRXY,1,{_fmt(props.nu)}",
        f"MP,DENS,1,{_fmt(props.rho_t_mm3)}",
        "ENG_REL=0",
        "SELTOL,1E-5",
        f"HY_C={_fmt(m.hy)}",
        f"HZ_C={_fmt(m.hz)}",
        f"TOE_X0={_fmt(m.toe)}",
        f"MESH_TOE={_fmt(m.pitch)}",
        "TOE_Z=0",
    ]
    if spec.joint_kind != SPLICE:
        yield f"HX_LEG={_fmt(m.anchor)}"
        yield f"HZ_LEG={_fmt(m.hz_leg)}"
    if spec.joint_kind == STAY:
        yield f"HX_STAY={_fmt(m.hx_stay)}"
        yield f"HY_STAY={_fmt(m.hy_stay)}"
        yield f"STAY_ANG={_fmt(spec.stay_angle_deg)}"
        yield f"SEAT_Y={_fmt(m.seat_y)}"
    for number, (label, var, thickness) in _sections(m).items():
        yield from [
            f"{var}={_fmt(thickness)}",
            f"SECTYPE,{number},SHELL,,{label}",
            f"SECDATA,{var},1,0,5",
            "SECOFFSET,MID",
        ]
    for key, fraction in TOE_FRACTIONS.items():
        yield f"TOE_X_{key}=TOE_X0+{fraction}*T_CHORD"


def _coord(m, p):
    """Render exact wall parameters, including the footprint of the stay seat."""
    values = [_fmt(x) for x in p]
    for i, v, label in ((1, m.hy, "HY_C"), (2, m.hz, "HZ_C"), (0, m.anchor, "HX_LEG")):
        if (i != 0 or m.spec.joint_kind != SPLICE) and abs(abs(p[i]) - v) < 1e-8:
            values[i] = ("-" if p[i] < 0 else "") + label
    if m.spec.joint_kind == STAY:
        if abs(abs(p[0]) - m.hx_stay) < 1e-8:
            values[0] = ("-" if p[0] < 0 else "") + "HX_STAY"
        if abs(abs(p[1] - m.seat_y) - m.hy_stay) < 1e-8:
            values[1] = "SEAT_Y" + ("-" if p[1] < m.seat_y else "+") + "HY_STAY"
    return ",".join(values)


def _solid_model(m):
    # Reuse coincident keypoints and edges at creation. No post-mesh
    # tolerance merging, duplicate seams or free-mesh fallback.
    points = sorted({p for edge in m.edges for p in edge})
    names = {p: f"PK{i}" for i, p in enumerate(points, 1)}
    for p in points:
        yield from [f"K,,{_coord(m, p)}", f"*GET,{names[p]},KP,0,NUM,MAX"]
    for a, b in m.edges:
        yield f"LSTR,{names[a]},{names[b]}"
    region_numbers = {"CHORD": 1, "STAY": 2, "HAUNCH": 3, "COLLAR": 3, "LEG": 4, "FLANGE": 5}
    grouped = defaultdict(list)
    for face in m.quads:
        grouped[face.region].append(face)
    for region, faces in grouped.items():
        yield f"! {region} outward wound midsurfaces"
        for face in faces:
            yield "A," + ",".join(names[p] for p in face.corners)
        # Intersect the actual region extents and exclude previously named
        # areas. This also separates the overlapping oblique collar/stay boxes.
        for i, axis in enumerate("XYZ"):
            coords = [p[i] for face in faces for p in face.corners]
            yield f"ASEL,{'S' if i == 0 else 'R'},LOC,{axis},{_fmt(min(coords))},{_fmt(max(coords))}"
        for before in grouped:
            if before == region:
                break
            yield f"CMSEL,U,CM_AREA_{before}"
        yield from [
            f"CM,CM_AREA_{region},AREA",
            f"CMSEL,S,CM_AREA_{region}",
            f"*GET,NA_{region},AREA,0,COUNT",
            f"AATT,1,,1,0,{region_numbers[region]}",
            "ALLSEL,ALL",
        ]
    yield "! Directed edge division counts and geometric size transitions"
    midpoints = set()
    for i, ((a, b), (n, ratio)) in enumerate(m.edges.items(), 1):
        midpoint = tuple((x + y) / 2 for x, y in zip(a, b))
        if midpoint in midpoints:
            raise ValueError("ambiguous mapped line midpoint")
        midpoints.add(midpoint)
        yield from _loc("L", "S", midpoint)
        yield from [f"CM,CM_EDGE_{i},LINE", f"LESIZE,ALL,,,{n},{_fmt(ratio)},1"]
    yield from [
        "ALLSEL,ALL",
        "MSHAPE,0,2D",
        "MSHKEY,1",
        "AMESH,ALL",
        "ALLSEL,ALL",
        "*GET,NE_MESH,ELEM,0,COUNT",
        "*GET,NN_MESH,NODE,0,COUNT",
        "*GET,FIRST_EL,ELEM,0,NUM,MIN",
        "*DIM,AR_TAB,ARRAY,NE_MESH",
        "*VGET,AR_TAB(1),ELEM,FIRST_EL,SHPAR,ASPE",
        "*VSCFUN,AR_MAX,MAX,AR_TAB(1)",
    ]
    for region in grouped:
        yield from [
            f"CMSEL,S,CM_AREA_{region}",
            "ESLA,S",
            "*GET,CUR_EL,ELEM,0,NUM,MIN",
            f"*GET,SEC_{region},ELEM,CUR_EL,ATTR,SECN",
            f"*GET,NE_{region},ELEM,0,COUNT",
            "ALLSEL,ALL",
        ]


def _bolt_ring(m):
    # Tie each washer footprint independently. CERIG carries the eccentric
    # moment across the plate separation (not equal translations at offset nodes).
    radius = 0.75 * m.spec.bolt_diameter_mm
    for i, (y, z) in enumerate(m.bolts, 1):
        yield f"! Rigid bolt group {i}, steel end plates"
        yield from _loc("N", "S", (-m.anchor, y, z))
        yield from [
            f"CM,CM_BOLT_C_{i},NODE",
            f"*GET,NB_C_{i},NODE,0,COUNT",
            "*GET,B_MASTER,NODE,0,NUM,MIN",
            "NSEL,S,LOC,X,-T_FLANGE/2,T_FLANGE/2",
            f"NSEL,R,LOC,Y,{_fmt(y - radius)},{_fmt(y + radius)}",
            f"NSEL,R,LOC,Z,{_fmt(z - radius)},{_fmt(z + radius)}",
            f"CMSEL,U,CM_BOLT_C_{i}",
            f"CM,CM_BOLT_SET_{i},NODE",
            f"*GET,NB_S_{i},NODE,0,COUNT",
            f"CMSEL,A,CM_BOLT_C_{i}",
            "*GET,NB_ALL,NODE,0,COUNT",
            "*GET,DEP_N,NODE,0,NUM,MIN",
            "*DO,I_DEP,1,NB_ALL",
            "*IF,DEP_N,NE,B_MASTER,THEN",
            "CERIG,B_MASTER,DEP_N,ALL",
            "*ENDIF",
            "DEP_N=NDNEXT(DEP_N)",
            "*ENDDO",
            "ALLSEL,ALL",
        ]


def _components(m):
    for cut in m.cuts:
        if cut.name == "CM_CUT_STAY_Z":
            _, y, z = cut.center
            # Rotate about X: local Z is antiparallel to the rising stay.
            yield from [
                "NSEL,S,LOC,Z,-10000,-HZ_C-1E-4",
                f"LOCAL,11,0,0,{_fmt(y)},{_fmt(z)},0,STAY_ANG,0",
                "NSEL,R,LOC,Z,0",
                "CSYS,0",
            ]
        else:
            coord = cut.center["XYZ".index(cut.axis)]
            yield f"NSEL,S,LOC,{cut.axis},{_fmt(coord)}"
        yield from [f"CM,{cut.name},NODE", f"*GET,N_{cut.name},NODE,0,COUNT", "ALLSEL,ALL"]
    for i, cut in enumerate(m.cuts):
        yield f"CMSEL,{'S' if i == 0 else 'A'},{cut.name}"
    yield from ["CM,CM_CUT_ALL,NODE", "*GET,N_CM_CUT_ALL,NODE,0,COUNT", "ALLSEL,ALL"]
    for side, sign in (("", ""), ("L_", "-")):
        for tag in TOE_FRACTIONS:
            key = f"CM_TOE_{side}{tag}"
            pos = f"{sign}TOE_X_{tag}"
            if tag == "09T" and round(m.t / (5 * m.pitch)) % 2:
                yield f"NSEL,S,LOC,X,{pos}-MESH_TOE*0.51,{pos}+MESH_TOE*0.51"
            else:
                yield f"NSEL,S,LOC,X,{pos}"
            yield from [
                "NSEL,R,LOC,Y,HY_C",
                "NSEL,R,LOC,Z,TOE_Z",
                f"CM,{key},NODE",
                f"*GET,N_{key},NODE,0,COUNT",
                "ALLSEL,ALL",
            ]


DOFS = ("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ")


def _solution(transfer, step):
    yield from [f"! {transfer.load_case_id}", f"TIME,{step}", "KBC,1", "NSUBST,1,1,1"]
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
    for key, var in (
        ("ENGINEERING_RELEASE", "ENG_REL"),
        ("N_ELEMENTS", "NE_MESH"),
        ("N_NODES", "NN_MESH"),
        ("MAX_ASPECT_RATIO", "AR_MAX"),
    ):
        yield from _write(key, var)
    for region in sorted({q.region for q in m.quads}):
        yield from _write(f"AREA_{region}", f"NA_{region}", f"NE_{region}", f"SEC_{region}")
    for i in range(1, len(m.bolts) + 1):
        yield from _write(f"BOLT_{i}", f"NB_C_{i}", f"NB_S_{i}")
    for key in (
        [cut.name for cut in m.cuts]
        + ["CM_CUT_ALL"]
        + [f"CM_TOE_{side}{tag}" for side in ("", "L_") for tag in TOE_FRACTIONS]
    ):
        yield from _write(key + "_COUNT", f"N_{key}")


def _resultants(m):
    for name in ["CM_CUT_ALL"] + [c.name for c in m.cuts]:
        suffix = "TOTAL" if name == "CM_CUT_ALL" else name[7:]
        yield from [f"CMSEL,S,{name}", "FSUM"]
        for kind, unit in (("F", "N"), ("M", "NMM")):
            for axis in "XYZ":
                yield f"*GET,R_{axis},FSUM,0,ITEM,{kind}{axis}"
            yield from _write(f"FSUM_{suffix}_{kind}_{unit}", "R_X", "R_Y", "R_Z")
        if name != "CM_CUT_ALL":
            # Record an actual boundary node for independent kinematic readback.
            yield from ["*GET,CUR_N,NODE,0,NUM,MIN"]
            for label, item in (("XYZ", "LOC"), ("U", "U"), ("ROT", "ROT")):
                for axis in "XYZ":
                    yield f"*GET,Q_{axis},NODE,CUR_N,{item},{axis}"
                yield from _write(f"BC_{suffix}_{label}", "Q_X", "Q_Y", "Q_Z")
        yield "ALLSEL,ALL"


def _toe_readout(side, tag):
    stem = f"TOE_{side}{tag}"
    yield from [f"CMSEL,S,CM_{stem}", "*GET,PT_A,NODE,0,NUM,MIN", "*GET,PT_B,NODE,0,NUM,MAX"]
    for p in ("A", "B"):
        yield from [f"P_X=NX(PT_{p})", f"P_Y=NY(PT_{p})", f"P_Z=NZ(PT_{p})"]
        yield from _write(f"{stem}_{p}_XYZ", "P_X", "P_Y", "P_Z")
        for key, item in (("SX", "X"), ("S1", "1"), ("S3", "3"), ("EQV", "EQV")):
            yield f"*GET,{p}_{key},NODE,PT_{p},S,{item}"
        yield from _write(f"{stem}_{p}_SX_EQV", f"{p}_SX", f"{p}_EQV")
        yield from _write(f"{stem}_{p}_S1_S3", f"{p}_S1", f"{p}_S3")
    for key in ("SX", "S1", "S3", "EQV"):
        yield f"T_{key}=(A_{key}+B_{key})/2"
    yield from _write(f"{stem}_SX_MPA", "T_SX")
    yield from _write(f"{stem}_SEQV_S1_S3_MPA", "T_EQV", "T_S1", "T_S3")
    yield "ALLSEL,ALL"


def _post(m, step):
    yield from [f"SET,{step},1", "RSYS,0", "SHELL,TOP", "*GET,LS_READ,ACTIVE,0,SET,LSTP"]
    yield from _write("LOAD_STEP", "LS_READ")
    yield from _resultants(m)
    yield from ["NSORT,U,SUM,0,0", "*GET,U_MAX,SORT,0,MAX", "NUSORT"]
    yield from _write("MAX_USUM_MM", "U_MAX")
    for face in ("BOT", "TOP"):
        yield from [
            f"SHELL,{face}",
            "NSORT,S,EQV,0,0",
            "*GET,S_MAX,SORT,0,MAX",
            "*GET,N_PEAK,SORT,0,IMAX",
            "NUSORT",
            "P_X=NX(N_PEAK)",
            "P_Y=NY(N_PEAK)",
            "P_Z=NZ(N_PEAK)",
        ]
        yield from _write(f"{face}_SEQV_MPA", "S_MAX")
        yield from _write(f"{face}_XYZ_MM", "P_X", "P_Y", "P_Z")
    yield "SHELL,TOP"
    for side in ("", "L_"):
        for tag in TOE_FRACTIONS:
            yield from _toe_readout(side, tag)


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
    m = ShellGeometry(joint_spec)
    steps = [boundary_transfer]
    if min_boundary_transfer is not None:
        if (
            boundary_transfer.load_case_id == min_boundary_transfer.load_case_id
            or boundary_transfer.stations == min_boundary_transfer.stations
        ):
            raise ValueError("distinct peak and tare fields required")
        steps.append(min_boundary_transfer)
    for transfer in steps:
        _check_transfer(m, transfer)
        if any(x in transfer.load_case_id for x in "\r\n$"):
            raise ValueError("invalid case label")
    lines = [
        "! SHELL181 | mm - N - MPa - tonne - s | engineering_release: false",
        f"! Graph SHA-256 {joint_spec.structural_graph_sha256}",
        f"! Joint {joint_spec.joint_kind}",
        f"! Workdir {workdir}",
        f"! Scratch {tmpdir}",
        "! Non-certified reference screening only",
        "FINISH",
        "/CLEAR,NOSTART",
        f"/FILNAME,{jobname},0",
        f"/TITLE,{jobname} engineering_release: false",
        *_parameters(m),
        *_solid_model(m),
        *_bolt_ring(m),
        *_components(m),
        "FINISH",
        "/SOLU",
        "ANTYPE,STATIC",
        "NLGEOM,OFF",
        "EQSLV,SPARSE",
        "OUTRES,ALL,ALL",
    ]
    for i, transfer in enumerate(steps, 1):
        lines.extend(_solution(transfer, i))
    lines.extend(["FINISH", "/POST1", "*CFOPEN,results_summary,txt", *_inventory(m)])
    for i in range(1, len(steps) + 1):
        lines.extend(_post(m, i))
    lines.extend(["*CFCLOS", "FINISH", "/EXIT,NOSAVE", ""])
    return "\n".join(lines)
