"""Unit tests for the pilot-chapter-review skill scanner, feedback emitter, and DAG wiring."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ORCH_ROOT = Path(__file__).resolve().parents[1]
ORCH_SCRIPTS = ORCH_ROOT / "scripts"
PILOT_SCRIPTS = ORCH_ROOT / "skills/pilot-chapter-review/scripts"
for _p in (ORCH_SCRIPTS, PILOT_SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from pilot_review import emit_feedback_and_ticket, render_dossier_markdown, scan_pilot_chapter
from plan_processing import build_processing_plan


class TestPilotChapterReview(unittest.TestCase):
    def _build_pilot_dir(self, root: Path) -> Path:
        book_dir = root / "2026高中知识清单数学（第一章）"
        for sub in ("_cardification/audit-pages", "知识点", "知识图谱", "二次理解", "小提示", "习题/解析"):
            (book_dir / sub).mkdir(parents=True)

        (book_dir / "_cardification/audit-pages/page-0026-annotated.png").write_bytes(b"PNG")
        (book_dir / "知识图谱/知识图谱-集合概念导图.md").write_text(
            '---\nid: "LM01"\nkind: "知识图谱"\ntitle: "集合概念导图"\n---\n\n![导图](attachments/aa/aa.png)\n',
            encoding="utf-8",
        )
        for i, title in enumerate(("集合的含义", "有限集合的子集个数公式", "量词命题求参数最值"), 1):
            body = "若 $B \\subseteq C \\subseteq A$ 且 $m<n$，则子集个数为 $2^{n-m}$。" if i == 2 else (
                "对所有 $x \\in D, y > 0$ 等价于 $y_{\\min} > 0$。" if i == 3 else "集合基本概念。"
            )
            (book_dir / f"知识点/知识点-{title}.md").write_text(
                f'---\nid: "LK0{i}"\nkind: "knowledge"\ntitle: "{title}"\n知识属性: "总结"\n---\n\n{body}\n',
                encoding="utf-8",
            )
        (book_dir / "小提示/小提示-N与N（或N+）的区别.md").write_text(
            '---\nid: "LT01"\nkind: "tip"\ntitle: "N与N（或N+）的区别"\n原栏目: "深度剖析"\n---\n\n正整数集记作 $N^*$。\n',
            encoding="utf-8",
        )
        (book_dir / "习题/LQ070000000001.md").write_text(
            '---\nid: "LQ070000000001"\nkind: "question"\n---\n\n判断命题否定。\n',
            encoding="utf-8",
        )
        (book_dir / "习题/解析/LA070000000001-01.md").write_text(
            '---\nid: "LA070000000001-01"\nkind: "answer"\n---\n\n> [!faq]- 2026版《高中知识清单·数学》\n> 解析正文。\n',
            encoding="utf-8",
        )
        manifest = {
            "schema_version": "book-cardification/v2",
            "book_title": "2026高中知识清单数学（第一章）",
            "source_label": "2026版《高中知识清单·数学》",
            "book_profile": {"book_type": "summary-checklist"},
            "book_index_file": "2026高中知识清单数学（第一章）.md",
            "cards": [
                {"id": "LM01", "kind": "知识图谱", "title": "集合概念导图", "rel_path": "知识图谱/知识图谱-集合概念导图.md"},
                {"id": "LK01", "kind": "knowledge", "title": "集合的含义", "rel_path": "知识点/知识点-集合的含义.md"},
                {"id": "LK02", "kind": "knowledge", "title": "有限集合的子集个数公式", "rel_path": "知识点/知识点-有限集合的子集个数公式.md"},
                {"id": "LK03", "kind": "knowledge", "title": "量词命题求参数最值", "rel_path": "知识点/知识点-量词命题求参数最值.md"},
                {"id": "LT01", "kind": "tip", "title": "N与N（或N+）的区别", "rel_path": "小提示/小提示-N与N（或N+）的区别.md"},
                {"id": "LQ070000000001", "kind": "question", "title": "", "rel_path": "习题/LQ070000000001.md"},
                {"id": "LA070000000001-01", "kind": "answer", "title": "解析", "rel_path": "习题/解析/LA070000000001-01.md"},
            ],
        }
        (book_dir / "_cardification/cardification-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return book_dir

    def test_scan_detects_all_real_pilot_chapter_issues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            book_dir = self._build_pilot_dir(Path(tmp))
            dossier = scan_pilot_chapter(book_dir)
            codes = {f["code"] for f in dossier["auto_findings"]}
            self.assertIn("image_only_knowledge_maps", codes)
            self.assertIn("coarse_knowledge_attribute", codes)
            self.assertIn("knowledge_missing_section_link", codes)
            self.assertIn("questions_missing_readable_title", codes)
            self.assertIn("answer_callout_uses_book_title_only", codes)
            self.assertIn("filename_or_title_smells", codes)

            risk_paths = {c["rel_path"] for c in dossier["math_premise_review_candidates"]}
            self.assertIn("知识点/知识点-有限集合的子集个数公式.md", risk_paths)
            self.assertIn("知识点/知识点-量词命题求参数最值.md", risk_paths)
            md = render_dossier_markdown(dossier)
            self.assertIn("需 LLM 重点核查数学前提的候选卡", md)

    def test_emit_feedback_blocks_premature_approval_and_emits_revision_ticket(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            book_dir = self._build_pilot_dir(root)
            dossier = scan_pilot_chapter(book_dir)

            # Cannot approve while unresolved high-priority or rule_upgrade items exist
            bad_fb = {
                "schema_version": "pilot-review-feedback/v1",
                "reviewer": "llm+user",
                "verdict": "approve_for_full_book",
                "items": [
                    {
                        "priority": "high",
                        "dimension": "math_rigor",
                        "action_scope": "pilot_fix",
                        "target": "知识点/知识点-量词命题求参数最值.md",
                        "problem": "漏写最小值能够取到的前提",
                        "suggestion": "补充前提条件并举反例",
                    }
                ],
            }
            with self.assertRaisesRegex(ValueError, "approve_for_full_book"):
                emit_feedback_and_ticket(dossier, bad_fb, root / "out_bad")

            # Valid upgrade_rules_and_rebuild_pilot verdict emits both report & ticket
            good_fb = {
                "schema_version": "pilot-review-feedback/v1",
                "reviewer": "llm+user",
                "verdict": "upgrade_rules_and_rebuild_pilot",
                "summary": "第一章可读性良好，但需补齐单卡数学前提门禁与图谱文字导航。",
                "items": [
                    {
                        "priority": "high",
                        "dimension": "math_rigor",
                        "action_scope": "pilot_fix",
                        "target": "知识点/知识点-有限集合的子集个数公式.md",
                        "problem": "计数公式漏掉 B ⊆ A 前提",
                        "suggestion": "在条件列明示 B ⊆ A",
                    },
                    {
                        "priority": "medium",
                        "dimension": "navigation",
                        "action_scope": "rule_upgrade",
                        "target": "book-cardification/scripts/emit_cards.py",
                        "problem": "知识图谱卡缺少文字导航链",
                        "suggestion": "在图下自动生成可点击的小节核心知识链",
                    },
                ],
            }
            res = emit_feedback_and_ticket(dossier, good_fb, root / "out_ok")
            self.assertFalse(res["ready_for_full_book"])
            self.assertEqual(res["counts"]["rule_upgrade"], 1)
            self.assertEqual(res["counts"]["pilot_fix"], 1)
            self.assertTrue(Path(res["ticket_path"]).is_file())
            self.assertTrue(Path(res["report_path"]).is_file())

    def test_processing_plan_dag_includes_pilot_chapter_review_before_full_book(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "2026高中知识清单数学.md"
            src.write_text("# 第一章 集合\n## 知识清单\n## 核心考点\n## 知识点 1 集合\n", encoding="utf-8")
            plan = build_processing_plan(src)
            ids = [t["id"] for t in plan["task_graph"]]
            self.assertEqual(ids[:4], ["book_cardify", "pilot_chapter_review", "book_cardify_full", "gate1_cardification"])
            pr = plan["task_graph"][1]
            self.assertEqual(pr["capability"], "pilot-review")
            self.assertTrue(pr["requires_approval"])
            self.assertEqual(pr["depends_on"], ["book_cardify"])


if __name__ == "__main__":
    unittest.main()
