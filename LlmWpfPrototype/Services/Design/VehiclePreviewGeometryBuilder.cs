namespace LlmWpfPrototype.Services.Design;

public enum PreviewMemberKind { Post, Brace, Tower }

public readonly record struct PreviewMember(Point2D A, Point2D B, PreviewMemberKind Kind);
public readonly record struct PreviewClearance(double SignedMm, Point2D CarPoint, Point2D BridgePoint);

/// <summary>Millimetres, S across the bridge and Y up. Positive S is the right half.</summary>
public sealed record VehiclePreviewGeometry(
    CarHalfGeometry Car,
    IReadOnlyList<Point2D> BridgeHalf,
    IReadOnlyList<Point2D> FullBridge,
    IReadOnlyList<Point2D> FullInner,
    IReadOnlyList<Point2D> FullOuter,
    IReadOnlyList<Point2D> TrussOutline,
    IReadOnlyList<PreviewMember> Members,
    IReadOnlyList<PreviewMember> EnvelopeMembers,
    IReadOnlyList<PreviewMember> RightArmPosts,
    PreviewClearance Clearance,
    double DeckTopY,
    double ArmAngleDeg,
    bool IsCustomAngleMode,
    string BraceTopology)
{
    public bool IsConcept => IsCustomAngleMode;
    public bool IsSchematic => IsCustomAngleMode || BraceTopology != "standard";
    public bool Interferes => Clearance.SignedMm < 0;
    public double DeltaHMm => Car.FixedPlatformYMm - DeckTopY;
    // The calibrated tip includes the column-to-hinge offset. The leaf itself is 1300 mm.
    public double EntryHingeS => Car.EntryPlateInwardTipSMm + 1300;
}

/// <summary>Preview only. Does not modify the accepted candidate, APDL inputs or CAD eligibility.</summary>
public static class VehiclePreviewGeometryBuilder
{
    public static VehiclePreviewGeometry Build(CarHalfGeometry baseGeom, IReadOnlyList<Point2D> bridgeHalf,
        double armAngleDeg, bool isCustomAngleMode, string braceTopology, CrossSectionCandidateResult? mother = null)
    {
        if (bridgeHalf.Count < 3) throw new ArgumentException("A closed half-section is required.", nameof(bridgeHalf));
        if (isCustomAngleMode && (!double.IsFinite(armAngleDeg) || armAngleDeg is < 30 or > 45))
            throw new ArgumentOutOfRangeException(nameof(armAngleDeg));
        if (braceTopology is not ("standard" or "FRXFR" or "K_BRACE" or "X_BRACE"))
            throw new ArgumentException("Unknown brace topology.", nameof(braceTopology));

        // Never reconstruct, round or rotate a measured mother coordinate, even at nominal 32°.
        var car = isCustomAngleMode ? Rotate(baseGeom, armAngleDeg) : baseGeom;
        var inner = car.InnerSteelPolyline;
        var outer = car.OuterSteelPolyline;
        var towerIn = inner[4].S;
        var towerOut = outer[4].S;
        var platform = car.FixedPlatformYMm;
        Point2D[] outline =
        [
            new(-towerOut, platform), Mirror(outer[4]), Mirror(outer[3]), Mirror(outer[2]),
            Mirror(outer[1]), outer[1], outer[2], outer[3], outer[4], new(towerOut, platform),
            new(towerIn, platform), inner[4], inner[3], inner[2], inner[1],
            Mirror(inner[1]), Mirror(inner[2]), Mirror(inner[3]), Mirror(inner[4]), new(-towerIn, platform)
        ];

        var armPosts = new PreviewMember[car.N2 + 1];
        for (var i = 0; i <= car.N2; ++i)
        {
            var t = (double)i / car.N2;
            if (isCustomAngleMode)
            {
                // Vertical posts span the common projection of the two parallel chord segments.
                var s = outer[2].S + t * (inner[3].S - outer[2].S);
                armPosts[i] = new(AtS(outer[2], outer[3], s), AtS(inner[2], inner[3], s), PreviewMemberKind.Post);
            }
            else
                armPosts[i] = new(Lerp(outer[2], outer[3], t), Lerp(inner[2], inner[3], t), PreviewMemberKind.Post);
        }

        // N1 working bays between the two rail axes, plus the short transition at each end.
        var xs = Enumerable.Range(0, car.N1 + 1).Select(i => -car.RailSMm + car.RailGaugeMm * i / car.N1)
            .Prepend(-inner[1].S).Append(inner[1].S).ToArray();
        var members = BuildMembers(car, xs, armPosts, braceTopology);
        var envelopeMembers = members;
        if (!isCustomAngleMode && braceTopology == "standard")
        {
            // Preserve the historical 2D drafting stations, including odd N1 and compensated gauges.
            var legacy = Enumerable.Range(-car.N1, 2 * car.N1 + 1).Select(k => k * CrossSectionEnvelopeService.StepN1Mm)
                .Where(x => Math.Abs(x) < inner[1].S - 180).Prepend(-inner[1].S).Append(inner[1].S).ToArray();
            if (!legacy.SequenceEqual(xs)) envelopeMembers = BuildMembers(car, legacy, armPosts, braceTopology);
        }
        var clearance = MeasureClearance(inner, bridgeHalf);
        if (!isCustomAngleMode && mother is not null)
            clearance = clearance with { SignedMm = mother.MinClearanceMm, BridgePoint = mother.ClearancePointBridgeMm };

        return new(car, bridgeHalf, MirrorFull(bridgeHalf), MirrorFull(inner), MirrorFull(outer), outline,
            members, envelopeMembers, armPosts, clearance, bridgeHalf.Max(p => p.Y),
            isCustomAngleMode ? armAngleDeg : 32, isCustomAngleMode, braceTopology);
    }

    private static CarHalfGeometry Rotate(CarHalfGeometry source, double degrees)
    {
        var inner = source.InnerSteelPolyline.ToArray();
        var outer = source.OuterSteelPolyline.ToArray();
        var origin = inner[2];
        var dx = inner[3].S - origin.S;
        var dy = inner[3].Y - origin.Y;
        var length = double.Hypot(dx, dy);
        var depth = ((outer[2].S - origin.S) * dy - (outer[2].Y - origin.Y) * dx) / length;
        var (sin, cos) = Math.SinCos(degrees * Math.PI / 180);
        var topEnd = new Point2D(origin.S + length * cos, origin.Y + length * sin);
        var shiftS = topEnd.S - inner[3].S;
        var shiftY = topEnd.Y - inner[3].Y;
        Point2D Shift(Point2D p) => new(p.S + shiftS, p.Y + shiftY);

        inner[3] = topEnd;
        for (var i = 4; i < inner.Length; ++i) inner[i] = Shift(inner[i]);
        for (var i = 4; i < outer.Length; ++i) outer[i] = Shift(outer[i]);

        // Lower line: (p - origin) · (sin, -cos) = depth. Clip at the outside column.
        // The transition meets the level deck at the start of the stair stringer, 240 mm
        // inwards along the normal. Vertical separation at a fixed S is 240 / cos(theta).
        const double inset = 240;
        var slope = sin / cos;
        double BottomY(double s) => origin.Y + (s - origin.S) * slope - depth / cos;
        var deck = source.StandingSegments[0].A;
        var kneeY = deck.Y - inset / cos;
        var kneeS = origin.S + (kneeY - origin.Y + depth / cos) / slope;
        outer[2] = new(kneeS, kneeY);
        outer[3] = new(outer[4].S, BottomY(outer[4].S));

        var ladderS = inner[4].S + 300;
        var start = new Point2D(kneeS, deck.Y);
        var end = new Point2D(ladderS, BottomY(ladderS) + inset / cos);
        // Use the unrounded platform station. FixedPlatformYMm in the mother is rounded to 0.01 mm.
        var platform = source.StandingSegments[2];
        var platY = platform.A.Y + shiftY;
        (Point2D, Point2D)[] standing =
        [
            (deck, start), (start, end), (Shift(platform.A), Shift(platform.B)), (end, new(ladderS, platY))
        ];
        return source with
        {
            InnerSteelPolyline = inner, OuterSteelPolyline = outer, StandingSegments = standing,
            FixedPlatformYMm = platY, EntryPlateInwardTipSMm = source.EntryPlateInwardTipSMm + shiftS,
            TrueWidthMm = 2 * outer[4].S, TrueHeightMm = inner[5].Y - source.PortalBaseYMm,
            CantileverLenMm = outer[4].S - source.RailSMm
        };
    }

    private static PreviewMember[] BuildMembers(CarHalfGeometry car, double[] xs,
        PreviewMember[] arm, string topology)
    {
        var inner = car.InnerSteelPolyline;
        var outer = car.OuterSteelPolyline;
        var members = new List<PreviewMember>();
        void Brace(Point2D a, Point2D b) => members.Add(new(a, b, PreviewMemberKind.Brace));
        void Bay(PreviewMember left, PreviewMember right, int index, int count, bool midspan)
        {
            // The two short midspan overhangs remain transition panels.
            var bay = midspan ? index - 1 : index;
            var transition = bay < 0 || bay >= count;
            switch (transition ? "standard" : topology)
            {
                case "FRXFR" when bay == 0 || bay == count - 1:
                    break; // end frames, X reinforcement in the interior
                case "FRXFR":
                case "X_BRACE":
                    Brace(left.A, right.B);
                    Brace(left.B, right.A);
                    break;
                case "K_BRACE":
                    var (leg, other) = midspan && bay < count / 2.0 ? (left, right) : (right, left);
                    var knee = Lerp(leg.A, leg.B, .5);
                    Brace(other.A, knee);
                    Brace(other.B, knee);
                    break;
                default:
                    if (index % 2 == 0) Brace(left.A, right.B);
                    else Brace(left.B, right.A);
                    break;
            }
        }

        PreviewMember MidPost(double x) => new(new(x, outer[0].Y), new(x, inner[0].Y), PreviewMemberKind.Post);
        for (var i = 0; i < xs.Length; ++i)
        {
            var post = MidPost(xs[i]);
            members.Add(post);
            if (i + 1 < xs.Length) Bay(post, MidPost(xs[i + 1]), i, xs.Length - 3, true);
        }
        foreach (var sign in new[] { -1, 1 })
        {
            PreviewMember Post(int i) => sign == 1 ? arm[i] : new(Mirror(arm[i].A), Mirror(arm[i].B), PreviewMemberKind.Post);
            for (var i = 0; i < arm.Length; ++i)
            {
                members.Add(Post(i));
                if (i + 1 < arm.Length) Bay(Post(i), Post(i + 1), i, car.N2, false);
            }
            for (var k = 1; k <= 2; ++k)
            {
                var y = inner[4].Y + (car.FixedPlatformYMm - inner[4].Y) * (k / 3.0);
                members.Add(new(new(sign * inner[4].S, y), new(sign * outer[4].S, y), PreviewMemberKind.Tower));
            }
        }
        return members.ToArray();
    }

    private static Point2D Mirror(Point2D p) => new(-p.S, p.Y);
    public static Point2D[] MirrorFull(IReadOnlyList<Point2D> half) =>
        half.Reverse().Select(Mirror).Concat(half).ToArray();
    private static Point2D Lerp(Point2D a, Point2D b, double t) =>
        new(a.S + (b.S - a.S) * t, a.Y + (b.Y - a.Y) * t);
    private static Point2D AtS(Point2D a, Point2D b, double s) =>
        new(s, a.Y + (b.Y - a.Y) * ((s - a.S) / (b.S - a.S)));

    /// <summary>
    /// Exact segment projections for a clear pair. Split each chord at all silhouette
    /// crossings, then find the deepest point of each inside interval to 0.001 mm.
    /// The symmetry axis closing the half polygon is not an exposed bridge surface.
    /// </summary>
    public static PreviewClearance MeasureClearance(IReadOnlyList<Point2D> inner, IReadOnlyList<Point2D> half)
    {
        var best = new PreviewClearance(double.PositiveInfinity, inner[0], half[0]);
        static Point2D Nearest(Point2D p, Point2D a, Point2D b)
        {
            var x = b.S - a.S;
            var y = b.Y - a.Y;
            var length2 = x * x + y * y;
            return length2 == 0 ? a : Lerp(a, b, Math.Clamp(((p.S - a.S) * x + (p.Y - a.Y) * y) / length2, 0, 1));
        }
        static double Distance(Point2D p, Point2D q) => double.Hypot(p.S - q.S, p.Y - q.Y);
        void Consider(Point2D p, Point2D q)
        {
            var d = Distance(p, q);
            if (d < best.SignedMm) best = new(d, p, q);
        }

        bool Inside(Point2D p)
        {
            var inside = false;
            for (var j = 1; j < half.Count; ++j)
            {
                var a = half[j - 1];
                var b = half[j];
                if ((a.Y > p.Y) != (b.Y > p.Y) && p.S < a.S + (b.S - a.S) * (p.Y - a.Y) / (b.Y - a.Y))
                    inside = !inside;
            }
            return inside;
        }

        void FindPenetration(Point2D a, Point2D b)
        {
            var mid = Lerp(a, b, .5);
            var boundary = half[0];
            var depth = double.PositiveInfinity;
            var upperBound = double.PositiveInfinity;
            for (var j = 1; j < half.Count; ++j)
            {
                var p = half[j - 1];
                var q = half[j];
                var hit = Nearest(mid, p, q);
                var d = Distance(mid, hit);
                if (d < depth) (depth, boundary) = (d, hit);
                // Distance to one segment is convex, so its maximum is at an endpoint.
                upperBound = Math.Min(upperBound, Math.Max(Distance(a, Nearest(a, p, q)), Distance(b, Nearest(b, p, q))));
            }
            if (depth > 1e-9 && -depth < best.SignedMm) best = new(-depth, mid, boundary);
            if (upperBound <= Math.Max(0, -best.SignedMm) + .001 || Distance(a, b) < .001) return;
            FindPenetration(a, mid);
            FindPenetration(mid, b);
        }

        for (var i = 1; i < inner.Count; ++i)
        {
            var a = inner[i - 1];
            var b = inner[i];
            var x = b.S - a.S;
            var y = b.Y - a.Y;
            var cuts = new List<double> { 0, 1 };
            for (var j = 1; j < half.Count; ++j)
            {
                var p = half[j - 1];
                var q = half[j];
                var u = q.S - p.S;
                var v = q.Y - p.Y;
                var det = x * v - y * u;
                if (det != 0)
                {
                    var t = ((p.S - a.S) * v - (p.Y - a.Y) * u) / det;
                    var r = ((p.S - a.S) * y - (p.Y - a.Y) * x) / det;
                    if (t is >= 0 and <= 1 && r is >= 0 and <= 1)
                    {
                        cuts.Add(t);
                        var contact = Lerp(a, b, t);
                        Consider(contact, contact);
                    }
                }
                Consider(a, Nearest(a, p, q));
                Consider(b, Nearest(b, p, q));
                Consider(Nearest(p, a, b), p);
                Consider(Nearest(q, a, b), q);
            }
            cuts.Sort();
            for (var k = 1; k < cuts.Count; ++k)
                if (cuts[k] > cuts[k - 1] && Inside(Lerp(a, b, (cuts[k] + cuts[k - 1]) * .5)))
                    FindPenetration(Lerp(a, b, cuts[k - 1]), Lerp(a, b, cuts[k]));
        }
        return best;
    }
}
