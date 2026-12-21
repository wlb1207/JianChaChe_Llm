using System.Windows.Media.Media3D;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.Presentation;

public enum Vehicle3DPart
{
    Chords, Posts, Braces, CrossTies, Portal, Rail28b, Tower, Guardrail,
    Walkway, Platform16, EntryPlate, StayCable, BridgeEdges, Bridge
}

/// <summary>One frozen mesh per part, not one visual per beam. X = S, Y up, Z along the bridge.</summary>
internal static class Vehicle3DSceneBuilder
{
    private const double FaceZ = 550;
    private const double BridgeZ = 2200;

    public static Dictionary<Vehicle3DPart, MeshGeometry3D> Build(VehiclePreviewGeometry geometry, double chordWidth)
    {
        var batches = Enum.GetValues<Vehicle3DPart>().ToDictionary(key => key, _ => new Batch());
        var car = geometry.Car;
        var top = car.InnerSteelPolyline;
        var bottom = car.OuterSteelPolyline;
        var platform = car.FixedPlatformYMm;
        var depth = Math.Max(1, car.ChordHMm);
        var width = Math.Max(1, chordWidth);
        var tower = batches[Vehicle3DPart.Tower];
        var guard = batches[Vehicle3DPart.Guardrail];
        var walk = batches[Vehicle3DPart.Walkway];
        var ties = batches[Vehicle3DPart.CrossTies];

        foreach (var z in new[] { -FaceZ, FaceZ })
        {
            foreach (var (a, b, kind) in geometry.Members)
            {
                var (part, size) = kind switch
                {
                    PreviewMemberKind.Post => (Vehicle3DPart.Posts, 58),
                    PreviewMemberKind.Brace => (Vehicle3DPart.Braces, 48),
                    _ => (Vehicle3DPart.Tower, 55)
                };
                batches[part].Beam(new(a.S, a.Y, z), new(b.S, b.Y, z), size);
                if (kind == PreviewMemberKind.Post && z > 0)
                    ties.Beam(new(a.S, a.Y, -FaceZ), new(a.S, a.Y, FaceZ), 62);
            }
        }

        foreach (var sign in new[] { -1, 1 })
        {
            Point3D P(Point2D p, double z) => new(sign * p.S, p.Y, z);
            void Belt(Batch batch, Point2D a, Point2D b, double size)
            {
                foreach (var z in new[] { -FaceZ, FaceZ }) batch.Beam(P(a, z), P(b, z), size);
            }
            void Link(Batch batch, Point2D p, double size) => batch.Beam(P(p, -FaceZ), P(p, FaceZ), size);

            foreach (var z in new[] { -FaceZ, FaceZ })
            {
                var chords = batches[Vehicle3DPart.Chords];
                for (var i = 1; i <= 4; ++i)
                    chords.Beam(P(top[i - 1], z), P(top[i], z), width, depth);
                for (var i = 1; i <= 3; ++i)
                    chords.Beam(P(bottom[i - 1], z), P(bottom[i], z), width, depth);
            }
            // The same contact points as the section view, including the outside miter.
            var inDeck = new Point2D(top[4].S, platform);
            var outDeck = new Point2D(bottom[4].S, platform);
            Belt(tower, bottom[3], bottom[4], 74);
            Belt(tower, bottom[4], outDeck, 74);
            Belt(tower, top[4], inDeck, 74);
            Belt(tower, top[4], bottom[4], 62);
            Belt(tower, top[4], bottom[3], 48);
            Link(tower, bottom[3], 62);
            Link(tower, top[4], 62);
            Link(tower, inDeck, 70);
            Link(tower, outDeck, 70);
            foreach (var p in new[] { top[2], top[3] }) Link(ties, p, 54);

            var (flatA, flatB) = car.StandingSegments[0];
            var (stairA, stairB) = car.StandingSegments[1];
            var (ladderA, ladderB) = car.StandingSegments[3];
            // Plate bands include their edge frames. The mother has two short landing offsets.
            walk.Beam(P(flatA, 0), P(flatB, 0), 940, 38);
            walk.Beam(P(flatB, 0), P(stairA, 0), 940, 38);
            walk.Beam(P(stairA, 0), P(stairB, 0), 940, 38);
            walk.Beam(P(stairB, 0), P(ladderA, 0), 940, 38);
            foreach (var z in new[] { -235, 235 }) tower.Beam(P(ladderA, z), P(ladderB, z), 36);
            var steps = (int)Math.Ceiling((ladderB.Y - ladderA.Y) / 315);
            for (var i = 1; i < steps; ++i)
            {
                var rung = new Point2D(ladderA.S, ladderA.Y + (ladderB.Y - ladderA.Y) * i / steps);
                tower.Beam(P(rung, -235), P(rung, 235), 30);
            }
            batches[Vehicle3DPart.Platform16].Beam(P(inDeck, 0), P(outDeck, 0), 1100, 84);
            Belt(guard, inDeck, top[5], 42);
            Belt(guard, outDeck, bottom[5], 42);
            Belt(guard, top[5], bottom[5], 42);
            var railY = (platform + top[5].Y) * .5;
            Belt(guard, new(inDeck.S, railY), new(outDeck.S, railY), 34);
            Link(guard, bottom[5], 42);
            Link(guard, new(outDeck.S, railY), 34);
            var tip = new Point2D(car.EntryPlateInwardTipSMm, platform);
            var hinge = new Point2D(geometry.EntryHingeS, platform);
            batches[Vehicle3DPart.EntryPlate].Beam(P(tip, 0), P(hinge, 0), 1050, 54);
            Link(tower, hinge, 64);
            foreach (var z in new[] { -500, 500 })
                batches[Vehicle3DPart.StayCable].Beam(P(tip, z), P(top[5], z), 22);
            Portal(batches[Vehicle3DPart.Portal], batches[Vehicle3DPart.Rail28b], car,
                sign * car.RailSMm, geometry.BridgeHalf[0].Y);
        }
        ExtrudeBridge(batches[Vehicle3DPart.Bridge], batches[Vehicle3DPart.BridgeEdges], geometry.FullBridge);
        return batches.Where(kv => kv.Value.Mesh.Positions.Count > 0).ToDictionary(kv => kv.Key, kv => kv.Value.Finish());
    }

    private static void Portal(Batch frame, Batch rail, CarHalfGeometry car, double s, double soffit)
    {
        var railTop = soffit - CrossSectionEnvelopeService.OemRailHangerOffsetMm;
        var railBottom = railTop - CrossSectionEnvelopeService.OemRail28bHeightMm;
        var foot = car.PortalBaseYMm + 75;
        var lug = car.PortalLugTopYMm;
        const double half = CrossSectionEnvelopeService.PortalHalfWidthSMm;
        frame.Beam(new(s, foot, -790), new(s, foot, 790), 150);
        frame.Beam(new(s, lug - 75, -790), new(s, lug - 75, 790), 150);
        foreach (var z in new[] { -710, 710 })
        {
            frame.Beam(new(s, foot, z), new(s, lug - 75, z), 150);
            frame.Beam(new(s - half, foot, z), new(s + half, foot, z), 150);
            frame.Beam(new(s, car.PortalHoleYMm, z), new(s, railBottom, z), 165);
            frame.Beam(new(s - 155, railBottom - 35, z), new(s + 155, railBottom - 35, z), 185, 70);
        }
        foreach (var z in new[] { -1550, 1550 })
        {
            frame.Beam(new(s, railTop, z), new(s, soffit, z), 88);
            frame.Beam(new(s - 140, soffit - 18, z), new(s + 140, soffit - 18, z), 175, 36);
        }
        void RailStrip(double y, double b, double h) => rail.Beam(new(s, y, -BridgeZ), new(s, y, BridgeZ), b, h);
        RailStrip(railTop - 7, 124, 14);
        RailStrip((railTop + railBottom) * .5, 11, railTop - railBottom - 28);
        RailStrip(railBottom + 7, 124, 14);
    }

    // Ear clipping keeps the cap inside the actual outline at re-entrant wing roots.
    // Mirroring repeats both centre points. Omit those seams and collinear vertices.
    private static void ExtrudeBridge(Batch solid, Batch edges, IReadOnlyList<Point2D> outline)
    {
        static double Cross(Point2D a, Point2D b, Point2D c) =>
            (b.S - a.S) * (c.Y - a.Y) - (b.Y - a.Y) * (c.S - a.S);
        static Point3D Front(Point2D p) => new(p.S, p.Y, BridgeZ);
        static Point3D Back(Point2D p) => new(p.S, p.Y, -BridgeZ);
        var loop = outline.Distinct().ToList();
        for (var i = loop.Count - 1; i >= 0 && loop.Count > 3; --i)
        {
            var a = loop[(i + loop.Count - 1) % loop.Count];
            var b = loop[i];
            var c = loop[(i + 1) % loop.Count];
            if (Math.Abs(Cross(a, b, c)) < 1e-7) loop.RemoveAt(i);
        }
        for (var i = 0; i < loop.Count; ++i)
        {
            var a = loop[i];
            var b = loop[(i + 1) % loop.Count];
            solid.Quad(Back(a), Back(b), Front(b), Front(a));
            edges.Beam(Front(a), Front(b), 22);
            edges.Beam(Back(a), Back(b), 22);
            edges.Beam(Back(a), Front(a), 18);
        }
        while (loop.Count >= 3)
        {
            var clipped = false;
            for (var i = 0; i < loop.Count; ++i)
            {
                var a = loop[(i + loop.Count - 1) % loop.Count];
                var b = loop[i];
                var c = loop[(i + 1) % loop.Count];
                if (Cross(a, b, c) <= 0 || loop.Any(p => p != a && p != b && p != c &&
                    Cross(a, b, p) >= 0 && Cross(b, c, p) >= 0 && Cross(c, a, p) >= 0)) continue;
                solid.Triangle(Front(a), Front(b), Front(c));
                solid.Triangle(Back(c), Back(b), Back(a));
                loop.RemoveAt(i);
                clipped = true;
                break;
            }
            if (!clipped) throw new ArgumentException("Bridge section is not a simple positive-area polygon.", nameof(outline));
        }
    }

    private sealed class Batch
    {
        internal MeshGeometry3D Mesh { get; } = new();

        internal void Beam(Point3D a, Point3D b, double width, double? height = null)
        {
            var axis = b - a;
            if (axis.LengthSquared < 1e-10) return;
            axis.Normalize();
            // B runs across the tube, H lies in the side elevation, normal to its centreline.
            var u = Math.Abs(axis.Z) > .99 ? new Vector3D(1, 0, 0) : new Vector3D(0, 0, 1);
            var v = Vector3D.CrossProduct(axis, u);
            v.Normalize();
            u = Vector3D.CrossProduct(v, axis) * (width / 2);
            v *= (height ?? width) / 2;
            var a0 = a - u - v; var a1 = a + u - v; var a2 = a + u + v; var a3 = a - u + v;
            var b0 = b - u - v; var b1 = b + u - v; var b2 = b + u + v; var b3 = b - u + v;
            Quad(a3, a2, a1, a0);
            Quad(b0, b1, b2, b3);
            Quad(a0, a1, b1, b0);
            Quad(a1, a2, b2, b1);
            Quad(a2, a3, b3, b2);
            Quad(a3, a0, b0, b3);
        }

        internal void Triangle(Point3D a, Point3D b, Point3D c)
        {
            var i = Mesh.Positions.Count;
            Mesh.Positions.Add(a);
            Mesh.Positions.Add(b);
            Mesh.Positions.Add(c);
            Mesh.TriangleIndices.Add(i);
            Mesh.TriangleIndices.Add(i + 1);
            Mesh.TriangleIndices.Add(i + 2);
        }

        internal void Quad(Point3D a, Point3D b, Point3D c, Point3D d)
        {
            // Vertices are shared only within a face for crisp flat WPF normals.
            var i = Mesh.Positions.Count;
            Triangle(a, b, c);
            Mesh.Positions.Add(d);
            Mesh.TriangleIndices.Add(i);
            Mesh.TriangleIndices.Add(i + 2);
            Mesh.TriangleIndices.Add(i + 3);
        }

        internal MeshGeometry3D Finish()
        {
            Mesh.Freeze();
            return Mesh;
        }
    }
}
