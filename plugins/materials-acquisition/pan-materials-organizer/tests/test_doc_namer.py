"""Offline tests for doc_namer first-3-pages extraction, standard filenames & short folders."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "skills" / "quark-pan-organizer" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import doc_namer as dn


def _write_4page_ascii_pdf(path: Path) -> None:
    """Create a valid 4-page PDF using pypdf where page 4 holds a trap token."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page_texts = [
        "Cover 2026-2027 Edition BookTitle",
        "Copyright 2026-2027",
        "Table of Contents Page 3",
        "TRAP_PAGE_4_2099_2100",
    ]
    for txt in page_texts:
        page = writer.add_blank_page(width=400, height=400)
        font_dict = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        font_ref = writer._add_object(font_dict)
        resources = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref}),
        })
        page[NameObject("/Resources")] = resources
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 40 300 Td ({txt}) Tj ET".encode("latin-1"))
        stream_ref = writer._add_object(stream)
        page[NameObject("/Contents")] = stream_ref

    with path.open("wb") as fp:
        writer.write(fp)


class TestDocNamer(unittest.TestCase):
    def test_standard_filename_from_first_3_pages_text(self) -> None:
        pages_text = (
            "2026-2027学年度 新教材同步辅导\n"
            "天星教育 教材帮\n"
            "高中数学 选择性必修第一册 人教A版\n"
            "图书在版编目(CIP)数据\n"
            "目录 第一章 空间向量与立体几何\n"
        )
        meta = dn.extract_naming_metadata(
            first_pages_text=pages_text,
            fallback_name="数学选必一_高清电子版(无水印).pdf",
        )
        std = dn.format_standard_filename(meta, ext=".pdf")
        self.assertEqual(std, "2026-2027 教材帮 高中数学 选择性必修第一册（人教A版）.pdf")

    def test_academic_year_normalization_variants(self) -> None:
        self.assertEqual(dn.normalize_academic_year("2026-2027学年度"), "2026-2027")
        self.assertEqual(dn.normalize_academic_year("2026—2027"), "2026-2027")
        self.assertEqual(dn.normalize_academic_year("2027版《必刷题》"), "2026-2027")
        self.assertEqual(dn.normalize_academic_year("2026秋五三"), "2026-2027")
        self.assertEqual(dn.normalize_academic_year("2027春一本"), "2026-2027")
        self.assertEqual(dn.normalize_academic_year("2026版《初中必刷题》"), "2025-2026")
        self.assertEqual(dn.normalize_academic_year("2026年8月第1版第1次印刷"), "2026-2027")
        self.assertEqual(dn.normalize_academic_year("2026年2月印刷"), "2025-2026")

    def test_companion_roles_avoid_filename_collision(self) -> None:
        base_pages = "2026-2027 教材帮 高中数学 选择性必修第一册 人教A版"
        m_main = dn.extract_naming_metadata(base_pages, fallback_name="主书.pdf")
        m_ans = dn.extract_naming_metadata(base_pages, fallback_name="选必一答案解析.pdf")
        m_key = dn.extract_naming_metadata(base_pages, fallback_name="狂K重点.pdf")

        self.assertEqual(
            dn.format_standard_filename(m_main, ".pdf"),
            "2026-2027 教材帮 高中数学 选择性必修第一册（人教A版）.pdf",
        )
        self.assertEqual(
            dn.format_standard_filename(m_ans, ".pdf"),
            "2026-2027 教材帮 高中数学 选择性必修第一册（人教A版） 答案解析.pdf",
        )
        self.assertEqual(
            dn.format_standard_filename(m_key, ".pdf"),
            "2026-2027 教材帮 高中数学 选择性必修第一册（人教A版） 狂K重点.pdf",
        )

    def test_short_folder_naming_max_year_and_title_or_single_title(self) -> None:
        r1 = dn.standardize_folder_name("2027版《天星教育•教材帮》高中数学 选择性必修第一册（人教A版）(高清PDF)")
        self.assertEqual(r1["suggested_name"], "2026-2027 教材帮")

        r2 = dn.standardize_folder_name("2026版《初中必刷题》数学 RJ 7上")
        self.assertEqual(r2["suggested_name"], "2025-2026 必刷题")

        r3 = dn.standardize_folder_name("高中数学二级结论（冲刺版）（共849页）-（持续更新）")
        self.assertEqual(r3["suggested_name"], "高中数学二级结论")

        r4 = dn.standardize_folder_name("2025-2026《金版教程》导学案-数学-选择性必修第一册-A版")
        self.assertEqual(r4["suggested_name"], "2025-2026 金版教程")

    def test_real_pdf_reads_only_first_3_pages_and_docx_chinese(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pdf_path = Path(td) / "sample.pdf"
            _write_4page_ascii_pdf(pdf_path)
            res = dn.extract_first_pages_text(pdf_path, max_pages=3)
            self.assertTrue(res["ok"])
            self.assertEqual(res["page_count"], 4)
            self.assertIn("2026-2027", res["text"])
            self.assertIn("Table of Contents Page 3", res["text"])
            self.assertNotIn("TRAP_PAGE_4_2099_2100", res["text"])

            import docx
            docx_path = Path(td) / "raw_unstandardized.docx"
            d = docx.Document()
            d.add_paragraph("2026-2027学年 新教材同步精讲")
            d.add_paragraph("教材帮 高中数学 选择性必修第一册")
            d.add_paragraph("人民教育出版社 人教A版")
            d.save(str(docx_path))

            std_res = dn.standardize_local_file(docx_path)
            self.assertEqual(
                std_res["suggested_name"],
                "2026-2027 教材帮 高中数学 选择性必修第一册（人教A版）.docx",
            )
            self.assertTrue(std_res["needs_rename"])
            self.assertFalse(std_res["needs_ocr_or_qa"])

    def test_quark_qa_query_and_rename_batch_conflict_guard(self) -> None:
        q = dn.build_quark_qa_naming_query("未命名教辅.pdf")
        self.assertIn("前3页", q)
        batch = dn.build_quark_rename_batch([
            {"fid": "f1", "parent_fid": "p1", "old_name": "a.pdf", "new_name": "2026-2027 教材帮 高中数学 必修第一册（人教A版）.pdf"},
            {"fid": "f2", "parent_fid": "p1", "old_name": "b.pdf", "new_name": "2026-2027 教材帮 高中数学 必修第一册（人教A版）.pdf"},
            {"fid": "f3", "parent_fid": "p1", "old_name": "same.pdf", "new_name": "same.pdf"},
        ])
        self.assertEqual(batch["schema_version"], 1)
        self.assertEqual(len(batch["items"]), 1)
        self.assertEqual(len(batch["conflicts"]), 1)
        self.assertEqual(batch["skipped_unchanged"], ["same.pdf"])


if __name__ == "__main__":
    unittest.main()
