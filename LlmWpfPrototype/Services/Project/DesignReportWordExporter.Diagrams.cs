using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.IO;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.Services.Project;

public static partial class DesignReportWordExporter
{
    /// <summary>
    /// Renders a crisp 300-DPI 2x2 black-and-white mechanical-drafting parametric cross-section schematic
    /// (academic / GB/T 4457 engineering drawing style: pure black ink, 45-deg section hatching, SimSun/SimHei/Times New Roman).
    /// </summary>
    private static string? RenderParametricSectionsDiagram(
        FiveDomainStateRecord state,
        EngineeringMaterialSpec trussMat,
        EngineeringMaterialSpec portalMat,
        EngineeringMaterialSpec plateMat,
        ReportBuildContext ctx)
    {
        try
        {
            var path = Path.Combine(AppPaths.TempDirectory, $"jc_sections_{Guid.NewGuid():N}.png");
            ctx.TempFilesToCleanup.Add(path);

            const int Wpx = 1680, Hpx = 960;
            using var bmp = new Bitmap(Wpx, Hpx);
            bmp.SetResolution(200f, 200f);
            using var g = Graphics.FromImage(bmp);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
            g.Clear(Color.White);

            using var titleFont = new Font("SimHei", 18f, FontStyle.Bold, GraphicsUnit.Pixel);
            using var subFont = new Font("SimHei", 14f, FontStyle.Regular, GraphicsUnit.Pixel);
            using var dimFont = new Font("Times New Roman", 13.5f, FontStyle.Bold, GraphicsUnit.Pixel);
            using var noteFont = new Font("SimSun", 12.5f, FontStyle.Regular, GraphicsUnit.Pixel);

            using var blackBrush = new SolidBrush(Color.Black);
            using var framePen = new Pen(Color.Black, 1.2f);
            using var rulePen = new Pen(Color.FromArgb(60, 60, 60), 0.9f);
            using var outlinePen = new Pen(Color.Black, 2.5f);
            using var dimPen = new Pen(Color.Black, 1.15f);
            using var centerPen = new Pen(Color.FromArgb(90, 90, 90), 0.95f) { DashStyle = DashStyle.DashDot };

            // Classic mechanical-drawing 45-degree section hatching (steel vs aluminum pitch)
            using var steelHatch = new HatchBrush(HatchStyle.ForwardDiagonal, Color.FromArgb(75, 75, 75), Color.White);
            using var alHatch = new HatchBrush(HatchStyle.DiagonalCross, Color.FromArgb(95, 95, 95), Color.White);

            // Clean academic header (pure white background, pure black title + thin divider line)
            g.DrawString(
                $"JC-GD-NG 当前方案核心构件截面参数标注图（主桁架 {trussMat.Code} · 门架 {portalMat.Code} · 走道板 {plateMat.Code}）",
                titleFont, blackBrush, 24, 18);
            g.DrawLine(new Pen(Color.Black, 1.8f), 24, 50, Wpx - 24, 50);

            var secUp = GbT6728SectionCatalogService.Evaluate(state.UpperB, state.UpperH, state.UpperT);
            var secLo = GbT6728SectionCatalogService.Evaluate(state.LowerB, state.LowerH, state.LowerT);
            var secCol = GbT6728SectionCatalogService.Evaluate(70m, 70m, state.Col70T);
            var secWeb = GbT6728SectionCatalogService.Evaluate(50m, 50m, state.WebT);

            Brush trussFill = trussMat.IsAluminum ? alHatch : steelHatch;
            Brush portalFill = portalMat.IsAluminum ? alHatch : steelHatch;
            Brush plateFill = plateMat.IsAluminum ? alHatch : steelHatch;

            void DrawCard(int x, int y, int w, int h, string header)
            {
                g.FillRectangle(Brushes.White, x, y, w, h);
                g.DrawRectangle(framePen, x, y, w, h);
                g.DrawLine(rulePen, x, y + 34, x + w, y + 34);
                g.DrawString(header, subFont, blackBrush, x + 14, y + 9);
            }

            void DrawHollowBox(int cx, int cy, double bMm, double hMm, double tMm, Brush fill, string specLabel, string statLine, double maxBoxPx = 185.0)
            {
                var scale = Math.Min(maxBoxPx / Math.Max(bMm, 50.0), maxBoxPx / Math.Max(hMm, 50.0));
                float ow = (float)(bMm * scale);
                float oh = (float)(hMm * scale);
                float tw = Math.Max(7f, (float)(tMm * scale));
                float ox = cx - ow / 2f;
                float oy = cy - oh / 2f;
                float rOut = Math.Min(16f, tw * 1.4f);
                float rIn = Math.Max(3f, rOut * 0.45f);

                // Mechanical centerlines
                g.DrawLine(centerPen, ox - 20, cy, ox + ow + 20, cy);
                g.DrawLine(centerPen, cx, oy - 20, cx, oy + oh + 20);

                using var outerPath = CreateRoundedRectPath(ox, oy, ow, oh, rOut);
                using var innerPath = CreateRoundedRectPath(ox + tw, oy + tw, Math.Max(8f, ow - 2 * tw), Math.Max(8f, oh - 2 * tw), rIn);
                g.FillPath(fill, outerPath);
                g.FillPath(Brushes.White, innerPath);
                g.DrawPath(outlinePen, outerPath);
                g.DrawPath(outlinePen, innerPath);

                // Width dimension (bottom)
                float dy = oy + oh + 22;
                DrawDimLine(g, dimPen, dimFont, ox, dy, ox + ow, dy, $"B = {bMm:0.#} mm", horizontal: true);
                // Height dimension (left)
                float dx = ox - 24;
                DrawDimLine(g, dimPen, dimFont, dx, oy, dx, oy + oh, $"H = {hMm:0.#}", horizontal: false);
                // Wall thickness leader callout (top-right)
                g.DrawLine(dimPen, ox + ow - tw / 2f, oy + 12, ox + ow + 26, oy - 12);
                g.DrawLine(dimPen, ox + ow + 26, oy - 12, ox + ow + 104, oy - 12);
                g.DrawString($"t = {tMm:0.#} mm", dimFont, blackBrush, ox + ow + 28, oy - 28);

                var lblX = Math.Max(cx - 175f, ox - 65f);
                g.DrawString(specLabel, subFont, blackBrush, lblX, oy + oh + 48);
                g.DrawString(statLine, noteFont, blackBrush, lblX, oy + oh + 72);
            }

            static double WxCm3(GbT6728RoundedSectionResult s) =>
                s.HeightMm > 0m ? (double)(s.RoundedIxCm4 / (s.HeightMm / 20m)) : 0.0;

            // Card (a): Upper chord
            DrawCard(24, 68, 804, 426, $"(a) G1 主桁架上弦杆截面（{trussMat.Code} · 闭口方矩管）");
            DrawHollowBox(
                310, 248, (double)state.UpperB, (double)state.UpperH, (double)state.UpperT, trussFill,
                $"规格：{state.UpperB:0.#}×{state.UpperH:0.#}×{state.UpperT:0.#} mm（外圆弧 R ≈ {secUp.NominalOuterRadiusMm:0.#} mm）",
                $"GB/T 6728：A = {secUp.RoundedAreaCm2 * 100m:0} mm²  |  Ix = {secUp.RoundedIxCm4:0.0} cm⁴  |  Wx = {WxCm3(secUp):0.0} cm³  |  ix = {secUp.RoundedRxCm * 10m:0.0} mm");

            // Card (b): Lower chord
            DrawCard(852, 68, 804, 426, $"(b) G2 主桁架下弦杆截面（{trussMat.Code} · 闭口方矩管）");
            DrawHollowBox(
                1138, 248, (double)state.LowerB, (double)state.LowerH, (double)state.LowerT, trussFill,
                $"规格：{state.LowerB:0.#}×{state.LowerH:0.#}×{state.LowerT:0.#} mm（外圆弧 R ≈ {secLo.NominalOuterRadiusMm:0.#} mm）",
                $"GB/T 6728：A = {secLo.RoundedAreaCm2 * 100m:0} mm²  |  Ix = {secLo.RoundedIxCm4:0.0} cm⁴  |  Wx = {WxCm3(secLo):0.0} cm³  |  ix = {secLo.RoundedRxCm * 10m:0.0} mm");

            // Card (c): Column & Web tubes
            DrawCard(24, 514, 804, 424, $"(c) G2C/G3 端框立柱与斜腹杆截面（{trussMat.Code} · 70×70×{state.Col70T:0.#} & 50×50×{state.WebT:0.#} mm）");
            DrawHollowBox(
                215, 695, 70.0, 70.0, (double)state.Col70T, trussFill,
                $"端框立柱 70×70×{state.Col70T:0.#} mm",
                $"A = {secCol.RoundedAreaCm2 * 100m:0} mm² | ix = {secCol.RoundedRxCm * 10m:0.0} mm",
                maxBoxPx: 120.0);
            DrawHollowBox(
                590, 695, 50.0, 50.0, (double)state.WebT, trussFill,
                $"斜腹杆 50×50×{state.WebT:0.#} mm",
                $"A = {secWeb.RoundedAreaCm2 * 100m:0} mm² | ix = {secWeb.RoundedRxCm * 10m:0.0} mm",
                maxBoxPx: 112.0);

            // Card (d): H150 Portal + Walkway Plate profile
            DrawCard(852, 514, 804, 424, $"(d) G5 上部 H150 承重门架（{portalMat.Code}）与 G6 走道花纹板（{plateMat.Code}）");
            {
                float cx = 1045, cy = 695, bw = 155, hh = 155;
                float tf = Math.Max(11f, (float)state.PortalTf * 1.4f);
                float tw = Math.Max(11f, (float)state.PortalTw * 1.3f);
                float x0 = cx - bw / 2f, y0 = cy - hh / 2f;
                g.DrawLine(centerPen, x0 - 18, cy, x0 + bw + 18, cy);
                g.DrawLine(centerPen, cx, y0 - 18, cx, y0 + hh + 18);

                g.FillRectangle(portalFill, x0, y0, bw, tf);
                g.FillRectangle(portalFill, x0, y0 + hh - tf, bw, tf);
                g.FillRectangle(portalFill, cx - tw / 2f, y0 + tf, tw, hh - 2 * tf);
                g.DrawRectangle(outlinePen, x0, y0, bw, tf);
                g.DrawRectangle(outlinePen, x0, y0 + hh - tf, bw, tf);
                g.DrawRectangle(outlinePen, cx - tw / 2f, y0 + tf, tw, hh - 2 * tf);
                DrawDimLine(g, dimPen, dimFont, x0, y0 + hh + 20, x0 + bw, y0 + hh + 20, "B = 150 mm", horizontal: true);
                DrawDimLine(g, dimPen, dimFont, x0 - 22, y0, x0 - 22, y0 + hh, "H = 150", horizontal: false);
                g.DrawString($"H150×150×tw{state.PortalTw:0.#}×tf{state.PortalTf:0.#}", subFont, blackBrush, x0 - 20, y0 + hh + 46);
                var areaPortal = 2.0 * 150.0 * (double)state.PortalTf + (150.0 - 2.0 * (double)state.PortalTf) * (double)state.PortalTw;
                g.DrawString($"截面面积 A = {areaPortal:0} mm²", noteFont, blackBrush, x0 - 20, y0 + hh + 70);
            }
            {
                float px = 1280, py = 656, pw = 310;
                float tMidPx = Math.Max(12f, (float)state.PlateMidT * 2.5f);
                float tIncPx = Math.Max(10f, (float)state.PlateIncT * 2.5f);
                g.FillRectangle(plateFill, px, py, pw, tMidPx);
                g.DrawRectangle(outlinePen, px, py, pw, tMidPx);
                for (float tx = px + 14; tx < px + pw - 10; tx += 22)
                    g.DrawLine(outlinePen, tx, py, tx + 6, py - 4);
                g.DrawString($"中跨 35# 主平台板：t_mid = {state.PlateMidT:0.#} mm", subFont, blackBrush, px, py - 32);

                float py2 = py + 84;
                g.FillRectangle(plateFill, px, py2, pw * 0.85f, tIncPx);
                g.DrawRectangle(outlinePen, px, py2, pw * 0.85f, tIncPx);
                g.DrawString($"斜段 17# 折弯踏步：t_inc = {state.PlateIncT:0.#} mm", subFont, blackBrush, px, py2 - 28);
                g.DrawString($"踢脚挡板：t_kick = {state.EffectivePlateKickT:0.#} mm | 材质：{plateMat.Code}", noteFont, blackBrush, px, py2 + tIncPx + 16);
                g.DrawString($"护栏方管：{state.GuardrailB:0.#}×{state.GuardrailB:0.#}×{state.GuardrailT:0.#} mm | 对接法兰 t = {state.FlangeT:0.#} mm", noteFont, blackBrush, px, py2 + tIncPx + 40);
            }

            bmp.Save(path, ImageFormat.Png);
            return path;
        }
        catch
        {
            return null;
        }
    }

    /// <summary>
    /// Renders a crisp 300-DPI black-and-white academic structural mechanics 3-panel diagram:
    /// (a) Double-cantilever Load &amp; Support Schematic, (b) Shear Force Q(x) with vertical hatching,
    /// (c) Bending Moment M(x) (drawn on tension side per Chinese structural mechanics convention) with vertical hatching.
    /// </summary>
    private static string? RenderLoadShearMomentDiagram(
        double deadVehKn,
        double liveMidKn,
        double liveEndKn,
        double windTotalKn,
        double rHeavyKn,
        double rLightKn,
        double mRootMaxKnm,
        double qRootMaxKn,
        string windLabel,
        ReportBuildContext ctx,
        double totalSpanM = 18.896,
        double railGaugeM = RailGaugeM,
        double cantileverLenM = CantileverLengthM,
        string? spanTag = null)
    {
        try
        {
            var path = Path.Combine(AppPaths.TempDirectory, $"jc_load_qm_{Guid.NewGuid():N}.png");
            ctx.TempFilesToCleanup.Add(path);

            const int Wpx = 1680, Hpx = 1100;
            using var bmp = new Bitmap(Wpx, Hpx);
            bmp.SetResolution(200f, 200f);
            using var g = Graphics.FromImage(bmp);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
            g.Clear(Color.White);

            using var titleFont = new Font("SimHei", 18f, FontStyle.Bold, GraphicsUnit.Pixel);
            using var secFont = new Font("SimHei", 14.5f, FontStyle.Regular, GraphicsUnit.Pixel);
            using var lblFont = new Font("Times New Roman", 13.5f, FontStyle.Bold, GraphicsUnit.Pixel);
            using var noteFont = new Font("SimSun", 12.5f, FontStyle.Regular, GraphicsUnit.Pixel);

            using var blackBrush = new SolidBrush(Color.Black);
            using var beamPen = new Pen(Color.Black, 3.8f);
            using var axisPen = new Pen(Color.Black, 1.3f);
            using var guidePen = new Pen(Color.FromArgb(145, 145, 145), 1.0f) { DashStyle = DashStyle.Dash };
            using var loadPen = new Pen(Color.Black, 2.2f);
            using var deadPen = new Pen(Color.FromArgb(55, 55, 55), 1.2f);
            using var reactPen = new Pen(Color.Black, 2.5f);
            using var curvePen = new Pen(Color.Black, 2.2f);
            using var hatchLinePen = new Pen(Color.FromArgb(145, 145, 145), 0.9f);
            using var lightGrayFill = new SolidBrush(Color.FromArgb(240, 240, 240));

            var effRailGaugeM = railGaugeM > 1.0 ? railGaugeM : RailGaugeM;
            var effCantM = cantileverLenM > 1.0 ? cantileverLenM : CantileverLengthM;
            var effTotalSpanM = totalSpanM > effRailGaugeM ? totalSpanM : effRailGaugeM + 2.0 * effCantM;
            var tagSuffix = string.IsNullOrWhiteSpace(spanTag) ? string.Empty : $" [{spanTag}]";

            // Clean academic header (pure white background, pure black title + rule)
            g.DrawString(
                $"JC-GD-NG{tagSuffix} 整车最不利偏载工况（LC2：{windLabel}）受力简图、剪力图 Q(x) 与弯矩图 M(x)",
                titleFont, blackBrush, 28, 18);
            g.DrawLine(new Pen(Color.Black, 1.8f), 28, 50, Wpx - 28, 50);

            // Dynamic coordinate mapping: x in [-halfSpan, +halfSpan] m -> pixel [140, 1540]
            var halfSpan = effRailGaugeM / 2.0 + effCantM;
            var halfGauge = effRailGaugeM / 2.0;
            float MapX(double xm) => (float)(140.0 + (xm + halfSpan) / (2.0 * halfSpan) * 1400.0);

            float xLeftEnd = MapX(-halfSpan);
            float xSupL = MapX(-halfGauge);
            float xMid = MapX(0.0);
            float xSupR = MapX(+halfGauge);
            float xRightEnd = MapX(+halfSpan);

            // Vertical guide lines at supports & ends
            foreach (var gx in new[] { xLeftEnd, xSupL, xSupR, xRightEnd })
                g.DrawLine(guidePen, gx, 85, gx, 1055);

            // ---------------- Panel 1: Load & Support Schematic ----------------
            float yBeam = 240f;
            g.DrawString($"(a) 整车双轨对称悬挂受力与载荷布置简图（总长 {effTotalSpanM:0.00} m ≈ {effCantM:0.00} m + {effRailGaugeM:0.00} m + {effCantM:0.00} m）", secFont, blackBrush, 36, 72);

            // Distributed dead-weight arrows (q_G = deadVehKn / totalSpanM kN/m)
            var qDead = deadVehKn / effTotalSpanM;
            g.DrawLine(deadPen, xLeftEnd, yBeam - 42, xRightEnd, yBeam - 42);
            for (int k = 0; k <= 18; k++)
            {
                var ax = xLeftEnd + k * (xRightEnd - xLeftEnd) / 18f;
                DrawArrow(g, deadPen, ax, yBeam - 42, ax, yBeam - 6);
            }
            g.DrawString($"等效均布自重 q_G = {qDead:0.00} kN/m（总自重 G_整 = {deadVehKn:0.00} kN）", noteFont, blackBrush, xLeftEnd + 210, yBeam - 68);

            // Main beam
            g.DrawLine(beamPen, xLeftEnd, yBeam, xRightEnd, yBeam);

            // Left tip concentrated live load P_end (LC2 unbalanced)
            DrawArrow(g, loadPen, xLeftEnd + 6, yBeam - 115, xLeftEnd + 6, yBeam - 4);
            g.DrawString($"P_端 = {liveEndKn:0.00} kN", lblFont, blackBrush, xLeftEnd + 14, yBeam - 124);
            g.DrawString("(LC2 左悬臂满载)", noteFont, blackBrush, xLeftEnd + 14, yBeam - 105);

            // Midspan concentrated live load P_mid
            DrawArrow(g, loadPen, xMid, yBeam - 115, xMid, yBeam - 4);
            g.DrawString($"P_中 = {liveMidKn:0.00} kN", lblFont, blackBrush, xMid + 10, yBeam - 118);

            // Lateral wind note
            g.DrawString($"横向风载 P_WⅡ = {windTotalKn:0.00} kN（垂直纸面 Z 向，作用中心高 H_w = {WindCentroidHeightM:0.00} m）",
                noteFont, blackBrush, xSupR + 40, yBeam - 110);

            // Pin supports & upward reactions
            DrawSupportTriangle(g, xSupL, yBeam + 4);
            DrawSupportTriangle(g, xSupR, yBeam + 4);
            DrawArrow(g, reactPen, xSupL, yBeam + 92, xSupL, yBeam + 26);
            DrawArrow(g, reactPen, xSupR, yBeam + 92, xSupR, yBeam + 26);
            g.DrawString($"R_max = {rHeavyKn:0.00} kN（重载侧）", lblFont, blackBrush, xSupL - 92, yBeam + 96);
            g.DrawString($"R_min = {rLightKn:0.00} kN（轻载侧）", lblFont, blackBrush, xSupR - 72, yBeam + 96);

            // Span labels
            g.DrawString($"L' = {effCantM:0.00} m（左侧悬臂）", noteFont, blackBrush, (xLeftEnd + xSupL) / 2f - 76, yBeam + 20);
            g.DrawString($"L_s = {effRailGaugeM:0.00} m", noteFont, blackBrush, xMid - 42, yBeam + 20);
            g.DrawString($"L' = {effCantM:0.00} m（右侧空载悬臂）", noteFont, blackBrush, (xSupR + xRightEnd) / 2f - 88, yBeam + 20);

            // ---------------- Panel 2: Exact Analytical Shear Force Diagram Q(x) ----------------
            float yQ0 = 560f;
            g.DrawString("(b) 整车等效梁剪力图 Q(x)（kN）", secFont, blackBrush, 36, 408);
            g.DrawLine(axisPen, xLeftEnd - 20, yQ0, xRightEnd + 20, yQ0);

            double QAt(double x, bool rightSideOfSupport)
            {
                double q = -liveEndKn - qDead * (x + halfSpan);
                if (x > -halfGauge || (Math.Abs(x + halfGauge) < 1e-6 && rightSideOfSupport)) q += rHeavyKn;
                if (x > 0.0 || (Math.Abs(x) < 1e-6 && rightSideOfSupport)) q -= liveMidKn;
                if (x > halfGauge || (Math.Abs(x - halfGauge) < 1e-6 && rightSideOfSupport)) q += rLightKn;
                return q;
            }

            var qSamples = new (double x, double q)[]
            {
                (-halfSpan, QAt(-halfSpan, false)),
                (-halfGauge, QAt(-halfGauge, false)),
                (-halfGauge, QAt(-halfGauge, true)),
                (0.0, QAt(0.0, false)),
                (0.0, QAt(0.0, true)),
                (halfGauge, QAt(halfGauge, false)),
                (halfGauge, QAt(halfGauge, true)),
                (halfSpan, 0.0)
            };
            var qAbsMax = Math.Max(1.0, qSamples.Max(p => Math.Abs(p.q)));
            float MapQ(double qv) => (float)(yQ0 - (qv / qAbsMax) * 95.0);

            var qPts = qSamples.Select(p => new PointF(MapX(p.x), MapQ(p.q))).ToArray();
            var qPoly = new List<PointF> { new(xLeftEnd, yQ0) };
            qPoly.AddRange(qPts);
            qPoly.Add(new PointF(xRightEnd, yQ0));
            g.FillPolygon(lightGrayFill, qPoly.ToArray());

            // Classic structural-mechanics textbook vertical ordinate hatching for Q(x)
            for (int hx = (int)xLeftEnd + 16; hx < (int)xRightEnd; hx += 20)
            {
                double xm = -halfSpan + (hx - 140.0) / 1400.0 * (2.0 * halfSpan);
                double qv = QAt(xm, rightSideOfSupport: true);
                g.DrawLine(hatchLinePen, hx, yQ0, hx, MapQ(qv));
            }
            g.DrawLines(curvePen, qPts);
            g.DrawLine(curvePen, xLeftEnd, yQ0, xLeftEnd, qPts[0].Y);
            g.DrawLine(axisPen, xLeftEnd - 20, yQ0, xRightEnd + 20, yQ0);

            g.DrawString($"Q_左根 = -{qRootMaxKn:0.00} kN", lblFont, blackBrush, xSupL - 165, MapQ(-qRootMaxKn) - 6);
            g.DrawString($"+{QAt(-halfGauge, true):0.00} kN", lblFont, blackBrush, xSupL + 8, MapQ(QAt(-halfGauge, true)) - 20);
            g.DrawString($"-{Math.Abs(QAt(halfGauge, false)):0.00} kN", lblFont, blackBrush, xSupR - 95, MapQ(QAt(halfGauge, false)) + 5);
            g.DrawString($"+{QAt(halfGauge, true):0.00} kN", lblFont, blackBrush, xSupR + 8, MapQ(QAt(halfGauge, true)) - 20);

            // ---------------- Panel 3: Exact Analytical Bending Moment Diagram M(x) ----------------
            float yM0 = 895f;
            g.DrawString("(c) 整车等效梁弯矩图 M(x)（kN·m，按结构力学习惯受拉侧绘于上方）", secFont, blackBrush, 36, 718);
            g.DrawLine(axisPen, xLeftEnd - 20, yM0, xRightEnd + 20, yM0);

            double MAt(double x)
            {
                double s = x + halfSpan;
                double m = -liveEndKn * s - 0.5 * qDead * s * s;
                if (x > -halfGauge) m += rHeavyKn * (x + halfGauge);
                if (x > 0.0) m -= liveMidKn * x;
                if (x > halfGauge) m += rLightKn * (x - halfGauge);
                return m;
            }

            var mPtsList = new List<PointF>();
            var mValues = new List<(double x, double m)>();
            for (int i = 0; i <= 180; i++)
            {
                var xm = -halfSpan + i * (2.0 * halfSpan) / 180.0;
                mValues.Add((xm, MAt(xm)));
            }
            var mAbsMax = Math.Max(1.0, mValues.Max(v => Math.Abs(v.m)));
            // Draw negative hogging moment UPWARD (tension on top chord) per Chinese structural mechanics convention
            float MapM(double mv) => (float)(yM0 + (mv / mAbsMax) * 110.0);

            foreach (var (xm, mv) in mValues)
                mPtsList.Add(new PointF(MapX(xm), MapM(mv)));

            var mPoly = new List<PointF> { new(xLeftEnd, yM0) };
            mPoly.AddRange(mPtsList);
            mPoly.Add(new PointF(xRightEnd, yM0));
            g.FillPolygon(lightGrayFill, mPoly.ToArray());

            // Classic structural-mechanics textbook vertical ordinate hatching for M(x)
            for (int hx = (int)xLeftEnd + 16; hx < (int)xRightEnd; hx += 20)
            {
                double xm = -halfSpan + (hx - 140.0) / 1400.0 * (2.0 * halfSpan);
                double mv = MAt(xm);
                g.DrawLine(hatchLinePen, hx, yM0, hx, MapM(mv));
            }
            g.DrawLines(curvePen, mPtsList.ToArray());
            g.DrawLine(axisPen, xLeftEnd - 20, yM0, xRightEnd + 20, yM0);

            var mLeftRoot = Math.Abs(MAt(-halfGauge));
            var mRightRoot = Math.Abs(MAt(halfGauge));
            var mCenter = MAt(0.0);
            g.DrawString($"M_max（左支座根部）= -{mRootMaxKnm:0.00} kN·m（上弦受拉 / 下弦受压）", lblFont, blackBrush, xSupL - 220, MapM(-mLeftRoot) - 24);
            g.DrawString($"M_右根 = -{mRightRoot:0.00} kN·m", lblFont, blackBrush, xSupR + 10, MapM(-mRightRoot) - 20);
            g.DrawString($"M_跨中 = {mCenter:+0.0;-0.0} kN·m", lblFont, blackBrush, xMid - 65, MapM(mCenter) + 8);

            bmp.Save(path, ImageFormat.Png);
            return path;
        }
        catch
        {
            return null;
        }
    }

    private static string? ConvertImageToTempPngIfNeeded(string? sourcePath, ReportBuildContext ctx)
    {
        if (string.IsNullOrWhiteSpace(sourcePath) || !File.Exists(sourcePath)) return null;
        if (sourcePath.EndsWith(".png", StringComparison.OrdinalIgnoreCase)) return sourcePath;
        try
        {
            var outPath = Path.Combine(AppPaths.TempDirectory, $"jc_cad_iso_{Guid.NewGuid():N}.png");
            ctx.TempFilesToCleanup.Add(outPath);
            using var img = System.Drawing.Image.FromFile(sourcePath);
            img.Save(outPath, ImageFormat.Png);
            return outPath;
        }
        catch
        {
            return null;
        }
    }

    private static string? RenderCrossSectionEnvelopeDiagram(
        CrossSectionDesignSnapshotRecord cs,
        decimal chordHMm,
        ReportBuildContext ctx)
    {
        try
        {
            var path = Path.Combine(AppPaths.TempDirectory, $"jc_cs_envelope_{Guid.NewGuid():N}.png");
            ctx.TempFilesToCleanup.Add(path);

            var bridgeInp = new BridgeCrossSectionInput(
                cs.BridgeName,
                BottomWidthMm: cs.BottomWidthMm,
                WebTopWidthMm: cs.IsStreamlinedBox ? null : cs.WebTopWidthMm,
                DeckTotalWidthMm: cs.DeckTotalWidthMm,
                GirderHeightMm: cs.GirderHeightMm,
                WingRootThickMm: cs.WingRootThickMm,
                WingTipThickMm: cs.WingTipThickMm,
                IsStreamlinedBox: cs.IsStreamlinedBox,
                NoseTipHeightMm: cs.NoseTipHeightMm,
                RailMode: cs.RailMode,
                RailGaugeMm: cs.RailGaugeTargetMm,
                WalkwayToSoffitMm: cs.WalkwayToSoffitMm,
                RatedLoadKn: cs.RatedLoadKn,
                InspectionTargets: cs.InspectionTargets);
            var (bridgeHalf, _) = CrossSectionEnvelopeService.BuildBridgeHalfPolygon(bridgeInp);
            var geom = CrossSectionEnvelopeService.BuildCarHalfGeometry(cs.N1, cs.N2, (double)chordHMm, CrossSectionEnvelopeService.FixedInnerDeltaMm(cs.N1, "fixed", cs.CarRailGaugeMm));

            static List<Point2D> Mirror(IReadOnlyList<Point2D> half)
            {
                var full = new List<Point2D>(half.Count * 2);
                for (var i = half.Count - 1; i >= 0; i--) full.Add(new(-half[i].S, half[i].Y));
                full.AddRange(half);
                return full;
            }

            var bFull = Mirror(bridgeHalf);
            var inFull = Mirror(geom.InnerSteelPolyline);
            var outFull = Mirror(geom.OuterSteelPolyline);

            const int Wpx = 1600, Hpx = 940;
            using var bmp = new Bitmap(Wpx, Hpx);
            bmp.SetResolution(200f, 200f);
            using var g = Graphics.FromImage(bmp);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
            g.Clear(Color.White);

            using var titleFont = new Font("SimHei", 18f, FontStyle.Bold, GraphicsUnit.Pixel);
            using var noteFont = new Font("SimSun", 13f, FontStyle.Regular, GraphicsUnit.Pixel);
            using var smallFont = new Font("SimHei", 12f, FontStyle.Bold, GraphicsUnit.Pixel);
            using var lblFont = new Font("Times New Roman", 13.5f, FontStyle.Bold, GraphicsUnit.Pixel);
            using var blackBrush = new SolidBrush(Color.Black);
            using var darkBrush = new SolidBrush(Color.FromArgb(40, 48, 60));
            using var headerPen = new Pen(Color.Black, 1.8f);

            g.DrawString(
                $"跨桥梁断面二维包络适配图：{cs.BridgeName} × 检查车 ({cs.N1}, {cs.N2}) [H={chordHMm:0} mm]",
                titleFont, blackBrush, 28, 16);
            g.DrawLine(headerPen, 28, 46, Wpx - 28, 46);

            var allPts = bFull.Concat(inFull).Concat(outFull).ToList();
            var maxAbsS = Math.Max(9500.0, allPts.Max(p => Math.Abs(p.S)) + 900.0);
            var minY = Math.Min(-1000.0, allPts.Min(p => p.Y) - 380.0);
            var maxY = Math.Max(8500.0, allPts.Max(p => p.Y) + 750.0);

            const float plotLeft = 70f, plotTop = 82f, plotW = 1460f, plotH = 740f;
            var scale = Math.Min(plotW / (2.0 * maxAbsS), plotH / Math.Max(1000.0, maxY - minY));
            var cx = plotLeft + plotW * 0.5;
            var cy = plotTop + plotH + minY * scale;
            PointF Map(Point2D p) => new((float)(cx + p.S * scale), (float)(cy - p.Y * scale));
            PointF MapSY(double s, double y) => new((float)(cx + s * scale), (float)(cy - y * scale));
            static Point2D Lerp(Point2D a, Point2D b, double t) => new(a.S + (b.S - a.S) * t, a.Y + (b.Y - a.Y) * t);

            // Compact monochrome technical drawing legend strip
            g.DrawString("图例（黑白工程制图）：斜影灰区=桥梁箱梁 | 粗黑实线=主桁架外廓与16#固定平台 | 细灰线=腹杆/护栏 | 中灰框=H150门架 | 实心黑I=28b吊轨(距梁底180mm) | 点划线=防撞内缘 | 虚线=走道爬梯",
                noteFont, darkBrush, 32, 54);

            // 1. Bridge section with subtle 45-deg concrete hatch & crisp charcoal outline
            using var bridgeHatch = new HatchBrush(HatchStyle.LightUpwardDiagonal, Color.FromArgb(208, 212, 218), Color.FromArgb(240, 242, 245));
            using var bridgePen = new Pen(Color.FromArgb(45, 48, 54), 2.0f);
            var bPts = bFull.Select(Map).ToArray();
            g.FillPolygon(bridgeHatch, bPts);
            g.DrawPolygon(bridgePen, bPts);

            // 2. Closed structural truss band (stops at 16# fixed platform, distinct from upper guardrail)
            var inner = geom.InnerSteelPolyline;
            var outer = geom.OuterSteelPolyline;
            var midTopS = inner[1].S;
            var midTopY = inner[1].Y;
            var midBotS = outer[1].S;
            var midBotY = outer[1].Y;
            var armTopIn = inner[2];
            var armTopOut = inner[3];
            var armBotIn = outer[2];
            var armBotOut = outer[3];
            var towInS = inner[4].S;
            var towOutS = outer[4].S;
            var towYLo = inner[4].Y;
            var platY = geom.FixedPlatformYMm;
            var towYHi = inner[5].Y;

            Point2D[] trussPoly =
            [
                new(-towOutS, platY), new(-towOutS, towYLo), new(-armBotOut.S, armBotOut.Y), new(-armBotIn.S, armBotIn.Y),
                new(-midBotS, midBotY), new(midBotS, midBotY),
                armBotIn, armBotOut, new(towOutS, towYLo), new(towOutS, platY),
                new(towInS, platY), new(towInS, towYLo), armTopOut, armTopIn, new(midTopS, midTopY),
                new(-midTopS, midTopY), new(-armTopIn.S, armTopIn.Y), new(-armTopOut.S, armTopOut.Y),
                new(-towInS, towYLo), new(-towInS, platY)
            ];
            using var trussFill = new SolidBrush(Color.FromArgb(250, 250, 251));
            using var trussPen = new Pen(Color.FromArgb(24, 24, 27), 2.3f);
            using var webPen = new Pen(Color.FromArgb(148, 154, 164), 1.05f);
            using var railGuardPen = new Pen(Color.FromArgb(95, 102, 112), 1.25f);
            g.FillPolygon(trussFill, trussPoly.Select(Map).ToArray());

            // Midspan + exact N2 inclined-arm truss web members
            var midXs = new List<double> { -midTopS };
            for (var k = -cs.N1; k <= cs.N1; k++)
            {
                var x = k * CrossSectionEnvelopeService.StepN1Mm;
                if (Math.Abs(x) < midTopS - 180.0) midXs.Add(x);
            }
            midXs.Add(midTopS);
            midXs.Sort();
            for (var i = 0; i < midXs.Count; i++)
            {
                g.DrawLine(webPen, MapSY(midXs[i], midBotY), MapSY(midXs[i], midTopY));
                if (i < midXs.Count - 1)
                {
                    var up = (i % 2) == 0;
                    g.DrawLine(webPen, MapSY(midXs[i], up ? midBotY : midTopY), MapSY(midXs[i + 1], up ? midTopY : midBotY));
                }
            }
            foreach (var sign in new[] { -1.0, 1.0 })
            {
                Point2D S(Point2D p) => new(sign * p.S, p.Y);
                for (var i = 0; i <= cs.N2; i++)
                {
                    var t = i / (double)cs.N2;
                    var topP = Lerp(armTopIn, armTopOut, t);
                    var botP = Lerp(armBotIn, armBotOut, t);
                    g.DrawLine(webPen, Map(S(botP)), Map(S(topP)));
                    if (i < cs.N2)
                    {
                        var tN = (i + 1) / (double)cs.N2;
                        var topN = Lerp(armTopIn, armTopOut, tN);
                        var botN = Lerp(armBotIn, armBotOut, tN);
                        g.DrawLine(webPen, Map(S(i % 2 == 0 ? botP : topP)), Map(S(i % 2 == 0 ? topN : botN)));
                    }
                }
                // End-tower lower shaft bracing + upper 1351 mm guardrail frame
                for (var k = 1; k <= 2; k++)
                {
                    var ry = towYLo + (platY - towYLo) * (k / 3.0);
                    g.DrawLine(webPen, MapSY(sign * towInS, ry), MapSY(sign * towOutS, ry));
                }
                g.DrawLine(railGuardPen, MapSY(sign * towInS, platY), MapSY(sign * towInS, towYHi));
                g.DrawLine(railGuardPen, MapSY(sign * towOutS, platY), MapSY(sign * towOutS, towYHi));
                g.DrawLine(railGuardPen, MapSY(sign * towInS, towYHi), MapSY(sign * towOutS, towYHi));
                g.DrawLine(railGuardPen, MapSY(sign * towInS, platY + (towYHi - platY) * 0.5), MapSY(sign * towOutS, platY + (towYHi - platY) * 0.5));
            }
            g.DrawPolygon(trussPen, trussPoly.Select(Map).ToArray());

            // 3. Complete walkway + inclined arm stairs + end-tower vertical ladder
            var walkEnd = geom.StandingSegments[0].B.S;
            var (stA, stB) = geom.StandingSegments[1];
            var (ladA, ladB) = geom.StandingSegments[3];
            using var walkPen = new Pen(Color.FromArgb(105, 112, 122), 1.5f) { DashStyle = DashStyle.Dash };
            g.DrawLine(walkPen, MapSY(-walkEnd, 0), MapSY(walkEnd, 0));
            foreach (var sign in new[] { -1.0, 1.0 })
            {
                g.DrawLine(walkPen, MapSY(sign * stA.S, stA.Y), MapSY(sign * stB.S, stB.Y));
                g.DrawLine(walkPen, MapSY(sign * ladA.S, ladA.Y), MapSY(sign * ladB.S, ladB.Y));
            }

            // 4. Rectangular H150 portal frame + H150 base cradle + trolley clevis + solid black 28b I-beam rail (180 mm below soffit)
            var soffitY = cs.WalkwayToSoffitMm;
            var railTopY = soffitY - CrossSectionEnvelopeService.OemRailHangerOffsetMm;
            var railBotY = railTopY - CrossSectionEnvelopeService.OemRail28bHeightMm;
            var pw = CrossSectionEnvelopeService.PortalHalfWidthSMm;
            var baseTopY = geom.PortalBaseYMm + 150.0;
            using var portalFill = new SolidBrush(Color.FromArgb(205, 218, 222, 228));
            using var portalBaseFill = new SolidBrush(Color.FromArgb(55, 60, 68));
            using var portalPen = new Pen(Color.FromArgb(30, 34, 40), 1.7f);
            using var hangerPen = new Pen(Color.FromArgb(30, 34, 40), 2.2f);
            using var railFill = new SolidBrush(Color.FromArgb(17, 17, 17));
            using var innerEnvPen = new Pen(Color.FromArgb(24, 24, 27), 1.8f) { DashStyle = DashStyle.DashDot };
            using var platPen = new Pen(Color.FromArgb(17, 17, 17), 4.0f);
            using var entryPen = new Pen(Color.FromArgb(30, 34, 40), 3.4f);
            using var cablePen = new Pen(Color.FromArgb(100, 106, 116), 1.3f) { DashStyle = DashStyle.Dot };

            foreach (var sign in new[] { -1.0, 1.0 })
            {
                var rs = sign * geom.RailSMm;
                var upright = new[]
                {
                    MapSY(rs - pw, baseTopY),
                    MapSY(rs + pw, baseTopY),
                    MapSY(rs + pw, geom.PortalLugTopYMm),
                    MapSY(rs - pw, geom.PortalLugTopYMm)
                };
                g.FillPolygon(portalFill, upright);
                g.DrawPolygon(portalPen, upright);

                var baseCradle = new[]
                {
                    MapSY(rs - pw, geom.PortalBaseYMm),
                    MapSY(rs + pw, geom.PortalBaseYMm),
                    MapSY(rs + pw, baseTopY),
                    MapSY(rs - pw, baseTopY)
                };
                g.FillPolygon(portalBaseFill, baseCradle);
                g.DrawPolygon(portalPen, baseCradle);

                // Trolley clevis & lug pin between 1343 mm and 28b rail lower flange
                var trolleyTopY = Math.Max(railBotY, geom.PortalHoleYMm + 40.0);
                g.DrawLine(hangerPen, MapSY(rs - 110.0, geom.PortalHoleYMm), MapSY(rs - 110.0, trolleyTopY));
                g.DrawLine(hangerPen, MapSY(rs + 110.0, geom.PortalHoleYMm), MapSY(rs + 110.0, trolleyTopY));
                g.DrawLine(hangerPen, MapSY(rs - 180.0, geom.PortalHoleYMm), MapSY(rs + 180.0, geom.PortalHoleYMm));

                // Bridge soffit hanger (180 mm)
                g.DrawLine(hangerPen, MapSY(rs, railTopY), MapSY(rs, soffitY));
                g.DrawLine(hangerPen, MapSY(rs - 140.0, soffitY), MapSY(rs + 140.0, soffitY));

                // 28b I-beam cross-section (solid engineering black)
                const double hf = 135.0, hw = 44.0, ft = 48.0;
                PointF[] iBeam =
                [
                    MapSY(rs - hf, railTopY), MapSY(rs + hf, railTopY),
                    MapSY(rs + hf, railTopY - ft), MapSY(rs + hw, railTopY - ft),
                    MapSY(rs + hw, railBotY + ft), MapSY(rs + hf, railBotY + ft),
                    MapSY(rs + hf, railBotY), MapSY(rs - hf, railBotY),
                    MapSY(rs - hf, railBotY + ft), MapSY(rs - hw, railBotY + ft),
                    MapSY(rs - hw, railTopY - ft), MapSY(rs - hf, railTopY - ft)
                ];
                g.FillPolygon(railFill, iBeam);

                // 16# fixed platform + 1.30 m inward entry plate + diagonal stay cable
                g.DrawLine(platPen, MapSY(sign * towInS, platY), MapSY(sign * towOutS, platY));
                g.DrawLine(cablePen, MapSY(sign * towInS, towYHi), MapSY(sign * geom.EntryPlateInwardTipSMm, platY));
                g.DrawLine(entryPen, MapSY(sign * geom.EntryPlateInwardTipSMm, platY), MapSY(sign * towInS, platY));
            }

            // 5. Anti-collision inner steel envelope (crisp black dash-dot line)
            g.DrawLines(innerEnvPen, inFull.Select(Map).ToArray());

            // 6. Standard GB/T monochrome engineering leader callouts (rail + portal + entry plate)
            using var leaderPen = new Pen(Color.FromArgb(45, 48, 54), 1.2f);
            using var whiteBg = new SolidBrush(Color.White);
            void DrawLeader(Point2D anchor, double dxMm, double dyMm, string text)
            {
                var p0 = Map(anchor);
                var p1 = MapSY(anchor.S + dxMm, anchor.Y + dyMm);
                var sz = g.MeasureString(text, noteFont);
                var rightSide = dxMm >= 0;
                var p2 = new PointF(rightSide ? p1.X + sz.Width + 6f : p1.X - sz.Width - 6f, p1.Y);
                g.DrawLine(leaderPen, p0, p1);
                g.DrawLine(leaderPen, p1, p2);
                g.FillEllipse(blackBrush, p0.X - 2.5f, p0.Y - 2.5f, 5f, 5f);
                var tx = rightSide ? p1.X + 3f : p2.X + 3f;
                var ty = p1.Y - sz.Height - 1f;
                g.FillRectangle(whiteBg, tx - 2f, ty, sz.Width + 4f, sz.Height);
                g.DrawString(text, noteFont, blackBrush, tx, ty);
            }
            DrawLeader(new(-geom.RailSMm, 0.5 * (railTopY + railBotY)), 620.0, -80.0, "28b吊轨(距梁底180mm)");
            DrawLeader(new(-geom.EntryPlateInwardTipSMm - 500.0, platY), 600.0, 480.0, "1.30m可翻踏板与16#固定平台");

            // 7. Platform vs bridge deck elevation gap dimension line (monochrome GB/T dimension arrows)
            var deckTopY = bridgeHalf.Max(p => p.Y);
            var deckOuterS = bridgeHalf.Max(p => p.S);
            var deltaY = platY - deckTopY;
            if (Math.Abs(deltaY) > CrossSectionEnvelopeService.AccessElevationAdvisoryMm)
            {
                var dimS = Math.Min(deckOuterS - 200.0, geom.EntryPlateInwardTipSMm + 240.0);
                using var dimPen = new Pen(Color.FromArgb(24, 24, 27), 1.4f);
                using var dimDashPen = new Pen(Color.FromArgb(24, 24, 27), 1.3f) { DashStyle = DashStyle.Dash };
                var ptBot = MapSY(dimS, deckTopY);
                var ptTop = MapSY(dimS, platY);
                g.DrawLine(dimDashPen, ptBot, ptTop);
                g.DrawLine(dimPen, MapSY(dimS - 220.0, deckTopY), MapSY(dimS + 220.0, deckTopY));
                g.DrawLine(dimPen, MapSY(dimS - 220.0, platY), MapSY(dimS + 220.0, platY));
                // Clean black arrowheads
                g.FillPolygon(blackBrush, [ptTop, new PointF(ptTop.X - 4f, ptTop.Y + 9f), new PointF(ptTop.X + 4f, ptTop.Y + 9f)]);
                g.FillPolygon(blackBrush, [ptBot, new PointF(ptBot.X - 4f, ptBot.Y - 9f), new PointF(ptBot.X + 4f, ptBot.Y - 9f)]);

                var mid = MapSY(dimS - 260.0, 0.5 * (deckTopY + platY));
                var warnTxt = $"ΔH = {deltaY:+0;-0;0} mm (需登临适配)";
                var sz = g.MeasureString(warnTxt, smallFont);
                var rx = Math.Max(40f, mid.X - sz.Width - 10f);
                var ry = mid.Y - sz.Height * 0.5f - 3f;
                g.FillRectangle(whiteBg, rx, ry, sz.Width + 10f, sz.Height + 6f);
                g.DrawRectangle(dimPen, rx, ry, sz.Width + 10f, sz.Height + 6f);
                g.DrawString(warnTxt, smallFont, blackBrush, rx + 5f, ry + 3f);
            }

            // Summary metrics box at bottom
            var infoLine = $"轨距 L_s = {cs.CarRailGaugeMm / 1000.0:0.00} m（模式：{cs.RailMode}） | 总宽 {cs.CarTrueWidthMm / 1000.0:0.00} m | 单侧悬臂 L' = {cs.CarCantileverLenMm / 1000.0:0.00} m | 最小净距 {cs.MinClearanceMm:+0.0;-0.0;0.0} mm | 最远覆盖 {cs.WorstReachMm:0.0} mm | 28b 轨顶距梁底 180 mm (v2.2)";
            g.DrawString(infoLine, noteFont, darkBrush, 36, Hpx - 60);
            var accessSuffix = Math.Abs(cs.PlatformMinusDeckYMm) > CrossSectionEnvelopeService.AccessElevationAdvisoryMm ? "（超过 1.0 m，需登临/端塔适配）" : "（与桥面基本齐平）";
            var verdictLine = $"几何包络结论：{(cs.IsGeometryFeasible ? "PASS 通过" : "存在几何冲突")} | 端塔隙 {cs.TowerEdgeGapMm:0.0} mm | 平台-桥面高差 {cs.PlatformMinusDeckYMm:+0.0;-0.0;0.0} mm{accessSuffix}";
            g.DrawString(verdictLine, lblFont, blackBrush, 36, Hpx - 36);

            bmp.Save(path, ImageFormat.Png);
            return path;
        }
        catch
        {
            return null;
        }
    }

    private static GraphicsPath CreateRoundedRectPath(float x, float y, float w, float h, float r)
    {
        var path = new GraphicsPath();
        float d = Math.Max(1f, r * 2f);
        path.AddArc(x, y, d, d, 180, 90);
        path.AddArc(x + w - d, y, d, d, 270, 90);
        path.AddArc(x + w - d, y + h - d, d, d, 0, 90);
        path.AddArc(x, y + h - d, d, d, 90, 90);
        path.CloseFigure();
        return path;
    }

    private static void DrawDimLine(Graphics g, Pen pen, Font font, float x1, float y1, float x2, float y2, string label, bool horizontal)
    {
        g.DrawLine(pen, x1, y1, x2, y2);
        if (horizontal)
        {
            g.DrawLine(pen, x1, y1 - 5, x1, y1 + 5);
            g.DrawLine(pen, x2, y2 - 5, x2, y2 + 5);
            var sz = g.MeasureString(label, font);
            g.DrawString(label, font, Brushes.Black, (x1 + x2) / 2f - sz.Width / 2f, y1 + 4);
        }
        else
        {
            g.DrawLine(pen, x1 - 5, y1, x1 + 5, y1);
            g.DrawLine(pen, x2 - 5, y2, x2 + 5, y2);
            var sz = g.MeasureString(label, font);
            g.DrawString(label, font, Brushes.Black, x1 - sz.Width - 6, (y1 + y2) / 2f - sz.Height / 2f);
        }
    }

    private static void DrawArrow(Graphics g, Pen pen, float x1, float y1, float x2, float y2)
    {
        g.DrawLine(pen, x1, y1, x2, y2);
        var angle = Math.Atan2(y2 - y1, x2 - x1);
        const double len = 9.0;
        const double spread = 0.40;
        var p1 = new PointF((float)(x2 - len * Math.Cos(angle - spread)), (float)(y2 - len * Math.Sin(angle - spread)));
        var p2 = new PointF((float)(x2 - len * Math.Cos(angle + spread)), (float)(y2 - len * Math.Sin(angle + spread)));
        using var b = new SolidBrush(pen.Color);
        g.FillPolygon(b, [new PointF(x2, y2), p1, p2]);
    }

    private static void DrawSupportTriangle(Graphics g, float x, float y)
    {
        var pts = new[] { new PointF(x, y), new PointF(x - 13, y + 19), new PointF(x + 13, y + 19) };
        using var pen = new Pen(Color.Black, 1.8f);
        g.FillPolygon(Brushes.White, pts);
        g.DrawPolygon(pen, pts);
    }

    private static string? ResolveBundledAssetPath(string relativeSubFolder, string fileName)
    {
        var roots = new[]
        {
            Path.Combine(AppPaths.BaseDirectory, "Assets", relativeSubFolder),
            Path.Combine(Path.GetDirectoryName(typeof(DesignReportWordExporter).Assembly.Location) ?? string.Empty, "Assets", relativeSubFolder),
            Path.Combine(AppPaths.ProjectRoot, "Assets", relativeSubFolder)
        };
        foreach (var r in roots)
        {
            if (string.IsNullOrWhiteSpace(r)) continue;
            var full = Path.Combine(r, fileName);
            if (File.Exists(full)) return full;
        }
        return null;
    }

    private static string? ResolveKnowledgeBaseFigurePath(string relPath)
    {
        try
        {
            var kbRoot = new Services.Rag.KnowledgeBaseLoader().ResolveKnowledgeBaseRootPath();
            if (!string.IsNullOrWhiteSpace(kbRoot))
            {
                var full = Path.Combine(kbRoot, relPath.Replace('/', Path.DirectorySeparatorChar));
                if (File.Exists(full)) return full;
            }
        }
        catch
        {
        }
        return null;
    }
}
