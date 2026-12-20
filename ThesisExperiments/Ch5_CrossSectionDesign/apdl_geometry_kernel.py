"""P12 station registration and beam audits, in the P35-centred APDL frame (mm)."""
from collections import Counter, defaultdict
import math

X_SYM = 3277.50
RAIL_Z = (50., 1300.)
CONVENTION_VERSION = "0A-2E"


def _stringer_id(a, b, sec):
    """Identify longitudinal P12 lines only. Leave treads, drops and the roof untouched."""
    if not (sec == 19 and a[2] == b[2] and a[2] in RAIL_Z
            and abs(a[0] - b[0]) > .05 and min(a[1], b[1]) > 650.0
            and (a[0] - X_SYM) * (b[0] - X_SYM) > 0):
        return None
    return (-1 if a[0] < X_SYM else 1, a[2])


def _order_baseline_stringers(stairs):
    """Reuse every measured joint once. Never remove a short but distinct connection."""
    by_rail = defaultdict(list)
    for ln in stairs:
        a, b = [tuple(ln[axis+j] for axis in "xyz") for j in ("1", "2")]
        key = _stringer_id(a, b, ln["elem_sec"])
        if key is not None:
            by_rail[key].append((ln, a, b))
    if len(by_rail) != 4:
        raise RuntimeError("P12 needs four complete baseline stringers")
    for (direction, z), rows in by_rail.items():
        if any(u[2] != v[1] for u, v in zip(rows, rows[1:])):
            raise RuntimeError(f"Discontinuous P12 input at side {direction}, z={z}")
        seq = [rows[0][1]] + [row[2] for row in rows]
        if len(set(seq)) != len(seq):
            raise RuntimeError("Repeated P12 source joint")
        seq.sort(key=lambda pt: direction * pt[0])
        for (ln, _, _), a, b in zip(rows, seq, seq[1:]):
            for axis, x, y in zip("xyz", a, b):
                ln[axis+"1"], ln[axis+"2"] = x, y


def register_root(lines, dx, seat, arm):
    """Reinsert the two real stations in axial order, before point merging.

    P20 is transverse. The post on the face of the truss follows the outer
    pattern. Their projections may exchange order without swapping the
    transverse beam, brace or upright. Only the *joint* on the post centreline
    is interpolated, between the unchanged seat and its next chord neighbour.
    """
    flange_x = -739.71 + dx
    post_x = -935.57 + dx - arm * 45 / 53
    if post_x + 25 >= flange_x:
        raise ValueError("First 50 mm upright reaches the flange station")
    result = []
    for side in (-1, 1):
        def mirror(x):
            return x if side == -1 else 2 * X_SYM - x
        for z in (0., 1350.):
            def point(edge, end):
                return (mirror(edge["x"+end]), edge["y"+end])
            segments = [e for e in lines if e["elem_sec"] == 12 and not e["kori"]
                        and e["z1"] == e["z2"] == z
                        and any(abs(point(e, "1")[0] - x) < .001 for x in (flange_x, seat[0], post_x))
                        and point(e, "2")[0] < flange_x]
            # Follow the source chain, never a sorted list of unrelated members.
            def one(start):
                match = [e for e in segments if math.dist(point(e, "1"), start) < .001]
                if len(match) != 1:
                    raise ValueError("Ambiguous lower chord root")
                return match[0]
            start = (flange_x, 460.01)
            first = one(start)
            second = one(seat)
            post = point(second, "2")
            third = one(post)
            end = point(third, "2")
            if (math.dist(point(first, "2"), seat) > .001 or abs(post[0]-post_x) > .001
                    or not end[0] < min(post_x, seat[0]) < max(post_x, seat[0]) < flange_x):
                raise ValueError("Unmapped P20 / first upright chain")
            inner = post_x > seat[0]
            ref = start if inner else end
            y = seat[1] + (post_x-seat[0])*(ref[1]-seat[1])/(ref[0]-seat[0])
            joint = (post_x, y)
            if math.dist(joint, seat) <= .6:
                raise ValueError("P20 and first upright require a common seat review (<=0.6 mm)")
            posts = [(e, j) for e in lines if e["elem_sec"] == 13 for j in ("1", "2")
                     if e["z"+j] == z and math.dist(point(e, j), post) < .001]
            if len(posts) != 1:
                raise ValueError("Expected one first upright at each lower chord")
            web, j = posts[0]
            web["y"+j] = y
            path = [start, joint, seat, end] if inner else [start, seat, joint, end]
            for edge, a, b in zip((first, second, third), path, path[1:]):
                for j, (x, y0) in zip(("1", "2"), (a, b)):
                    edge["x"+j], edge["y"+j] = mirror(x), y0
            result.append(dict(side=side, z_mm=z, order="web_P20" if inner else "P20_web",
                               seat_mm=seat, original_web_mm=post, joint_mm=joint,
                               min_pitch_mm=min(math.dist(a, b) for a, b in zip(path, path[1:]))))
    return result


def register_guard_stubs(points, edges, stubs):
    """Reunite guard rails at the elevation of their transverse socket.

    In the CSV each 40 mm SEC19 stub runs exactly on Z. One repeated bay
    rises 644.528 mm, while the source coordinates have 0.01 mm precision.
    After splicing, a longitudinal SEC15 endpoint can otherwise win the KP
    lookup on one side of a stub, and a SEC13 post on the other side.
    Only the rail node can move and only within the source rounding error.
    """
    incident = defaultdict(list)
    for a,b,section,_ in edges:
        incident[a].append(section)
        incident[b].append(section)
    changes = []
    for post,rail in stubs:
        x,y,z = points[post-1]
        u,v,w = points[rail-1]
        if abs(u-x) < 1.e-9 and abs(v-y) < 1.e-9:
            continue
        if (abs(u-x) > 1.e-9 or abs(v-y) > .005 or 13 not in incident[post]
                or sorted(incident[rail]) != [15,15,19] or abs(z-w) != 40):
            raise ValueError("Unexpected guard stub at inclined splice")
        changes.append(dict(post=post, rail=rail, before_mm=(u,v,w), after_mm=(x,y,w)))
        points[rail-1] = (x,y,w)
    return changes


def register_p12_faces(frame, ties, rungs, side=None):
    """Place a shared bearing point on the 50 mm tie face, never shift P13.

    The ties and rung axes are still distinct source records here. A sliver
    between the two attachment points cannot be a P12 element. For an
    interior tie only, locate its rail-side contact vertically over P13 on
    the same rail line. The frame end of the transverse stub stays fixed.
    The spatial merge and the independent vertical link check remain exact.
    """
    a, b = max(ties), min(ties)
    slope = (b[1]-a[1])/(b[0]-a[0])
    contacts = {}
    if side not in (None, -1, 1):
        raise ValueError("side must be -1, 1 or None")
    for idx, (x, y) in enumerate(rungs):
        projected = (x, a[1]+(x-a[0])*slope)
        for tie in ties:
            if abs(tie[0]-x) <= .05 or min(math.dist(tie, projected), math.dist(tie, (x,y+10.46))) > .6:
                continue
            if (tie in (a,b) or idx in contacts or projected[1]-y <= .6
                    or math.dist(tie, projected) > .6):
                raise ValueError("Ambiguous P12 contact on transverse tie")
            roles = set()
            for e in frame:
                if e["elem_sec"] != 19:
                    continue
                for j, k in (("1", "2"), ("2", "1")):
                    z = e["z"+j]
                    if (z not in RAIL_Z or (z, e["z"+k]) not in ((50.,0.), (1300.,1350.))):
                        continue
                    line_side = -1 if e["x"+j] < X_SYM else 1
                    if side is not None and line_side != side:
                        continue
                    def mx(u):
                        return u if line_side < 0 else 2*X_SYM-u
                    if any(math.dist((mx(e["x"+t]), e["y"+t]), tie) > .001 for t in (j,k)):
                        continue
                    e["x"+j], e["y"+j] = mx(x), projected[1]
                    roles.add((line_side,z))
            expected_roles = 2 if side is not None else 4
            if len(roles) != expected_roles:
                raise ValueError("Partial P12 tie seat")
            contacts[idx] = dict(source="frame_tie/P13_drop", rung_index=idx,
                                 frame_mm=tie, seat_mm=projected, tread_mm=(x,y),
                                 contact_offset_mm=math.dist(tie,projected), roles=sorted(roles))
    return contacts


def _staged_p12(points, lines, fixed_links=None):
    """Identify temporary near-coincident stations by their neighbours, never by slope alone."""
    ties, drops = set(), {}
    for i, j, sec, _ in lines:
        if sec != 19:
            continue
        a, b = points[i-1], points[j-1]
        if abs(a[0]-b[0]) >= .001:
            continue
        if a[2] == b[2] in RAIL_Z and abs(abs(a[1]-b[1])-10.46) < .025:
            high, low = (i, j) if a[1] > b[1] else (j, i)
            if high in drops:
                raise RuntimeError("Ambiguous P12 rung link")
            drops[high] = low
        if abs(a[1]-b[1]) < .001 and abs(abs(a[2]-b[2])-50) < .001:
            if a[2] in RAIL_Z and b[2] in (0., 1350.):
                ties.add(i)
            if b[2] in RAIL_Z and a[2] in (0., 1350.):
                ties.add(j)

    # The 0.6 mm wireframe merge can already have identified a link top
    # with a tie. Keep that tie fixed, and require an actual transverse tread.
    tread_ends = {k for i, j, sec, _ in lines if sec in (13, 19)
                  and {points[i-1][2], points[j-1][2]} == set(RAIL_Z) for k in (i, j)}
    shared = dict(fixed_links or {})
    for high, low in shared.items():
        a, b = points[high-1], points[low-1]
        if low not in tread_ends or abs(a[0]-b[0]) > .05 or a[1]-b[1] <= .6 or a[2] != b[2]:
            raise RuntimeError("Invalid registered P12 link")
        drops.pop(high, None)
    staged = {}
    for i, j, sec, _ in lines:
        a, b = points[i-1], points[j-1]
        if sec == 19 and a[2] == b[2] in RAIL_Z and abs(a[0]-b[0]) <= .05:
            high, low = (i, j) if a[1] > b[1] else (j, i)
            if high in ties and low in tread_ends and abs(abs(a[1]-b[1])-10.46) <= .6:
                if high in shared:
                    raise RuntimeError("Ambiguous shared P12 tie")
                shared[high] = low
                drops.pop(high, None)
        if not (sec == 19 and a[2] == b[2] in RAIL_Z and min(a[1], b[1]) > 650
                and (a[0]-X_SYM)*(b[0]-X_SYM) > 0 and abs(a[0]-b[0]) <= .05
                and abs(a[1]-b[1]) < 5):
            continue
        if not ((i in ties and j in drops) or (j in ties and i in drops)):
            continue
        if (i in drops) == (j in drops) or (i in ties) == (j in ties):
            raise RuntimeError("Ambiguous near P12 roles")
        sign = -1 if a[0] < X_SYM else 1
        if sign*(b[0]-a[0]) <= 0:
            raise RuntimeError("Out-of-order staged P12 station")
        staged[i, j] = (sign, a[2])
    if staged and (len(staged) != 4 or len(set(staged.values())) != 4):
        raise RuntimeError("Partial or asymmetric near P12 group")
    return staged, drops, shared


def _collapse_stations(points, lines, clashes, drops):
    """Keep the frame tie and P13 centre. Merge only the projected link top."""
    aliases, witness = {}, []
    for i, j in clashes:
        moving, anchor = (i, j) if i in drops else (j, i)
        lower = drops[moving]
        fixed, upper, bottom = (points[k-1] for k in (anchor, moving, lower))
        distance = math.dist(fixed, upper)
        if not (distance <= .05 and abs(fixed[0]-bottom[0]) <= .05 and fixed[1]-bottom[1] > .6
                and fixed[2] == upper[2] == bottom[2] and moving not in aliases):
            raise RuntimeError("Projected P12 stations not coincident within 0.05 mm")
        neighbours = [e for e in lines if moving in e[:2]]
        if len(neighbours) != 3 or any(e[2] != 19 for e in neighbours):
            raise RuntimeError("Unexpected P12 top degree")
        aliases[moving] = anchor
        witness.append(dict(temporary=moving, retained=anchor, tread=lower, xyz_mm=fixed,
                            projected_mm=upper, measured_tread_mm=bottom,
                            projected_separation_mm=distance, link_length_mm=math.dist(fixed, bottom)))
    result = []
    for i, j, sec, ori in lines:
        a, b = aliases.get(i, i), aliases.get(j, j)
        if a == b:
            if (i, j) not in clashes or sec != 19:
                raise RuntimeError("Unexpected collapsed beam")
            continue
        result.append((a, b, sec, ori))
    if len(result) + len(clashes) != len(lines):
        raise RuntimeError("Unexpected P12 beam count")
    lines[:] = result
    return witness


def _fit_rung_connections(kps, lines, rung_count, fixed_links=None, *, min_rise_mm=0.6):
    """Keep each tread and every frame tie fixed, place only the top of its short vertical link.
    For regenerated rails a constant 10.46 mm offset would kink the two straight tubes when
    the chord height changes. Use the two extreme fixed frame ties as the reference line.
    This is an FE connection idealisation, not the measured size of a weld.
    """
    staged, drops, shared = _staged_p12(kps, lines, fixed_links)
    rails = defaultdict(list)
    for i, j, sec, _ in lines:
        key = staged.get((i, j)) or _stringer_id(kps[i-1], kps[j-1], sec)
        if key is not None:
            rails[key].append((i, j))
    adjusted = list(kps)
    offsets = []
    for key, edges in rails.items():
        ids = [edges[0][0]] + [e[1] for e in edges]
        anchors = [kps[i-1] for i in ids if i not in drops]
        fixed_links = [i for i in ids if i in shared]
        offsets.extend(kps[i-1][1] - kps[shared[i]-1][1] for i in fixed_links)
        if len(anchors) < 2 or len(ids)-len(anchors)+len(fixed_links) != rung_count:
            raise RuntimeError(f"Missing P12 frame ties or treads at {key}")
        a, b = anchors[0], anchors[-1]
        if abs(a[0]-b[0]) < 1.:
            raise RuntimeError("Invalid P12 frame reference")
        for i in ids:
            if i not in drops:
                continue
            x, _, z = kps[i-1]
            y = a[1]+(x-a[0]) * (b[1]-a[1])/(b[0]-a[0])
            tread_y = kps[drops[i]-1][1]
            if y - tread_y <= min_rise_mm:
                y = tread_y + min_rise_mm
            rise = y - tread_y
            if rise <= .6:
                raise RuntimeError(f"Collapsed P12 tread link at {key}")
            adjusted[i-1] = (x, y, z)
            offsets.append(rise)
        for i, j in edges:
            if (i, j) not in staged and math.dist(adjusted[i-1],adjusted[j-1]) <= .6:
                raise RuntimeError(f"Coincident P12 stations at {key}")
    if len(offsets) != 4*rung_count:
        raise RuntimeError("Incomplete P12 link placement")
    meta = dict(method="fit_to_fixed_frame_ties", link_count=len(offsets),
                min_rise_mm=round(min(offsets),6), max_rise_mm=round(max(offsets),6))
    if shared:
        meta["shared_ties"] = sorted(shared)
    if staged:
        meta["registered_stations"] = _collapse_stations(adjusted, lines, staged, drops)
    return adjusted, meta


def audit_stringers(kps, line_tuples, *, check_shape=True, path_tolerance_mm=2.0):
    """A connected graph can still contain folded or duplicated ladder runs."""
    staged = _staged_p12(kps, line_tuples)[0] if not check_shape else {}
    by_rail = defaultdict(list)
    for i, j, sec, _ in line_tuples:
        a, b = kps[i-1], kps[j-1]
        key = staged.get((i, j)) or _stringer_id(a, b, sec)
        if key is not None:
            by_rail[key].append((i, j, a, b))
    if len(by_rail) != 4:
        raise RuntimeError(f"Expected 4 P12 stringers, found {len(by_rail)}")
    checks = []
    for (direction, z), rows in sorted(by_rail.items()):
        ids = [rows[0][0]] + [row[1] for row in rows]
        if len(set(ids)) != len(ids) or any(r[1] != s[0] for r, s in zip(rows, rows[1:])):
            raise RuntimeError(f"Disconnected or repeated P12 joint at {direction}, {z}")
        reverse_count = sum(direction*(b[0]-a[0]) <= 0 for _, _, a, b in rows)
        if reverse_count:
            raise RuntimeError(f"Folded P12 run at {direction}, {z}")
        length = sum(math.dist(a, b) for _, _, a, b in rows)
        chord = math.dist(rows[0][2], rows[-1][3])
        if not math.isfinite(length) or (check_shape and length - chord > path_tolerance_mm):
            raise RuntimeError(f"P12 path departs from centreline by {length-chord:.3f} mm in length")
        checks.append(dict(side="L" if direction < 0 else "R", z_mm=z, segments=len(rows),
                           length_mm=round(length, 6), chord_mm=round(chord, 6), reverse_count=reverse_count))
    return checks


def parse_beams(text):
    """Read the generator's numeric K/L, LSEL ranges and LATT assignments in line order."""
    points, edges, attrs, selected = {}, [], {}, []
    for raw in text.splitlines():
        q = raw.strip().upper().replace(" ", "").split(",")
        if q[0] == "K" and q[1].isdigit() and int(q[1]) < 10000:
            i = int(q[1])
            xyz = tuple(map(float, q[2:5]))
            if i in points or not all(map(math.isfinite, xyz)):
                raise ValueError("Invalid beam keypoint")
            points[i] = xyz
        elif q[0] == "L" and q[1].isdigit() and q[2].isdigit():
            edges.append((int(q[1]), int(q[2])))
        elif q[:2] == ["LSEL", "NONE"]:
            selected = []
        elif q[:4] == ["LSEL", "A", "LINE", ""]:
            selected.extend(range(int(q[4]), 1 + int(q[5] if len(q) > 5 else q[4])))
        elif q[0] == "LATT":
            for lid in selected:
                if lid in attrs or not 1 <= lid <= len(edges):
                    raise ValueError("Invalid beam section assignment")
                attrs[lid] = (int(q[-1]), int(q[5] or 0))
    if not edges or len(attrs) != len(edges):
        raise ValueError("Incomplete beam attributes")
    return points, [(*edge, *attrs[lid]) for lid, edge in enumerate(edges, 1)]


def audit_beams(points, lines, rung_count):
    """Check the emitted graph after rounding and station registration, including both tread ends."""
    adj, rails, treads = defaultdict(set), set(), []
    for i, j, sec, _ in lines:
        a, b = points[i], points[j]
        if j in adj[i] or math.dist(a, b) == 0:
            raise ValueError("Duplicate or zero-length beam")
        adj[i].add(j)
        adj[j].add(i)
        if _stringer_id(a, b, sec):
            rails.update((i, j))
        if sec in (13, 19) and a[:2] == b[:2] and {a[2], b[2]} == set(RAIL_Z):
            treads.append((i, j))
    if len(set(points.values())) != len(points):
        raise ValueError("Duplicate beam coordinates")
    seen, stack = set(), [next(iter(adj))]
    while stack:
        i = stack.pop()
        if i not in seen:
            seen.add(i)
            stack.extend(adj[i] - seen)
    if seen != set(points):
        raise ValueError("Disconnected wireframe")
    if isinstance(rung_count, dict):
        expected_treads = sum(rung_count.values())
    elif isinstance(rung_count, (tuple, list)):
        expected_treads = sum(rung_count)
    else:
        expected_treads = 2 * rung_count
    if len(treads) != expected_treads:
        raise ValueError("Incomplete transverse treads")
    for pair in treads:
        for i in pair:
            links = adj[i] & rails
            if len(links) != 1:
                raise ValueError("Detached or ambiguous tread end")
            x, y, z = points[links.pop()]
            a = points[i]
            if z != a[2] or round(abs(x-a[0]), 9) > .05 or y-a[1] <= .6:
                raise ValueError("Invalid tread link")


def audit_chords(points, lines):
    """Trace each inclined lower chord and transition from its lower end."""
    adj, other = defaultdict(set), []
    for i, j, sec, ori in lines:
        if sec not in (12, 112, 212) or ori:
            continue
        a, b = points[i], points[j]
        dx, dy = b[0]-a[0], b[1]-a[1]
        if a[2] != b[2] or a[2] not in (0., 1350.) or abs(dx) < .001:
            continue
        if ((a[0]+b[0])/2-X_SYM)*dy/dx <= 0:
            other.append((i, j))
        else:
            if j in adj[i]:
                raise ValueError("Duplicate lower chord")
            adj[i].add(j)
            adj[j].add(i)
    # Restore a reversed segment only between open ends in the same plane and section.
    ends = {k for k, v in adj.items() if len(v) == 1 and points[k][1] > .1}
    for i, j in other:
        if i in ends and j in ends and (points[i][0]-X_SYM)*(points[j][0]-X_SYM) > 0:
            adj[i].add(j)
            adj[j].add(i)
    if any(len(v) > 2 for v in adj.values()):
        raise ValueError("Branched lower chord")
    seen, tracks, reverse = set(), [], []
    for root in sorted(adj, key=lambda i: points[i][1]):
        if len(adj[root]) != 1 or root in seen:
            continue
        x, y, z = points[root]
        side = -1 if x < X_SYM else 1
        family = "内侧过渡" if abs(y) < .1 else "斜臂"
        i, changes = root, []
        seen.add(i)
        while remaining := adj[i] - seen:
            j, = remaining
            a, b = points[i], points[j]
            if (b[0]-X_SYM)*side <= 0:
                raise ValueError("Lower chord crosses centre")
            dx = round(side*(b[0]-a[0]), 6)
            if math.dist(a,b) <= .6:
                raise ValueError("Lower chord joint spacing <=0.6 mm after emission")
            changes.append(dx)
            if dx <= 0 or b[1] <= a[1]:
                reverse.append(dict(family=family, side=side, z=z, points=[i, j], a=a, b=b,
                                    advance_x_mm=dx, advance_y_mm=round(b[1]-a[1], 6)))
            seen.add(j)
            i = j
        tracks.append(dict(family=family, side=side, z=z, root=root, end=i,
                           vertices=len(changes)+1, min_dx_mm=min(changes)))
    expected = Counter((k, s, z) for k in ("斜臂", "内侧过渡") for s in (-1, 1) for z in (0., 1350.))
    if seen != set(adj) or Counter((t["family"], t["side"], t["z"]) for t in tracks) != expected:
        raise ValueError("Expected four inclined and four transition lower chords")
    return dict(ok=not reverse, paths=len(tracks), min_dx_mm=min(t["min_dx_mm"] for t in tracks),
                reverse=reverse, reason="下弦站位折返" if reverse else "")


def audit_text(text):
    return audit_chords(*parse_beams(text))
