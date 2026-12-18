"""Concept-only symmetric extension outside the unchanged rail planes (mm)."""
import math
from apdl_geometry_kernel import X_SYM
from design_space_contract import APDL, apdl_flat


def splice(points, lines, pins, flat):
    """Change the 570 mm outboard bay or insert complete transverse frames.

    No changes between supports. For positive adjustments duplicate the 16
    pin-plane joints, their cross-members and ten longitudinal members.
    Add lower-plane and side diagonals (SEC 13). These are proposed members,
    with no calibrated joint eccentricities or native part numbers.
    """
    if not apdl_flat(flat):
        raise ValueError("Outside the outer flat concept range")
    count = max(0, math.ceil(flat/APDL["outer_flat_max_pitch_mm"]))
    pitch = flat/count if count else 570.+flat
    proof = dict(topology_tag="custom_outer_flat", adjustment_each_mm=flat, pin_x_mm=list(pins),
                 concept_only=True, added_frames_each=count, pitch_mm=pitch, added_beams=0,
                 original_outer_bay_mm=570., joint_design_verified=False)
    for sign, pin in zip((-1,1),pins):
        distance = {i:sign*(x-pin) for i,(x,_,_) in enumerate(points,1)}
        plane = {i for i,q in distance.items() if abs(q)<1.e-5}
        if len(plane) != 16:
            raise ValueError("Unexpected outboard frame")
        for i,q in distance.items():
            if q > 1.e-5:
                x,y,z = points[i-1]
                shift = flat if count else flat*min(1., q/570.)
                points[i-1] = (x+sign*shift,y,z)
        if not count:
            continue
        cross = []
        rails = {}
        outer = []
        for k, (i,j,s,o) in enumerate(lines):
            if i in plane and j in plane:
                cross.append((i,j,s,o))
            elif i in plane or j in plane:
                a,b = (i,j) if i in plane else (j,i)
                if distance[b] > 0:
                    if a in rails:
                        raise ValueError("Ambiguous longitudinal splice")
                    rails[a] = (s,o)
                    outer.append(k)
            elif distance[i]*distance[j] < 0:
                raise ValueError("Beam bypasses the rail plane")
        if len(rails) != 10:
            raise ValueError("Expected ten continuous longitudinal members")
        corners = [sorted((i for i in plane if points[i-1][2] == z),key=lambda i:points[i-1][1])
                   for z in (0.,1350.)]
        first, last = [(side[0],side[-1]) for side in corners]
        previous = dict(zip(plane,plane))
        for bay in range(1,count+1):
            current = {}
            for i in sorted(plane):
                points.append((pin+sign*bay*pitch, *points[i-1][1:]))
                current[i] = len(points)
            block = [(current[i],current[j],s,o) for i,j,s,o in cross]
            block.extend((previous[i],current[i],s,o) for i,(s,o) in rails.items())
            for a,b in (first,last,(first[0],last[0])):
                if bay % 2 == 0:
                    a,b = b,a
                block.append((previous[a],current[b],13,0))
            lines.extend(block)
            proof["added_beams"] += len(block)
            previous = current
        for k in outer:
            i,j,s,o = lines[k]
            lines[k] = previous.get(i,i),previous.get(j,j),s,o
    return proof


def walkway(xb, pins, flat, footprint):
    """Update the P35 supports, LC7 patch and the two deflection references."""
    left,right = pins
    start = left-max(flat,0.)
    end = left-570.-flat
    if start-end <= footprint:
        raise ValueError("P35 load patch crosses a support")
    if flat:
        count = max(0,math.ceil(flat/APDL["outer_flat_max_pitch_mm"]))
        xb = [x-flat if x < left-1.e-5 else x+flat if x > right+1.e-5 else x for x in xb]
        xb += [pin+sign*k*flat/count for sign,pin in zip((-1,1),pins) for k in range(1,count+1)]
        xb.sort()
    if min(b-a for a,b in zip(xb, xb[1:])) <= .6:
        raise ValueError("Overlapping P35 stations")
    return xb,end,start
