# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "lxml>=5.2",
#     "pillow>=10.3",
#     "python-docx>=1.1",
# ]
# ///
"""
Surgically replace Fig 2-4 (rId12 -> word/media/image4.png) and Fig 2-5 (rId13 -> word/media/image5.png)
inside 第2章_完整增强定稿版.docx while preserving 100% of OMML equations, styles, tables, and headers/footers.
Creates a verified byte-exact backup first and validates all post-write invariants.
"""
from __future__ import annotations

import hashlib
import shutil
import zipfile
from pathlib import Path

from docx import Document
from lxml import etree
from PIL import Image

CH2_DIR = Path(r"E:\毕业论文\02已写论文\第二章")
QA_ARCHIVE_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\qa_ch2_figs")

DOCX_PATH = CH2_DIR / "第2章_完整增强定稿版.docx"
BACKUP_PATH = CH2_DIR / "第2章_完整增强定稿版_换图前备份.docx"

TARGETS = {
    "rId12": {
        "expected_media": "word/media/image4.png",
        "new_png": CH2_DIR / "图2-4_极简封框版_600DPI.png",
        "label": "图 2-4",
    },
    "rId13": {
        "expected_media": "word/media/image5.png",
        "new_png": CH2_DIR / "图2-5_极简封框版_600DPI.png",
        "label": "图 2-5",
    },
}

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def inspect_docx_metrics(path: Path) -> dict[str, int]:
    doc = Document(str(path))
    with zipfile.ZipFile(path, "r") as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    return {
        "paragraphs": len(doc.paragraphs),
        "tables": len(doc.tables),
        "inline_shapes": len(doc.inline_shapes),
        "omath": len(root.xpath(".//m:oMath", namespaces=NS)),
        "omath_para": len(root.xpath(".//m:oMathPara", namespaces=NS)),
    }


def archive_qa_sidecars() -> None:
    QA_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    moved = []
    for pattern in ("*.alignment.json", "*.alignment.svg", "*.collision-audit.json"):
        for f in CH2_DIR.glob(pattern):
            dest = QA_ARCHIVE_DIR / f.name
            if dest.exists():
                dest.unlink()
            shutil.move(str(f), str(dest))
            moved.append(f.name)
    print(f"Archived {len(moved)} QA sidecar files -> {QA_ARCHIVE_DIR}")


def main() -> None:
    assert DOCX_PATH.exists(), f"Missing target docx: {DOCX_PATH}"
    for rid, info in TARGETS.items():
        assert info["new_png"].exists(), f"Missing replacement PNG: {info['new_png']}"

    # 1. Cleanly archive temporary QA JSON/SVG files out of the thesis chapter folder
    archive_qa_sidecars()

    # 2. Byte-exact backup (create once; if already created from an earlier run, preserve original untouched)
    orig_sha = sha256_file(DOCX_PATH)
    if not BACKUP_PATH.exists():
        shutil.copy2(DOCX_PATH, BACKUP_PATH)
        assert sha256_file(BACKUP_PATH) == orig_sha, "Backup SHA-256 mismatch!"
        print(f"Created verified backup: {BACKUP_PATH} (sha256={orig_sha[:12]})")
    else:
        print(f"Existing backup preserved: {BACKUP_PATH} (sha256={sha256_file(BACKUP_PATH)[:12]})")

    before_metrics = inspect_docx_metrics(DOCX_PATH)
    print(f"Before metrics: {before_metrics}")

    # 3. Inspect rels & load new PNG dimensions
    png_payloads: dict[str, tuple[bytes, int, int]] = {}
    for rid, info in TARGETS.items():
        raw = info["new_png"].read_bytes()
        with Image.open(info["new_png"]) as im:
            w_px, h_px = im.size
        png_payloads[rid] = (raw, w_px, h_px)

    with zipfile.ZipFile(DOCX_PATH, "r") as zin:
        rels_root = etree.fromstring(zin.read("word/_rels/document.xml.rels"))
        rel_map = {el.attrib["Id"]: el.attrib["Target"] for el in rels_root}
        for rid, info in TARGETS.items():
            actual_target = "word/" + rel_map[rid].lstrip("/")
            assert actual_target == info["expected_media"], (
                f"Relationship mismatch for {rid}: got {actual_target}, expected {info['expected_media']}"
            )

        doc_xml_bytes = zin.read("word/document.xml")
        doc_root = etree.fromstring(doc_xml_bytes)

        updated_counts: dict[str, int] = {rid: 0 for rid in TARGETS}
        for drawing in doc_root.xpath(".//w:drawing", namespaces=NS):
            blips = drawing.xpath(".//a:blip", namespaces=NS)
            for blip in blips:
                embed_rid = blip.attrib.get(f"{{{NS['r']}}}embed")
                if embed_rid not in TARGETS:
                    continue
                _, w_px, h_px = png_payloads[embed_rid]
                extents = drawing.xpath(".//wp:extent", namespaces=NS)
                a_exts = drawing.xpath(".//pic:spPr/a:xfrm/a:ext", namespaces=NS)
                assert len(extents) == 1 and len(a_exts) == 1, f"Unexpected extent count in {embed_rid}"

                old_cx = int(extents[0].attrib["cx"])
                old_cy = int(extents[0].attrib["cy"])
                new_cx = old_cx  # preserve exact Word width (14.0 cm = 5040000 EMU)
                new_cy = round(new_cx * h_px / w_px)

                extents[0].attrib["cx"] = str(new_cx)
                extents[0].attrib["cy"] = str(new_cy)
                a_exts[0].attrib["cx"] = str(new_cx)
                a_exts[0].attrib["cy"] = str(new_cy)
                updated_counts[embed_rid] += 1
                print(
                    f"Updated {TARGETS[embed_rid]['label']} ({embed_rid} -> {TARGETS[embed_rid]['expected_media']}): "
                    f"{old_cx/360000:.2f}x{old_cy/360000:.2f} cm -> {new_cx/360000:.2f}x{new_cy/360000:.2f} cm "
                    f"(px={w_px}x{h_px}, ratio_err={abs((new_cx/new_cy) - (w_px/h_px)):.6f})"
                )

        for rid, cnt in updated_counts.items():
            assert cnt == 1, f"Expected exactly 1 drawing for {rid}, got {cnt}"

        new_doc_xml = etree.tostring(doc_root, xml_declaration=True, encoding="UTF-8", standalone=True)
        media_replacements = {
            info["expected_media"]: png_payloads[rid][0] for rid, info in TARGETS.items()
        }

        # 4. Atomic write to temp file, then replace DOCX_PATH
        tmp_path = DOCX_PATH.with_suffix(".tmp.docx")
        with zipfile.ZipFile(tmp_path, "w") as zout:
            for item in zin.infolist():
                if item.filename == "word/document.xml":
                    zout.writestr(item, new_doc_xml)
                elif item.filename in media_replacements:
                    zout.writestr(item, media_replacements[item.filename])
                else:
                    zout.writestr(item, zin.read(item.filename))

    tmp_path.replace(DOCX_PATH)

    # 5. Post-write full integrity verification
    after_metrics = inspect_docx_metrics(DOCX_PATH)
    print(f"After metrics:  {after_metrics}")
    assert before_metrics == after_metrics, f"Document structure changed! {before_metrics} != {after_metrics}"

    with zipfile.ZipFile(DOCX_PATH, "r") as zverify:
        for rid, info in TARGETS.items():
            embedded_sha = sha256_bytes(zverify.read(info["expected_media"]))
            expected_sha = sha256_bytes(png_payloads[rid][0])
            assert embedded_sha == expected_sha, f"Embedded media SHA mismatch for {rid}"
            print(f"VERIFIED embedded {info['expected_media']} sha256={embedded_sha[:12]} == {info['new_png'].name}")

    print("ALL CHECKS PASSED: Ch2 docx updated cleanly with zero distortion or structural loss.")


if __name__ == "__main__":
    main()
