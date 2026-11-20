from __future__ import annotations

import unittest
import subprocess
import tempfile
from pathlib import Path
import sys

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import semantic_atomization
import materialize_book
import run_pipeline


class PipelineAndAtomizationImprovementTests(unittest.TestCase):
    def test_opening_scenario_absorbed_into_knowledge_detected(self) -> None:
        lines = [
            "在小学和初中，我们已经接触过一些集合。为了更有效地使用集合语言，我们需要进一步了解集合的有关知识。",
            "看下面的例子：",
            "(1) 1~10 之间的所有偶数；",
            "(2) 立德中学今年入学的全体高一学生；",
            "#### 思考",
            "上面的例（3）到例（6）也都能组成集合吗？它们的元素分别是什么？",
            "一般地，我们把研究对象统称为元素（element），把一些元素组成的总体叫做集合（set）（简称为集）。",
            "给定的集合，它的元素必须是确定的。也就是说，给定一个集合，那么一个元素在或不在这个集合中就确定了。",
        ]
        atom = {
            "atom_id": "k1",
            "category": "knowledge",
            "title": "集合的概念",
            "source_range": [1, len(lines)],
        }
        config = semantic_atomization.effective_config({"mode": "llm-category-aware-graph"})
        issues = semantic_atomization.quality_issues(atom, lines, config, "test-job", final=True)
        codes = {item["code"] for item in issues}
        self.assertIn("section-introduction-absorbed-into-knowledge", codes)

    def test_pure_definition_does_not_trigger_absorbed_issue(self) -> None:
        lines = [
            "一般地，我们把研究对象统称为元素（element），把一些元素组成的总体叫做集合（set）（简称为集）。",
            "给定的集合，它的元素必须是确定的。也就是说，给定一个集合，那么一个元素在或不在这个集合中就确定了。",
            "一个给定集合中的元素是互不相同的。也就是说，集合中的元素是不重复出现的。",
            "只要构成两个集合的元素是一样的，我们就称这两个集合是相等的。",
        ]
        atom = {
            "atom_id": "k1",
            "category": "knowledge",
            "title": "集合的概念",
            "source_range": [1, len(lines)],
            "standalone_kind": "formal-definition",
            "standalone_reason": "该知识单元围绕明确的数学概念展开，具备完整的主体、条件记号与推导结论。",
            "learning_objective": "理解元素与集合的含义、集合中元素的确定性与互异性。",
            "confidence": 0.98,
        }
        config = semantic_atomization.effective_config({"mode": "llm-category-aware-graph"})
        issues = semantic_atomization.quality_issues(atom, lines, config, "test-job", final=True)
        codes = {item["code"] for item in issues}
        self.assertNotIn("section-introduction-absorbed-into-knowledge", codes)

    def test_multiline_math_protection_prevents_corrupting_formula(self) -> None:
        rendered_entries = [
            (1, "设集合满足条件："),
            (2, "$$"),
            (3, "\\mathrm{集合} = \\{x \\mid x \\in \\mathbf{R}\\}"),
            (4, "$$"),
            (5, "一般地，把研究对象构成的总体叫做集合。"),
        ]
        concept_node = {
            "title": "集合",
            "preferred_label": "集合",
            "aliases": [],
            "source_range": [1, 5],
            "filename": "原子层/概念/集合.md",
        }
        injected = materialize_book._inject_single_concept_wikilink(rendered_entries, concept_node)
        self.assertTrue(injected)
        # Entry 3 inside $$ must NOT be replaced
        self.assertEqual(rendered_entries[2][1], "\\mathrm{集合} = \\{x \\mid x \\in \\mathbf{R}\\}")
        # Entry 5 outside display math with definition cue should receive the wikilink
        self.assertIn("[[集合]]", rendered_entries[4][1])

    def test_run_pipeline_stage_selection(self) -> None:
        stages = run_pipeline.ALL_STAGES
        self.assertLess(stages.index("build-draft"), stages.index("refine-organizers"))
        self.assertLess(stages.index("atomize"), stages.index("relate"))
        self.assertLess(stages.index("materialize"), stages.index("canvas-review"))
        self.assertLess(stages.index("canvas-review"), stages.index("validate"))

    def test_entrypoint_waits_at_review_checkpoints(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.md"
            staging, book = root / "staging", root / "book"
            source.write_text("# Textbook\n\nA definition and a proof.\n")
            cmd = [sys.executable, str(SCRIPTS_DIR / "run_pipeline.py"), str(staging), str(book)]
            started = subprocess.run([*cmd, "--source", str(source)], capture_output=True, text=True)
            self.assertEqual(started.returncode, 2, started.stderr)
            self.assertTrue((staging / "book-profile.json").is_file())
            self.assertIn("toc-plan.json", started.stderr)
            missing = subprocess.run([*cmd, "--stages", "atomize,relate"], capture_output=True, text=True)
            self.assertEqual(missing.returncode, 2, missing.stderr)
            self.assertIn("refined-draft-book-graph.json", missing.stderr)
            self.assertNotIn("Completed requested stages", missing.stdout)
            self.assertFalse(book.exists())


if __name__ == "__main__":
    unittest.main()
