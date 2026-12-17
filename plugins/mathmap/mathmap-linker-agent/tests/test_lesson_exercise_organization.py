from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import test_six_folder_import as fixtures
from audit_book_import import audit
from import_book_graph import body, frontmatter, link
from lesson_exercise_organization import (
    audit_lesson_exercise_organization,
    build_lesson_exercise_page,
    derive_exercise_page_path,
    update_lesson_practice_section,
)
from mathmap_registry import sha256_bytes
import repair_lesson_presentation as repair


class LessonExerciseAndChronologyTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SixFolderImportTests("runTest")
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)

    def test_lesson_exercise_organization_roundtrip_and_canvas_boundary(self):
        self.fx.review.pop("atom_contract")
        self.fx.review["nodes"]["原子层/知识点/K.md"]["pieces"][0]["title"] = "圆的标准方程及其推导"
        self.fx.review["nodes"]["原子层/情景引入/P.md"]["pieces"][0]["title"] = "思考-如何确定一个圆"
        self.fx.review["exercise_organization"] = {
            "chapter": {"status": "passed", "reason": "章节题组。", "evidence": {"file": "组织层/书/书.md"},
                "organizers": ["root"], "memberships": {"q": ["root"], "e": ["root"]}},
            "question_type": {"status": "not-in-source", "reason": "无题型分类。"},
        }
        importer = self.fx.plan()
        importer.apply()
        vault = self.fx.vault
        lesson = "Mathmap/知识串联/教材A/第二章 圆/圆的标准方程及其推导.md"
        (vault / lesson).parent.mkdir(parents=True, exist_ok=True)
        k = importer.units["k"]["destination"]
        q = importer.units["q"]["destination"]
        p = importer.units["p"]["destination"]
        e = importer.units["e"]["destination"]
        text = frontmatter({
            "source_id": "book-a",
            "system_id": "book-a",
            "source": "教材 A",
            "source_organizer_key": "root",
            "knowledge_id": importer.units["k"]["id"],
            "title": "圆的标准方程及其推导",
            "organizer_role": "lesson-unit",
        })
        text += "# 圆的标准方程及其推导\n\n## 知识讲解\n\n" + link(lesson, k, "", embed=True)
        text += "\n\n## 后置问题\n\n" + link(lesson, p, "", embed=True)
        text += "\n\n## 本节例题与练习\n\n- " + link(lesson, q, "例题") + "\n- " + link(lesson, e, "练习") + "\n"
        (vault / lesson).write_text(text, encoding="utf-8")

        baseline = repair.prepare(vault)
        review = {
            "kind": "lesson-presentation-review",
            "status": "passed",
            "review_method": "llm",
            "baseline_sha256": baseline["artifact_sha256"],
            "lessons": {
                lesson: {
                    "examples": [q],
                    "teaching_order": [k, q, p],
                    "exercise_order": [e],
                    "reason": "将课后练习归集到独立题型组织页，例题保留在知识讲解流程中。",
                }
            },
        }
        proposal = repair.plan(vault, baseline, review, organize_exercises=True)
        ex_path = derive_exercise_page_path(lesson, "圆的标准方程及其推导")
        self.assertEqual(ex_path, "Mathmap/题型/按章节分类/教材A/第二章 圆/圆的标准方程及其推导练习.md")
        self.assertIn(ex_path, proposal["writes"])
        self.assertEqual(proposal["summary"]["exercise_pages"], 1)

        repair.apply(vault, json.loads(repair.packed(proposal)), self.fx.root / "ex-backup")
        self.assertTrue((vault / ex_path).is_file())
        self.assertFalse((vault / ex_path).with_suffix(".canvas").exists())
        self.assertEqual(audit_lesson_exercise_organization(vault, lesson), [])

        checked = audit(vault, "book-a", source=self.fx.source)
        self.assertTrue(checked["passed"], checked["errors"])

        # Forbidden sibling canvas triggers audit failure
        (vault / ex_path).with_suffix(".canvas").write_text("{}", encoding="utf-8")
        errs = audit_lesson_exercise_organization(vault, lesson)
        self.assertIn("lesson_exercise_forbidden_canvas", {err["kind"] for err in errs})

    def test_v2_chronological_problem_placement_puts_post_kp_problem_in_follow_ups(self):
        self.fx.review.pop("atom_contract")
        self.fx.review["nodes"]["原子层/知识点/K.md"]["pieces"][0]["title"] = "圆的一般方程与成立条件"
        self.fx.review["nodes"]["原子层/情景引入/P.md"]["pieces"][0]["title"] = "思考-圆的标准方程与一般方程的特点"
        self.fx.review["exercise_organization"] = {
            "chapter": {"status": "passed", "reason": "章节题组。", "evidence": {"file": "组织层/书/书.md"},
                "organizers": ["root"], "memberships": {"q": ["root"], "e": ["root"]}},
            "question_type": {"status": "not-in-source", "reason": "无题型分类。"},
        }
        # In fixture, K has source_range [1, 1] and P has source_range [3, 3] (AFTER K!)
        plan = self.fx.plan()
        k_dest = plan.units["k"]["destination"]
        k_body = body(plan.outputs[k_dest].decode())
        self.assertNotIn("## 情境引入与思考", k_body)
        self.assertIn("## 后置问题", k_body)

        # Now place P BEFORE K ([1, 1] vs [5, 5]) -> should go into ## 情境引入与思考!
        graph_path = self.fx.source / "book-graph.json"
        graph = json.loads(graph_path.read_text(encoding="utf-8"))
        for node in graph["nodes"]:
            if node["key"] == "p":
                node["source_range"] = [1, 1]
            elif node["key"] == "k":
                node["source_range"] = [5, 5]
        graph_path.write_text(json.dumps(graph), encoding="utf-8")
        self.fx.seal()
        plan2 = self.fx.plan()
        k_body2 = body(plan2.outputs[plan2.units["k"]["destination"]].decode())
        self.assertIn("## 情境引入与思考", k_body2)
        self.assertNotIn("## 后置问题", k_body2)

    def test_audit_detects_misplaced_post_kp_problem_in_lesson_intro(self):
        self.fx.review.pop("atom_contract")
        self.fx.review["nodes"]["原子层/知识点/K.md"]["pieces"][0]["title"] = "圆的一般方程与成立条件"
        self.fx.review["nodes"]["原子层/情景引入/P.md"]["pieces"][0]["title"] = "思考-圆的标准方程与一般方程的特点"
        self.fx.review["exercise_organization"] = {
            "chapter": {"status": "passed", "reason": "章节题组。", "evidence": {"file": "组织层/书/书.md"},
                "organizers": ["root"], "memberships": {"q": ["root"], "e": ["root"]}},
            "question_type": {"status": "not-in-source", "reason": "无题型分类。"},
        }
        importer = self.fx.plan()
        importer.apply()
        vault = self.fx.vault
        lesson = "Mathmap/知识串联/教材A/第二章 圆/圆的一般方程与成立条件.md"
        (vault / lesson).parent.mkdir(parents=True, exist_ok=True)
        # Wrongly put post-KP problem P ([3, 3] > K [1, 1]) into ## 情境引入与思考
        lesson_text = frontmatter({
            "source_id": "book-a",
            "knowledge_id": importer.units["k"]["id"],
            "title": "圆的一般方程与成立条件",
            "organizer_role": "lesson-unit",
        })
        lesson_text += "# 圆的一般方程与成立条件\n\n## 情境引入与思考\n\n"
        lesson_text += link(lesson, importer.units["p"]["destination"], "", embed=True)
        lesson_text += "\n\n## 知识讲解\n\n" + link(lesson, importer.units["k"]["destination"], "", embed=True) + "\n"
        (vault / lesson).write_text(lesson_text, encoding="utf-8")

        reg_path = vault / "Mathmap/.mathmap-linker/import-registry.json"
        reg = json.loads(reg_path.read_text(encoding="utf-8"))
        reg["files"][lesson] = sha256_bytes((vault / lesson).read_bytes())
        reg["owners"][lesson] = ["book-a"]
        reg_path.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")

        result = audit(vault, "book-a", source=self.fx.source)
        self.assertIn("lesson_misplaced_intro_problem", {err["kind"] for err in result["errors"]})


if __name__ == "__main__":
    unittest.main()
