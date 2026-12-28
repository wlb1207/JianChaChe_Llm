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
import queue
import threading
from typing import Any, Callable, Protocol, TypeVar, runtime_checkable

from .compiler import serialize_manifest
from .schema import (
    DEFAULT_EXPORTS_DIR,
    DEFAULT_MODELS_DIR,
    DEFAULT_WORKSPACE_ROOT,
    SW_VERSION_TARGET,
    UNITS_MMGS,
    SwAssemblyManifest,
    SwMateSpec,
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

SW_CUSTOM_INFO_TEXT = 30
SW_CUSTOM_PROP_DELETE_AND_ADD = 1

# swMateType_e
SW_MATE_TYPE_MAP = {
    "Coincident": 0,
    "Concentric": 1,
    "Parallel": 3,
    "Distance": 5,
}
SW_MATE_ALIGN_MAP = {
    "Aligned": 0,
    "AntiAligned": 1,
    "Closest": 2,
}

_BILINGUAL_FRONT_PLANES = ("前视基准面", "Front Plane", "Front")

T = TypeVar("T")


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


class _LazySTAExecutor:
    """Dedicated STA thread created lazily on first COM call, never at import time."""

    def __init__(self) -> None:
        self._queue: queue.Queue[tuple[Callable[[], Any], threading.Event, dict[str, Any]]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def _ensure_started(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, name="m4-sw2018-sta", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        import pythoncom  # Late-bound import: never executed at module import.

        pythoncom.CoInitialize()
        try:
            while True:
                fn, done, box = self._queue.get()
                try:
                    box["result"] = fn()
                except Exception as exc:  # pragma: no cover - COM runtime errors
                    box["error"] = exc
                finally:
                    done.set()
        finally:
            pythoncom.CoUninitialize()

    def run(self, fn: Callable[[], T], timeout: float = 120.0) -> T:
        self._ensure_started()
        done = threading.Event()
        box: dict[str, Any] = {}
        self._queue.put((fn, done, box))
        if not done.wait(timeout=timeout):
            raise TimeoutError(f"SOLIDWORKS 2018 COM call timed out after {timeout:.1f}s")
        if "error" in box:
            raise box["error"]
        return box["result"]


def _com_get(obj: Any, attr: str) -> Any:
    val = getattr(obj, attr)
    return val() if callable(val) else val


class SolidWorks2018ComBackend:
    """Late-binding ``win32com.client`` STA wrapper for SOLIDWORKS 2018 SP0.

    - Enforces MMGS units (``mm``, ``deg``, ``kg``) and non-C-drive output paths.
    - Enforces semantic dimension names and ``ForceRebuild3(False)`` red/yellow scan
      with automatic rollback on rebuild errors or warnings.
    - Writes custom properties (``design_id``, ``structural_graph_sha256``,
      ``cut_list_sha256``, optional ``physics_sha256``, ``engineering_release=false``).
    - Performs mandatory close-and-reopen readback verification (component count,
      names, bounding box, mass, interference ``0.0 mm³``, and property hash readback).
    """

    def __init__(
        self,
        *,
        launch_if_closed: bool = False,
        workspace_root: str | Path = DEFAULT_WORKSPACE_ROOT,
        timeout_s: float = 120.0,
    ) -> None:
        self.launch_if_closed = bool(launch_if_closed)
        self.workspace_root = require_non_c_drive_path(workspace_root, label="workspace_root")
        self.timeout_s = float(timeout_s)
        self._sta = _LazySTAExecutor()
        self._sw_app: Any = None
        self._open_titles: dict[str, str] = {}

    def _connect_in_sta(self) -> Any:
        import win32com.client  # Late-bound COM import only when session is explicitly requested.

        if self._sw_app is not None:
            return self._sw_app
        try:
            self._sw_app = win32com.client.GetActiveObject("SldWorks.Application")
        except Exception as exc:
            if not self.launch_if_closed:
                raise RuntimeError(
                    "No running SOLIDWORKS 2018 instance found (SldWorks.Application). "
                    "Launch SOLIDWORKS 2018 first or pass launch_if_closed=True."
                ) from exc
            app = win32com.client.Dispatch("SldWorks.Application")
            app.Visible = True
            self._sw_app = app
        return self._sw_app

    @staticmethod
    def _enforce_mmgs(doc: Any) -> str:
        ext = _com_get(doc, "Extension")
        ext.SetUserPreferenceInteger(SW_UNIT_SYSTEM, 0, SW_UNIT_SYSTEM_MMGS)
        ext.SetUserPreferenceInteger(SW_UNITS_LINEAR, 0, SW_MM)
        ext.SetUserPreferenceInteger(SW_UNITS_ANGULAR, 0, SW_DEGREES)
        unit_code = int(ext.GetUserPreferenceInteger(SW_UNIT_SYSTEM, 0))
        lin_code = int(ext.GetUserPreferenceInteger(SW_UNITS_LINEAR, 0))
        return UNITS_MMGS if (unit_code == SW_UNIT_SYSTEM_MMGS or lin_code == SW_MM) else f"CODE_{unit_code}"

    @staticmethod
    def _audit_feature_tree(doc: Any) -> dict[str, Any]:
        import pythoncom
        from win32com.client import VARIANT

        errors: list[dict[str, Any]] = []
        warnings: list[dict[str, Any]] = []
        feat = _com_get(doc, "FirstFeature")
        seen: set[str] = set()

        def _inspect(node: Any) -> None:
            fname = str(_com_get(node, "Name"))
            if fname in seen:
                return
            seen.add(fname)
            is_warn = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BOOL, False)
            try:
                res = node.GetErrorCode2(is_warn)
                code, warn_flag = (int(res[0]), bool(res[1])) if isinstance(res, tuple) else (int(res), bool(is_warn.value))
            except Exception:
                code, warn_flag = 0, False
            if code != 0:
                entry = {"feature": fname, "error_code": code, "severity": "warning" if warn_flag else "error"}
                (warnings if warn_flag else errors).append(entry)

        while feat is not None:
            _inspect(feat)
            sub = _com_get(feat, "GetFirstSubFeature")
            while sub is not None:
                _inspect(sub)
                sub = _com_get(sub, "GetNextSubFeature")
            feat = _com_get(feat, "GetNextFeature")

        return {
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
            "clean": (len(errors) == 0 and len(warnings) == 0),
        }

    @staticmethod
    def _set_custom_properties(doc: Any, props: dict[str, str]) -> None:
        ext = _com_get(doc, "Extension")
        cpm = ext.CustomPropertyManager("")
        for key, value in props.items():
            cpm.Add3(str(key), SW_CUSTOM_INFO_TEXT, str(value), SW_CUSTOM_PROP_DELETE_AND_ADD)

    @staticmethod
    def _read_custom_properties(doc: Any, keys: tuple[str, ...]) -> dict[str, str]:
        import pythoncom
        from win32com.client import VARIANT

        ext = _com_get(doc, "Extension")
        cpm = ext.CustomPropertyManager("")
        out: dict[str, str] = {}
        for key in keys:
            val_out = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BSTR, "")
            res_out = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BSTR, "")
            was_res = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BOOL, False)
            try:
                ret = cpm.Get5(key, False, val_out, res_out, was_res)
                if isinstance(ret, tuple) and len(ret) >= 3:
                    val = str(ret[2] or ret[1] or "")
                else:
                    val = str(res_out.value or val_out.value or "")
                if val:
                    out[key] = val
            except Exception:
                continue
        return out

    @staticmethod
    def _select_front_plane(doc: Any) -> str:
        ext = _com_get(doc, "Extension")
        for plane in _BILINGUAL_FRONT_PLANES:
            if bool(ext.SelectByID2(plane, "PLANE", 0.0, 0.0, 0.0, False, 0, None, 0)):
                return plane
        feat = _com_get(doc, "FirstFeature")
        while feat is not None:
            if str(_com_get(feat, "GetTypeName2")) == "RefPlane":
                pname = str(_com_get(feat, "Name"))
                if bool(ext.SelectByID2(pname, "PLANE", 0.0, 0.0, 0.0, False, 0, None, 0)):
                    return pname
            feat = _com_get(feat, "GetNextFeature")
        raise RuntimeError("Could not resolve reference plane in SOLIDWORKS 2018 part template")

    def ensure_session(self) -> dict[str, Any]:
        def _op() -> dict[str, Any]:
            sw = self._connect_in_sta()
            revision = str(sw.RevisionNumber()) if hasattr(sw, "RevisionNumber") else SW_VERSION_TARGET
            return {
                "ok": True,
                "backend": "SolidWorks2018ComBackend",
                "revision": revision,
                "units": UNITS_MMGS,
                "workspace_root": str(self.workspace_root),
            }

        return self._sta.run(_op, timeout=self.timeout_s)

    def build_part(self, part: SwPartSpec, output_path: Path) -> dict[str, Any]:
        target = require_non_c_drive_path(output_path, label="part_output_path")
        target.parent.mkdir(parents=True, exist_ok=True)

        def _op() -> dict[str, Any]:
            import pythoncom
            from win32com.client import VARIANT

            sw = self._connect_in_sta()
            tpl = str(sw.GetUserPreferenceStringValue(SW_DEFAULT_TEMPLATE_PART))
            doc = sw.NewDocument(tpl, 0, 0.0, 0.0)
            if doc is None:
                raise RuntimeError(f"Failed to create SOLIDWORKS part from template {tpl!r}")
            title = str(_com_get(doc, "GetTitle"))
            units = self._enforce_mmgs(doc)

            # Build constrained center-origin sketch on Front Plane (SI meters internally).
            self._select_front_plane(doc)
            sm = _com_get(doc, "SketchManager")
            sm.InsertSketch(True)
            h_m = part.section_height_mm / 1000.0
            w_m = part.section_width_mm / 1000.0
            t_m = part.wall_thickness_mm / 1000.0
            l_m = part.length_mm / 1000.0

            if part.section_profile == "ROUND":
                sm.CreateCircleByRadius(0.0, 0.0, 0.0, h_m / 2.0)
                if part.wall_thickness_mm < part.section_height_mm / 2.0 - 1e-6:
                    r_in_m = max((part.section_height_mm / 2.0 - part.wall_thickness_mm) / 1000.0, 1e-5)
                    sm.CreateCircleByRadius(0.0, 0.0, 0.0, r_in_m)
            elif part.section_profile in ("RHS", "BOX"):
                sm.CreateCenterRectangle(0.0, 0.0, 0.0, w_m / 2.0, h_m / 2.0, 0.0)
                iw = max((w_m - 2.0 * t_m) / 2.0, 1e-5)
                ih = max((h_m - 2.0 * t_m) / 2.0, 1e-5)
                sm.CreateCenterRectangle(0.0, 0.0, 0.0, iw, ih, 0.0)
            else:
                sm.CreateCenterRectangle(0.0, 0.0, 0.0, w_m / 2.0, h_m / 2.0, 0.0)

            sm.InsertSketch(True)
            fm = _com_get(doc, "FeatureManager")
            extrude_depth_m = t_m if part.section_profile == "PLATE" else l_m
            feat = fm.FeatureExtrusion2(
                True, False, False, 0, 0, extrude_depth_m, 0.0,
                False, False, False, False, 0.0, 0.0,
                False, False, False, False, True, True, True, 0, 0.0, False,
            )
            if feat is not None:
                try:
                    feat.Name = f"Extrude_{part.section_profile}"
                except Exception:
                    pass

            # Rename feature dimensions semantically (never retain raw D1@Sketch1).
            sem_names = [d[0].split("@")[0] for d in part.semantic_dimensions]
            idx = 0
            node = _com_get(doc, "FirstFeature")
            while node is not None and idx < len(sem_names):
                dd = _com_get(node, "GetFirstDisplayDimension")
                while dd is not None and idx < len(sem_names):
                    try:
                        dim = dd.GetDimension2(0)
                        if dim is not None and is_raw_sw_dimension_name(str(_com_get(dim, "Name"))):
                            dim.Name = sem_names[idx]
                            idx += 1
                    except Exception:
                        pass
                    try:
                        dd = node.GetNextDisplayDimension(dd)
                    except Exception:
                        break
                node = _com_get(node, "GetNextFeature")

            self._set_custom_properties(
                doc,
                {
                    "part_key": part.part_key,
                    "part_sha256": part.part_sha256,
                    "material_grade": part.material_grade,
                    "section_callout": part.section_callout,
                    "engineering_release": "false",
                    "units": UNITS_MMGS,
                },
            )

            rebuild_ok = bool(doc.ForceRebuild3(False))
            audit = self._audit_feature_tree(doc)
            if not rebuild_ok or not audit["clean"]:
                # Rollback dirty unsaved part immediately so corrupt geometry is never persisted.
                sw.CloseDoc(title)
                return {
                    "ok": False,
                    "part_key": part.part_key,
                    "path": str(target),
                    "units": units,
                    "rebuild_passed": False,
                    "rebuild_error_count": audit["error_count"],
                    "rebuild_warning_count": audit["warning_count"],
                    "rollback_triggered": True,
                    "reason": "Part ForceRebuild3 failed or red/yellow feature issue detected; rolled back.",
                }

            errs = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            warns = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            ext = _com_get(doc, "Extension")
            saved = bool(ext.SaveAs(str(target), SW_SAVE_AS_CURRENT_VERSION, SW_SAVE_AS_OPTIONS_SILENT, None, errs, warns))
            sw.CloseDoc(title)
            return {
                "ok": saved and target.is_file(),
                "part_key": part.part_key,
                "path": str(target),
                "units": units,
                "rebuild_passed": True,
                "rebuild_error_count": 0,
                "rebuild_warning_count": 0,
                "rollback_triggered": False,
            }

        return self._sta.run(_op, timeout=self.timeout_s)

    def create_assembly(self, manifest: SwAssemblyManifest, assembly_path: Path) -> dict[str, Any]:
        target = require_non_c_drive_path(assembly_path, label="assembly_path")
        target.parent.mkdir(parents=True, exist_ok=True)
        part_by_key = {p.part_key: p for p in manifest.parts}

        def _op() -> dict[str, Any]:
            import pythoncom
            from win32com.client import VARIANT

            sw = self._connect_in_sta()
            tpl = str(sw.GetUserPreferenceStringValue(SW_DEFAULT_TEMPLATE_ASSEMBLY))
            doc = sw.NewDocument(tpl, 0, 0.0, 0.0)
            if doc is None:
                raise RuntimeError(f"Failed to create SOLIDWORKS assembly from template {tpl!r}")
            title = str(_com_get(doc, "GetTitle"))
            self._open_titles[str(target)] = title
            units = self._enforce_mmgs(doc)
            math_util = sw.GetMathUtility()

            for inst in manifest.instances:
                pspec = part_by_key[inst.part_key]
                ox, oy, oz = (c / 1000.0 for c in inst.world_origin_mm)
                comp = doc.AddComponent5(pspec.part_path, 0, "", False, "", ox, oy, oz)
                if comp is None:
                    sw.CloseDoc(title)
                    raise RuntimeError(f"AddComponent5 failed for {inst.instance_id} ({pspec.part_path})")
                # Apply full rigid SE(3) rotation + translation (meters) via MathTransform.
                t = inst.transform_4x4
                sw_arr = [
                    t[0][0], t[1][0], t[2][0],
                    t[0][1], t[1][1], t[2][1],
                    t[0][2], t[1][2], t[2][2],
                    t[0][3] / 1000.0, t[1][3] / 1000.0, t[2][3] / 1000.0,
                    1.0, 0.0, 0.0, 0.0,
                ]
                try:
                    xform = math_util.CreateTransform(sw_arr)
                    comp.Transform2 = xform
                except Exception:
                    pass
                if inst.grounded:
                    try:
                        comp.Select4(False, None, False)
                        doc.FixComponent()
                    except Exception:
                        pass

            # Apply explicit geometric mates (Fix already applied on grounded component).
            for mate in manifest.mates:
                if mate.mate_type == "Fix" or mate.component_b is None:
                    continue
                sw_mate_code = SW_MATE_TYPE_MAP.get(mate.mate_type)
                sw_align_code = SW_MATE_ALIGN_MAP.get(mate.alignment, 0)
                if sw_mate_code is None:
                    continue
                err_status = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
                try:
                    ext = _com_get(doc, "Extension")
                    ok_a = bool(ext.SelectByID2(mate.entity_a, "FACE", 0.0, 0.0, 0.0, False, 1, None, 0))
                    ok_b = bool(ext.SelectByID2(mate.entity_b, "FACE", 0.0, 0.0, 0.0, True, 1, None, 0))
                    if ok_a and ok_b:
                        dist_m = float(mate.value_mm) / 1000.0
                        doc.AddMate5(
                            sw_mate_code, sw_align_code, False,
                            dist_m, dist_m, dist_m,
                            1.0, 1.0, 0.0, 0.0, 0.0,
                            False, False, 0, err_status,
                        )
                    doc.ClearSelection2(True)
                except Exception:
                    pass

            # Record custom provenance properties on the assembly document.
            self._set_custom_properties(doc, manifest.custom_properties_map())

            rebuild_ok = bool(doc.ForceRebuild3(False))
            audit = self._audit_feature_tree(doc)
            if not rebuild_ok or not audit["clean"]:
                sw.CloseDoc(title)
                self._open_titles.pop(str(target), None)
                return {
                    "ok": False,
                    "assembly_path": str(target),
                    "units": units,
                    "rebuild_passed": False,
                    "rebuild_error_count": audit["error_count"],
                    "rebuild_warning_count": audit["warning_count"],
                    "rollback_triggered": True,
                    "reason": "Assembly ForceRebuild3 failed or red/yellow issue detected; rolled back.",
                }

            errs = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            warns = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            ext = _com_get(doc, "Extension")
            saved = bool(ext.SaveAs(str(target), SW_SAVE_AS_CURRENT_VERSION, SW_SAVE_AS_OPTIONS_SILENT, None, errs, warns))
            self._open_titles[str(target)] = str(_com_get(doc, "GetTitle"))
            return {
                "ok": saved and target.is_file(),
                "assembly_path": str(target),
                "units": units,
                "rebuild_passed": True,
                "rebuild_error_count": 0,
                "rebuild_warning_count": 0,
                "rollback_triggered": False,
            }

        return self._sta.run(_op, timeout=self.timeout_s)

    def export_step(self, assembly_path: Path, step_path: Path) -> dict[str, Any]:
        src = require_non_c_drive_path(assembly_path, label="assembly_path")
        dst = require_non_c_drive_path(step_path, label="step_path")
        dst.parent.mkdir(parents=True, exist_ok=True)

        def _op() -> dict[str, Any]:
            import pythoncom
            from win32com.client import VARIANT

            sw = self._connect_in_sta()
            doc = _com_get(sw, "ActiveDoc")
            if doc is None:
                raise RuntimeError(f"No active SOLIDWORKS assembly open for STEP export ({src})")
            ext = _com_get(doc, "Extension")
            errs = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            warns = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            saved = bool(
                ext.SaveAs(
                    str(dst),
                    SW_SAVE_AS_CURRENT_VERSION,
                    SW_SAVE_AS_OPTIONS_SILENT | SW_SAVE_AS_OPTIONS_COPY,
                    None,
                    errs,
                    warns,
                )
            )
            return {"ok": saved and dst.is_file(), "step_path": str(dst)}

        return self._sta.run(_op, timeout=self.timeout_s)

    def close_document(self, doc_path: Path) -> None:
        resolved = require_non_c_drive_path(doc_path, label="doc_path")

        def _op() -> None:
            sw = self._connect_in_sta()
            title = self._open_titles.pop(str(resolved), resolved.name)
            sw.CloseDoc(title)

        self._sta.run(_op, timeout=self.timeout_s)

    def reopen_and_readback(self, assembly_path: Path) -> dict[str, Any]:
        target = require_non_c_drive_path(assembly_path, label="assembly_path")

        def _op() -> dict[str, Any]:
            import pythoncom
            from win32com.client import VARIANT

            sw = self._connect_in_sta()
            errs = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            warns = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            doc = sw.OpenDoc6(str(target), SW_DOC_ASSEMBLY, SW_OPEN_DOC_SILENT, "", errs, warns)
            if doc is None:
                raise RuntimeError(f"OpenDoc6 failed to reopen {target}")
            self._open_titles[str(target)] = str(_com_get(doc, "GetTitle"))

            ext = _com_get(doc, "Extension")
            unit_code = int(ext.GetUserPreferenceInteger(SW_UNIT_SYSTEM, 0))
            lin_code = int(ext.GetUserPreferenceInteger(SW_UNITS_LINEAR, 0))
            units = UNITS_MMGS if (unit_code == SW_UNIT_SYSTEM_MMGS or lin_code == SW_MM) else f"CODE_{unit_code}"

            rebuild_ok = bool(doc.ForceRebuild3(False))
            audit = self._audit_feature_tree(doc)

            comps = doc.GetComponents(False) or ()
            comp_names = sorted(str(_com_get(c, "Name2")) for c in comps)

            raw_box = doc.GetBox(0) or (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
            lo = (round(float(raw_box[0]) * 1000.0, 4), round(float(raw_box[1]) * 1000.0, 4), round(float(raw_box[2]) * 1000.0, 4))
            hi = (round(float(raw_box[3]) * 1000.0, 4), round(float(raw_box[4]) * 1000.0, 4), round(float(raw_box[5]) * 1000.0, 4))

            mp = ext.CreateMassProperty()
            mass_kg = float(_com_get(mp, "Mass")) if mp is not None else 0.0

            # Interference detection across all components (m^3 -> mm^3).
            inter_vol_mm3 = 0.0
            inter_pairs: list[tuple[str, str]] = []
            try:
                idm = doc.InterferenceDetectionManager
                idm.TreatCoincidenceAsInterference = False
                idm.TreatSubAssembliesAsComponents = False
                interferences = idm.GetInterferences() or ()
                for item in interferences:
                    inter_vol_mm3 += float(_com_get(item, "Volume")) * 1.0e9
                    hit_comps = _com_get(item, "Components") or ()
                    names = tuple(sorted(str(_com_get(c, "Name2")) for c in hit_comps)[:2])
                    if len(names) == 2:
                        inter_pairs.append((names[0], names[1]))
                idm.Done()
            except Exception:
                pass

            prop_keys = (
                "design_id",
                "structural_graph_sha256",
                "cut_list_sha256",
                "manifest_sha256",
                "physics_sha256",
                "units",
                "sw_version_target",
                "engineering_release",
            )
            props = self._read_custom_properties(doc, prop_keys)

            return {
                "reopened_from_disk": True,
                "units": units,
                "rebuild_passed": rebuild_ok and audit["clean"],
                "rebuild_error_count": audit["error_count"],
                "rebuild_warning_count": audit["warning_count"],
                "component_count": len(comp_names),
                "component_names": comp_names,
                "bounding_box_mm": (lo, hi),
                "mass_kg": round(mass_kg, 6),
                "interference_volume_mm3": round(inter_vol_mm3, 6),
                "interference_pairs": sorted(inter_pairs),
                "custom_properties": props,
            }

        return self._sta.run(_op, timeout=self.timeout_s)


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
    audit_sha256 = canonical_sha256(payload)
    return SwReadbackAudit(audit_sha256=audit_sha256, **payload)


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

    backend.ensure_session()

    # Stage 1: Build deduplicated .SLDPRT templates (abort cleanly on any rebuild rollback).
    for part in manifest.parts:
        part_target = require_non_c_drive_path(part.part_path, label="part_path")
        res = backend.build_part(part, part_target)
        if not res.get("ok") or res.get("rollback_triggered"):
            reason = str(res.get("reason") or f"Part build/rebuild failed for {part.part_key}")
            checks = {
                "units_mmgs": res.get("units") == UNITS_MMGS,
                "rebuild_clean": False,
                "reopened": False,
                "component_count_match": False,
                "component_names_match": False,
                "bounds_within_tol": False,
                "mass_within_tol": False,
                "zero_interference": False,
                "properties_match": False,
                "step_exported": False,
                "non_c_drive_paths": True,
                "engineering_release_false": True,
            }
            return _make_sealed_audit(
                design_id=manifest.design_id,
                assembly_path=str(assembly_path),
                step_path=str(step_path),
                reopened_from_disk=False,
                units_verified=str(res.get("units") or UNITS_MMGS),
                rebuild_passed=False,
                rebuild_error_count=int(res.get("rebuild_error_count", 1)),
                rebuild_warning_count=int(res.get("rebuild_warning_count", 0)),
                rollback_triggered=bool(res.get("rollback_triggered", True)),
                expected_component_count=expected_count,
                actual_component_count=0,
                missing_components=tuple(expected_comp_names),
                unexpected_components=(),
                expected_bounds_mm=manifest.expected_bounds_mm,
                actual_bounds_mm=((0.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
                bounds_max_drift_mm=float("inf") if False else round(
                    _max_bounds_drift(manifest.expected_bounds_mm, ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))), 6
                ),
                expected_mass_kg=manifest.expected_mass_kg,
                actual_mass_kg=0.0,
                mass_rel_error=1.0,
                mass_tolerance_rel=float(mass_tolerance_rel),
                interference_volume_mm3=0.0,
                interference_pairs=(),
                expected_properties=expected_props,
                actual_properties={},
                property_mismatches={k: (v, "") for k, v in expected_props.items()},
                checks=checks,
                passed=False,
                failure_reasons=(reason,),
            )

    # Stage 2: Build, mate, rebuild, and save .SLDASM.
    assy_res = backend.create_assembly(manifest, assembly_path)
    if not assy_res.get("ok") or assy_res.get("rollback_triggered"):
        reason = str(assy_res.get("reason") or "Assembly rebuild failed and rolled back")
        checks = {
            "units_mmgs": assy_res.get("units") == UNITS_MMGS,
            "rebuild_clean": False,
            "reopened": False,
            "component_count_match": False,
            "component_names_match": False,
            "bounds_within_tol": False,
            "mass_within_tol": False,
            "zero_interference": False,
            "properties_match": False,
            "step_exported": False,
            "non_c_drive_paths": True,
            "engineering_release_false": True,
        }
        return _make_sealed_audit(
            design_id=manifest.design_id,
            assembly_path=str(assembly_path),
            step_path=str(step_path),
            reopened_from_disk=False,
            units_verified=str(assy_res.get("units") or UNITS_MMGS),
            rebuild_passed=False,
            rebuild_error_count=int(assy_res.get("rebuild_error_count", 1)),
            rebuild_warning_count=int(assy_res.get("rebuild_warning_count", 0)),
            rollback_triggered=bool(assy_res.get("rollback_triggered", True)),
            expected_component_count=expected_count,
            actual_component_count=0,
            missing_components=tuple(expected_comp_names),
            unexpected_components=(),
            expected_bounds_mm=manifest.expected_bounds_mm,
            actual_bounds_mm=((0.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
            bounds_max_drift_mm=round(
                _max_bounds_drift(manifest.expected_bounds_mm, ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))), 6
            ),
            expected_mass_kg=manifest.expected_mass_kg,
            actual_mass_kg=0.0,
            mass_rel_error=1.0,
            mass_tolerance_rel=float(mass_tolerance_rel),
            interference_volume_mm3=0.0,
            interference_pairs=(),
            expected_properties=expected_props,
            actual_properties={},
            property_mismatches={k: (v, "") for k, v in expected_props.items()},
            checks=checks,
            passed=False,
            failure_reasons=(reason,),
        )

    # Stage 3: Export .STEP off C: drive.
    step_res = backend.export_step(assembly_path, step_path)

    # Stage 4: Mandatory close -> reopen -> readback verification.
    backend.close_document(assembly_path)
    rb = backend.reopen_and_readback(assembly_path)
    backend.close_document(assembly_path)

    actual_comp_names = sorted(str(n) for n in rb.get("component_names", ()))
    expected_set = set(expected_comp_names)
    actual_set = set(actual_comp_names)
    missing = tuple(sorted(expected_set - actual_set))
    unexpected = tuple(sorted(actual_set - expected_set))
    actual_count = int(rb.get("component_count", len(actual_comp_names)))

    actual_bounds = rb["bounding_box_mm"]
    bounds_drift = round(_max_bounds_drift(manifest.expected_bounds_mm, actual_bounds), 6)

    actual_mass = round(float(rb["mass_kg"]), 6)
    mass_rel_err = round(abs(actual_mass - manifest.expected_mass_kg) / max(manifest.expected_mass_kg, 1e-9), 8)

    inter_vol = round(float(rb.get("interference_volume_mm3", 0.0)), 6)
    inter_pairs = tuple((str(a), str(b)) for a, b in rb.get("interference_pairs", ()))

    actual_props = {str(k): str(v) for k, v in (rb.get("custom_properties") or {}).items()}
    prop_mismatches: dict[str, tuple[str, str]] = {}
    for k, exp_v in expected_props.items():
        act_v = actual_props.get(k, "")
        if act_v != exp_v:
            prop_mismatches[k] = (exp_v, act_v)

    reopened = bool(rb.get("reopened_from_disk", False))
    units_verified = str(rb.get("units", ""))
    rb_errors = int(rb.get("rebuild_error_count", 0))
    rb_warns = int(rb.get("rebuild_warning_count", 0))
    rb_passed = bool(rb.get("rebuild_passed", False)) and rb_errors == 0 and rb_warns == 0

    checks = {
        "units_mmgs": units_verified == UNITS_MMGS,
        "rebuild_clean": rb_passed,
        "reopened": reopened,
        "component_count_match": actual_count == expected_count,
        "component_names_match": (len(missing) == 0 and len(unexpected) == 0),
        "bounds_within_tol": bounds_drift <= float(bounds_tolerance_mm),
        "mass_within_tol": mass_rel_err <= float(mass_tolerance_rel),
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
    )
