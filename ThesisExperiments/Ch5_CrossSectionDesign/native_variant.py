"""Ch5 CAD adapter. Load only in the isolated single-design SW process."""
from contextlib import contextmanager
import json
from pathlib import Path

from design_space_contract import native_trial, PORTAL_Y


@contextmanager
def _cad_function(module, name, replacement):
    """Scope the workstation library callback to this process and build."""
    previous = getattr(module, name)
    setattr(module, name, replacement)
    try:
        yield
    finally:
        setattr(module, name, previous)


def _new_pattern(sw, g, path, seeds, rail, axis, pitch, copies, direction):
    """Use the physical seed and check *all* repeated instances before saving."""
    se, warn = g.int_ref(), g.int_ref()
    doc = sw.OpenDoc6(str(path), 2, 65, "", se, warn)
    if doc is None or se.value or Path(g._get(doc, "GetPathName")).resolve() != path:
        raise RuntimeError("Not the requested truss")
    g.fully_resolve(doc)

    def members():
        return {str(g._get(c, "Name2")): c for c in doc.GetComponents(True) or ()}

    before = members()
    if axis == 0 and sum(k.startswith("7-方管50×50×5-1834-") and g._get(c, "GetSuppression") != 0
                         for k, c in before.items()) != 10:
        raise RuntimeError("Unexpected number of existing arm diagonals")
    for flip in (direction, not direction):
        parts = members()
        edge = g.find_axis_edge(parts[rail], axis)
        feature = g.add_linear_pattern(doc, [parts[k] for k in seeds], edge, abs(pitch)/1000, copies+1, flip)
        if feature is None:
            raise RuntimeError("Failed creating supplementary diagonal pattern")
        doc.ForceRebuild3(False)
        after = members()
        added = set(after)-set(before)
        expected = sorted((key.rsplit("-", 1)[0], g.pos_mm(parts[key])[axis]+k*pitch)
                          for k in range(1, copies+1) for key in seeds)
        actual = sorted((key.rsplit("-", 1)[0], g.pos_mm(after[key])[axis]) for key in added)
        print("PATTERN_CHECK", path.name, flip, expected, actual, flush=True)
        if (len(actual) == len(expected)
                and all(a == b and abs(x-y) < .01 for (a,x),(b,y) in zip(actual, expected))):
            report = g.real_audit(doc, "Additional diagonals")
            if (report["red_errors"] or report["yellow_warnings"]
                    or not doc.Save3(1, se, warn) or se.value):
                raise RuntimeError(("New diagonal pattern rebuild/save", report))
            sw.CloseDoc(str(g._get(doc, "GetTitle")))
            return dict(axis=axis, pitch_mm=pitch, seeds=seeds, added=sorted(added),
                        coordinates_mm=actual, audit=report)
        if not feature.Select2(False, 0) or not doc.Extension.DeleteSelection2(0):
            raise RuntimeError("Cannot undo trial pattern in fresh copy")
        doc.ForceRebuild3(False)
        if set(members()) != set(before):
            raise RuntimeError("Unexpected entities after trial pattern")
    raise RuntimeError("Cannot place additional diagonals")


def _six_bays(sw, g, dst):
    # The outermost alternating diagonals are 2100 mm from their inner
    # counterparts on EACH side. Three instances from one side overlap the
    # outboard bay on the opposite side and leave one centre bay empty.
    original = g.add_linear_pattern

    def single_centre(doc, seeds, edge, pitch, count, flip):
        if pitch == 2.1:
            if count != 3 or len(seeds) != 3:
                raise RuntimeError("Unexpected centre pattern seed")
            count = 2
        return original(doc, seeds, edge, pitch, count, flip)

    with _cad_function(g, "add_linear_pattern", single_centre):
        truss = g.update_truss1(sw, str(dst), 2)
    truss["opposite_diagonal"] = _new_pattern(
        sw, g, dst/"桁架1/桁架1-2分之1.SLDASM",
        ["7-方管50×50×5×1748-8", "7-方管50×50×5×1748-3", "21-方管50×50×5×1535-3"],
        "34-方管70×70×5×6575-1", 2, 2100., 1, True)
    return truss


@contextmanager
def _seed_end_frame(sw, g, dst, shift):
    """Seed the free P14/P25 orientations before solving the existing end mates.

    Reprofiling a long arm can put the free step support on the reverse
    solution. Preserve each component's width-dependent Z. No fixed pose or
    replacement of the support contact checks is permitted.
    """
    import semantic_end_restraints as end
    reference=json.loads((dst.parent/"diagonal_placement_reference.json").read_bytes())
    targets=list(g.TRUSS2_YLOCK_TARGETS)
    constrain=end.constrain
    frame=dst/"桁架2"/"桁架2(3-3).SLDASM"
    if frame.resolve()!=frame:
        raise ValueError("External truss path")
    def seed(doc,name,key):
        if Path(g._get(doc,"GetPathName")).resolve()!=frame:
            raise RuntimeError("Unexpected truss during end restraint")
        obj,=[c for c in doc.GetComponents(True) or () if g._get(c,"Name2")==name]
        if g._get(obj,"IsFixed") or not g._get(obj,"GetSuppression"):
            raise RuntimeError(("Unavailable end member",name))
        original=end.matrix(obj)
        matrix=original[:]
        matrix[:11]=reference[key][:11]
        matrix[9]-=shift/1000.
        end.set_matrix(obj,matrix)
        print("END_MATE_SEED",name,original[9:12],end.angle(original,reference[key]),
              end.matrix(obj)[9:12],end.angle(end.matrix(obj),reference[key]),flush=True)
        return obj

    # The four stair seeds are a coupled group. Moving P14 alone can give
    # the right X but a 131 degree flip. Freeze the relative starting poses
    # read from the saved N47b truss and keep each current width-dependent Z.
    from wave2_native import ROOT as prior_batch, digest
    source=prior_batch/"N47b/placement_evidence/stair_before.tsv"
    expected="961fbcbe417a99560ade656cf8fdd15e5ed5172785064689c6b7293dec898054"
    if digest(source)!=expected:
        raise RuntimeError("Wrong end-seat reference")
    group={}
    for line in source.read_text("utf16").splitlines():
        name,*fields=line.split("\t")
        if name.startswith(("13-","14-","17-","11-")) and name.endswith("-1"):
            group[name]=list(map(float,fields[3:15]))
    if len(group)!=4:
        raise RuntimeError("Missing stair seeds")

    def y_locks():
        for name,y in targets:
            if name.startswith("13-方管"):
                doc=sw.GetOpenDocumentByName(str(frame))
                if Path(g._get(doc,"GetPathName")).resolve()!=frame:
                    raise RuntimeError("Wrong assembly at initial stair placement")
                items={g._get(c,"Name2"):c for c in doc.GetComponents(True) or ()}
                for key,pose in group.items():
                    obj=items[key]
                    if g._get(obj,"IsFixed") or not g._get(obj,"GetSuppression"):
                        raise RuntimeError(("Unavailable stair seed",key))
                    initial=end.matrix(obj)
                    matrix=initial[:]
                    matrix[:11]=pose[:11]
                    matrix[9]+=(2440.-shift)/1000.
                    end.set_matrix(obj,matrix)
                    print("STAIR_SEED",key,end.angle(initial,pose),end.angle(end.matrix(obj),pose),flush=True)
            yield name,y

    def relative(doc,ref,dl2):
        if ref!=reference or abs(shift-dl2)>1.e-6:
            raise ValueError("Wrong end-frame reference")
        seed(doc,"25-方管50×50×5-615-1","step_support_matrix")
        result=constrain(doc,ref,dl2)
        bar,=[c for c in doc.GetComponents(True) or () if g._get(c,"Name2")=="14-方管50×50×5-1280-1"]
        x,y,_=g.pos_mm(bar)
        err=end.angle(end.matrix(bar),ref["step_crossbar_matrix"])
        result.update(crossbar_x_mm=x,crossbar_y_mm=y,crossbar_rotation_error_deg=err)
        expected=dict(targets)[g._get(bar,"Name2")]
        if abs(x-(ref["step_crossbar_matrix"][9]*1000-dl2))>.01 or abs(y-expected)>.01 or err>.1:
            raise RuntimeError(("Step crossbar did not follow end mates",x,y,err))
        return result

    with _cad_function(g,"TRUSS2_YLOCK_TARGETS",y_locks()), _cad_function(end,"constrain",relative):
        yield


def generate(sw, g, n1, n2, tag, *, chord_bht, web_t, col70_t, p16_mm=None,
             inner_delta_mm=0., arm_delta_mm=0., save_floating=False, study_design=None):
    """Retain the native cleanup, cope, stair, interference, BOM and reference checks."""
    from cleanup_duplicate_gussets import cleanup as gussets
    from cleanup_coincident_crossmember import cleanup as crossmember
    from portal_joint_copes import repair
    from stair_variant import layout
    import continuous_midspan
    from native_inner_bays import apply_continuous_midspan
    from functools import partial
    from design_contract import isolated_model

    native_trial(n1, n2, arm_delta_mm, inner_delta_mm, save_floating=save_floating)
    dst = Path(g.MODELS_ROOT)/tag
    if dst.exists() or not isolated_model(dst) or (Path(g.EXPORTS_DIR)/(tag+"_audit.json")).exists():
        raise ValueError("Choose a fresh isolated target")
    dn1, dn2 = n1-4, n2-5
    stairs = layout(dn2, arm_delta_mm)
    g.copy_and_rebind(sw, str(dst))
    folder = dst/"placement_evidence"
    folder.mkdir(exist_ok=True)

    def record(file, value):
        with file.open("x", encoding="utf8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)

    if p16_mm is not None:
        record(folder/"platform_readback.json", g.set_platform_thickness(sw, str(dst), p16_mm))
    record(folder/"native_duplicate_cleanup.json", dict(gussets=gussets(sw, str(dst), folder),
                                                        crossmember=crossmember(sw, str(dst), folder)))
    repair(sw, str(dst), folder)
    parts = [(rel, [(d, shift*mult) for d, mult in dims])
             for family, shift in [(g.TRUSS1_PARTS, dn1*1050.), (g.TRUSS2_PARTS, dn2*1220.+arm_delta_mm)]
             if shift for rel, dims in family]
    if study_design and study_design.get("portal7_offset_mm"):
        # Raising the main chord moves P19 outward faster than its P2 seat.
        # Grow the free end only. All eight P19 footprints are measured again after saving.
        from end_flange import PART, DEPTH
        parts.append((str(PART),[(DEPTH,study_design["portal7_offset_mm"])]))
    dimensions = g.update_part_dims(sw, str(dst), parts)
    sections = g.apply_section_upgrades(sw, str(dst), chord_bht=chord_bht, web_t=web_t, col70_t=col70_t)
    record(dst/"section_readback.json", sections)
    t1 = _six_bays(sw, g, dst) if n1 == 6 else g.update_truss1(sw, str(dst), dn1)
    from contextlib import nullcontext
    seed = n2==7 and chord_bht[1]>PORTAL_Y
    with (_seed_end_frame(sw,g,dst,dn2*1220.+arm_delta_mm) if seed else nullcontext()):
        t2 = g.update_truss2(sw, str(dst), dn2, stairs["intervals"]-10, refit_stock=dn2 == 0,
                             arm_delta_mm=arm_delta_mm)
    if n2 == 7:
        # The older extension checked the first new diagonal against the last
        # station (-1007.8 mm). At two extra bays it discarded both trials.
        # Confirm the missing two members, then check each station from the seed.
        t2["second_face_pattern"] = _new_pattern(
            sw, g, dst/"桁架2/桁架2(3-3).SLDASM", ["7-方管50×50×5-1834-6"],
            "10-方管70×70×5-6375-1", 0, 1220., 2, False)
    if study_design and study_design.get("portal7_offset_mm"):
        from portal_interface import apply_portal
        apply_portal(sw,g,dst,study_design)
    if study_design and study_design.get("material_profile"):
        from native_mass import set_materials
        sw.CloseAllDocuments(True)
        set_materials(sw,g,dst,study_design)
    adapter = partial(apply_continuous_midspan,save_floating=save_floating)
    with _cad_function(continuous_midspan, "apply_continuous_midspan", adapter):
        return g.finish_top_assembly(sw, n1, n2, tag, True, chord_bht, web_t, col70_t, dimensions,
                                     sections, t1, t2, inner_delta_mm=inner_delta_mm)
