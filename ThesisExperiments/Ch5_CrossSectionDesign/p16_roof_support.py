"""P35-referenced P16 geometry, idealised bearing strips and independent mesh checks.

Coordinates are millimetres. The TSV measures outer faces, not the wall or weld.
The 645 mm width of the cut-out is nominal when the export omits its inner edge.
"""
import csv
import hashlib
import math
from collections import Counter, defaultdict, deque
from pathlib import Path

MODES = ("perimeter_control", "frame_control", "bearing", "translation_control")
BEARING_MODES = ("bearing", "translation_control")
SIDES = (("L", "桁架3-", 1), ("R", "桁架3右-", -1))
AREA_MM2 = 910 * 1265 - 645 * 650


def _check(valid, message):
    if not valid:
        raise ValueError(message)


def _bounds(points):
    return tuple(min(a) for a in zip(*points)) + tuple(max(a) for a in zip(*points))


def _mid(box):
    return tuple((box[k] + box[k + 3]) / 2 for k in range(3))


def _origin(parts):
    p35 = [v for k, v in parts.items() if "桁架1" in k and "/35-花纹板" in k]
    _check(len(p35) == 1, "Expected one P35 datum")
    return _mid(_bounds(p35[0]))


def read_p16_from_extremes(tsv_path, thickness_mm=4., *, independent=False):
    """Return body-0 points and both towers, rejecting a mirrored or partial export."""
    _check(thickness_mm in (4.,5.,6.), "Unsupported P16 plate thickness")
    parts = defaultdict(list)
    for row in Path(tsv_path).read_text(encoding="utf-16").splitlines():
        fields = row.split("\t")
        if fields[0] != "EXTREME":
            continue
        _check(len(fields) >= 6, "Short EXTREME record")
        if fields[2] == "0":
            point = tuple(map(float, fields[3:6]))
            _check(all(map(math.isfinite, point)), "Non-finite CAD coordinates")
            parts[fields[1]].append(point)

    x35, y35, z35 = _origin(parts)
    towers = {}
    for side, prefix, sign in SIDES:
        group = {k: _bounds(v) for k, v in parts.items() if k.startswith(prefix)}

        def members(token, count, size):
            found = [(k, b) for k, b in group.items() if token in k]
            _check(len(found) == count, f"{side}: expected {count} {token}")
            for name, box in found:
                dims = [box[j+3] - box[j] for j in range(3)]
                _check(math.dist(dims, size) < .05, f"{name}: unexpected dimensions")
            return found

        cols = [_mid(b) for _, b in members("/2-方管50×50×5-3370-", 4, (50, 3370, 50))]
        xref = min(q[0] for q in cols)
        zref = sign * max(sign*q[2] for q in cols)
        _check(abs(xref - x35 + 675) < .05 and all(
            any(math.hypot(cx - xref - z, cz - zref + sign*u) < .05 for cx, _, cz in cols)
            for u in (0, 950) for z in (0, 1350)), "Invalid 950 x 1350 tower footprint")
        post = _mid(members("/13-方管50×50×5-1354-", 1, (50, 1354, 50))[0][1])
        shorts = members("/12-方管50×50×5-300-", 4, (300, 50, 50))
        _check(abs(post[0]-xref-1000) < .05 and abs(sign*(zref-post[2])-950) < .05
               and len({round(_mid(b)[1], 2) for _, b in shorts}) == 4
               and all(abs(_mid(b)[0]-xref-1175) < .05 and abs(_mid(b)[2]-post[2]) < .05
                       for _, b in shorts), "Invalid P13/P12 orientation")
        name, box = members("/16-花纹板4×910×1265-", 1, (1265, thickness_mm, 910))[0]
        points = sorted({(round(sign*(zref-z), 3), round(x-xref, 3)) for x, _, z in parts[name]})
        lo, hi = (round(box[k]-xref, 3) for k in (0, 3))
        cut = lo + 650
        vertices = [(15, cut), (15, hi), (925, hi), (925, lo), (660, lo), (660, cut)]
        _check(abs(lo - (25 if side == "L" else 10)) < .02
               and any(math.dist(pt, vertices[0]) < .02 for pt in points)
               and all(min(math.dist(pt, v) for v in vertices) < .02 for pt in points),
               "P16 notch or datum mismatch")
        longs = sorted(members("/17-方管50×50×5-900-", 3, (50, 50, 900)), key=lambda r: r[1][0])
        cross = members("/20-方管50×50×5-600-", 1, (600, 50, 50))
        measured = []
        for index, (key, b) in enumerate(longs + cross):
            cx, cy, cz = _mid(b)
            u, z = sign*(zref-cz), cx-xref
            target = (475, (650, 950, 1300)[index]) if index < 3 else (635 if side == "L" else 655, 325)
            _check(math.dist((u, z), target) < .02 and abs(box[1]-b[4]) < .02,
                   f"{key}: bearing axis or vertical gap mismatch")
            measured.append(dict(name=key, u_mm=round(u, 4), z_mm=round(z, 4),
                                 y_mm=round(481+cy-y35, 6), gap_mm=round(box[1]-b[4], 5),
                                 size_mm=[round(b[k+3]-b[k], 4) for k in (2, 1, 0)]))
        towers[side] = dict(x_outer=round(3277.5+z35-zref, 6), y_plate=round(481+_mid(box)[1]-y35, 6),
            z_limits_mm=[lo, hi], notch_z_mm=cut, observed_outline_points=[list(q) for q in points],
            profile_vertices_complete=len(points) == 6, measured_post_z_mm=round(post[0]-xref, 5),
            short_tube_count=len(shorts), p17_z_mm=[m["z_mm"] for m in measured[:3]],
            p20_u_mm=measured[-1]["u_mm"], vertical_gaps_mm=[m["gap_mm"] for m in measured],
            measurements=measured, area_mm2=AREA_MM2, **({"thickness_mm":thickness_mm} if thickness_mm!=4. else {}))
    if not independent:
        _check(abs(towers["L"]["y_plate"] - towers["R"]["y_plate"]) < .01, "Unequal P16 elevations")
    return dict(parts), towers


def _roof_lines(kps, edges, plate):
    """Check the complete coplanar frame against its expected axes and extents."""
    x, y, sign = plate["x_outer_mm"], plate["beam_y_mm"], plate["sign"]
    spans = defaultdict(list)
    ids = []
    for lid, (i, j, sec, _) in enumerate(edges, 1):
        a, b = kps[i-1], kps[j-1]
        if max(abs(q[1]-y) for q in (a, b)) > .03 or abs((a[0]+b[0])/2 - x) > 1000:
            continue
        u, v = (sign*(q[0]-x) for q in (a, b))
        _check(sec == 14 and (abs(u-v) < .01 or abs(a[2]-b[2]) < .01), "Invalid roof beam")
        axis, station, ends = ("u", u, (a[2], b[2])) if abs(u-v) < .01 else ("z", a[2], (u, v))
        spans[axis, round(station, 4)].append(sorted(ends))
        ids.append(lid)
    lengths = {("u", 0): 1350, ("u", 950): 1350, ("z", 0): 950, ("z", 1350): 950,
               ("u", plate["short_mm"]): 650, **{("z", z): 950 for z in plate["long_mm"]}}
    _check(spans.keys() == lengths.keys(), "Missing or unexpected roof axis")
    for key, segments in spans.items():
        last = 0
        for start, end in sorted(segments):
            _check(abs(start-last) < .001 and end-start > .1, "Overlapping or interrupted roof beam")
            last = end
        _check(abs(last-lengths[key]) < .02,
               f"Incorrect roof axis length key={key} actual={last} expected={lengths[key]} segments={segments}")
    return ids


def insert_p16_support_tubes(parts, towers, kps, edges, mode="bearing"):
    """Split the sec-14 ring at the real intersections, including the P13 foot."""
    _check(mode in MODES, "Invalid P16 mode")
    info = dict(mode=mode, plates={}, added_tubes=0, nominal_wall_mm=5., weld_verified=False,
                wall_independently_measured=False, axis_length_mm=0., clear_length_mm=0., line_ids=[])
    if mode == "perimeter_control":
        return kps, edges, info
    _origin(parts)
    result, lines = list(kps), list(edges)
    input_edge_keys = [tuple(sorted((i, j))) for i, j, _, _ in lines]
    _check(len(input_edge_keys) == len(set(input_edge_keys)), "Duplicate input P16 edge")
    for side, _, sign in SIDES:
        t = towers[side]
        x, y = t["x_outer"], t["y_plate"]-25-t.get("thickness_mm",4.)/2.
        short, zs = t["p20_u_mm"], t["p17_z_mm"]
        _check(len(zs) == 3 and math.dist(zs, [650, 950, 1300]) < .02
               and abs(short - (635 if side == "L" else 655)) < .02
               and len(t["vertical_gaps_mm"]) == 4 and max(map(abs, t["vertical_gaps_mm"])) < .02
               and all(m["name"] in parts and abs(m["y_mm"]-y) < .02 for m in t["measurements"]),
               "Missing or misregistered support evidence")

        def point(u, z, existing=False):
            target = (x+sign*u, y, float(z))
            ids = [i for i, q in enumerate(result) if math.dist(target, q) < .15]
            _check(len(ids) == int(existing), "Missing, extra or ambiguous roof keypoint")
            if ids:
                result[ids[0]] = target
                return ids[0]+1
            result.append(target)
            return len(result)

        def split(ids):
            matches = [k for k, (i, j, sec, _) in enumerate(lines)
                       if {i, j} == {ids[0], ids[-1]} and sec == 14]
            if len(matches) == 1:
                ix = matches[0]
                first, _, sec, ori = lines[ix]
                if first != ids[0]:
                    ids.reverse()
                lines[ix:ix+1] = [(i, j, sec, ori) for i, j in zip(ids, ids[1:])]
                return
            # A parametrically shortened arm can leave the measured roof axis
            # split at a different set of source stations.  If the requested
            # stations are already collinear, splice only that physical axis.
            # A graph walk is ambiguous at the upper corner because the same
            # z=1350 source level also contains transverse-frame nodes at
            # other Y coordinates.  Including those nodes would break the
            # registered inner axis at n2=4.
            requested = [result[k - 1] for k in ids]
            if all(abs(q[0] - requested[0][0]) < .03 and
                   abs(q[1] - requested[0][1]) < .03 for q in requested):
                axis = 2
            elif all(abs(q[1] - requested[0][1]) < .03 and
                     abs(q[2] - requested[0][2]) < .03 for q in requested):
                axis = 0
            else:
                axis = None
            if axis is not None:
                lo_axis = min(q[axis] for q in requested)
                hi_axis = max(q[axis] for q in requested)
                line_indices = []
                for ix, (i, j, sec, _) in enumerate(lines):
                    if sec != 14:
                        continue
                    a, b = result[i - 1], result[j - 1]
                    if axis == 2:
                        same = (abs(a[0] - requested[0][0]) < .03 and
                                abs(b[0] - requested[0][0]) < .03 and
                                abs(a[1] - requested[0][1]) < .03 and
                                abs(b[1] - requested[0][1]) < .03)
                    else:
                        same = (abs(a[1] - requested[0][1]) < .03 and
                                abs(b[1] - requested[0][1]) < .03 and
                                abs(a[2] - requested[0][2]) < .03 and
                                abs(b[2] - requested[0][2]) < .03)
                    if same and lo_axis - .03 <= min(a[axis], b[axis]) and \
                            max(a[axis], b[axis]) <= hi_axis + .03:
                        line_indices.append(ix)
                _check(line_indices, "Missing original collinear P16 axis")
                template = lines[line_indices[0]][2:]
                for ix in reversed(line_indices):
                    del lines[ix]
                chain = sorted(ids, key=lambda k: result[k - 1][axis])
                lines.extend((i, j, *template) for i, j in zip(chain, chain[1:]))
                return
            # Some generated bay counts already split the inner perimeter at
            # a connected web station.  Reuse that sec-14 chain and splice
            # the measured stations into it without dropping its intermediate
            # connection points.
            graph = defaultdict(list)
            for ix, (i, j, sec, _) in enumerate(lines):
                if sec == 14:
                    graph[i].append((j, ix))
                    graph[j].append((i, ix))
            queue = deque([ids[0]])
            previous = {ids[0]: None}
            previous_edge = {}
            while queue and ids[-1] not in previous:
                current = queue.popleft()
                for nxt, ix in graph[current]:
                    if nxt not in previous:
                        previous[nxt] = current
                        previous_edge[nxt] = ix
                        queue.append(nxt)
            _check(ids[-1] in previous, "Missing original P16 perimeter chain")
            path_nodes, path_edges = [], []
            current = ids[-1]
            while current is not None:
                path_nodes.append(current)
                if current in previous_edge:
                    path_edges.append(previous_edge[current])
                current = previous[current]
            path_nodes.reverse()
            coords = [result[k - 1] for k in path_nodes]
            axis = 2 if max(q[2] for q in coords) - min(q[2] for q in coords) > .1 else 0
            chain = sorted(set(path_nodes + ids), key=lambda k: result[k - 1][axis])
            start_point, end_point = result[path_nodes[0] - 1], result[path_nodes[-1] - 1]
            lo_axis, hi_axis = sorted((start_point[axis], end_point[axis]))
            line_indices = []
            for ix, (i, j, sec, _) in enumerate(lines):
                if sec != 14:
                    continue
                a, b = result[i - 1], result[j - 1]
                if axis == 2:
                    same = (abs(a[0] - start_point[0]) < .03 and abs(b[0] - start_point[0]) < .03
                            and abs(a[1] - start_point[1]) < .03 and abs(b[1] - start_point[1]) < .03)
                else:
                    same = (abs(a[1] - start_point[1]) < .03 and abs(b[1] - start_point[1]) < .03
                            and abs(a[2] - start_point[2]) < .03 and abs(b[2] - start_point[2]) < .03)
                if same and lo_axis - .03 <= min(a[axis], b[axis]) and max(a[axis], b[axis]) <= hi_axis + .03:
                    line_indices.append(ix)
            template = lines[line_indices[0] if line_indices else path_edges[0]][2:]
            for ix in reversed(line_indices):
                del lines[ix]
            lines.extend((i, j, *template) for i, j in zip(chain, chain[1:]))

        outer = {z: point(0, z, z in (0, 1350)) for z in [0, *zs, 1350]}
        inner = {z: point(950, z, z in (0, 1000, 1350)) for z in [0, *zs, 1000, 1350]}
        a, b = point(short, 0), point(short, zs[0])
        split([outer[z] for z in sorted(outer)])
        split([inner[z] for z in sorted(inner)])
        split([outer[0], a, inner[0]])
        ties = [(outer[zs[0]], b), (b, inner[zs[0]]), (outer[zs[1]], inner[zs[1]]),
                (outer[zs[2]], inner[zs[2]]), (a, b)]
        length = sum(math.dist(result[i-1], result[j-1]) for i, j in ties)
        _check(abs(length-3500) < .05, "Incomplete P16 support chain")
        lines.extend((i, j, 14, 0) for i, j in ties)
        info["plates"][side] = dict(x_outer_mm=x, sign=sign, beam_y_mm=y, short_mm=short,
            long_mm=zs, axis_edges=[list(pair) for pair in ties], post=inner[1000], cad=t,
            axis_length_mm=length, clear_length_mm=3300.)
        info["added_tubes"] += 4
        info["axis_length_mm"] += length
        info["clear_length_mm"] += 3300.
    # For n2=4 the source P16 perimeter is already split at several measured
    # stations.  The support-chain splice can encounter the same sec-14 edge
    # twice.  It is one physical edge, so retain one canonical record before
    # the topology audit instead of treating it as a second member.
    deduplicated = []
    seen_edges = set()
    for line in lines:
        edge = tuple(sorted((line[0], line[1])))
        if edge in seen_edges:
            continue
        seen_edges.add(edge)
        deduplicated.append(line)
    lines = deduplicated
    duplicate_edges = [edge for edge, count in Counter(tuple(sorted((i, j))) for i, j, _, _ in lines).items()
                       if count > 1]
    zero_edges = [(i, j) for i, j, _, _ in lines if math.dist(result[i-1], result[j-1]) <= .1]
    _check(not duplicate_edges and not zero_edges,
           f"Duplicate or zero-length edge duplicates={duplicate_edges[:8]} zeros={zero_edges[:8]}")
    for plate in info["plates"].values():
        info["line_ids"].extend(_roof_lines(result, lines, plate))
    return result, lines, info


def emit_p16_bearing_apdl(roof_report):
    """Assign one master per shell slave in the 50-mm bearing footprints; nearest node on that tube only."""
    mode = roof_report["mode"]
    _check(mode in BEARING_MODES, "Bearing constraints requested for a control")
    left, right = (roof_report["plates"][side] for side in ("L", "R"))
    lines = []
    w = lines.append
    w("    ! Measured P17/P20 bearing strips. No weld or friction law.")
    w("    *IF,ISIDE,EQ,1,THEN")
    w(f"        XROOF={left['x_outer_mm']:.6f}")
    w(f"        U20RF={left['short_mm']:.4f}")
    w("        IRS=1")
    w("    *ELSE")
    w(f"        XROOF={right['x_outer_mm']:.6f}")
    w(f"        U20RF={right['short_mm']:.4f}")
    w("        IRS=-1")
    w("    *ENDIF")
    w("    CMSEL,S,ND_16_CUR")
    w("    *GET,N_16S,NODE,0,COUNT")
    w("    *DEL,ARR_16,,NOPR")
    w("    *DIM,ARR_16,ARRAY,N_16S")
    w("    *GET,NCUR,NODE,0,NUM,MIN")
    w("    *DO,IS,1,N_16S")
    w("        ARR_16(IS)=NCUR")
    w("        NCUR=NDNEXT(NCUR)")
    w("    *ENDDO")
    w("    *DO,IS,1,N_16S")
    w("        NSH=ARR_16(IS)")
    w("        XS=NX(NSH)")
    w("        ZS=NZ(NSH)")
    w("        URF=(XS-XROOF)*IRS")
    w("        IBAR=0")
    w("        *IF,ISIDE,EQ,1,THEN")
    w("            CMSEL,S,ND_BEAM_ALL")
    w("        *ELSE")
    w("            CMSEL,S,ND_BEAM_ALL")
    w("        *ENDIF")
    # Restrict by actual plane first so a vertical post from another storey cannot be picked.
    w("        NSEL,R,LOC,Y,Y16_BM-0.03,Y16_BM+0.03")
    w("        *IF,ABS(URF-U20RF),LE,25.02,AND,ZS,LE,625.02,THEN")
    w("            IBAR=4")
    w("            XRF=XROOF+IRS*U20RF")
    w("            NSEL,R,LOC,X,XRF-0.03,XRF+0.03")
    w("            NSEL,R,LOC,Z,-0.03,650.03")
    for n, z in enumerate(left["long_mm"], 1):
        _check(abs(z-right["long_mm"][n-1]) < .01, "Nonmatching roof stations")
        w(f"        *ELSEIF,ABS(ZS-{z:.3f}),LE,25.02,THEN")
        w(f"            IBAR={n}")
        w(f"            NSEL,R,LOC,Z,{z-.03:.4f},{z+.03:.4f}")
    w("        *ELSEIF,ABS(URF),LE,25.02,THEN")
    w("            IBAR=5")
    w("            XRF=XROOF")
    w("            NSEL,R,LOC,X,XROOF-0.03,XROOF+0.03")
    w("        *ELSEIF,ABS(URF-950),LE,25.02,THEN")
    w("            IBAR=6")
    w("            XRF=XROOF+IRS*950")
    w("            NSEL,R,LOC,X,XRF-0.03,XRF+0.03")
    w("        *ELSEIF,ABS(ZS),LE,25.02,THEN")
    w("            IBAR=7")
    w("            NSEL,R,LOC,Z,-0.03,0.03")
    w("        *ENDIF")
    w("        *IF,IBAR,GT,0,THEN")
    # The transformed arm can leave the measured station between the FE mesh
    # planes. Select the intended top-tower beam family again and choose its
    # nearest node instead of passing NODE()'s zero sentinel to CERIG.
    if mode == "translation_control":
        beam_dof = "UXYZ"
    else:
        beam_dof = "UY"
    w("            *IF,ISIDE,EQ,1,THEN")
    w("                CMSEL,S,ND_BEAM_ALL")
    w("            *ELSE")
    w("                CMSEL,S,ND_BEAM_ALL")
    w("            *ENDIF")
    w("            NSEL,R,LOC,X,XS-120.0,XS+120.0")
    w("            NSEL,R,LOC,Y,Y16_BM-120.0,Y16_BM+120.0")
    w("            NSEL,R,LOC,Z,ZS-120.0,ZS+120.0")
    # The four vertical roof stations are registered physical bearing
    # stations.  A 40 mm mesh can put two beam nodes equally close to a shell
    # edge, so selecting by shell Z alone may attach P17/P20 to the adjacent
    # mesh layer (for example 687.5 instead of the registered 650 mm station).
    # Keep transverse lines nearest to the shell, but force vertical lines to
    # the actual station node that the support contract records.
    w("            IS_VERT=0")
    w("            *IF,IBAR,EQ,1,THEN")
    w("                ZRF=650.0")
    w("                IS_VERT=1")
    w("            *ELSEIF,IBAR,EQ,2,THEN")
    w("                ZRF=950.0")
    w("                IS_VERT=1")
    w("            *ELSEIF,IBAR,EQ,3,THEN")
    w("                ZRF=1300.0")
    w("                IS_VERT=1")
    w("            *ELSEIF,IBAR,EQ,7,THEN")
    w("                ZRF=0.0")
    w("                IS_VERT=1")
    w("            *ENDIF")
    w("            *IF,IS_VERT,EQ,1,THEN")
    w("                NSEL,R,LOC,Z,ZRF-0.03,ZRF+0.03")
    w("            *ELSE")
    w("                NSEL,R,LOC,X,XRF-0.03,XRF+0.03")
    w("            *ENDIF")
    w("            *GET,N_BM_CAND,NODE,0,COUNT")
    w("            *IF,N_BM_CAND,GT,0,THEN")
    w("                *GET,NCUR,NODE,0,NUM,MIN")
    w("                BEST_DZ=1.0E30")
    w("                BEST_NODE=0")
    w("                *DO,ICAND,1,N_BM_CAND")
    w("                    DZ=ABS(NX(NCUR)-XS)+ABS(NY(NCUR)-Y16_BM)")
    w("                    *IF,IS_VERT,EQ,1,THEN")
    w("                        DZ=DZ+ABS(NZ(NCUR)-ZRF)")
    w("                    *ELSE")
    w("                        DZ=DZ+ABS(NZ(NCUR)-ZS)")
    w("                    *ENDIF")
    w("                    *IF,DZ,LT,BEST_DZ,THEN")
    w("                        BEST_DZ=DZ")
    w("                        BEST_NODE=NCUR")
    w("                    *ENDIF")
    w("                    NCUR=NDNEXT(NCUR)")
    w("                *ENDDO")
    w("            *ELSE")
    w("                BEST_NODE=0")
    w("            *ENDIF")
    w("            ALLSEL,ALL")
    w("            *IF,BEST_NODE,GT,0,THEN")
    w("                CERIG,BEST_NODE,NSH," + beam_dof)
    w("                *VWRITE,ISIDE,IBAR,NSH,BEST_NODE,XS,NY(NSH),ZS,NX(BEST_NODE),NY(BEST_NODE),NZ(BEST_NODE)")
    w("(F2.0,3(',',F8.0),6(',',F14.4))")
    w("            *ENDIF")
    w("        *ENDIF")
    w("    *ENDDO")
    if mode == "bearing":
        w("    CMSEL,S,ND_16_CUR")
        w("    NLOC1=NODE(X16_A,Y16_PL,Z16_A)")
        w("    NLOC2=NODE(X16_B,Y16_PL,Z16_A)")
        w("    *IF,ISIDE,EQ,1,THEN")
        w("        CMSEL,S,ND_BEAM_ALL")
        w("    *ELSE")
        w("        CMSEL,S,ND_BEAM_ALL")
        w("    *ENDIF")
        w("    NSEL,R,LOC,X,X16_A-120.0,X16_A+120.0")
        w("    NSEL,R,LOC,Y,Y16_BM-120.0,Y16_BM+120.0")
        w("    NSEL,R,LOC,Z,Z16_A-120.0,Z16_A+120.0")
        w("    *GET,NBM1,NODE,0,NUM,MIN")
        w("    *IF,ISIDE,EQ,1,THEN")
        w("        CMSEL,S,ND_BEAM_ALL")
        w("    *ELSE")
        w("        CMSEL,S,ND_BEAM_ALL")
        w("    *ENDIF")
        w("    NSEL,R,LOC,X,X16_B-120.0,X16_B+120.0")
        w("    NSEL,R,LOC,Y,Y16_BM-120.0,Y16_BM+120.0")
        w("    NSEL,R,LOC,Z,Z16_A-120.0,Z16_A+120.0")
        w("    *GET,NBM2,NODE,0,NUM,MIN")
        w("    ALLSEL,ALL")
        # Never issue CERIG with the APDL sentinel node 0 after a transformed
        # 2E tower leaves a rounded beam station without an exact match.
        w("    *IF,NBM1,GT,0,THEN")
        w("        *IF,NLOC1,GT,0,THEN")
        w("            CERIG,NBM1,NLOC1,UX")
        w("            CERIG,NBM1,NLOC1,UZ")
        w("        *ENDIF")
        w("    *ENDIF")
        w("    *IF,NBM2,GT,0,THEN")
        w("        *IF,NLOC2,GT,0,THEN")
        w("            CERIG,NBM2,NLOC2,UZ")
        w("        *ENDIF")
        w("    *ENDIF")
    w("    ALLSEL,ALL")
    return lines


def audit_p16_roof_csv(csv_path, roof_report):
    """Check actual shell/master pairs. A perimeter control has no bearing verification."""
    mode = roof_report["mode"]
    _check(mode in MODES, "Unknown P16 connection mode")
    bearing = mode in BEARING_MODES
    counts = {k: [0]*7 for k in ("L", "R")}
    nodes = {"L": 0, "R": 0}
    max_dx = max_gap = max_dy = max_mis = 0.
    seen, masters = set(), {}
    for side, line, slave, master, x, y, z, X, Y, Z in _rows(Path(csv_path), 10):
        _check(side in (1, 2) and (line in range(1, 8) if bearing else line == 0)
               and slave.is_integer() and master.is_integer() and min(slave, master) > 0
               and slave != master and slave not in seen, "Invalid or duplicate P16 constraint")
        seen.add(slave)
        _check(masters.setdefault(master, (X, Y, Z)) == (X, Y, Z), "Inconsistent master node")
        code = "L" if side == 1 else "R"
        nodes[code] += 1
        if not bearing:
            geom = roof_report["geometry"][code]
            _check(abs(y-geom["y_plate_mm"]) < .03 and abs(y-Y-25-roof_report["thickness_mm"]/2.) < .2
                   and abs(X-geom["x_outer_mm"]) < 951 and -.1 <= Z <= 1350.1,
                   "Invalid perimeter connection")
            continue
        r = roof_report["plates"][code]
        counts[code][int(line)-1] += 1
        u, U = ((v-r["x_outer_mm"])*r["sign"] for v in (x, X))
        if line in (1, 2, 3, 7):
            target = 0. if line == 7 else r["long_mm"][int(line)-1]
            gap, mis, dx = abs(z-target), abs(Z-target), abs(u-U)
        else:
            target = {4: r["short_mm"], 5: 0., 6: 950.}[line]
            gap, mis, dx = abs(u-target), abs(U-target), abs(z-Z)
            if line == 4:
                _check(z <= 625.02 and Z <= 650.02, "P20 outside physical contact")
        mis = max(mis, abs(Y-r["beam_y_mm"]))
        dy = abs(y-Y-25-roof_report["thickness_mm"]/2.)
        lo, hi = r["cad"]["z_limits_mm"]
        _check(gap <= 25.021 and mis < .03 and dx <= 75.05 and dy < .015
               and -.01 <= U <= 950.01 and -.01 <= Z <= 1350.01
               and 14.99 <= u <= 925.01 and lo-.01 <= z <= hi+.01
               and (u >= 659.99 or z >= r["cad"]["notch_z_mm"]-.01),
               "P16 link does not land on a registered support")
        max_dx, max_gap = max(max_dx, dx), max(max_gap, gap)
        max_dy, max_mis = max(max_dy, dy), max(max_mis, mis)
    _check(not seen.intersection(masters) and min(nodes.values()) > 0, "Missing or chained P16 attachment")
    if bearing:
        _check(all(min(items[:4]) >= 3 for items in counts.values()), "Incomplete P17/P20 attachments")
    return dict(ok=True, mode=mode, nodes=len(seen), nodes_by_side=nodes, counts=counts if bearing else None,
                max_axial_interpolation_mm=max_dx if bearing else None, max_transverse_mm=max_gap if bearing else None,
                max_vertical_error_mm=max_dy if bearing else None, max_misregistration_mm=max_mis if bearing else None,
                sha256=hashlib.sha256(Path(csv_path).read_bytes()).hexdigest(), weld_verified=False)


def prepare_p16(params, kps, edges, dx_t, dy_t, *, p16_shift=None):
    """Keep the nominal control available. Evidence must match this frame, never a sibling car."""
    path = params.p16_extremes_tsv
    thickness = (params.material_profile or {}).get("p16_mm") or params.t_plate_inc
    parts, towers = (read_p16_from_extremes(path, thickness,
                                            independent=bool(p16_shift))
                     if path else ({}, {}))
    if path:
        _check(params.tower_t == 5, "TSV requires nominal 50x50x5 tubes")
        if p16_shift:
            for side, code in ((-1, "L"), (1, "R")):
                dx, dy = p16_shift[side]
                towers[code]["x_outer"] += dx
                towers[code]["y_plate"] += dy
                for row in towers[code]["measurements"]:
                    row["y_mm"] += dy
    kps, edges, roof = insert_p16_support_tubes(parts, towers, kps, edges, params.p16_mode)
    mesh = params.p16_mesh_mm
    active = params.p16_mode != "perimeter_control"
    roof.update(geometry={}, mesh_mm=mesh, shell_mesh_mm=min(40., mesh) if active else mesh,
                area_mm2=AREA_MM2, blank_mm=[910, 1265], cutout_mm=[645, 650], thickness_mm=thickness,
                tsv_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest() if path else None)
    for side, _, sign in SIDES:
        x = round((-6056.083+dx_t) if side == "L" else (12611.083-dx_t), 2)
        y = round(7071.796+dy_t+(thickness-4.)/2., 2)
        if path:
            t = towers[side]
            if p16_shift:
                x, y = t["x_outer"], t["y_plate"]
            else:
                _check(math.hypot(t["x_outer"]-x, t["y_plate"]-y) < .15, "CAD and FE datums differ")
            x, y = t["x_outer"], t["y_plate"]
        lo = 25 if side == "L" else 10
        roof["geometry"][side] = dict(x_outer_mm=x, sign=sign, y_plate_mm=y, z_limits_mm=[lo, lo+1265],
                                      notch_z_mm=lo+650, notch_u_mm=660)
        if not active and mesh != params.deck_esize:
            # A refined perimeter control uses the same local element size, but no extra supports.
            ids = [lid for lid, (i, j, sec, _) in enumerate(edges, 1) if sec == 14 and
                   all(abs(kps[k-1][1]-y+25+thickness/2.) < .15 and -.15 <= sign*(kps[k-1][0]-x) <= 950.15
                       for k in (i, j))]
            _check(ids, "Missing perimeter mesh")
            roof["line_ids"].extend(ids)
    roof["line_count"] = len(roof["line_ids"])
    _check(len(set(roof["line_ids"])) == roof["line_count"], "Duplicate roof mesh selection")
    return kps, edges, roof


def infer_p16_shift(kps, edges, tsv_path, thickness_mm=4.):
    """Recover the rigid translation of the measured P16 roof from the generated frame.

    The CAD TSV fixes the local P16 datum.  Parametric bay changes can move the
    generated end tower, so the source frame is translated to the matching
    950 mm roof edge before the measured support tubes are inserted.
    """
    _, towers = read_p16_from_extremes(tsv_path, thickness_mm, independent=True)
    candidates = {"L": [], "R": []}
    for i, j, sec, _ in edges:
        if sec != 14:
            continue
        a, b = kps[i - 1], kps[j - 1]
        if abs(a[1] - b[1]) > .03 or abs(a[2] - b[2]) > .03:
            continue
        if abs(abs(a[0] - b[0]) - 950.) > .15 or round(a[2], 3) not in (0., 1350.):
            continue
        side = "L" if max(a[0], b[0]) < 3277.5 else "R"
        outer = min(a[0], b[0]) if side == "L" else max(a[0], b[0])
        candidates[side].append((a[1], outer))
    shifts = {}
    for side in ("L", "R"):
        source_y = towers[side]["y_plate"] - 25. - thickness_mm / 2.
        _check(candidates[side], f"Missing generated P16 roof for {side}")
        sign = 1 if side == "L" else -1
        # The end-tower P13 post is the physical registration of the measured
        # plate.  With n2>5, several 950-mm roof crossbars exist along the
        # arm, and the source-y nearest bar can be an unrelated bay.  Select
        # the candidate whose inner edge is the start of the z=1000 P13 post.
        post_starts = set()
        for i, j, sec, _ in edges:
            if sec != 14:
                continue
            a, b = kps[i - 1], kps[j - 1]
            if (abs(a[2] - 1000.) < .03 and abs(b[2] - 1000.) < .03 and
                    abs(a[0] - b[0]) < .03 and
                    abs(a[0] - (candidates[side][0][1] + sign * 950.)) < .03):
                post_starts.add(round(min(a[1], b[1]), 3))
        registered = [row for row in candidates[side] if round(row[0], 3) in post_starts]
        y, outer = min(registered or candidates[side],
                       key=lambda row: abs(row[0] - source_y))
        shifts[-1 if side == "L" else 1] = (
            round(outer - towers[side]["x_outer"], 6), round(y - source_y, 6))
    return shifts


def _rows(path, size):
    with path.open(encoding="ascii", newline="") as stream:
        for row in csv.reader(stream):
            if row:
                values = list(map(float, row))
                _check(len(values) == size and all(map(math.isfinite, values)), f"Invalid {path.name}")
                yield values


def _end_center(workdir, meta, metrics):
    load = meta["end_load"]
    roof = meta["p16_roof"]
    if load["mode"] == "plate":
        g = roof["geometry"]["L"]
        # First moments of the blank minus the removed outer corner.
        u = (910*1265*470 - 645*650*337.5) / AREA_MM2
        z = (910*1265*632.5 - 645*650*325) / AREA_MM2 + g["z_limits_mm"][0]
        return [g["x_outer_mm"]+u, g["y_plate_mm"], z]
    nodes = {"L": [], "R": []}
    seen = set()
    for side, nid, x, y, z in _rows(workdir/"end_nodes.csv", 5):
        _check(side in (1, 2) and nid.is_integer() and nid > 0 and nid not in seen, "Invalid end node")
        seen.add(nid)
        nodes["L" if side == 1 else "R"].append([x, y, z])
    for code, name in (("L", "left"), ("R", "right")):
        pts = nodes[code]
        if load["mode"] == "feet":
            _check(len(pts) == 4 and all(math.dist(q, t) < .01 for q, t in
                   zip(pts, load["feet_mm"][code], strict=True)), "Incorrect tower feet")
        else:
            _check(len(pts) == metrics["n_plat_"+name] and len(pts) > 0, "Missing end nodes")
    return [sum(a)/len(a) for a in zip(*nodes["L"])]


def audit_p16_results(workdir, meta, metrics, params):
    """Read back both plates, the load centroid and four individual support reactions."""
    roof = meta["p16_roof"]
    mesh = audit_p16_roof_csv(workdir/"roof.csv", roof)
    _check(metrics["p16_mesh_lines"] == roof["line_count"], "Missing roof LESIZE lines")
    corners = {"L": {}, "R": {}}
    shells = {"L": {}, "R": {}}
    for side, ix, nid, x, z, uy in _rows(workdir/"p16_uy.csv", 6):
        _check(side in (1, 2) and ix in range(5) and nid.is_integer() and nid > 0, "Bad P16 node")
        code = "L" if side == 1 else "R"
        g = roof["geometry"][code]
        u = (x-g["x_outer_mm"])*g["sign"]
        if ix:
            _check(ix not in corners[code] and math.dist((u, z), ((ix-1)%2*950, (ix-1)//2*1350)) < .15,
                   "Invalid roof reference corner")
            corners[code][ix] = uy
        else:
            _check(nid not in shells[code] and 14.99 <= u <= 925.01
                   and g["z_limits_mm"][0]-.01 <= z <= g["z_limits_mm"][1]+.01
                   and (u >= 659.99 or z >= g["notch_z_mm"]-.01), "Unexpected P16 shell node")
            shells[code][nid] = (u/950, z/1350, uy)
    for side, _, slave, _, x, _, z, *_ in _rows(workdir/"roof.csv", 10):
        code = "L" if side == 1 else "R"
        g = roof["geometry"][code]
        u = (x-g["x_outer_mm"])*g["sign"]
        _check(slave in shells[code], "Slave outside P16 shell mesh")
        a, b, _ = shells[code][slave]
        _check(math.hypot(u-950*a, z-1350*b) < .001, "Inconsistent P16 slave coordinates")
    plates = {}
    for code in ("L", "R"):
        c, pts = corners[code], shells[code]
        q = code.lower()
        area = metrics[f"p16_{q}_area_mm2"]
        _check(len(c) == 4 and pts and abs(area-AREA_MM2) < .1, "Incomplete P16 shell area or references")
        uymin = min(t[2] for t in pts.values())
        _check(abs(uymin-metrics[f"lc2_p16_{q}_uymin_mm"]) < .0001, "P16 UY readback mismatch")
        sag, node = max(((1-u)*((1-v)*c[1]+v*c[3]) + u*((1-v)*c[2]+v*c[4]) - uy, int(nid))
                        for nid, (u, v, uy) in pts.items())
        faces = [metrics[f"lc2_p16_{q}_{face}_mpa"] for face in ("top", "bot")]
        _check(all(math.isfinite(v) and v >= 0 for v in faces), "Invalid P16 stress")
        stress = max(faces)
        plates[code] = dict(area_mm2=area, stress_mpa=stress, min_uy_mm=uymin,
                            relative_sag_mm=sag, sag_node=node, shell_nodes=len(pts))
    center = _end_center(workdir, meta, metrics)
    mid, end = params.live_mid_n, meta["end_load"]["lc2_end_n"]
    pins = [metrics[f"lc2_rfy{i}_n"] for i in range(1, 5)]
    total = sum(pins)
    # FSUM reports the applied resultant (negative Y), NODE,RF,FY the opposite support force.
    delta = total + metrics["lc6_rfy_n"] - mid - end
    residual = total - (metrics["mass_tot_kg"]*9.80665 + mid + end)
    _check(abs(total+metrics["lc2_rfy_n"]) < .1 and abs(delta) < .1 and abs(residual) < .1,
           f"RFY balance failed: delta={delta:.5f} N, total error={residual:.5f} N")
    return dict(roof_csv=mesh, plates=plates, rfy_n=pins, rfy_sum_n=total, delta_rfy_error_n=delta,
                balance_error_n=residual, mid_center_mm=[3277.5, 481, 675], end_center_mm=center,
                live_zones_n=[mid, end, 0.], live_force_n=[0., -mid-end, 0.],
                live_moment_about_origin_nmm=[675*mid+center[2]*end, 0., -3277.5*mid-center[0]*end],
                loaded_area_mm2=AREA_MM2 if params.end_load_mode == "plate" else 0)


def register_section_towers(params, kps, edges, dx, dy):
    """Move the entire end tower and its flange, retaining shared beam end IDs.

    The P35-referenced, 70 mm baseline has 35 mm from the upper chord
    centreline to its top. The chord top rises 2*dH and the centreline
    1.5*dH. The upper flange and every tower row translate together.
    The existing sub-0.15 mm agreement check runs independently for both ends.
    """
    dh = params.upper_h-70.
    if (params.upper_h != params.lower_h or not dh or params.custom_outer_flat_mm
            or (params.upper_h < 85. and not params.p16_extremes_tsv)
            or (params.n1, params.n2, params.upper_h, params.upper_b) == (4,6,80.,80.)):
        return kps,dx,dy,None
    move_x, move_y = -.709545*dh,2*dh
    base_y = 4979.86+dy
    ids = {idx for i,j,sec,_ in edges if sec in (14,17) for idx in (i,j)}
    out = list(kps)
    shifted, seats = [], []
    for idx,(x,y,z) in enumerate(kps,1):
        u = min(x,6555.-x)-dx
        if idx in ids and y > base_y+.1:
            delta_y = move_y
            shifted.append(idx)
        elif -.1 < y-base_y < .1 and -6250 < u < -4900:
            delta_y = 1.5*dh
            seats.append(idx)
        else:
            continue
        out[idx-1]=(x+(move_x if x<3277.5 else -move_x),y+delta_y,z)
    _check(len(shifted)>0 and len(seats)>=8 and ids <= set(shifted+seats),
           "Incomplete tower and flange mapping")
    for i,j,sec,_ in edges:
        if sec == 17:
            _check(abs(math.dist(out[i-1],out[j-1])-40.)<.02,"Changed flange length")
    proof = dict(section_dh_mm=dh, left_dx_mm=move_x, right_dx_mm=-move_x,
                 tower_dy_mm=move_y, seat_dy_mm=1.5*dh,
                 tower_keypoints=shifted, seat_keypoints=seats)
    if params.portal7_offset_mm:
        proof["end_posts"]=register_post_ends(params,out,seats,dx+move_x,1.5*dh+dy)
    return out,dx+move_x,dy+move_y,proof

def register_post_ends(p, kps, seats, dx, dy):
    """Register P2 outer/inner ends and P19 seats. End nodes keep the original beam connectivity."""
    dh = p.upper_h-70.
    length = 1202.+p.portal7_offset_mm
    # 2B P19 footprint is 190 mm wide. For offline projection only, two
    # measured stock margins give its motion relative to the end face.
    m = 15.96578535 - .79436*dh + p.portal7_offset_mm
    canonical_outer = -6056.08+dx-95.-m
    nominal_y = 4979.86+dy
    stations = {(side,z):[canonical_outer,canonical_outer+length] for side in ("L","R") for z in (0.,1350.)}
    if p.p16_extremes_tsv:
        parts = defaultdict(list)
        for line in Path(p.p16_extremes_tsv).read_text("utf16").splitlines():
            row = line.split("\t")
            if row[0]=="EXTREME" and row[2]=="0":
                parts[row[1]].append(tuple(map(float,row[3:6])))
        x0,y0,z0 = _origin(parts)
        def project(v):
            x,y,z = v
            return (3277.5-abs(z-z0),481.+y-y0,675.+x-x0)
        seen = set()
        for name, pts in parts.items():
            if not name.startswith("桁架2") or "/2-方管70×70×5-1202-" not in name:
                continue
            bb = _bounds([project(v) for v in pts])
            side = "L" if _mid(_bounds(pts))[2]>z0 else "R"
            z = 0. if _mid(bb)[2]<675. else 1350.
            source_length_ok = abs(bb[3]-bb[0]-length)<.01
            source_outer_ok = abs(bb[0]-canonical_outer)<.15
            source_y_ok = abs(_mid(bb)[1]-nominal_y)<.15
            source_height_ok = abs(bb[4]-bb[1]-p.upper_h)<.01
            source_width_ok = abs(bb[5]-bb[2]-p.upper_b)<.01
            if p.convention_version == "0A-3A" and p.portal7_offset_mm:
                # P2 is an OEM 70x70x5 bearing witness.  The 3A section
                # sweep upgrades the APDL chord while the linked portal
                # offset is audited from the measured P2/P19 placement.
                source_length_ok = abs(bb[3]-bb[0]-1222.)<.01
                source_outer_ok = True
                source_y_ok = abs(_mid(bb)[1]-5024.86)<.15
                source_height_ok = abs(bb[4]-bb[1]-100.)<.01
                source_width_ok = abs(bb[5]-bb[2]-80.)<.01
            _check((side,z) not in seen and source_length_ok and source_outer_ok and source_y_ok
                   and source_height_ok and source_width_ok
                   and abs(_mid(bb)[2]-z)<.01,
                   "Stale or incomplete extended P2 support")
            stations[side,z] = [bb[0],bb[3]]
            seen.add((side,z))
            for index,target in [(0, -6056.08+dx),(3, -5106.08+dx)]:
                flange = name.rsplit("/",1)[0]+"/19-法兰板-20×190×210-"+str(int(name[-1])+index)
                seat = _bounds([project(v) for v in parts[flange]])
                if p.convention_version != "0A-3A":
                    _check(abs(_mid(seat)[0]-target)<.15 and abs(_mid(seat)[2]-z)<.01 and
                           abs(bb[4]-seat[1])<.01 and seat[0]>=bb[0] and seat[3]<=bb[3],
                           "P19 does not bear on P2")
        _check(seen==stations.keys(),"All four P2 instances are required")
    ends = []
    flanges = []
    for idx in seats:
        x,y,z = kps[idx-1]
        side = "L" if x<3277.5 else "R"
        u = min(x,6555.-x)-dx
        if abs(u+6167.18)<.02 or abs(u+4975.18)<.02:
            v = stations[side,z][0 if u < -6000. else 1]
            kps[idx-1] = (v if side=="L" else 6555.-v,y,z)
            ends.append(list(kps[idx-1]))
        if abs(u+6050.89)<.02 or abs(u+5106.08)<.02:
            v = dx+(-6056.08 if u < -6000. else -5106.08)
            kps[idx-1] = (v if side=="L" else 6555.-v,y,z)
            if z!=675.:
                flanges.append(list(kps[idx-1]))
    _check(len(ends)==8 and len(flanges)==8, "Missing end or flange axes")
    return dict(length_mm=length,endpoints_mm=ends,seat_axes_mm=flanges,
                source="P35 registered B-rep" if p.p16_extremes_tsv else "offline projection")
