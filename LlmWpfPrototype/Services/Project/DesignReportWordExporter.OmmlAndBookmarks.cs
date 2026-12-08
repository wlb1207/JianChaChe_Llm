using System.IO;
using System.Xml.Linq;

namespace LlmWpfPrototype.Services.Project;

public static partial class DesignReportWordExporter
{
    private static readonly XNamespace M = "http://schemas.openxmlformats.org/officeDocument/2006/math";

    private sealed record ParameterBookmarkEntry(
        string Category,
        string ParameterLabel,
        string CurrentValue,
        string CadCaeVariableCode,
        string BookmarkName,
        string TargetSection);

    private sealed class ReportBuildContext
    {
        private int _nextBookmarkId = 100;
        private int _nextSdtId = 5000;
        private int _nextImageIndex = 1;

        public List<EmbeddedImage> Images { get; } = [];
        public List<ParameterBookmarkEntry> BookmarkIndex { get; } = [];
        public List<string> TempFilesToCleanup { get; } = [];
        private readonly HashSet<string> _usedBookmarkNames = new(StringComparer.OrdinalIgnoreCase);

        public int AllocateBookmarkId() => _nextBookmarkId++;
        public int AllocateSdtId() => _nextSdtId++;

        public string ReserveBookmarkName(string rawName)
        {
            var cleaned = new string(rawName
                .Select(ch => char.IsLetterOrDigit(ch) || ch == '_' ? ch : '_')
                .ToArray());
            if (string.IsNullOrWhiteSpace(cleaned) || char.IsDigit(cleaned[0]))
            {
                cleaned = "BM_" + cleaned;
            }
            if (cleaned.Length > 38)
            {
                cleaned = cleaned[..38];
            }

            var candidate = cleaned;
            var suffix = 2;
            while (!_usedBookmarkNames.Add(candidate))
            {
                var tag = $"_{suffix++}";
                candidate = (cleaned.Length + tag.Length > 40 ? cleaned[..(40 - tag.Length)] : cleaned) + tag;
            }
            return candidate;
        }

        public EmbeddedImage RegisterImage(string fullPath, string captionBase, string? bookmarkName = null)
        {
            var idx = _nextImageIndex++;
            var (w, h) = ReadPngDimensions(fullPath);
            var caption = $"图 {idx}  {captionBase}";
            var bm = string.IsNullOrWhiteSpace(bookmarkName) ? null : ReserveBookmarkName(bookmarkName);
            var img = new EmbeddedImage(
                RelId: $"rIdImg{idx}",
                ZipMediaPath: $"word/media/figure_{idx}.png",
                FullPath: fullPath,
                Caption: caption,
                WidthPx: w,
                HeightPx: h,
                DrawingId: idx,
                BookmarkName: bm);
            Images.Add(img);
            return img;
        }

        public void RegisterIndexEntry(
            string category,
            string parameterLabel,
            string currentValue,
            string cadCaeVariableCode,
            string bookmarkName,
            string targetSection)
        {
            BookmarkIndex.Add(new ParameterBookmarkEntry(
                category,
                parameterLabel,
                currentValue,
                cadCaeVariableCode,
                bookmarkName,
                targetSection));
        }

        public void CleanupTempFiles()
        {
            foreach (var f in TempFilesToCleanup)
            {
                try
                {
                    if (File.Exists(f)) File.Delete(f);
                }
                catch
                {
                }
            }
        }
    }

    // =========================================================================
    // Native Office Math (OMML <m:oMath>) Compositional Primitives
    // =========================================================================

    /// <summary>
    /// Creates an OMML math run (&lt;m:r&gt;). Use normal=true for numbers, units, Chinese subscripts, and operators.
    /// </summary>
    private static XElement MR(string text, bool normal = false)
    {
        var r = new XElement(M + "r");
        if (normal)
        {
            r.Add(new XElement(M + "rPr", new XElement(M + "nor")));
        }
        r.Add(new XElement(W + "rPr",
            new XElement(W + "rFonts",
                new XAttribute(W + "ascii", "Cambria Math"),
                new XAttribute(W + "hAnsi", "Cambria Math"),
                new XAttribute(W + "eastAsia", "SimSun")),
            new XElement(W + "color", new XAttribute(W + "val", "000000")),
            new XElement(W + "sz", new XAttribute(W + "val", 21)),
            new XElement(W + "szCs", new XAttribute(W + "val", 21))));
        r.Add(new XElement(M + "t", new XAttribute(XNamespace.Xml + "space", "preserve"), SanitizeXmlText(text)));
        return r;
    }

    private static XElement MNum(string text) => MR(text, normal: true);
    private static XElement MOp(string op) => MR($" {op} ", normal: true);

    private static XElement MFrac(IEnumerable<XElement> num, IEnumerable<XElement> den) =>
        new(M + "f",
            new XElement(M + "num", num),
            new XElement(M + "den", den));

    private static XElement MFrac(XElement num, XElement den) => MFrac([num], [den]);
    private static XElement MFrac(XElement num, IEnumerable<XElement> den) => MFrac([num], den);
    private static XElement MFrac(IEnumerable<XElement> num, XElement den) => MFrac(num, [den]);

    private static XElement MSub(XElement baseEl, XElement subEl) =>
        new(M + "sSub",
            new XElement(M + "e", baseEl),
            new XElement(M + "sub", subEl));

    private static XElement MSub(string sym, string sub, bool subNormal = true) =>
        MSub(MR(sym, normal: false), MR(sub, normal: subNormal));

    private static XElement MSup(XElement baseEl, XElement supEl) =>
        new(M + "sSup",
            new XElement(M + "e", baseEl),
            new XElement(M + "sup", supEl));

    private static XElement MSup(string sym, string sup, bool baseNormal = false) =>
        MSup(MR(sym, normal: baseNormal), MR(sup, normal: true));

    private static XElement MSubSup(XElement baseEl, XElement subEl, XElement supEl) =>
        new(M + "sSubSup",
            new XElement(M + "e", baseEl),
            new XElement(M + "sub", subEl),
            new XElement(M + "sup", supEl));

    private static XElement MSqrt(params XElement[] radicand) =>
        new(M + "rad",
            new XElement(M + "radPr", new XElement(M + "degHide", new XAttribute(M + "val", "1"))),
            new XElement(M + "deg"),
            new XElement(M + "e", radicand));

    private static XElement MDelims(string beg, string end, params XElement[] inner) =>
        new(M + "d",
            new XElement(M + "dPr",
                new XElement(M + "begChr", new XAttribute(M + "val", beg)),
                new XElement(M + "endChr", new XAttribute(M + "val", end))),
            new XElement(M + "e", inner));

    /// <summary>
    /// Creates a centered native Word OMML display equation with a right-aligned equation number (e.g., (2-1))
    /// and an optional Word bookmark anchor directly on the equation paragraph.
    /// </summary>
    private static XElement CreateFormulaParagraph(
        string equationNumber,
        ReportBuildContext ctx,
        string? bookmarkName,
        params XElement[] mathElements)
    {
        var pPr = new XElement(W + "pPr",
            new XElement(W + "keepNext"),
            new XElement(W + "tabs",
                new XElement(W + "tab", new XAttribute(W + "val", "center"), new XAttribute(W + "pos", 4600)),
                new XElement(W + "tab", new XAttribute(W + "val", "right"), new XAttribute(W + "pos", 9200))),
            new XElement(W + "spacing",
                new XAttribute(W + "before", 80),
                new XAttribute(W + "after", 60),
                new XAttribute(W + "line", 280),
                new XAttribute(W + "lineRule", "auto")));

        var p = new XElement(W + "p", pPr);
        int? bmId = null;
        if (!string.IsNullOrWhiteSpace(bookmarkName))
        {
            bmId = ctx.AllocateBookmarkId();
            p.Add(new XElement(W + "bookmarkStart",
                new XAttribute(W + "id", bmId.Value),
                new XAttribute(W + "name", bookmarkName)));
        }

        p.Add(new XElement(W + "r", new XElement(W + "tab")));
        p.Add(new XElement(M + "oMath", mathElements));
        p.Add(new XElement(W + "r", new XElement(W + "tab")));
        p.Add(CreateRun($"({equationNumber})", fontSizeHalfPt: 20, bold: false, colorHex: "000000"));

        if (bmId.HasValue)
        {
            p.Add(new XElement(W + "bookmarkEnd", new XAttribute(W + "id", bmId.Value)));
        }

        return p;
    }

    /// <summary>
    /// Renders the Sanliu-standard "式中：符号 —— 含义；" legend block right below an equation in academic pure black SimSun/Times.
    /// </summary>
    private static XElement CreateFormulaWhereBlock(params (string Symbol, string Meaning)[] items)
    {
        var pPr = new XElement(W + "pPr",
            new XElement(W + "ind", new XAttribute(W + "left", 360)),
            new XElement(W + "spacing",
                new XAttribute(W + "before", 20),
                new XAttribute(W + "after", 80),
                new XAttribute(W + "line", 280),
                new XAttribute(W + "lineRule", "auto")));

        var p = new XElement(W + "p", pPr);
        for (int i = 0; i < items.Length; i++)
        {
            if (i > 0) p.Add(new XElement(W + "r", new XElement(W + "br")));
            var prefix = i == 0 ? "式中：" : "　　　";
            p.Add(CreateRun(prefix, fontSizeHalfPt: 18, bold: false, colorHex: "000000"));
            p.Add(CreateRun(SanitizeXmlText(items[i].Symbol), fontSizeHalfPt: 18, bold: true, colorHex: "000000"));
            p.Add(CreateRun($" —— {SanitizeXmlText(items[i].Meaning)}", fontSizeHalfPt: 18, bold: false, colorHex: "000000"));
        }
        return p;
    }

    // =========================================================================
    // Native Word Bookmarks, Internal Hyperlinks & Parameter Content Controls (<w:sdt>)
    // =========================================================================

    private static XElement CreateTaggedParameterRun(
        string displayText,
        string aliasTitle,
        string tagCode,
        string? bookmarkName,
        ReportBuildContext ctx,
        int fontSizeHalfPt = 18,
        bool bold = false,
        string colorHex = "000000")
    {
        var contentElements = new List<object>();
        int? bmId = null;
        if (!string.IsNullOrWhiteSpace(bookmarkName))
        {
            bmId = ctx.AllocateBookmarkId();
            contentElements.Add(new XElement(W + "bookmarkStart",
                new XAttribute(W + "id", bmId.Value),
                new XAttribute(W + "name", bookmarkName)));
        }

        contentElements.Add(CreateRun(SanitizeXmlText(displayText), fontSizeHalfPt, bold, "000000"));

        if (bmId.HasValue)
        {
            contentElements.Add(new XElement(W + "bookmarkEnd", new XAttribute(W + "id", bmId.Value)));
        }

        return new XElement(W + "sdt",
            new XElement(W + "sdtPr",
                new XElement(W + "alias", new XAttribute(W + "val", SanitizeXmlText(aliasTitle))),
                new XElement(W + "tag", new XAttribute(W + "val", SanitizeXmlText(tagCode))),
                new XElement(W + "id", new XAttribute(W + "val", ctx.AllocateSdtId())),
                new XElement(W + "text")),
            new XElement(W + "sdtContent", contentElements));
    }

    private static XElement CreateBookmarkedCell(
        string text,
        int widthDxa,
        string? shadeHex,
        string? aliasTitle,
        string? tagCode,
        string? bookmarkName,
        ReportBuildContext ctx,
        bool bold = false,
        string colorHex = "000000")
    {
        _ = shadeHex; // Academic three-line tables strictly avoid colored/gray cell fills
        _ = colorHex;
        var tcPr = new XElement(W + "tcPr",
            new XElement(W + "tcW", new XAttribute(W + "w", widthDxa), new XAttribute(W + "type", "dxa")),
            new XElement(W + "vAlign", new XAttribute(W + "val", "center")));

        var p = new XElement(W + "p",
            new XElement(W + "pPr",
                new XElement(W + "spacing", new XAttribute(W + "before", 0), new XAttribute(W + "after", 0), new XAttribute(W + "line", 260), new XAttribute(W + "lineRule", "auto"))));

        if (!string.IsNullOrWhiteSpace(aliasTitle) && !string.IsNullOrWhiteSpace(tagCode))
        {
            p.Add(CreateTaggedParameterRun(text, aliasTitle, tagCode, bookmarkName, ctx, fontSizeHalfPt: 18, bold: bold, colorHex: "000000"));
        }
        else if (!string.IsNullOrWhiteSpace(bookmarkName))
        {
            var bmId = ctx.AllocateBookmarkId();
            p.Add(new XElement(W + "bookmarkStart", new XAttribute(W + "id", bmId), new XAttribute(W + "name", bookmarkName)));
            p.Add(CreateRun(SanitizeXmlText(text), fontSizeHalfPt: 18, bold: bold, colorHex: "000000"));
            p.Add(new XElement(W + "bookmarkEnd", new XAttribute(W + "id", bmId)));
        }
        else
        {
            p.Add(CreateRun(SanitizeXmlText(text), fontSizeHalfPt: 18, bold: bold, colorHex: "000000"));
        }

        return new XElement(W + "tc", tcPr, p);
    }

    private static XElement CreateHyperlinkCell(string linkText, string anchorBookmark, int widthDxa, string? shadeHex)
    {
        _ = shadeHex; // Academic pure-white three-line table
        var tcPr = new XElement(W + "tcPr",
            new XElement(W + "tcW", new XAttribute(W + "w", widthDxa), new XAttribute(W + "type", "dxa")),
            new XElement(W + "vAlign", new XAttribute(W + "val", "center")));

        var run = CreateRun(SanitizeXmlText(linkText), fontSizeHalfPt: 18, bold: false, colorHex: "000000");
        run.Element(W + "rPr")?.Add(new XElement(W + "u", new XAttribute(W + "val", "single")));

        var p = new XElement(W + "p",
            new XElement(W + "pPr",
                new XElement(W + "spacing", new XAttribute(W + "before", 0), new XAttribute(W + "after", 0), new XAttribute(W + "line", 260), new XAttribute(W + "lineRule", "auto"))),
            new XElement(W + "hyperlink",
                new XAttribute(W + "anchor", anchorBookmark),
                new XAttribute(W + "tooltip", $"按住 Ctrl 点击跳转至书签 [{anchorBookmark}]"),
                run));

        return new XElement(W + "tc", tcPr, p);
    }

    /// <summary>
    /// Builds the interactive Parameter ↔ Word Bookmark navigation table in standard academic three-line table style.
    /// </summary>
    private static XElement CreateBookmarkNavigationTable(ReportBuildContext ctx)
    {
        int[] colWidths = [1250, 2150, 1850, 1750, 2200];
        var tbl = new XElement(W + "tbl",
            new XElement(W + "tblPr",
                new XElement(W + "tblW", new XAttribute(W + "w", colWidths.Sum()), new XAttribute(W + "type", "dxa")),
                new XElement(W + "jc", new XAttribute(W + "val", "center")),
                CreateAcademicThreeLineTableBorders(),
                new XElement(W + "tblCellMar",
                    new XElement(W + "top", new XAttribute(W + "w", 55), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "left", new XAttribute(W + "w", 85), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "bottom", new XAttribute(W + "w", 55), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "right", new XAttribute(W + "w", 85), new XAttribute(W + "type", "dxa")))),
            new XElement(W + "tblGrid", colWidths.Select(w => new XElement(W + "gridCol", new XAttribute(W + "w", w)))));

        var headers = new[] { "归属类别", "参数 / 校核项名称", "当前方案取值", "同源变量代号", "Word 书签定位（Ctrl+点击跳转）" };
        var headerTr = new XElement(W + "tr",
            new XElement(W + "trPr", new XElement(W + "cantSplit"), new XElement(W + "tblHeader")));
        for (int c = 0; c < headers.Length; c++)
        {
            headerTr.Add(CreateCell(headers[c], colWidths[c], isHeader: true, shadeHex: null, addHeaderBottomRule: true));
        }
        tbl.Add(headerTr);

        for (int i = 0; i < ctx.BookmarkIndex.Count; i++)
        {
            var e = ctx.BookmarkIndex[i];
            var tr = new XElement(W + "tr", new XElement(W + "trPr", new XElement(W + "cantSplit")));
            tr.Add(CreateCell(e.Category, colWidths[0], isHeader: false, shadeHex: null));
            tr.Add(CreateCell(e.ParameterLabel, colWidths[1], isHeader: false, shadeHex: null));
            tr.Add(CreateBookmarkedCell(
                e.CurrentValue, colWidths[2], null,
                aliasTitle: e.ParameterLabel,
                tagCode: e.CadCaeVariableCode,
                bookmarkName: null,
                ctx: ctx,
                bold: false,
                colorHex: "000000"));
            tr.Add(CreateCell(e.CadCaeVariableCode, colWidths[3], isHeader: false, shadeHex: null));
            tr.Add(CreateHyperlinkCell($"{e.BookmarkName}（{e.TargetSection}）", e.BookmarkName, colWidths[4], null));
            tbl.Add(tr);
        }

        return tbl;
    }

    private static void AppendBookmarkedFigure(
        XElement body,
        EmbeddedImage img,
        ReportBuildContext ctx,
        long maxWidthEmu = 5_650_000L,
        long maxHeightEmu = 3_650_000L)
    {
        var imgPara = CreateImageParagraph(img, maxWidthEmu, maxHeightEmu, keepWithCaption: true);
        if (!string.IsNullOrWhiteSpace(img.BookmarkName))
        {
            var bmId = ctx.AllocateBookmarkId();
            var pPr = imgPara.Element(W + "pPr");
            if (pPr is not null)
            {
                pPr.AddAfterSelf(new XElement(W + "bookmarkStart",
                    new XAttribute(W + "id", bmId),
                    new XAttribute(W + "name", img.BookmarkName)));
            }
            else
            {
                imgPara.AddFirst(new XElement(W + "bookmarkStart",
                    new XAttribute(W + "id", bmId),
                    new XAttribute(W + "name", img.BookmarkName)));
            }
            imgPara.Add(new XElement(W + "bookmarkEnd", new XAttribute(W + "id", bmId)));
        }

        body.Add(imgPara);
        body.Add(CreateParagraph(
            img.Caption,
            fontSizeHalfPt: 18,
            bold: false,
            colorHex: "000000",
            align: "center",
            spaceBefore: 20,
            spaceAfter: 120));
    }
}
