#!/usr/bin/env python3
"""Unit tests for Module 2: content_audit.py and apply_repair.py."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from apply_repair import execute_repair_plan
from content_audit import run_content_audit
from curator_core import get_yaml_map, sha256_text


def _build_repair_vault(root: Path) -> Path:
    mm = root / "Mathmap"
    for d in [
        "知识点",
        "概念或公式",
        "问题袋",
        "小提示",
        "习题/解析",
        "知识串联/人教A/第二章/2.2 节",
        "canvas/四层/人教A",
        ".mathmap-linker/concept-ownership",
    ]:
        (mm / d).mkdir(parents=True, exist_ok=True)

    (mm / "知识点" / "直线的点斜式与斜截式方程.md").write_text(
        '---\nid: "K5e3a20f35fccf0"\nkind: "knowledge"\ntitle: "直线的点斜式与斜截式方程"\nknowledge_number: 353\nlearning_objective: "掌握点斜式"\n---\n'
        '# 违规标题\n\n点斜式方程 $y - y_0 = k(x - x_0)$。\n\n思考\n\n点满足吗？\n',
        encoding="utf-8",
    )
    (mm / "习题" / "Q070000001120.md").write_text(
        '---\nid: "Q070000001120"\nkind: "question"\n---\n求直线点斜式方程。\n\n![](解析/A070000000125.md)\n',
        encoding="utf-8",
    )
    (mm / "习题/解析" / "A070000000125.md").write_text(
        '---\nid: "A070000000125"\nkind: "answer"\nquestion_id: "Q070000001120"\n来源: ["人教A"]\n---\n'
        '> [!faq]- 人教A\n'
        '> 解：代入得 $y-3=x+2$。\n'
        '>\n'
        '> 下面我们看点斜式的一种特殊情形：我们把方程 $y=kx+b$ 叫做直线的斜截式方程。\n'
        '>\n'
        '> 截距是距离吗？\n',
        encoding="utf-8",
    )
    (mm / "知识串联/人教A/第二章/2.2 节/直线的点斜式与斜截式方程.md").write_text(
        '---\n'
        'id: "lesson-221"\n'
        'organizer_role: "lesson-unit"\n'
        'knowledge_id: "K5e3a20f35fccf0"\n'
        'knowledge_ids: ["K5e3a20f35fccf0"]\n'
        'title: "直线的点斜式与斜截式方程"\n'
        '---\n'
        '# 直线的点斜式与斜截式方程\n\n'
        '## 知识讲解\n\n'
        '![](../../../../知识点/直线的点斜式与斜截式方程.md)\n\n'
        '这里有一段误留在课时页里的散落纯文本提示，应该抽成独立小提示。\n\n'
        '### 例题\n\n'
        '![](../../../../习题/Q070000001120.md)\n\n'
        '## 本节练习\n\n'
        '![](../../../../习题/Q070000001120.md)\n\n'
        '<!-- BEGIN mathmap-knowledge-contribution:mst -->\n'
        '## 教辅贡献\n'
        '<!-- END mathmap-knowledge-contribution:mst -->\n',
        encoding="utf-8",
    )
    (mm / "canvas/四层/人教A/canvas-直线的点斜式与斜截式方程.canvas").write_text(
        json.dumps(
            {
                "nodes": [
                    {"id": "1111111111111111", "type": "text", "text": "[[Mathmap/知识点/直线的点斜式与斜截式方程|直线的点斜式与斜截式方程]]", "x": 0, "y": 0, "width": 250, "height": 60}
                ],
                "edges": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (mm / ".mathmap-linker/knowledge-number-ledger.json").write_text(
        json.dumps({"version": 1, "next_number": 1200, "assignments": {"K5e3a20f35fccf0": {"number": 353, "status": "active"}}}, ensure_ascii=False),
        encoding="utf-8",
    )
    (mm / ".mathmap-linker/import-registry.json").write_text(
        json.dumps(
            {
                "version": 1,
                "files": {
                    "Mathmap/习题/解析/A070000000125.md": sha256_text((mm / "习题/解析/A070000000125.md").read_text(encoding="utf-8"))
                },
                "owners": {},
                "sources": {},
            }
        ),
        encoding="utf-8",
    )
    return root


class TestContentRepairModule(unittest.TestCase):
    def test_content_audit_recalls_chapter_closure_issues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_repair_vault(Path(tmp))
            rep = run_content_audit(vault, scopes=["Mathmap/知识串联/人教A/第二章"])
            self.assertEqual(rep["summary"]["answer_swallowed_candidates"], 1)
            self.assertEqual(rep["summary"]["knowledge_issues"], 1)
            self.assertEqual(rep["summary"]["lesson_issues"], 1)
            ans_sigs = rep["answer_swallowed_candidates"][0]["signals"]
            self.assertIn("definition_or_steps_phrase", ans_sigs)
            self.assertIn("trailing_question_sentence", ans_sigs)
            kp_issues = rep["knowledge_issues"][0]["issues"]
            self.assertIn("knowledge_has_h1_heading", kp_issues)
            self.assertIn("bare_activity_tag", kp_issues)
            self.assertIn("missing_concept_ownership", kp_issues)

    def test_apply_repair_requires_llm_review_and_dry_run_is_readonly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_repair_vault(Path(tmp))
            bad_plan = {
                "kind": "mathmap-curator-repair-plan",
                "review_method": "regex",
                "repair_id": "bad",
                "reason": "test",
                "operations": [],
            }
            with self.assertRaises(ValueError):
                execute_repair_plan(vault, bad_plan, apply=False)

            good_plan = {
                "kind": "mathmap-curator-repair-plan",
                "review_method": "llm",
                "repair_id": "split-slope-intercept-20261126",
                "reason": "拆出解析吞并的斜截式知识点与生活类比小提示，并修正原知识点名称",
                "operations": [
                    {
                        "action": "create_atom",
                        "kind": "knowledge",
                        "title": "直线的斜截式方程",
                        "learning_objective": "理解直线的斜截式方程及截距含义。",
                        "body": "斜率为 $k$ 且过 $(0, b)$ 的直线方程为 $y = kx + b$，称为直线的斜截式方程。",
                    },
                    {
                        "action": "create_atom",
                        "kind": "tip",
                        "title": "坡度与斜率类比",
                        "类别": "生活类比",
                        "tags": ["生活类比", "教材边注"],
                        "来源": ["人教A"],
                        "来源知识点": ["[[Mathmap/知识点/直线的斜截式方程.md]]"],
                        "body": "日常生活中用坡度 $= \\frac{\\text{铅直高度}}{\\text{水平宽度}}$ 表示倾斜程度。",
                    },
                    {
                        "action": "update_file",
                        "path": "Mathmap/习题/解析/A070000000125.md",
                        "replace_target": ">\n> 下面我们看点斜式的一种特殊情形：我们把方程 $y=kx+b$ 叫做直线的斜截式方程。\n>\n> 截距是距离吗？\n",
                        "replace_with": "",
                    },
                    {
                        "action": "embed_in_lesson",
                        "lesson": "Mathmap/知识串联/人教A/第二章/2.2 节/直线的点斜式与斜截式方程.md",
                        "target": "Mathmap/知识点/直线的斜截式方程.md",
                        "heading": "### 直线的斜截式方程",
                        "after_anchor": "![](../../../../习题/Q070000001120.md)",
                    },
                    {
                        "action": "rename_atom",
                        "old_path": "Mathmap/知识点/直线的点斜式与斜截式方程.md",
                        "new_path": "Mathmap/知识点/直线的点斜式方程.md",
                        "new_title": "直线的点斜式方程",
                    },
                ],
            }

            # Dry-run: must not touch files or consume ledger number
            dry = execute_repair_plan(vault, good_plan, apply=False)
            self.assertTrue(dry["dry_run"])
            self.assertFalse((vault / "Mathmap/知识点/直线的斜截式方程.md").exists())
            ledger_after_dry = json.loads((vault / "Mathmap/.mathmap-linker/knowledge-number-ledger.json").read_text())
            self.assertEqual(ledger_after_dry["next_number"], 1200)

            # Apply transactionally
            applied = execute_repair_plan(vault, good_plan, apply=True, sync_registry=True)
            self.assertFalse(applied["dry_run"])
            self.assertTrue((vault / "Mathmap/知识点/直线的斜截式方程.md").is_file())
            self.assertTrue((vault / "Mathmap/小提示/坡度与斜率类比.md").is_file())
            self.assertTrue((vault / "Mathmap/知识点/直线的点斜式方程.md").is_file())
            self.assertFalse((vault / "Mathmap/知识点/直线的点斜式与斜截式方程.md").exists())

            # Lesson has new embed, updated knowledge_ids, and preserved contribution block
            lesson_text = (vault / "Mathmap/知识串联/人教A/第二章/2.2 节/直线的点斜式与斜截式方程.md").read_text(encoding="utf-8")
            self.assertIn("<!-- BEGIN mathmap-knowledge-contribution:mst -->", lesson_text)
            self.assertIn("直线的斜截式方程", lesson_text)
            ymap = get_yaml_map(lesson_text)
            self.assertEqual(len(ymap["knowledge_ids"]), 2)

            # Canvas reference was rewritten automatically by rename_atom
            canvas_text = (vault / "Mathmap/canvas/四层/人教A/canvas-直线的点斜式与斜截式方程.canvas").read_text(encoding="utf-8")
            self.assertIn("Mathmap/知识点/直线的点斜式方程|", canvas_text)

            # Ledger incremented cleanly
            ledger_after = json.loads((vault / "Mathmap/.mathmap-linker/knowledge-number-ledger.json").read_text())
            self.assertEqual(ledger_after["next_number"], 1201)
            # Backup and archive saved
            self.assertTrue((vault / "Mathmap/.mathmap-linker/repairs/split-slope-intercept-20261126/plan.json").is_file())

    def test_transaction_rolls_back_on_later_op_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_repair_vault(Path(tmp))
            failing_plan = {
                "kind": "mathmap-curator-repair-plan",
                "review_method": "llm",
                "repair_id": "failing-tx",
                "reason": "verify rollback",
                "operations": [
                    {
                        "action": "create_atom",
                        "kind": "knowledge",
                        "title": "临时知识点",
                        "body": "完整数学内容 $a=b$。",
                    },
                    {
                        "action": "update_file",
                        "path": "Mathmap/习题/解析/A070000000125.md",
                        "replace_target": "不存在的锚点文本",
                        "replace_with": "",
                    },
                ],
            }
            with self.assertRaises(ValueError):
                execute_repair_plan(vault, failing_plan, apply=True)
            # First operation's created file must be rolled back
            self.assertFalse((vault / "Mathmap/知识点/临时知识点.md").exists())
            ledger_after = json.loads((vault / "Mathmap/.mathmap-linker/knowledge-number-ledger.json").read_text())
            self.assertEqual(ledger_after["next_number"], 1200)

    def test_content_audit_recalls_trailing_unextracted_question_in_knowledge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mm = root / "Mathmap"
            for sub in ("知识点", "概念或公式/公式", ".mathmap-linker/article-reviews", ".mathmap-linker/concept-ownership"):
                (mm / sub).mkdir(parents=True, exist_ok=True)
            kp = mm / "知识点/知识点-交集的概念与基本运算性质.md"
            kp.write_text(
                '---\nid: "K48fb147bce6c81"\nkind: "knowledge"\n---\n\n'
                "由属于集合 $A$ 且属于集合 $B$ 的所有元素组成的集合称为交集。\n\n"
                "[下列关系式成立吗](../概念或公式/公式/公式-交集的基本运算性质.md)？\n\n"
                "(1) $A \\cap A = A$ ; (2) $A \\cap \\varnothing = \\varnothing$ .\n",
                encoding="utf-8",
            )
            (mm / ".mathmap-linker/concept-ownership/K48fb147bce6c81.json").write_text(
                json.dumps({"article_id": "K48fb147bce6c81"}, ensure_ascii=False),
                encoding="utf-8",
            )
            # Heuristic trailing question is surfaced as non-blocking advisory for LLM review (no false positive on 探究/阅读)
            adv = run_content_audit(root, scopes=["Mathmap/知识点/知识点-交集的概念与基本运算性质.md"])
            self.assertEqual(adv["summary"]["knowledge_issues"], 0)
            self.assertEqual(adv["advisory_counts"]["knowledge_advisories"], 1)
            self.assertIn(
                "trailing_unextracted_question:trailing_question_subitems",
                adv["knowledge_advisories"][0]["advisories"],
            )
            self.assertTrue(adv["gate_passed"])

            # Swallowed activity heading (## 思考) inside 知识点/ IS a hard blocking structural defect
            kp.write_text(
                '---\nid: "K48fb147bce6c81"\nkind: "knowledge"\n---\n\n'
                "由属于集合 $A$ 且属于集合 $B$ 的所有元素组成的集合称为交集。\n\n"
                "## 思考\n\n"
                "下列关系式成立吗？\n",
                encoding="utf-8",
            )
            bad = run_content_audit(root, scopes=["Mathmap/知识点/知识点-交集的概念与基本运算性质.md"])
            self.assertEqual(bad["summary"]["knowledge_issues"], 1)
            self.assertIn("swallowed_activity_heading", bad["knowledge_issues"][0]["issues"])
            self.assertFalse(bad["gate_passed"])

            kp.write_text(
                '---\nid: "K48fb147bce6c81"\nkind: "knowledge"\n---\n\n'
                "由属于集合 $A$ 且属于集合 $B$ 的所有元素组成的集合称为交集。\n",
                encoding="utf-8",
            )
            clean = run_content_audit(root, scopes=["Mathmap/知识点/知识点-交集的概念与基本运算性质.md"])
            self.assertEqual(clean["summary"]["knowledge_issues"], 0)
            self.assertEqual(clean["advisory_counts"]["knowledge_advisories"], 0)
            self.assertTrue(clean["gate_passed"])

    def test_content_audit_recalls_unextracted_footnote_cues_in_q_a_and_kp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mm = root / "Mathmap"
            for sub in ("知识点", "概念或公式/概念", "小提示", "习题/解析", ".mathmap-linker/concept-ownership"):
                (mm / sub).mkdir(parents=True, exist_ok=True)
            (mm / "习题/Q070000000057.md").write_text(
                "---\nid: \"Q070000000057\"\nkind: \"question\"\n---\n\n"
                "任何素数 $^{①}$ 都是奇数。\n\n"
                "① 如果一个大于 1 的整数，除了 1 和自身外没有其他正因数，称这个正整数为素数。\n",
                encoding="utf-8",
            )
            (mm / "习题/解析/A070000000057-01.md").write_text(
                "---\nid: \"A070000000057-01\"\nkind: \"answer\"\n---\n\n"
                "> [!faq]- 人教A\n> 判断命题为假只需举反例 $^{①}$ 即可。\n",
                encoding="utf-8",
            )
            (mm / "知识点/知识点-充要条件.md").write_text(
                "---\nid: \"K00000000000099\"\nkind: \"knowledge\"\n---\n\n"
                "充分条件与必要条件 $^{①}$。\n",
                encoding="utf-8",
            )
            (mm / ".mathmap-linker/concept-ownership/K00000000000099.json").write_text(
                json.dumps({"article_id": "K00000000000099"}, ensure_ascii=False),
                encoding="utf-8",
            )
            aud = run_content_audit(root, scopes=["Mathmap/习题", "Mathmap/知识点"])
            self.assertTrue(aud["gate_passed"], aud)
            self.assertEqual(aud["advisory_counts"]["footnote_advisories"], 3, aud["footnote_advisories"])
            by_file = {item["file"]: item["cue"] for item in aud["footnote_advisories"]}
            self.assertEqual(by_file["习题/Q070000000057.md"], "footnote_explanation_line")
            self.assertEqual(by_file["习题/解析/A070000000057-01.md"], "unlinked_superscript_footnote_term")
            self.assertEqual(by_file["知识点/知识点-充要条件.md"], "unlinked_superscript_footnote_term")

    def test_knowledge_graph_explanatory_kp_repair_audit_and_backlinks(self) -> None:
        from backlink_sync import run_backlink_sync

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kg = root / "KnowledgeGraph"
            (kg / "讲解性知识点").mkdir(parents=True)
            (kg / "概念或公式/重点").mkdir(parents=True)
            (kg / "概念或公式/公式").mkdir(parents=True)
            (kg / "知识串联/人教A/第一章").mkdir(parents=True)
            (kg / ".mathmap-linker/concept-ownership").mkdir(parents=True)

            formula_rel = "概念或公式/公式/公式-空间向量平行的坐标判定.md"
            (kg / formula_rel).write_text(
                '---\nid: "C00000000000001"\nkind: "concept_formula"\ntitle: "空间向量平行的坐标判定"\n来源: ["人教A"]\n---\n\n'
                "设 $\\boldsymbol{b}\\neq\\boldsymbol{0}$，$\\boldsymbol{a}\\parallel\\boldsymbol{b}\\iff \\boldsymbol{a}=\\lambda\\boldsymbol{b}$。\n",
                encoding="utf-8",
            )
            lesson_rel = "知识串联/人教A/第一章/空间向量运算.md"
            (kg / lesson_rel).write_text(
                '---\nid: "lesson-1"\norganizer_role: "lesson-unit"\nknowledge_ids: []\n---\n\n'
                "# 空间向量运算\n\n## 知识讲解\n\n## 本节练习\n",
                encoding="utf-8",
            )

            plan = {
                "kind": "mathmap-curator-repair-plan",
                "review_method": "llm",
                "repair_id": "test-kg-explanatory-01",
                "reason": "Verify KnowledgeGraph/讲解性知识点 create, focus, embed, rename, and ownership preservation.",
                "operations": [
                    {
                        "action": "create_atom",
                        "kind": "knowledge",
                        "id": "K00000000000101",
                        "title": "平行判定旧名",
                        "filename": "知识点-平行判定旧名.md",
                        "learning_objective": "掌握空间向量平行的坐标判定。",
                        "body": "当 $\\boldsymbol{b}\\neq\\boldsymbol{0}$ 时，$\\boldsymbol{a}\\parallel\\boldsymbol{b}\\iff \\boldsymbol{a}=\\lambda\\boldsymbol{b}$。\n",
                    },
                    {
                        "action": "create_atom",
                        "kind": "focus",
                        "id": "H00000000000101",
                        "title": "平行判定旧名",
                        "filename": "重点-平行判定旧名.md",
                        "knowledge_id": "K00000000000101",
                        "知识点": "[[KnowledgeGraph/讲解性知识点/知识点-平行判定旧名.md]]",
                        "body": "对 $\\boldsymbol{b}\\neq\\boldsymbol{0}$，$\\boldsymbol{a}\\parallel\\boldsymbol{b}\\iff a_i=\\lambda b_i$。\n",
                    },
                    {
                        "action": "embed_in_lesson",
                        "lesson": f"KnowledgeGraph/{lesson_rel}",
                        "target": "KnowledgeGraph/讲解性知识点/知识点-平行判定旧名.md",
                        "heading": "### 平行判定",
                    },
                    {
                        "action": "rename_atom",
                        "old_path": "KnowledgeGraph/讲解性知识点/知识点-平行判定旧名.md",
                        "new_path": "KnowledgeGraph/讲解性知识点/知识点-空间向量平行的坐标判定.md",
                        "new_title": "空间向量平行的坐标判定",
                    },
                    {
                        "action": "set_concept_ownership",
                        "knowledge_id": "K00000000000101",
                        "knowledge_path": "KnowledgeGraph/讲解性知识点/知识点-空间向量平行的坐标判定.md",
                        "focus": {"id": "H00000000000101", "path": "KnowledgeGraph/概念或公式/重点/重点-平行判定旧名.md"},
                        "concepts": [{"path": f"KnowledgeGraph/{formula_rel}"}],
                    },
                    {
                        "action": "set_concept_ownership",
                        "knowledge_id": "K00000000000101",
                        "concepts": [{"path": f"KnowledgeGraph/{formula_rel}"}],
                    },
                ],
            }
            res = execute_repair_plan(root, plan, output_dir="KnowledgeGraph", apply=True, sync_registry=False)
            self.assertEqual(res["operations_count"], 6)
            new_kp = kg / "讲解性知识点/知识点-空间向量平行的坐标判定.md"
            self.assertTrue(new_kp.is_file())
            self.assertFalse((kg / "讲解性知识点/知识点-平行判定旧名.md").exists())
            from urllib.parse import unquote

            self.assertIn("K00000000000101", (kg / lesson_rel).read_text(encoding="utf-8"))
            self.assertIn("知识点-空间向量平行的坐标判定", unquote((kg / lesson_rel).read_text(encoding="utf-8")))
            co = json.loads((kg / ".mathmap-linker/concept-ownership/K00000000000101.json").read_text(encoding="utf-8"))
            self.assertEqual(co["knowledge_path"], "KnowledgeGraph/讲解性知识点/知识点-空间向量平行的坐标判定.md")
            self.assertEqual(co["focus"]["id"], "H00000000000101")

            aud = run_content_audit(root, output_dir="KnowledgeGraph", scopes=["KnowledgeGraph/讲解性知识点"])
            self.assertTrue(aud["gate_passed"], aud)

            # Verify backlink_sync recognizes 讲解性知识点 and emits 被知识点引用
            (new_kp).write_text(
                new_kp.read_text(encoding="utf-8")
                + "\n参见[公式](../概念或公式/公式/公式-空间向量平行的坐标判定.md)。\n",
                encoding="utf-8",
            )
            bs = run_backlink_sync(root, output_dir="KnowledgeGraph", apply=True, backup_dir=root / "bs-backup")
            self.assertGreaterEqual(bs["files_to_update"], 1)
            f_text = (kg / formula_rel).read_text(encoding="utf-8")
            self.assertIn("KnowledgeGraph/讲解性知识点/知识点-空间向量平行的坐标判定.md", f_text)


if __name__ == "__main__":
    unittest.main()
