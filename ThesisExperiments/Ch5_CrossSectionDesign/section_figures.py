"""Bind a single solver run to the figures consumed by the variable-span report."""
import csv
import hashlib
import json
import math
from pathlib import Path
from shutil import copyfile

LC2_PICTURES = ("ansys_01_lc2_disp.png", "ansys_02_lc2_stress.png", "ansys_lc2_truss_disp.png",
                "ansys_lc2_combined_stress.png", "ansys_lc2_deck_disp.png", "ansys_lc2_deck_top.png",
                "ansys_lc2_deck_bottom.png")
PICTURES = (*LC2_PICTURES, "ansys_lc2_strain.png", "ansys_05_modal1.png", "ansys_06_modal2.png", "ansys_07_modal3.png")


def lc2_plot_commands():
    """Only import the reviewed graphics commands. Never import solver or model input."""
    template = Path(__file__).resolve().parents[2] / "LlmWpfPrototype/Templates/jc_gd_ng_5domain_verified.inp"
    text = template.read_bytes().decode("latin1").replace("\r\n", "\n")
    start, end = "    ! BEGIN LC2_GALLERY_V2", "    ! END LC2_GALLERY_V2"
    if text.count(start) != 1 or text.count(end) != 1:
        raise ValueError("Missing or duplicated LC2 gallery markers")
    block = text[text.index(start):text.index(end)+len(end)]
    if hashlib.sha256(block.encode("ascii")).hexdigest() != "969986cf67bb9d8852817aad9be13d7d6e2f8f2cda0799130936df3afec1d5c9":
        raise ValueError("Unreviewed LC2 plotting sequence")
    return block.splitlines()


def draw_range(source, target, reference):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    with source.open(encoding="ascii") as f:
        rows = list(csv.DictReader(f))
    segments, values = [], []
    for row in rows:
        # Axonometric projection of the two end nodes of each audited beam.
        segments.append([(float(row["x"+i]) + .48*float(row["z"+i]),
                          float(row["y"+i]) + .30*float(row["z"+i])) for i in ("1", "2")])
        values.append(float(row["ds_mpa"]))
    if not values or not all(math.isfinite(v) for v in values) or abs(max(values) - reference) > .01:
        raise ValueError("Inconsistent or missing fatigue range data")
    fig, ax = plt.subplots(figsize=(12, 5.4), layout="constrained")
    collection = LineCollection(segments, cmap="viridis", linewidths=1.35)
    collection.set_array(values)
    collection.set_clim(0, max(values))
    ax.add_collection(collection)
    ax.autoscale()
    ax.set_aspect("equal")
    ax.axis("off")
    fig.colorbar(collection, ax=ax, fraction=.035, shrink=.84, label="Stress range at K4 controlling corner (MPa)")
    fig.savefig(target, dpi=185, facecolor="white")
    plt.close(fig)
    return len(rows)


def bind_figures(record, folder):
    if not record.get("ok") or record.get("ansys_errors") != 0:
        raise ValueError("A complete solver run is required")
    folder = Path(folder)
    macro = Path(record["meta"]["mac_path"])
    params = record["params"]
    if not all(params.get(k) == 1 for k in ("do_modal", "modal_prestress", "do_fatigue", "do_png")):
        raise ValueError("Requested plots require prestressed modal and fatigue results")
    src = macro.parent
    pngs = sorted(src.glob(macro.stem + "[0-9][0-9][0-9].png"))
    if pngs != [src / f"{macro.stem}{i:03d}.png" for i in range(len(PICTURES))]:
        raise ValueError("Missing or ambiguous contour images")
    fatigue = record["audit"]["fatigue_e4_gb3811"]
    count = draw_range(src / "fatigue_range.csv", folder / "ansys_08_fatigue.png", fatigue["max_delta_s_mpa"])
    for path, name in zip(pngs, PICTURES):
        copyfile(path, folder / name)
    record["figure_sha256"] = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
                               for name in (*PICTURES, "ansys_08_fatigue.png")}
    record["figure_schema"] = "LC2_GALLERY_V2"
    record["fatigue_member_count"] = count
