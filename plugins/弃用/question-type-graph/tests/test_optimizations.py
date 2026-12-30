from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from question_type_graph.answers import (
    detect_suspicious_stem,
    extract_choice_answer,
    extract_nonchoice_answer_prefix,
    format_answer_callout_with_metadata,
)
from question_type_graph.common import (
    ConfigurationError,
    validate_adapter_contract,
    write_json_atomic,
)
from question_type_graph.coordinator import main as coordinator_main
from question_type_graph.inventory import build_inventory, build_review_worksheet, inventory_markdown
from question_type_graph.profile import create_profile


def _minimal_adapter(profile_path: Path) -> dict:
    return {
        "schema_version": 1,
        "status": "passed",
        "reviewer_confirmed": True,
        "profile": str(profile_path.resolve()),
        "output_policy": {"generate_index": False, "generate_canvas": False},
        "hierarchy": {
            "source_role": "questions",
            "root_output": "index.md",
            "no_toc_authority": {
                "status": "passed",
                "reviewer_confirmed": True,
                "reason": "test",
                "evidence": "test",
            },
            "entries": [
                {
                    "key": "sec1",
                    "title": "第一节",
                    "level": 1,
                    "output": "sec1.md",
                }
            ],
        },
        "content": {
            "roles": [{"role": "exercise-section", "depth": 1, "pattern": r"^##\s+练习"}],
            "question_patterns": [r"^(?P<number>\d+)\.\s+"],
        },
        "answers": {
            "source_role": "answers",
            "answer_patterns": [r"^(?P<number>\d+)\.\s+"],
            "contexts": [{"key": "sec1", "start_line": 1}],
        },
    }


class TestTriangleAnswerMarkers(unittest.TestCase):
    def test_extract_choice_answer_supports_triangle_variants(self) -> None:
        self.assertEqual(extract_choice_answer("由题意得 $x=1$，答案▶A"), "A")
        self.assertEqual(extract_choice_answer("解析：略。\n答案▷BC"), "BC")
        self.assertEqual(extract_choice_answer("计算得 $k=2$。\n答案$\\blacktriangleright$D"), "D")
        self.assertEqual(extract_choice_answer("答案 $\\triangleright$ $AC$"), "AC")
        self.assertEqual(extract_choice_answer("答案\\blacktriangleright B"), "B")
        self.assertEqual(extract_choice_answer("答案$\\blacktriangleright A$"), "A")

    def test_format_answer_callout_extracts_triangle_choice_and_nonchoice(self) -> None:
        rendered_choice, meta_choice = format_answer_callout_with_metadata(
            "由 $a+b=2$ 得最大值。\n答案▶B",
            callout_title="教材帮解析",
            question_body="1. 已知 $a+b=2$，选（ ）。\nA. 1  B. 2  C. 3  D. 4",
        )
        self.assertEqual(meta_choice["answer_value"], "B")
        self.assertEqual(meta_choice["confidence"], "HIGH")
        self.assertIn("**【答案】** B", rendered_choice)

        rendered_short, meta_short = format_answer_callout_with_metadata(
            "化简得原式等于 $2\\sqrt{3}$。\n答案$\\blacktriangleright$ $2\\sqrt{3}$",
            callout_title="教材帮解析",
            question_body="2. 求值：___。",
        )
        self.assertEqual(meta_short["answer_value"], "$2\\sqrt{3}$")
        self.assertIn("**【答案】** $2\\sqrt{3}$", rendered_short)

    def test_extract_nonchoice_answer_prefix_strips_triangle(self) -> None:
        ans, body = extract_nonchoice_answer_prefix("1. 答案▶$3\\pi$\n【解析】由公式得。")
        self.assertEqual(ans, "$3\\pi$")
        self.assertEqual(body, "由公式得。")


class TestAdapterValidationDiagnostics(unittest.TestCase):
    def test_validation_reports_exact_missing_field_and_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            q_md = root / "q.md"
            a_md = root / "a.md"
            q_md.write_text("# 第一节\n1. 题干\n", encoding="utf-8")
            a_md.write_text("1. 答案▶A\n", encoding="utf-8")
            profile_path = root / "staging" / "question-type-profile.json"
            profile = create_profile(
                [f"questions={q_md}", f"answers={a_md}"],
                "测试书",
                root / "staging",
                root / "vault",
                root / "vault" / "book",
                "zh-CN",
                "separate",
                False,
                None,
            )
            write_json_atomic(profile_path, profile, overwrite=True)

            # Missing source_page on reviewed_semantic_line_exclusions[0]
            adapter = _minimal_adapter(profile_path)
            adapter["content"]["reviewed_semantic_line_exclusions"] = [
                {
                    "context": "sec1",
                    "raw_line": 5,
                    "reason": "duplicate OCR line",
                    "reviewer_confirmed": True,
                    "anchor_text": "foo",
                }
            ]
            with self.assertRaises(ConfigurationError) as ctx:
                validate_adapter_contract(adapter, profile)
            self.assertIn("reviewed_semantic_line_exclusions[0]", str(ctx.exception))
            self.assertIn("source_page", str(ctx.exception))

            # Missing source_page & reviewer_confirmed on recovered_questions[0]
            adapter2 = _minimal_adapter(profile_path)
            adapter2["content"]["recovered_questions"] = [
                {
                    "context": "sec1",
                    "number": "2",
                    "body": "2. 补回题干",
                    "after_line": 2,
                    "anchor_text": "1. 题干",
                }
            ]
            with self.assertRaises(ConfigurationError) as ctx2:
                validate_adapter_contract(adapter2, profile)
            self.assertIn("recovered_questions[0]", str(ctx2.exception))
            self.assertIn("source_page", str(ctx2.exception))
            self.assertIn("reviewer_confirmed", str(ctx2.exception))


class TestCoordinatorHelperSubcommands(unittest.TestCase):
    def _run_cli(self, argv: list[str]) -> tuple[int, dict]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = coordinator_main(argv)
        return code, json.loads(buf.getvalue())

    def test_validate_adapter_page_for_and_simulate_patterns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            q_md = root / "q.md"
            a_md = root / "a.md"
            q_md.write_text(
                "# 第一节\n1. 已知 $x=1$，求 $x^2$。\n3 直线与圆的位置关系\n2. 已知 $y=2$，求 $y^2$。\n",
                encoding="utf-8",
            )
            a_md.write_text("1. 1\n2. 4\n", encoding="utf-8")
            profile_path = staging / "question-type-profile.json"
            profile = create_profile(
                [f"questions={q_md}", f"answers={a_md}"],
                "测试书",
                staging,
                root / "vault",
                root / "vault" / "book",
                "zh-CN",
                "separate",
                False,
                None,
            )
            write_json_atomic(profile_path, profile, overwrite=True)

            adapter_path = Path(profile["format"]["adapter"])
            adapter = _minimal_adapter(profile_path)
            write_json_atomic(adapter_path, adapter, overwrite=True)

            # 1. validate-adapter passes
            code, payload = self._run_cli(["validate-adapter", str(profile_path), "--pretty"])
            self.assertEqual(code, 0)
            self.assertEqual(payload["status"], "passed")
            self.assertEqual(payload["summary"]["question_patterns"], 1)

            # 2. validate-adapter with draft & --allow-unreviewed
            draft_path = staging / "draft.json"
            draft = _minimal_adapter(profile_path)
            draft["status"] = "review_required"
            draft["reviewer_confirmed"] = False
            write_json_atomic(draft_path, draft, overwrite=True)
            code_fail, _ = self._run_cli(["validate-adapter", str(profile_path), "--adapter", str(draft_path)])
            self.assertEqual(code_fail, 1)
            code_ok, payload_ok = self._run_cli(
                ["validate-adapter", str(profile_path), "--adapter", str(draft_path), "--allow-unreviewed"]
            )
            self.assertEqual(code_ok, 0)
            self.assertTrue(payload_ok["warnings"])

            # 3. page-for using hierarchy-coverage-manifest + source-provenance-index
            corpus_file = staging / "hierarchy-corpus" / "sec1.md"
            corpus_file.parent.mkdir(parents=True, exist_ok=True)
            corpus_file.write_text(
                "# 第一节\n\n1. 已知 $x=1$，求 $x^2$。\n3 直线与圆的位置关系\n2. 已知 $y=2$，求 $y^2$。\n",
                encoding="utf-8",
            )
            write_json_atomic(
                staging / "hierarchy-coverage-manifest.json",
                {
                    "schema_version": 1,
                    "status": "passed",
                    "source_role": "questions",
                    "notes": [
                        {
                            "key": "sec1",
                            "title": "第一节",
                            "answer_context": "sec1",
                            "path": str(root / "vault" / "book" / "sec1.md"),
                            "content_source": str(corpus_file),
                            "source_line_map": [None, None, 2, 3, 4],
                        }
                    ],
                },
                overwrite=True,
            )
            write_json_atomic(
                staging / "source-provenance-index.json",
                {
                    "schema_version": 1,
                    "status": "passed",
                    "sources": [
                        {
                            "role": "questions",
                            "markdown": str(q_md),
                            "line_map": {
                                "2": [{"block_id": "q:p10:b1", "source_page": 10, "bbox": [0, 0, 100, 20]}],
                                "4": [{"block_id": "q:p11:b1", "source_page": 11, "bbox": [0, 20, 100, 40]}],
                            },
                        }
                    ],
                },
                overwrite=True,
            )
            code_pf, payload_pf = self._run_cli(
                [
                    "page-for",
                    str(profile_path),
                    "--context",
                    "sec1",
                    "--corpus-line",
                    "1",
                    "--corpus-line",
                    "3",
                    "--corpus-line",
                    "4",
                ]
            )
            self.assertEqual(code_pf, 0)
            self.assertEqual(payload_pf["results"][0]["match_type"], "synthetic-line")
            self.assertEqual(payload_pf["results"][1]["match_type"], "exact")
            self.assertEqual(payload_pf["results"][1]["source_page"], 10)
            self.assertEqual(payload_pf["results"][1]["raw_line"], 2)
            self.assertEqual(payload_pf["results"][2]["match_type"], "nearest")
            self.assertEqual(payload_pf["results"][2]["raw_line"], 3)
            self.assertIn(payload_pf["results"][2]["source_page"], {10, 11})

            # 4. simulate-patterns diffing a looser pattern against base adapter
            code_sim, payload_sim = self._run_cli(
                [
                    "simulate-patterns",
                    str(profile_path),
                    "--pattern",
                    r"^(?P<number>\d+)[.\s]+",
                    "--summary",
                ]
            )
            self.assertEqual(code_sim, 0)
            self.assertEqual(payload_sim["total_hits"], 3)
            self.assertEqual(payload_sim["added_count"], 1)
            self.assertEqual(payload_sim["removed_count"], 0)
            self.assertIn("直线与圆的位置关系", payload_sim["added"][0]["line_preview"])


class TestSuspiciousStemAndLongLines(unittest.TestCase):
    def test_detect_suspicious_stem(self) -> None:
        self.assertEqual(detect_suspicious_stem("3 直线与圆的位置关系"), "short-cjk-heading-like-stem")
        self.assertIsNone(detect_suspicious_stem("2 直线 $3x+4y=0$ 与圆相交，求半径。"))
        self.assertIsNone(detect_suspicious_stem("1. 如图，求阴影部分面积"))
        self.assertIsNone(detect_suspicious_stem("1. 下列说法正确的是\nA. 甲  B. 乙"))
        self.assertIsNone(detect_suspicious_stem("1. ![](images/fig1.png)"))

    def test_inventory_detects_long_lines_in_worksheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            md = root / "answers.md"
            long_text = "1. " + ("由题意可知计算过程如下，" * 40)
            md.write_text(f"# 答案\n{long_text}\n| a | b |\n", encoding="utf-8")
            detail = inventory_markdown(md)
            self.assertEqual(len(detail["long_lines"]), 1)
            self.assertEqual(detail["long_lines"][0]["line"], 2)

            profile_path = root / "staging" / "question-type-profile.json"
            profile = create_profile(
                [f"questions={md}"],
                "超长行测试",
                root / "staging",
                root / "vault",
                root / "vault" / "book",
                "zh-CN",
                "unavailable",
                False,
                None,
            )
            write_json_atomic(profile_path, profile, overwrite=True)
            inv = build_inventory(profile_path)
            ws = build_review_worksheet(profile_path, inv, {"hierarchy": {}})
            self.assertIn("## Long-line hints", ws)
            self.assertIn("| 2 |", ws)


class TestSecondRoundSafeguards(unittest.TestCase):
    def test_low_confidence_choice_withheld_when_disallowed(self) -> None:
        stem = "已知集合 $A=\\{x \\mid x^2-1=0\\}$，则集合 $A$ 为（  ）\nA. $\\{-1, 1\\}$  B. $\\{1\\}$  C. $\\{-1\\}$  D. $\\varnothing$"
        ans_body = "【解析】由 $x^2-1=0$ 解得 $x=\\pm 1$，因此集合 $A=\\{-1, 1\\}$。"
        rendered, meta = format_answer_callout_with_metadata(
            ans_body,
            callout_title="解析",
            question_body=stem,
            allow_low_confidence_choice=False,
        )
        self.assertEqual(meta["answer_value"], "详见解析")
        self.assertEqual(meta["confidence"], "FALLBACK")
        self.assertTrue(meta.get("low_confidence_withheld"))
        self.assertEqual(meta.get("deduced_candidate"), "A")
        self.assertIn("**【答案】** 详见解析", rendered)

    def test_anchor_text_matches_normalizes_rebased_image_links(self) -> None:
        from question_type_graph.common import anchor_text_matches

        self.assertTrue(
            anchor_text_matches(
                "1. 如图 ![](../../images/abc123.jpg) 所示",
                "1. 如图 ![](images/abc123.jpg) 所示",
            )
        )
        self.assertFalse(
            anchor_text_matches(
                "1. 如图 ![](../../images/other999.jpg) 所示",
                "1. 如图 ![](images/abc123.jpg) 所示",
            )
        )

    def test_validate_adapter_recheck_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            q_md = root / "q.md"
            a_md = root / "a.md"
            q_md.write_text("# 第一节\n1. 如图 ![](images/img1.jpg)\n", encoding="utf-8")
            a_md.write_text("1. 答案▶A\n", encoding="utf-8")
            profile_path = staging / "question-type-profile.json"
            profile = create_profile(
                [f"questions={q_md}", f"answers={a_md}"],
                "锚点测试",
                staging,
                root / "vault",
                root / "vault" / "book",
                "zh-CN",
                "separate",
                False,
                None,
            )
            write_json_atomic(profile_path, profile, overwrite=True)

            corpus_file = staging / "hierarchy-corpus" / "sec1.md"
            corpus_file.parent.mkdir(parents=True, exist_ok=True)
            corpus_file.write_text("# 第一节\n1. 如图 ![](../../images/img1.jpg)\n", encoding="utf-8")
            write_json_atomic(
                staging / "hierarchy-coverage-manifest.json",
                {
                    "schema_version": 1,
                    "status": "passed",
                    "source_role": "questions",
                    "notes": [
                        {
                            "key": "sec1",
                            "answer_context": "sec1",
                            "content_source": str(corpus_file),
                        }
                    ],
                },
                overwrite=True,
            )

            adapter_path = Path(profile["format"]["adapter"])
            adapter = _minimal_adapter(profile_path)
            adapter["content"]["reviewed_semantic_line_exclusions"] = [
                {
                    "context": "sec1",
                    "raw_line": 2,
                    "source_page": "p1",
                    "reason": "test",
                    "reviewer_confirmed": True,
                    "anchor_text": "1. 如图 ![](images/img1.jpg)",
                }
            ]
            write_json_atomic(adapter_path, adapter, overwrite=True)

            buf = io.StringIO()
            with redirect_stdout(buf):
                code_ok = coordinator_main(["validate-adapter", str(profile_path), "--recheck-anchors"])
            payload_ok = json.loads(buf.getvalue())
            self.assertEqual(code_ok, 0)
            self.assertEqual(payload_ok["anchor_check"]["checked"], 1)
            self.assertEqual(payload_ok["anchor_check"]["drifted_count"], 0)

            # Now break the anchor
            adapter["content"]["reviewed_semantic_line_exclusions"][0]["anchor_text"] = "完全不匹配的文本"
            write_json_atomic(adapter_path, adapter, overwrite=True)
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                code_fail = coordinator_main(["validate-adapter", str(profile_path), "--recheck-anchors"])
            payload_fail = json.loads(buf2.getvalue())
            self.assertEqual(code_fail, 1)
            self.assertEqual(payload_fail["anchor_check"]["drifted_count"], 1)

    def test_emit_title_does_not_swallow_non_equivalent_heading(self) -> None:
        from question_type_graph.hierarchy import apply_hierarchy, plan_hierarchy

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            q_md = root / "q.md"
            q_md.write_text("## 知识点 2 直线方程\n正文内容\n", encoding="utf-8")
            profile_path = staging / "question-type-profile.json"
            profile = create_profile(
                [f"questions={q_md}"],
                "标题吞噬测试",
                staging,
                root / "vault",
                root / "vault" / "book",
                "zh-CN",
                "unavailable",
                False,
                None,
            )
            write_json_atomic(profile_path, profile, overwrite=True)
            raw_md = Path(profile["sources"][0]["markdown_path"])
            raw_md.parent.mkdir(parents=True, exist_ok=True)
            raw_md.write_text(q_md.read_text(encoding="utf-8"), encoding="utf-8")
            adapter = _minimal_adapter(profile_path)
            adapter["hierarchy"]["entries"] = [
                {
                    "key": "sec1",
                    "title": "第三节 直线与方程",
                    "level": 1,
                    "start_line": 1,
                    "emit_title": True,
                    "output": "sec1.md",
                }
            ]
            adapter_path = Path(profile["format"]["adapter"])
            write_json_atomic(adapter_path, adapter, overwrite=True)
            manifest = plan_hierarchy(profile_path, adapter_path)
            manifest_path = staging / "hierarchy-manifest.json"
            write_json_atomic(manifest_path, manifest, overwrite=True)
            apply_hierarchy(profile_path, adapter_path, manifest_path, overwrite=True)
            written = (root / "vault" / "book" / "sec1.md").read_text(encoding="utf-8")
            self.assertIn("# 第三节 直线与方程", written)
            self.assertIn("## 知识点 2 直线方程", written)

    def test_audit_reports_compacted_overflow_and_missing_knowledge_atoms(self) -> None:
        from question_type_graph.audit import audit_graph

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            graph = root / "vault" / "book"
            q_md = root / "q.md"
            q_md.write_text("# 第一节\n1. 题目\n", encoding="utf-8")
            profile_path = staging / "question-type-profile.json"
            profile = create_profile(
                [f"questions={q_md}"],
                "审计测试",
                staging,
                root / "vault",
                graph,
                "zh-CN",
                "unavailable",
                False,
                None,
            )
            write_json_atomic(profile_path, profile, overwrite=True)
            raw_md = Path(profile["sources"][0]["markdown_path"])
            raw_md.parent.mkdir(parents=True, exist_ok=True)
            raw_md.write_text(q_md.read_text(encoding="utf-8"), encoding="utf-8")
            adapter = _minimal_adapter(profile_path)
            adapter["knowledge"] = {"enabled": True}
            adapter["content"]["max_compacted_files_allowed"] = 1
            adapter_path = Path(profile["format"]["adapter"])
            write_json_atomic(adapter_path, adapter, overwrite=True)

            note_path = graph / "sec1.md"
            note_path.parent.mkdir(parents=True, exist_ok=True)
            note_path.write_text("# 第一节\n", encoding="utf-8")
            cov_path = staging / "hierarchy-coverage-manifest.json"
            write_json_atomic(
                cov_path,
                {
                    "schema_version": 1,
                    "status": "passed",
                    "source_markdown": str(q_md),
                    "line_count": 2,
                    "owned_line_count": 2,
                    "line_owners": ["sec1", "sec1"],
                    "notes": [{"key": "sec1", "path": str(note_path)}],
                },
                overwrite=True,
            )
            cm_path = staging / "question-type-manifest.json"
            write_json_atomic(
                cm_path,
                {
                    "schema_version": 1,
                    "status": "passed",
                    "functional_nodes": [],
                    "questions": [],
                    "compacted_files": [
                        {"id": "q1", "compacted_path": str(graph / "_compact" / "a.md")},
                        {"id": "q2", "compacted_path": str(graph / "_compact" / "b.md")},
                    ],
                },
                overwrite=True,
            )
            report = audit_graph(profile_path, cov_path, cm_path, None, None)
            self.assertEqual(report["compacted_file_count"], 2)
            self.assertTrue(any(e.get("kind") == "compacted-file-overflow" for e in report["errors"]))
            self.assertTrue(any(w.get("kind") == "knowledge-atoms-missing" for w in report["warnings"]))


if __name__ == "__main__":
    unittest.main()
