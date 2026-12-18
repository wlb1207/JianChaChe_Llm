"""One physical input contract for a job, candidate, on-disk cache and result replay."""

from math import isfinite

LEGACY_PRESSURE_PA = 125.0


def wind_pa(value, *, required=False):
    """0 Pa is explicit. None is allowed for pre-existing research records only."""
    if value is None:
        if required:
            raise ValueError("请明确项目工作风压（Pa），不能用风速或风级代替。")
        return LEGACY_PRESSURE_PA
    if type(value) not in (float, int) or not isfinite(value) or value < 0:
        raise ValueError("工作风压须为非负有限数，单位 Pa。")
    if float(f"{value:.3f}") != value:
        raise ValueError("风压超过命令流的 0.001 Pa 表达精度，请明确输入。")
    return float(value)


def bridge_wind(bridge):
    return wind_pa(bridge.get("wind_q_pa") if isinstance(bridge, dict) else bridge.wind_q_pa)


def physical_spec(bridge, n1, n2, spec):
    from fixed_span import fixed_delta
    q = bridge_wind(bridge)
    if "wind_q_pa" in spec and wind_pa(spec["wind_q_pa"], required=True) != q:
        raise ValueError("候选方案与项目风压不同。")
    return dict(spec, inner_delta_mm=fixed_delta(n1, n2, bridge), wind_q_pa=q)


def candidate_params(n1, n2, spec, live_kn, measured_webs):
    from build_parametric_apdl import ApdlDesignParams
    if type(live_kn) not in (int, float) or not isfinite(live_kn) or live_kn <= 0:
        raise ValueError("额定活载须为正数，单位 kN。")
    dims = {side + "_" + axis: spec["chord_" + axis + "_mm"]
            for side in ("upper", "lower") for axis in "bht"}
    return ApdlDesignParams(
        n1=n1, n2=n2, **dims, web_t=spec["web_t_mm"], col70_t=spec["col70_t_mm"],
        inner_delta_mm=spec.get("inner_delta_mm", 0.0),
        arm_delta_mm=spec.get("arm_delta_mm", 0.0),
        custom_outer_flat_mm=spec.get("custom_outer_flat_mm", 0.0),
        portal7_offset_mm=spec.get("portal7_offset_mm",0.),
        live_total_n=live_kn * 1000.0, wind_q_pa=wind_pa(spec.get("wind_q_pa")),
        material_profile=spec.get("material_profile"),
        do_modal=1, modal_prestress=1, do_fatigue=1, measured_web_override=measured_webs,
        do_png=int(measured_webs and spec.get("export_figures", False))).resolved()
