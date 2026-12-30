"""SOLIDWORKS 2018 SP0 COM backend protocol, late-bound STA driver, and offline mock.

CRITICAL SAFETY CONTRACT:
- Importing this module NEVER imports ``win32com``/``pythoncom`` and NEVER launches
  ``SLDWORKS.exe``. COM initialization happens lazily ONLY inside
  ``SolidWorks2018ComBackend.ensure_session()``.
- All native saves (``.SLDPRT``/``.SLDASM``) and exports (``.STEP``) strictly enforce
  non-C-drive paths (defaulting to ``E:\\SolidWorks_CAD_Workspace``) and MMGS units.
- Every assembly build finishes with mandatory **close -> reopen -> readback** audit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
from contextlib import contextmanager, ExitStack
import threading
from typing import Any, Protocol, runtime_checkable

from .features import checked, get, inspect_part, material_database, model_part, null_dispatch, read_mass, ref
from .session import launch_private, lock_temp
from .schema import (
    cad_path,
    DEFAULT_EXPORTS_DIR,
    DEFAULT_MODELS_DIR,
    DEFAULT_WORKSPACE_ROOT,
    SW_VERSION_TARGET,
    UNITS_MMGS,
    SwAssemblyManifest,
    SwPartSpec,
    SwReadbackAudit,
    canonical_sha256,
    is_raw_sw_dimension_name,
    require_non_c_drive_path,
)

# ---------------------------------------------------------------------------
# Verified SOLIDWORKS 2018 SP0 (v26.100.5031) Enum Constants
# ---------------------------------------------------------------------------

SW_DOC_PART = 1
SW_DOC_ASSEMBLY = 2

SW_UNITS_LINEAR = 47
SW_UNITS_ANGULAR = 51
SW_UNIT_SYSTEM = 263
SW_UNIT_SYSTEM_MMGS = 5
SW_MM = 0
SW_DEGREES = 0

SW_DEFAULT_TEMPLATE_PART = 8
SW_DEFAULT_TEMPLATE_ASSEMBLY = 9

SW_SAVE_AS_CURRENT_VERSION = 0
SW_SAVE_AS_OPTIONS_SILENT = 1
SW_SAVE_AS_OPTIONS_COPY = 2
SW_OPEN_DOC_SILENT = 1
SW_OPEN_OVERRIDE_LIGHTWEIGHT = 64

SW_CUSTOM_INFO_TEXT = 30
SW_CUSTOM_PROP_DELETE_AND_ADD = 1

@runtime_checkable
class SolidWorksBackend(Protocol):
    """Abstract SOLIDWORKS backend contract implemented by real COM and offline mock."""

    def ensure_session(self) -> dict[str, Any]:
        """Connect to or verify backend session readiness."""
        ...

    def build_part(self, part: SwPartSpec, output_path: Path) -> dict[str, Any]:
        """Create/rebuild/save one ``.SLDPRT`` with MMGS units & semantic dimensions."""
        ...

    def create_assembly(self, manifest: SwAssemblyManifest, assembly_path: Path) -> dict[str, Any]:
        """Create/mate/rebuild/save ``.SLDASM`` with bound custom provenance properties."""
        ...

    def export_step(self, assembly_path: Path, step_path: Path) -> dict[str, Any]:
        """Export assembled ``.SLDASM`` to ``.STEP`` off C: drive."""
        ...

    def close_document(self, doc_path: Path) -> None:
        """Close the active/open document so readback must reload fresh from storage."""
        ...

    def reopen_and_readback(self, assembly_path: Path) -> dict[str, Any]:
        """Reopen saved ``.SLDASM`` fresh and read back units, components, bounds, mass, clash, properties."""
        ...


# ---------------------------------------------------------------------------
# Real Late-Bound SOLIDWORKS 2018 SP0 STA COM Backend (Never auto-initialized!)
# ---------------------------------------------------------------------------


class _OwnedSTA:
    """Bind all handles to one STA in the time-limited worker process."""

    def __init__(self):
        self._thread = None

    def start(self):
        import pythoncom
        if self._thread is not None:
            self.check()
            return
        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
        self._thread = threading.current_thread()

    def check(self):
        if threading.current_thread() is not self._thread:
            raise RuntimeError("All native calls must use the original STA")

    def stop(self):
        if self._thread is not None:
            import pythoncom
            self.check()
            pythoncom.CoUninitialize()
            self._thread = None


def _installed_version():
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall") as root:
        for index in range(winreg.QueryInfoKey(root)[0]):
            with winreg.OpenKey(root, winreg.EnumKey(root, index)) as key:
                try:
                    title = winreg.QueryValueEx(key, "DisplayName")[0]
                except FileNotFoundError:
                    continue
                if title == "SOLIDWORKS 2018 SP0":
                    return winreg.QueryValueEx(key, "DisplayVersion")[0]
    raise RuntimeError("Missing SOLIDWORKS 2018 SP0 registration")


def _template(sw, part):
    key, suffix = (SW_DEFAULT_TEMPLATE_PART, "prtdot") if part else (SW_DEFAULT_TEMPLATE_ASSEMBLY, "asmdot")
    pref = sw.GetUserPreferenceStringValue(key)
    if pref and Path(pref).suffix.lower() == "."+suffix and Path(pref).is_file():
        return str(pref)
    base = Path(r"D:\sw\SOLIDWORKS")
    for root in (Path(r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2018\templates"),
                 base / "templates", base / "lang/chinese-simplified", base / "lang/english"):
        if root.is_dir():
            found = sorted(root.rglob(f"*.{suffix}"))
            if found:
                return str(found[0])
    raise FileNotFoundError(f"No installed .{suffix} template, preference={pref!r}")


def _units(doc, set_mmgs=False):
    ext = get(doc, "Extension")
    keys = (SW_UNIT_SYSTEM, SW_UNITS_LINEAR, SW_UNITS_ANGULAR)
    if set_mmgs:
        ext.SetUserPreferenceInteger(SW_UNIT_SYSTEM, 0, SW_UNIT_SYSTEM_MMGS)
    values = tuple(int(ext.GetUserPreferenceInteger(k, 0)) for k in keys)
    if values != (SW_UNIT_SYSTEM_MMGS, SW_MM, SW_DEGREES):
        raise RuntimeError(f"MMGS verification failed for system/linear/angular={values}")
    return UNITS_MMGS


def _rebuild(doc):
    result = bool(doc.ForceRebuild3(False))
    audit = SolidWorks2018ComBackend._audit_feature_tree(doc)
    if not result or not audit["clean"]:
        raise RuntimeError(f"Rebuild of {get(doc,'GetTitle')} failed (ForceRebuild3={result}): {audit}")
    return audit


def _save(doc, path, copy=False):
    errors, warnings = ref(), ref()
    options = SW_SAVE_AS_OPTIONS_SILENT | (SW_SAVE_AS_OPTIONS_COPY if copy else 0)
    ext = get(doc, "Extension")
    ok = ext.SaveAs(str(path), SW_SAVE_AS_CURRENT_VERSION, options, null_dispatch(), errors, warnings)
    if not ok or errors.value or not path.is_file() or path.stat().st_size <= 0:
        raise RuntimeError(f"SaveAs failed {path}, ok={ok}, errors={errors.value}, warnings={warnings.value}")
    return {"ok": True, "path": str(path), "bytes": path.stat().st_size,
            "error_mask": errors.value, "warning_mask": warnings.value}


def _open(sw, path, kind):
    errors, warnings = ref(), ref()
    # Override automatic lightweight loading for complete part and interference readback.
    flags = SW_OPEN_DOC_SILENT | (SW_OPEN_OVERRIDE_LIGHTWEIGHT if kind == SW_DOC_ASSEMBLY else 0)
    doc = sw.OpenDoc6(str(path), kind, flags, "", errors, warnings)
    if doc is None or errors.value or Path(get(doc, "GetPathName")).resolve() != path:
        raise RuntimeError(f"OpenDoc6 failed for {path}, errors={errors.value}, warnings={warnings.value}")
    return doc, warnings.value


def _activate(sw, doc):
    errors = ref()
    title = str(get(doc, "GetTitle"))
    active = sw.ActivateDoc3(title, False, 1, errors)
    if active is None or errors.value or get(get(sw, "ActiveDoc"), "GetTitle") != title:
        raise RuntimeError(f"ActivateDoc3 failed {title}, error={errors.value}")
    return active


@contextmanager
def _bulk_insert(doc):
    fm, view = get(doc, "FeatureManager"), get(doc, "ActiveView")
    with ExitStack() as release:
        for obj, attr in ((fm, "EnableFeatureTree"), (fm, "EnableFeatureTreeWindow"),
                          (view, "EnableGraphicsUpdate")):
            old = getattr(obj, attr)
            release.callback(setattr, obj, attr, old)
            setattr(obj, attr, False)
        yield


def sw_transform(inst):
    t = inst.transform_4x4
    return [t[i][j] for j in range(3) for i in range(3)] + [
        t[i][3]/1000 for i in range(3)] + [1., 0., 0., 0.]


def _pose(comp, inst, fixed=None, *, owner_fixed=None):
    raw = tuple(get(get(comp, "Transform2"), "ArrayData"))
    if len(raw) != 16 or not all(map(math.isfinite, raw)):
        raise RuntimeError(f"Bad Transform2.ArrayData on {inst.instance_id}")
    target = sw_transform(inst)
    rotation = max(abs(raw[i]-target[i]) for i in (*range(9),12))
    drift = math.dist(raw[9:12], target[9:12])*1000
    fixed = inst.grounded if fixed is None else fixed
    observed = bool(get(comp, "IsFixed")) if owner_fixed is None else owner_fixed
    if rotation > 1e-7 or drift > .001 or observed != fixed:
        raise RuntimeError(f"Pose rejected {inst.instance_id}, read={raw}, target={target}, "
                           f"rotation={rotation}, translation={drift} mm, fixed={observed}")
    return raw, rotation, drift


def _body_bounds(comp, raw):
    """Read local body boxes and refine oblique extents with exact support points in world directions."""
    bodies = comp.GetBodies2(0)
    if not bodies or len(bodies) != 1:
        raise RuntimeError(f"Expected one solid on {get(comp,'Name2')}, found {len(bodies or ())}")
    body = bodies[0]
    box = get(body, "GetBodyBox")
    if not box or len(box) != 6 or not all(map(math.isfinite, box)):
        raise RuntimeError(f"Bad GetBodyBox on {get(comp,'Name2')}")
    lo, hi = [], []
    for j in range(3):
        direction = [raw[i*3+j] for i in range(3)]
        for sign, result in ((-1, lo), (1, hi)):
            out = [ref(5, 0.) for _ in range(3)]
            # IBody2::GetExtremePoint (DISPID 101). The 2018 type info advertises
            # doubles as inputs, so InvokeTypes attempts float(VARIANT) on BYREF outputs.
            checked(body._oleobj_.Invoke(101, 0, 1, True, *(sign*x for x in direction), *out),
                    "GetExtremePoint")
            point = [x.value for x in out]
            if any(not math.isfinite(x) or x < box[i]-1e-5 or x > box[3+i]+1e-5 for i,x in enumerate(point)):
                raise RuntimeError(f"Extreme point {point} inconsistent with body box {box}")
            result.append(1000*(sum(a*b for a,b in zip(direction, point)) + raw[9+j]))
    return (lo, hi)


def _interferences(doc):
    idm = checked(get(doc, "InterferenceDetectionManager"), "InterferenceDetectionManager")
    try:
        idm.TreatCoincidenceAsInterference = False
        idm.TreatSubAssembliesAsComponents = False
        idm.IgnoreHiddenBodies = False
        idm.ShowIgnoredInterferences = True
        idm.MakeInterferingPartsTransparent = False
        raw = get(idm, "GetInterferences")
        count = int(get(idm, "GetInterferenceCount"))
        entries = () if raw is None and count == 0 else raw
        if entries is None or count < 0 or count != len(entries):
            raise RuntimeError(f"Inconsistent interference array and count={count}")
        details = []
        for item in entries:
            volume = float(get(item, "Volume"))*1e9
            names = sorted(str(get(c, "Name2")) for c in get(item, "Components"))
            if not math.isfinite(volume) or volume < 0 or len(names) != 2:
                raise RuntimeError(f"Bad interference result {names}, {volume}")
            details.append({"pair": names, "volume_mm3": volume,
                            "possible": bool(get(item, "IsPossibleInterference")),
                            "ignored": bool(get(item, "Ignore"))})
        return sorted(details, key=lambda x: (x["pair"], x["volume_mm3"]))
    finally:
        get(idm, "Done")


class SolidWorks2018ComBackend:
    """Exclusive STA. The command-line supervisor owns the hard wall timeout."""

    def __init__(self, *, launch_if_closed=False, workspace_root=DEFAULT_WORKSPACE_ROOT,
                 timeout_s=120., log=None, screenshots=False):
        self.workspace_root = require_non_c_drive_path(workspace_root, "workspace_root")
        self._sta = _OwnedSTA()
        self._sw_app = self.process = self.manifest = None
        self._launch = launch_if_closed
        self.timeout_s = timeout_s
        self.log = log or (lambda event, **context: None)
        self.screenshots = screenshots
        self.details = {"parts": {}, "engineering_release": False}
        self._open_titles = {}
        self._material_search = None
        self._temporary_folders = {}

    @property
    def sw(self):
        self._sta.check()
        return checked(self._sw_app, "private session")

    def ensure_session(self):
        if self._sw_app is None:
            if not self._launch:
                raise RuntimeError("Use launch_if_closed=True in the isolated verification worker")
            lock_temp()
            self._sta.start()
            self.process, self._sw_app = launch_private(self.log)
            sw = self.sw
            revision = str(get(sw, "RevisionNumber"))
            base, current = ref(8, ""), ref(8, "")
            sw.GetBuildNumbers(base, current)
            version = _installed_version()
            self.log("version", revision=revision, base=base.value, current=current.value, version=version)
            if revision != "26.0.0" or base.value != "sw2018_SP0" or version != "26.100.5031":
                raise RuntimeError(f"Unexpected COM version {revision}, build {current.value}")
            sw.CommandInProgress = True
            sw.Visible = False
            scratch = lock_temp()
            # Native backup and recovery directories are independent of TEMP.
            for index, label in ((11,"backup"),(53,"recovery")):
                folder = scratch/label
                folder.mkdir(exist_ok=True)
                if folder.resolve()!=folder:
                    raise RuntimeError("Native temporary directory redirected")
                prior = sw.GetUserPreferenceStringValue(index) or ""
                if Path(prior).resolve() != folder:
                    self._temporary_folders[index] = prior
                    sw.SetUserPreferenceStringValue(index,str(folder))
                    actual_folder = sw.GetUserPreferenceStringValue(index)
                    if not actual_folder or Path(actual_folder).resolve()!=folder:
                        raise RuntimeError("Failed to isolate native "+label+" directory")
                self.log("session_scratch", role=label, path=str(folder))
            self.templates = {kind: _template(sw, kind == SW_DOC_PART) for kind in (1, 2)}
            self.details["session"] = {"ok": True, "revision": revision, "build": current.value,
                                       "base": base.value, "display_version": version, "pid": self.process.pid,
                                       "templates": {str(k): Path(p).name for k,p in self.templates.items()}}
            self.log("connected", **self.details["session"])
        return self.details["session"]

    def shutdown(self):
        try:
            if self._sw_app is not None:
                sw = self.sw
                try:
                    self.log("closing_session", documents=get(sw,"GetDocumentCount"))
                    sw.CloseAllDocuments(True)
                finally:
                    try:
                        failures = []
                        for index, previous in self._temporary_folders.items():
                            sw.SetUserPreferenceStringValue(index, previous)
                            if (sw.GetUserPreferenceStringValue(index) or "") != previous:
                                failures.append(index)
                        self._temporary_folders.clear()
                        if self._material_search is not None:
                            sw.SetUserPreferenceStringValue(28, self._material_search)
                            if sw.GetUserPreferenceStringValue(28) != self._material_search:
                                raise RuntimeError("Failed to restore material search folders")
                            self.log("material_search_restored")
                        sw.CommandInProgress = False
                        if failures:
                            raise RuntimeError(f"Failed to restore native temporary settings {failures}")
                    finally:
                        get(sw, "ExitApp")
                        self._sw_app = None
                        del sw
        finally:
            self._sta.stop()
            if self.process is not None:
                self.log("exit_requested", pid=self.process.pid)

    @staticmethod
    def _audit_feature_tree(doc):
        errors, warnings = [], []
        scanned = 0
        def visit(node, child=False):
            nonlocal scanned
            while node is not None:
                warning = ref(11, False)
                result = node.GetErrorCode2(warning)
                code, yellow = ((int(result[0]), bool(result[1])) if isinstance(result, tuple)
                                else (int(result), bool(warning.value)))
                scanned += 1
                if code or yellow:
                    (warnings if yellow else errors).append({"feature": str(get(node,"Name")), "code": code})
                if not child:
                    visit(get(node, "GetFirstSubFeature"), True)
                node = get(node, "GetNextSubFeature" if child else "GetNextFeature")
        visit(get(doc, "FirstFeature"))
        if not scanned:
            raise RuntimeError("No features were scanned")
        return dict(error_count=len(errors), warning_count=len(warnings), scanned=scanned,
                    errors=errors, warnings=warnings, clean=not errors and not warnings)

    @staticmethod
    def _set_custom_properties(doc, props):
        if props.get("engineering_release") != "false":
            raise ValueError("engineering_release must remain false")
        cpm = get(doc, "Extension").CustomPropertyManager("")
        for key, value in props.items():
            code = cpm.Add3(key, SW_CUSTOM_INFO_TEXT, str(value), SW_CUSTOM_PROP_DELETE_AND_ADD)
            if code != 0:
                raise RuntimeError(f"Add3 failed for {key}, code={code}")

    def _read_custom_properties(self, doc, keys):
        import pythoncom
        cpm = get(doc, "Extension").CustomPropertyManager("")
        out = {}
        for key in keys:
            raw, resolved, valid = ref(8, ""), ref(8, ""), ref(11, False)
            value = None
            try:
                result = cpm.Get5(key, False, raw, resolved, valid)
                value = (result[2] or result[1]) if isinstance(result, tuple) else resolved.value or raw.value
            except (pythoncom.com_error, AttributeError, TypeError) as exc:
                self.log("property_fallback", key=key, error=str(exc))
            if not value:
                value = doc.GetCustomInfoValue("", key)
            if value:
                out[key] = str(value)
        return out

    def build_part(self, part, output_path):
        sw = self.sw
        target = cad_path(output_path, DEFAULT_MODELS_DIR, ".SLDPRT")
        if target.exists():
            raise FileExistsError(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        root = target.parent.parent
        database = material_database(root.parent if root.name == "subassemblies" else root)
        self.register_material(database)
        self.log("build_part", index=len(self.details["parts"])+1, part=part.part_key)
        doc = checked(sw.NewDocument(self.templates[SW_DOC_PART], 0, 0., 0.), "new part")
        try:
            _units(doc, True)
            model_part(sw, doc, part, database, self.log)
            self._set_custom_properties(doc,part.custom_properties_map())
            self.log("part_rebuild", part=part.part_key)
            audit = _rebuild(doc)
            physical = inspect_part(doc, part)
            self.log("part_save", part=part.part_key, mass_kg=physical["mass_kg"])
            saved = _save(doc, target)
            self.details["parts"][part.part_key] = dict(physical, rebuild=audit, save=saved)
            return saved
        finally:
            sw.CloseDoc(str(get(doc, "GetTitle")))

    def register_material(self, database):
        sw = self.sw
        if self._material_search is None:
            self._material_search = sw.GetUserPreferenceStringValue(28) or ""
            folders = [str(database.parent), self._material_search]
            sw.SetUserPreferenceStringValue(28, ";".join(filter(None, folders)))
            available = [Path(p).resolve() for p in get(sw, "GetMaterialDatabases") or ()]
            self.log("material_registered", found=database in available, count=len(available))
            if database not in available:
                raise RuntimeError("Generated material library not found by GetMaterialDatabases")

    def create_assembly(self, manifest, assembly_path):
        _check_single_document(manifest)
        import pythoncom
        from win32com.client import VARIANT

        target = cad_path(assembly_path, DEFAULT_MODELS_DIR, ".SLDASM")
        if target.exists():
            raise FileExistsError(target)
        self.manifest = manifest
        sw = self.sw
        paths = {p.part_key: cad_path(p.part_path, DEFAULT_MODELS_DIR, ".SLDPRT") for p in manifest.parts}
        self.log("new_assembly", instances=len(manifest.instances))
        doc = checked(sw.NewDocument(self.templates[SW_DOC_ASSEMBLY], 0, 0., 0.), "new assembly")
        _units(doc, True)
        math_util = checked(get(sw, "GetMathUtility"), "math utility")
        # A VARIANT can be omitted by IDispatch. Force METHOD to avoid an implicit
        # zero-argument property get followed by a call to the transform's default member.
        math_util._FlagAsMethod("CreateTransform")
        opened = []
        max_rotation = max_translation = 0.
        self.details["part_open_warning_masks"] = {}
        try:
            sw.DocumentVisible(False, SW_DOC_PART)
            for key, path in paths.items():
                pdoc, warnings = _open(sw, path, SW_DOC_PART)
                opened.append(get(pdoc, "GetTitle"))
                if warnings:
                    self.details["part_open_warning_masks"][key] = warnings
                del pdoc
            _activate(sw, doc)
            self.log("insert", preloaded=len(opened))
            from . import mates
            inserted, records = {}, []
            with _bulk_insert(doc):
                for i, inst in enumerate(manifest.instances):
                    if i % 50 == 0:
                        self.log("position", index=i, instance=inst.instance_id)
                    sw_arr = sw_transform(inst)
                    comp = checked(doc.AddComponent5(str(paths[inst.part_key]), 0, "", False, "",
                                                     *sw_arr[9:12]), f"AddComponent5 {inst.instance_id}")
                    if i == 0 or get(comp, "IsFixed"):
                        checked(comp.Select4(False, null_dispatch(), False), "select auto-fixed component")
                        get(doc, "UnfixComponent")
                        doc.ClearSelection2(True)
                    xf = math_util.CreateTransform(VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, sw_arr))
                    comp.Transform2 = checked(xf, "CreateTransform")
                    if inst.group.startswith(("10_","11_")):
                        comp.ExcludeFromBOM = True
                    if inst.grounded:
                        checked(comp.Select4(False, null_dispatch(), False), "select datum component")
                        get(doc, "FixComponent")
                        doc.ClearSelection2(True)
                    inserted[inst.instance_id] = comp
                    _, rotation, translation = _pose(comp, inst)
                    max_rotation, max_translation = max(rotation, max_rotation), max(translation, max_translation)
                    if get(comp, "Name2") != inst.component_name:
                        raise RuntimeError(f"Component mapping {get(comp,'Name2')} != {inst.component_name}")
                for inst in manifest.instances:
                    datum = inst.mate_parent_id or manifest.datum_anchor_id
                    if not inst.grounded:
                        key = inst.instance_id
                        records.append(mates.lock(doc, inserted[datum], inserted[key], datum, key))
            self.details["add_mate5"] = records
            self.details["placement"] = {"count": len(manifest.instances), "max_rotation_delta": max_rotation,
                                         "max_translation_mm": max_translation}
            self._set_custom_properties(doc, manifest.custom_properties_map())
            self.log("assembly_rebuild")
            self.details["assembly_rebuild"] = _rebuild(doc)
            get(doc, "ViewZoomtofit2")
            self.log("assembly_save")
            saved = _save(doc, target)
            self._open_titles[str(target)] = str(get(doc, "GetTitle"))
            self.details["assembly_save"] = saved
            return saved
        finally:
            try:
                for title in reversed(opened):
                    sw.CloseDoc(title)
            finally:
                sw.DocumentVisible(True, SW_DOC_PART)

    def export_step(self, assembly_path, step_path):
        src = cad_path(assembly_path, DEFAULT_MODELS_DIR, ".SLDASM")
        dst = cad_path(step_path, DEFAULT_EXPORTS_DIR, ".STEP")
        if dst.exists():
            raise FileExistsError(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        doc = checked(get(self.sw, "ActiveDoc"), "STEP requires active assembly")
        if Path(get(doc, "GetPathName")).resolve() != src or get(doc, "GetType") != SW_DOC_ASSEMBLY:
            raise RuntimeError(f"Wrong ActiveDoc before STEP export: expected {src}")
        self.log("export_step")
        doc.ClearSelection2(True)
        saved = _save(doc, dst, copy=True)
        with dst.open("rb") as fh:
            if b"ISO-10303-21;" not in fh.read(128):
                raise RuntimeError("Invalid STEP header")
            fh.seek(max(0, saved["bytes"]-256))
            if b"END-ISO-10303-21;" not in fh.read():
                raise RuntimeError("Incomplete STEP file")
        self.details["step"] = saved
        return saved

    def close_document(self, doc_path):
        target = cad_path(doc_path, DEFAULT_MODELS_DIR, ".SLDASM")
        self.log("close_assembly")
        self.sw.CloseDoc(self._open_titles.pop(str(target), target.name))
        if get(self.sw, "GetDocumentCount") != 0:
            self.sw.CloseAllDocuments(True)
        if get(self.sw, "GetDocumentCount") != 0 or self.sw.GetOpenDocumentByName(str(target)) is not None:
            raise RuntimeError("Close before readback did not release all documents")

    def reopen_and_readback(self, assembly_path):
        target = cad_path(assembly_path, DEFAULT_MODELS_DIR, ".SLDASM")
        sw = self.sw
        if get(sw, "GetDocumentCount") != 0:
            raise RuntimeError("Reopen attempted with cached documents")
        self.log("reopen")
        opened, warnings = _open(sw, target, SW_DOC_ASSEMBLY)
        doc = _activate(sw, opened)
        self._open_titles[str(target)] = str(get(doc, "GetTitle"))
        self.details["reopen_warning_mask"] = warnings
        self.log("reopened_rebuild", warning_mask=warnings)
        units = _units(doc)
        audit = _rebuild(doc)
        self.details["reopen_rebuild"] = audit
        manifest = self.manifest
        props = self._read_custom_properties(doc, tuple(manifest.custom_properties_map()))
        physical = read_mass(doc)
        self.log("assembly_mass", **physical)
        self.details.update(assembly_physical=physical, properties=props)
        expected = {inst.component_name: inst for inst in manifest.instances}
        parts = {p.part_key: p for p in manifest.parts}
        seen = set()
        names, boxes = [], []
        from .mates import actual_mates, FULLY_CONSTRAINED
        self.details["mate_features"] = actual_mates(doc, self.details["add_mate5"],
                                                   {i.instance_id:i.component_name for i in manifest.instances})
        fixed_instances = 0
        max_rotation = max_translation = max_extent = 0.
        for i, comp in enumerate(get_checked_components(doc)):
            if i % 100 == 0:
                self.log("readback_components", index=i)
            name = str(get(comp, "Name2"))
            inst = expected[name]
            names.append(name)
            part = parts[inst.part_key]
            if bool(get(comp,"ExcludeFromBOM")) != part.bom_exclude:
                raise RuntimeError("BOM exclusion drift "+name)
            if Path(get(comp, "GetPathName")).resolve() != Path(part.part_path).resolve():
                raise RuntimeError(f"External reference drift {name}")
            raw, rotation, translation = _pose(comp, inst)
            fixed_instances += int(bool(get(comp, "IsFixed")))
            if int(get(comp, "GetConstrainedStatus")) != FULLY_CONSTRAINED:
                raise RuntimeError("Unresolved component "+name)
            max_rotation, max_translation = max(max_rotation, rotation), max(max_translation, translation)
            box = _body_bounds(comp, raw)
            boxes.append(box)
            extent = _max_bounds_drift(inst.world_bounds_mm, box)
            max_extent = max(max_extent, extent)
            if extent > .05:
                raise RuntimeError(f"Component bounds drift {name}: {extent} mm, {box} vs {inst.world_bounds_mm}")
            if part.part_key not in seen:
                pdoc = checked(get(comp, "GetModelDoc2"), f"loaded part {name}")
                _units(pdoc)
                expected_props = part.custom_properties_map()
                if self._read_custom_properties(pdoc,tuple(expected_props)) != expected_props:
                    raise RuntimeError("Part manufacturing properties changed "+name)
                self.details["parts"][part.part_key]["reopened"] = inspect_part(pdoc, part)
                seen.add(part.part_key)
        self.details["readback"] = dict(unique_parts=len(seen), fixed_instances=fixed_instances,
                                         max_rotation_delta=max_rotation, max_translation_mm=max_translation,
                                         max_instance_extent_drift_mm=max_extent)
        lo = tuple(min(box[0][j] for box in boxes) for j in range(3))
        hi = tuple(max(box[1][j] for box in boxes) for j in range(3))
        self.log("interference_detection", components=len(names))
        doc.ClearSelection2(True)
        hits = _interferences(doc)
        volume = math.fsum(hit["volume_mm3"] for hit in hits)
        self.details["interferences"] = hits
        self.log("interference_result", count=len(hits), total_mm3=volume)
        if self.screenshots:
            from .views import capture_views
            self.log("screenshots")
            self.details["views"] = capture_views(sw, doc, manifest, self.log)
        return dict(reopened_from_disk=True, units=units, rebuild_passed=audit["clean"],
                    rebuild_error_count=audit["error_count"], rebuild_warning_count=audit["warning_count"],
                    component_count=len(names), component_names=names, bounding_box_mm=(lo,hi),
                    mass_kg=physical["mass_kg"], interference_volume_mm3=volume,
                    interference_pairs=[h["pair"] for h in hits], custom_properties=props)


def get_checked_components(doc):
    comps = doc.GetComponents(False)
    if not comps:
        raise RuntimeError("No resolved components on readback")
    return comps


# ---------------------------------------------------------------------------
# Pure In-Memory Offline Test Double (MockSolidWorksBackend)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MockFaultConfig:
    """Fault-injection controls for deterministic offline testing of all failure gates."""

    inject_part_rebuild_error: bool = False
    rebuild_error_part_key: str | None = None
    inject_assembly_rebuild_error: bool = False
    inject_rebuild_warning_count: int = 0
    inject_interference_mm3: float = 0.0
    inject_interference_pairs: tuple[tuple[str, str], ...] = ()
    inject_mass_drift_ratio: float = 0.0
    inject_bounds_drift_mm: float = 0.0
    inject_property_overrides: dict[str, str] = field(default_factory=dict)
    inject_dropped_component: str | None = None
    inject_wrong_units: str | None = None
    inject_step_export_failure: bool = False


class MockSolidWorksBackend:
    """Pure in-memory SOLIDWORKS 2018 test double — zero COM calls, zero disk clutter.

    Faithfully simulates part creation, semantic dimension validation, assembly
    mating, ForceRebuild3 error detection + automatic rollback, virtual disk save,
    mandatory close, and fresh reopen readback with optional fault injection.
    """

    def __init__(
        self,
        faults: MockFaultConfig | None = None,
        *,
        workspace_root: str | Path = DEFAULT_WORKSPACE_ROOT,
    ) -> None:
        self.faults = faults or MockFaultConfig()
        self.workspace_root = require_non_c_drive_path(workspace_root, label="workspace_root")
        self.session_started = False
        self.virtual_disk: dict[str, dict[str, Any]] = {}
        self.open_documents: set[str] = set()
        self.lifecycle_log: list[str] = []
        self.rollback_history: list[dict[str, Any]] = []

    def ensure_session(self) -> dict[str, Any]:
        self.session_started = True
        self.lifecycle_log.append("ensure_session")
        return {
            "ok": True,
            "backend": "MockSolidWorksBackend",
            "revision": f"{SW_VERSION_TARGET} (offline-mock)",
            "units": UNITS_MMGS,
            "workspace_root": str(self.workspace_root),
        }

    def build_part(self, part: SwPartSpec, output_path: Path) -> dict[str, Any]:
        target = require_non_c_drive_path(output_path, label="part_output_path")
        key = str(target)
        # Validate semantic dimension names strictly even in mock mode.
        for dim_name, _, _ in part.semantic_dimensions:
            if is_raw_sw_dimension_name(dim_name):
                raise ValueError(f"MockSolidWorksBackend rejected raw dimension name: {dim_name!r}")

        prior_snapshot = self.virtual_disk.get(key)
        should_fail = self.faults.inject_part_rebuild_error or (
            self.faults.rebuild_error_part_key is not None and part.part_key == self.faults.rebuild_error_part_key
        )
        if should_fail:
            # Rollback: restore prior clean disk snapshot (or leave unsaved if new).
            if prior_snapshot is None:
                self.virtual_disk.pop(key, None)
            else:
                self.virtual_disk[key] = prior_snapshot
            self.rollback_history.append(
                {"target": key, "kind": "part", "part_key": part.part_key, "restored_prior": prior_snapshot is not None}
            )
            self.lifecycle_log.append(f"build_part_rollback:{part.part_key}")
            return {
                "ok": False,
                "part_key": part.part_key,
                "path": key,
                "units": UNITS_MMGS,
                "rebuild_passed": False,
                "rebuild_error_count": 1,
                "rebuild_warning_count": self.faults.inject_rebuild_warning_count,
                "rollback_triggered": True,
                "reason": f"Injected part rebuild error on {part.part_key}; rolled back cleanly.",
            }

        self.virtual_disk[key] = {
            "doc_type": "PART",
            "part_key": part.part_key,
            "part_sha256": part.part_sha256,
            "units": UNITS_MMGS,
            "unit_mass_kg": part.unit_mass_kg,
            "volume_mm3": part.volume_mm3,
            "material_grade": part.material_grade,
            "semantic_dimensions": list(part.semantic_dimensions),
            "custom_properties": part.custom_properties_map(),
            "engineering_release": False,
        }
        self.lifecycle_log.append(f"build_part:{part.part_key}")
        return {
            "ok": True,
            "part_key": part.part_key,
            "path": key,
            "units": UNITS_MMGS,
            "rebuild_passed": True,
            "rebuild_error_count": 0,
            "rebuild_warning_count": 0,
            "rollback_triggered": False,
        }

    def create_assembly(self, manifest: SwAssemblyManifest, assembly_path: Path) -> dict[str, Any]:
        target = require_non_c_drive_path(assembly_path, label="assembly_path")
        key = str(target)
        prior_snapshot = self.virtual_disk.get(key)

        # Verify all referenced part templates were built onto virtual disk.
        for part in manifest.parts:
            if str(require_non_c_drive_path(part.part_path, label="part_path")) not in self.virtual_disk:
                raise RuntimeError(f"Missing built part template on virtual disk: {part.part_path}")
            if self.virtual_disk[str(Path(part.part_path))]["custom_properties"] != part.custom_properties_map():
                raise RuntimeError("Part manufacturing properties changed "+part.part_key)

        # Verify mate graph integrity against placed assembly instances.
        inst_ids = {inst.instance_id for inst in manifest.instances}
        has_fix = False
        for mate in manifest.mates:
            if mate.component_a not in inst_ids:
                raise ValueError(f"Mate {mate.mate_id} references unknown component_a {mate.component_a!r}")
            if mate.mate_type == "Fix":
                has_fix = True
            elif mate.component_b not in inst_ids:
                raise ValueError(f"Mate {mate.mate_id} references unknown component_b {mate.component_b!r}")
        if not has_fix:
            raise ValueError("Assembly manifest lacks a Fix grounding mate")

        warn_count = int(self.faults.inject_rebuild_warning_count)
        if self.faults.inject_assembly_rebuild_error or warn_count > 0:
            if prior_snapshot is None:
                self.virtual_disk.pop(key, None)
            else:
                self.virtual_disk[key] = prior_snapshot
            self.rollback_history.append(
                {
                    "target": key,
                    "kind": "assembly",
                    "design_id": manifest.design_id,
                    "restored_prior": prior_snapshot is not None,
                    "errors": 1 if self.faults.inject_assembly_rebuild_error else 0,
                    "warnings": warn_count,
                }
            )
            self.lifecycle_log.append(f"create_assembly_rollback:{manifest.design_id}")
            return {
                "ok": False,
                "assembly_path": key,
                "units": UNITS_MMGS,
                "rebuild_passed": False,
                "rebuild_error_count": 1 if self.faults.inject_assembly_rebuild_error else 0,
                "rebuild_warning_count": warn_count,
                "rollback_triggered": True,
                "reason": "Assembly ForceRebuild3 detected red/yellow issues; rolled back cleanly.",
            }

        part_mass = {p.part_key: p.unit_mass_kg for p in manifest.parts}
        total_mass = sum(part_mass[inst.part_key] for inst in manifest.instances)

        self.virtual_disk[key] = {
            "doc_type": "ASSEMBLY",
            "design_id": manifest.design_id,
            "units": UNITS_MMGS,
            "component_names": sorted(inst.component_name for inst in manifest.instances),
            "mate_count": len(manifest.mates),
            "bounding_box_mm": manifest.expected_bounds_mm,
            "mass_kg": round(total_mass, 6),
            "custom_properties": dict(manifest.custom_properties_map()),
            "engineering_release": False,
        }
        self.open_documents.add(key)
        self.lifecycle_log.append(f"create_assembly:{manifest.design_id}")
        return {
            "ok": True,
            "assembly_path": key,
            "units": UNITS_MMGS,
            "rebuild_passed": True,
            "rebuild_error_count": 0,
            "rebuild_warning_count": 0,
            "rollback_triggered": False,
        }

    def export_step(self, assembly_path: Path, step_path: Path) -> dict[str, Any]:
        src = require_non_c_drive_path(assembly_path, label="assembly_path")
        dst = require_non_c_drive_path(step_path, label="step_path")
        if str(src) not in self.virtual_disk:
            raise RuntimeError(f"Cannot export STEP: assembly not saved at {src}")
        if self.faults.inject_step_export_failure:
            self.lifecycle_log.append(f"export_step_failed:{dst.name}")
            return {"ok": False, "step_path": str(dst), "reason": "Injected STEP export failure"}
        self.virtual_disk[str(dst)] = {
            "doc_type": "STEP",
            "source_assembly": str(src),
            "engineering_release": False,
        }
        self.lifecycle_log.append(f"export_step:{dst.name}")
        return {"ok": True, "step_path": str(dst)}

    def close_document(self, doc_path: Path) -> None:
        key = str(require_non_c_drive_path(doc_path, label="doc_path"))
        self.open_documents.discard(key)
        self.lifecycle_log.append(f"close_document:{Path(key).name}")

    def reopen_and_readback(self, assembly_path: Path) -> dict[str, Any]:
        key = str(require_non_c_drive_path(assembly_path, label="assembly_path"))
        if key in self.open_documents:
            raise RuntimeError("Mandatory close-before-reopen violated: assembly was still open")
        stored = self.virtual_disk.get(key)
        if stored is None:
            raise FileNotFoundError(f"Saved assembly not found on virtual disk: {key}")

        self.open_documents.add(key)
        self.lifecycle_log.append(f"reopen_and_readback:{Path(key).name}")

        comp_names = list(stored["component_names"])
        if self.faults.inject_dropped_component:
            comp_names = [c for c in comp_names if c != self.faults.inject_dropped_component]

        lo, hi = stored["bounding_box_mm"]
        drift = float(self.faults.inject_bounds_drift_mm)
        if drift != 0.0:
            hi = (round(hi[0] + drift, 6), hi[1], hi[2])

        mass_kg = round(float(stored["mass_kg"]) * (1.0 + float(self.faults.inject_mass_drift_ratio)), 6)
        props = dict(stored["custom_properties"])
        props.update(self.faults.inject_property_overrides)

        inter_vol = max(0.0, float(self.faults.inject_interference_mm3))
        inter_pairs = list(self.faults.inject_interference_pairs)
        if inter_vol > 0.0 and not inter_pairs and len(comp_names) >= 2:
            inter_pairs = [(comp_names[0], comp_names[1])]

        units = self.faults.inject_wrong_units or str(stored["units"])
        return {
            "reopened_from_disk": True,
            "units": units,
            "rebuild_passed": True,
            "rebuild_error_count": 0,
            "rebuild_warning_count": 0,
            "component_count": len(comp_names),
            "component_names": sorted(comp_names),
            "bounding_box_mm": (lo, hi),
            "mass_kg": mass_kg,
            "interference_volume_mm3": round(inter_vol, 6),
            "interference_pairs": sorted(inter_pairs),
            "custom_properties": props,
        }


# ---------------------------------------------------------------------------
# End-to-End Orchestrator: Build -> Save -> Close -> Reopen -> Readback Audit
# ---------------------------------------------------------------------------


def _max_bounds_drift(
    expected: tuple[tuple[float, float, float], tuple[float, float, float]],
    actual: tuple[tuple[float, float, float], tuple[float, float, float]],
) -> float:
    return max(
        abs(float(expected[side][axis]) - float(actual[side][axis]))
        for side in (0, 1)
        for axis in range(3)
    )


def _make_sealed_audit(**kwargs: Any) -> SwReadbackAudit:
    payload = dict(kwargs)
    payload["engineering_release"] = False
    payload.setdefault("observations", None)
    audit_sha256 = canonical_sha256(payload)
    return SwReadbackAudit(audit_sha256=audit_sha256, **payload)


def _check_single_document(manifest):
    """The legacy single-document driver cannot represent R1 transport modules."""
    if manifest.preflight_summary.get("source_details", {}).get("transport"):
        raise ValueError("R1 transport vehicle requires the hierarchical R2 campaign "
                         "(run_m4_cad_sw_verify.py --run)")


def build_and_audit_assembly(
    manifest: SwAssemblyManifest,
    backend: SolidWorksBackend,
    out_dir: str | Path | None = None,
    *,
    mass_tolerance_rel: float = 0.01,
    bounds_tolerance_mm: float = 1.0,
    write_manifest_files: bool = False,
) -> SwReadbackAudit:
    """Build all parts & assembly, export STEP, close, reopen fresh, and produce ``SwReadbackAudit``."""
    if manifest.engineering_release is not False:
        raise ValueError("Refused to build manifest with engineering_release != False")
    if manifest.units != UNITS_MMGS:
        raise ValueError(f"Refused to build non-MMGS manifest: {manifest.units!r}")
    if isinstance(backend, SolidWorks2018ComBackend):
        _check_single_document(manifest)
    if write_manifest_files:
        from .compiler import serialize_manifest

    if out_dir is not None:
        base_out = require_non_c_drive_path(out_dir, label="out_dir")
        assembly_path = require_non_c_drive_path(base_out / "models" / f"{manifest.design_id}.SLDASM", label="assembly_path")
        step_path = require_non_c_drive_path(base_out / "exports" / f"{manifest.design_id}.STEP", label="step_path")
        if write_manifest_files:
            serialize_manifest(manifest, base_out)
    else:
        assembly_path = require_non_c_drive_path(manifest.assembly_file, label="assembly_path")
        step_path = require_non_c_drive_path(manifest.step_export_file, label="step_path")
        if write_manifest_files:
            serialize_manifest(manifest, assembly_path.parent)

    expected_props = manifest.custom_properties_map()
    expected_comp_names = sorted(inst.component_name for inst in manifest.instances)
    expected_count = len(expected_comp_names)

    def failed_build(record, reason):
        # Return only readings the backend actually collected before a failed save.
        # In particular, an unattempted interference measurement is unknown.
        checks = dict(units_mmgs=record.get("units") == UNITS_MMGS, rebuild_clean=False,
                      reopened=False, component_count_match=False, component_names_match=False,
                      bounds_within_tol=False, mass_within_tol=False, zero_interference=False,
                      properties_match=False, step_exported=False, non_c_drive_paths=True,
                      engineering_release_false=manifest.engineering_release is False)
        return _make_sealed_audit(
            design_id=manifest.design_id, assembly_path=str(assembly_path), step_path=str(step_path),
            reopened_from_disk=False, units_verified=str(record.get("units") or ""),
            rebuild_passed=False, rebuild_error_count=record.get("rebuild_error_count"),
            rebuild_warning_count=record.get("rebuild_warning_count"),
            rollback_triggered=bool(record.get("rollback_triggered")),
            expected_component_count=expected_count, actual_component_count=None,
            missing_components=(), unexpected_components=(), expected_bounds_mm=manifest.expected_bounds_mm,
            actual_bounds_mm=None, bounds_max_drift_mm=None, expected_mass_kg=manifest.expected_mass_kg,
            actual_mass_kg=None, mass_rel_error=None, mass_tolerance_rel=float(mass_tolerance_rel),
            interference_volume_mm3=None, interference_pairs=(), expected_properties=expected_props,
            actual_properties={}, property_mismatches={}, checks=checks, passed=False,
            failure_reasons=(reason,), observations=getattr(backend, "details", None),
        )

    if not math.isfinite(mass_tolerance_rel) or not 0 < mass_tolerance_rel <= .02:
        raise ValueError("Mass tolerance must be positive and no greater than 2 percent")
    if not math.isfinite(bounds_tolerance_mm) or bounds_tolerance_mm < 0:
        raise ValueError("Invalid bounds tolerance")
    backend.ensure_session()

    # Exercise each construction method once before spending time on duplicate feature patterns.
    first, rest = {}, []
    for part in manifest.parts:
        family = (part.section_profile, any(part.miter_slopes), bool(part.holes_mm),
                  any(h[3] < part.extrusion_mm - 1e-6 for h in part.holes_mm),
                  len(part.contours_mm[0]) if part.contours_mm else 0)
        if family in first:
            rest.append(part)
        else:
            first[family] = part
    for part in (*first.values(), *rest):
        part_target = require_non_c_drive_path(part.part_path, label="part_path")
        res = backend.build_part(part, part_target)
        if not res.get("ok") or res.get("rollback_triggered"):
            reason = str(res.get("reason") or f"Part build/rebuild failed for {part.part_key}")
            return failed_build(res, reason)

    # Stage 2: Build, mate, rebuild, and save .SLDASM.
    assy_res = backend.create_assembly(manifest, assembly_path)
    if not assy_res.get("ok") or assy_res.get("rollback_triggered"):
        reason = str(assy_res.get("reason") or "Assembly rebuild failed and rolled back")
        return failed_build(assy_res, reason)

    # Stage 3: Export .STEP off C: drive.
    try:
        step_res = backend.export_step(assembly_path, step_path)
    finally:
        backend.close_document(assembly_path)

    # Stage 4: Mandatory close -> reopen -> readback verification.
    try:
        rb = backend.reopen_and_readback(assembly_path)
    finally:
        backend.close_document(assembly_path)

    actual_comp_names = sorted(str(n) for n in rb.get("component_names", ()))
    expected_set = set(expected_comp_names)
    actual_set = set(actual_comp_names)
    missing = tuple(sorted(expected_set - actual_set))
    unexpected = tuple(sorted(actual_set - expected_set))
    actual_count = int(rb["component_count"])

    actual_bounds = rb["bounding_box_mm"]
    bounds_drift = round(_max_bounds_drift(manifest.expected_bounds_mm, actual_bounds), 6)

    actual_mass = float(rb["mass_kg"])
    if not math.isfinite(actual_mass) or actual_mass <= 0:
        raise ValueError("Invalid mass measurement")
    mass_rel_err = abs(actual_mass - manifest.expected_mass_kg) / manifest.expected_mass_kg

    inter_vol = float(rb["interference_volume_mm3"])
    if not math.isfinite(inter_vol) or inter_vol < 0:
        raise ValueError("Invalid interference measurement")
    inter_pairs = tuple((str(a), str(b)) for a, b in rb["interference_pairs"])

    actual_props = {str(k): str(v) for k, v in (rb.get("custom_properties") or {}).items()}
    prop_mismatches: dict[str, tuple[str, str]] = {}
    for k, exp_v in expected_props.items():
        act_v = actual_props.get(k, "")
        if act_v != exp_v:
            prop_mismatches[k] = (exp_v, act_v)

    reopened = bool(rb.get("reopened_from_disk", False))
    units_verified = str(rb.get("units", ""))
    rb_errors = int(rb["rebuild_error_count"])
    rb_warns = int(rb["rebuild_warning_count"])
    rb_passed = bool(rb.get("rebuild_passed", False)) and rb_errors == 0 and rb_warns == 0

    checks = {
        "units_mmgs": units_verified == UNITS_MMGS,
        "rebuild_clean": rb_passed,
        "reopened": reopened,
        "component_count_match": actual_count == len(actual_comp_names) == expected_count,
        "component_names_match": (len(missing) == 0 and len(unexpected) == 0),
        "bounds_within_tol": bounds_drift <= float(bounds_tolerance_mm),
        "mass_within_tol": mass_rel_err < float(mass_tolerance_rel),
        "zero_interference": (inter_vol == 0.0 and len(inter_pairs) == 0),
        "properties_match": len(prop_mismatches) == 0,
        "step_exported": bool(step_res.get("ok", False)),
        "non_c_drive_paths": True,
        "engineering_release_false": (
            manifest.engineering_release is False and actual_props.get("engineering_release") == "false"
        ),
    }

    reasons: list[str] = []
    if not checks["units_mmgs"]:
        reasons.append(f"Expected MMGS units on readback, got {units_verified!r}")
    if not checks["rebuild_clean"]:
        reasons.append(f"Rebuild check failed on readback: errors={rb_errors}, warnings={rb_warns}")
    if not checks["reopened"]:
        reasons.append("Readback did not reopen assembly fresh from disk")
    if not checks["component_count_match"] or not checks["component_names_match"]:
        reasons.append(
            f"Component mismatch: expected={expected_count}, actual={actual_count}, "
            f"missing={len(missing)}, unexpected={len(unexpected)}"
        )
    if not checks["bounds_within_tol"]:
        reasons.append(f"Bounding extent drift {bounds_drift:.3f} mm exceeds tolerance {bounds_tolerance_mm:.3f} mm")
    if not checks["mass_within_tol"]:
        reasons.append(
            f"Mass drift {mass_rel_err * 100:.3f}% (actual={actual_mass:.3f} kg vs expected={manifest.expected_mass_kg:.3f} kg) "
            f"exceeds tolerance {mass_tolerance_rel * 100:.2f}%"
        )
    if not checks["zero_interference"]:
        reasons.append(f"Interference detected: {inter_vol:.4f} mm^3 across {len(inter_pairs)} pair(s)")
    if not checks["properties_match"]:
        reasons.append(f"Custom property hash mismatch on keys: {sorted(prop_mismatches)}")
    if not checks["step_exported"]:
        reasons.append(f"STEP export failed for {step_path}")
    if not checks["engineering_release_false"]:
        reasons.append("engineering_release flag drifted from false")

    passed = all(checks.values()) and not reasons
    return _make_sealed_audit(
        design_id=manifest.design_id,
        assembly_path=str(assembly_path),
        step_path=str(step_path),
        reopened_from_disk=reopened,
        units_verified=units_verified,
        rebuild_passed=rb_passed,
        rebuild_error_count=rb_errors,
        rebuild_warning_count=rb_warns,
        rollback_triggered=False,
        expected_component_count=expected_count,
        actual_component_count=actual_count,
        missing_components=missing,
        unexpected_components=unexpected,
        expected_bounds_mm=manifest.expected_bounds_mm,
        actual_bounds_mm=actual_bounds,
        bounds_max_drift_mm=bounds_drift,
        expected_mass_kg=manifest.expected_mass_kg,
        actual_mass_kg=actual_mass,
        mass_rel_error=mass_rel_err,
        mass_tolerance_rel=float(mass_tolerance_rel),
        interference_volume_mm3=inter_vol,
        interference_pairs=inter_pairs,
        expected_properties=expected_props,
        actual_properties=actual_props,
        property_mismatches=prop_mismatches,
        checks=checks,
        passed=passed,
        failure_reasons=tuple(reasons),
        observations=getattr(backend, "details", None),
    )
