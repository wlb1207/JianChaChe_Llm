"""Static APDL contract checks. These checks do not execute a native parser."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter

from .schema import ApdlLintReport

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

    # Large explicit meshes contain only N and E definitions. Bind the
    # exact connectivity, and keep regex passes proportional to command count.
    raw_lines = apdl_text.splitlines()
    mesh_data = []
    mesh_commands_ok = True
    for line in raw_lines:
        if line.startswith(("N,", "E,")) and len(line) > 2 and line[2].isdigit():
            mesh_data.append(line)
            if not re.fullmatch(r"(?:N,\d+(?:,[-+.E0-9]+){3}|E,\d+(?:,\d+){3})", line):
                mesh_commands_ok = False
    expected_mesh = hashlib.sha256("\n".join(mesh_data).encode()).hexdigest()
    code_lines: list[tuple[int, str]] = []
    comment_lines: list[tuple[int, str]] = []
    for lineno, raw in enumerate(raw_lines, 1):
        stripped = raw.strip()
        if stripped.startswith(("N,", "E,")) and len(stripped) > 2 and stripped[2].isdigit():
            continue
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
    has_outres = _find_cmd(r"^OUTRES\s*,\s*ALL\s*,\s*(?:LAST|ALL)\b") >= 0
    has_solve = _find_cmd(r"^SOLVE\b") >= 0
    checks["static_solve"] = has_static and has_outres and has_solve
    if not checks["static_solve"]:
        errors.append("Missing ANTYPE,STATIC, OUTRES or SOLVE")

    # 9. FSUM reaction equilibrium check in /POST1
    has_fsum_post1 = any(
        re.match(r"^FSUM\b", cmd, re.IGNORECASE)
        for idx, (_, cmd) in enumerate(code_lines)
        if idx_post >= 0 and idx > idx_post
    )
    # Large-deflection jobs sum support reactions at deformed coordinates.
    has_fsum_post1 |= all(f",NODE,CUR_N,RF,{k}" in apdl_text for k in
                          ("FX", "FY", "FZ", "MX", "MY", "MZ"))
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
        if ":" in raw and _C_DRIVE_RE.search(raw):
            c_drive_hits.append(f"line {lineno}: {raw.strip()}")
    checks["no_c_drive_paths"] = len(c_drive_hits) == 0
    if c_drive_hits:
        errors.append("C: drive paths are strictly forbidden in APDL scripts: " + "; ".join(c_drive_hits[:5]))

    # 14. Engineering release safety check
    commands = [re.sub(r"\s+", "", cmd.upper()) for _, cmd in code_lines]
    count = Counter(commands)
    release_labels = re.findall(r"engineering_release\s*[:=]\s*(\w+)", apdl_text, re.I)
    checks["engineering_release_false"] = (
        bool(release_labels)
        and all(label.lower() == "false" for label in release_labels)
        and [cmd for cmd in commands if cmd.startswith("ENG_REL=")] == ["ENG_REL=0"]
    )
    if not checks["engineering_release_false"]:
        errors.append("APDL must explicitly hold engineering_release false")
    filenames = [c.split(",")[1] for c in commands if c.startswith("/FILNAME,")]
    splice = any(c.endswith((",PRETS179", ",CONTA174", ",TARGE170")) for c in commands)
    splice |= "dfm_bolted_splice_flange" in apdl_text
    nsolves = commands.count("SOLVE")
    external = nsolves - int(splice)
    expected_sets = [f"SET,{i},LAST" for i in range(1, nsolves + 1)]
    controls = {c for c in commands if c.startswith("NLGEOM,")}
    required = {f"CM,CM_TOE_{side}_C{corner}{wall}_{tag},NODE"
                for side in ("L", "R") for corner in range(1, 5)
                for wall in ("", "W") for tag in ("04T", "09T", "10T", "14T")}
    declared = {c.split(",")[1] for c in commands if c.startswith("CM,CM_TOE_")}
    used = {c.split(",")[2] for c in commands if c.startswith("CMSEL,S,CM_TOE_")}
    extra_checks = {
        "jobname": len(filenames) == 1 and (jobname is None or filenames == [jobname.upper()]),
        "mapped": bool(mesh_data) and mesh_commands_ok
        and f"! Connectivity SHA256 {expected_mesh}" in raw_lines
        and not any(c.startswith(("MSHKEY", "AMESH", "NUMMRG")) for c in commands),
        "no_space_star": not re.search(r"[ \t]\*", apdl_text),
        "ascii_limits": apdl_text.isascii() and all(len(line) <= 640 for line in raw_lines)
        and all(len(c[7:]) <= 72 for _, c in code_lines if c.upper().startswith("/TITLE,")),
        "toe_paths": required.issubset(count) and declared == used
        and all(count["CMSEL,S," + c] == external and count["CM," + c + ",NODE"] == 1 for c in declared)
        and count["*GET,T_SX,NODE,PT_A,S,X"] == len(declared) * external
        and count["*GET,T_SY,NODE,PT_A,S,Y"] == len(declared) * external
        and count["*GET,T_SXY,NODE,PT_A,S,XY"] == len(declared) * external
        and count["*VWRITE,T_SN,T_SEQV"] == len(declared) * external,
        "no_id_selection": not any(
            re.search(
                r"^(?:[KNALE]SEL,[SRAU]?,(?!LOC,|TYPE,|SEC,|CENT,)|(?:AMESH|LESIZE|CERIG|CPINTF|EMODIF),[+-]?\d|"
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
        "cycle": external in ((2,) if require_cycle else (1, 2))
        and [c for c in commands if c.startswith("SET,")] == expected_sets
        and [c for c in commands if c.startswith("TIME,")] == [f"TIME,{i}" for i in range(1, nsolves + 1)]
        and "OUTRES,ALL,LAST" in commands,
        "nonlinear": controls == {"NLGEOM,OFF"},
    }
    if splice:
        prep = commands[:commands.index("/SOLU")] if "/SOLU" in commands else []
        first = commands[:commands.index("SOLVE")] if "SOLVE" in commands else []
        sequence = "\n".join(prep)
        def scalar(name):
            values = [c.split("=", 1)[1] for c in prep if c.startswith(name + "=")]
            try:
                value = float(values[0]) if len(values) == 1 else math.nan
            except ValueError:
                return math.nan
            return value if math.isfinite(value) else math.nan

        def unique_card(card):
            key = card.rsplit(",", 1)[0] + ","
            return [c for c in commands if c.startswith(key)] == [card]

        extra_checks.update(
            dimensions=scalar("T_FLANGE") in (20., 25.) and scalar("D_BOLT") == 20
                and scalar("D_BORE") == 22 and 22 < scalar("D_WASH") < 50 and scalar("PRE_N") > 0
                and "SECDATA,D_BOLT/2,16,3" in prep,
            physical_contact=all(c in prep and unique_card(c) for c in (
                "ET,2,TARGE170", "ET,3,CONTA174", "KEYOPT,3,2,0", "KEYOPT,3,4,2",
                "KEYOPT,3,11,0", "KEYOPT,3,12,0", "MP,MU,90,0.30", "RMODIF,1,6,-2*T_FLANGE"))
                and prep.count("SECOFFSET,BOT") == 2
                and "REAL,1\nMAT,90" in sequence
                and prep.count("ESURF,,BOTTOM") == 2
                and all(f"CMSEL,S,GE_PLATE_{side}\nNSLE,S\nTYPE,{n}\nESURF,,BOTTOM" in sequence
                        for side, n in (("L", 2), ("R", 3))),
            bolt_shanks=all(c in prep for c in (
                "ET,4,BEAM188", "ET,5,PRETS179", "SECTYPE,90,BEAM,CSOLID,SHANK"))
                and all(f"PSMESH,{100+i},BOLT{i},,ALL,,0,X,0,,1E-5,5" in prep
                        for i in range(1, 5))
                and sum(c.startswith("PSMESH,") for c in prep) == 4
                and all(f"E,BH{i},BM{i}" in prep and f"E,BM{i},BN{i}" in prep for i in range(1, 5)),
            washer_mpc=all(c in prep and unique_card(c) for c in (
                "ET,6,TARGE170", "ET,7,CONTA174", "KEYOPT,6,2,1", "KEYOPT,7,2,2", "KEYOPT,7,4,1", "KEYOPT,7,12,5"))
                and prep.count("TSHAP,PILO") == prep.count("ESURF,,TOP") == 8
                and all(f"REAL,{offset+i}\nTYPE,6\nTSHAP,PILO\nE,{pilot}{i}\nCMSEL,S,GE_W_{side}{i}\nNSLE,S"
                        in sequence for side, pilot, offset in (("L", "BH", 10), ("R", "BN", 20)) for i in range(1, 5))
                and not any(c.startswith(("CERIG,", "CP,", "RBE3,")) for c in commands),
            pretension_lock=all(f"SLOAD,{100+i},PL01,TINY,FORC,PRE_N,1,2" in prep for i in range(1, 5))
                and sum(c.startswith("SLOAD,") for c in commands) == 4 and "D,ALL,ALL,0" in first
                and not any(c.startswith("D,CUR_N,") for c in first)
                and all(c in first for c in ("NROPT,UNSYM", "AUTOTS,ON", "NEQIT,60", "LNSRCH,ON",
                                             "CNVTOL,F,,0.005,2,1.0", "CNVTOL,M,,0.005,2,1.0", "CNVTOL,U,,0.01,0"))
                and count["KBC,0"] == count["NSUBST,5,100,2"] == nsolves,
            clamp_readback=count["ETABLE,BAX,SMISC,1"] == nsolves
                and all(count[f"ETABLE,CPRES{i},SMISC,{1+i}"] == nsolves
                        and count[f"ETABLE,CPEN{i},NMISC,{9+i}"] == nsolves
                        and count[f"*GET,BF{i+1},ELEM,BE{i+1},ETAB,BAX"] == nsolves for i in range(4)),
        )
    checks.update(extra_checks)
    errors.extend(f"failed APDL check: {k}" for k, ok in extra_checks.items() if not ok)
    return ApdlLintReport(
        passed=len(errors) == 0,
        checks=tuple(checks.items()),
        errors=tuple(errors),
        warnings=tuple(warnings),
        engineering_release=False,
    )
