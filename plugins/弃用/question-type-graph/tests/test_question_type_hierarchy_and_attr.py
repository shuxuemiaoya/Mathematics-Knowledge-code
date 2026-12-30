"""Regression tests for catalogue+question-type hierarchy splitting and mandatory `所属题型` metadata."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from question_type_graph.audit import audit_graph
from question_type_graph.common import sha256_file, write_json_atomic
from question_type_graph.content import apply_content, normalize_question_type_label, plan_content
from question_type_graph.handoff import write_question_type_inventory
from question_type_graph.hierarchy import apply_hierarchy, plan_hierarchy


class TestQuestionTypeHierarchyAndAttr(unittest.TestCase):
    def test_normalize_question_type_label(self) -> None:
        self.assertEqual(normalize_question_type_label("## 题型一 } 集合的判断"), "集合的判断")
        self.assertEqual(normalize_question_type_label("## 题型四 互异性在求参中的应用易错题型"), "互异性在求参中的应用")
        self.assertEqual(normalize_question_type_label("## 考向二} 动点问题"), "动点问题")

    def test_type_split_non_type_single_band_and_mandatory_attr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            staging = root / "staging"
            graph_root = vault / "高中/解题觉醒/必修1"
            staging.mkdir(parents=True)
            graph_root.mkdir(parents=True)

            q_md = staging / "questions.md"
            q_md.write_text(
                "# 第一章 集合\n"
                "## 1.1 集合的概念\n"
                "## 题型觉醒\n"
                "## 题型一 } 集合的判断\n"
                "1 下列对象能构成集合的是（ ）。\n"
                "A. 所有的好人 B. 小于5的自然数 C. 高个子同学 D. 很大的数\n"
                "## 题型二 } 集合的表示方法\n"
                "2 用列举法表示方程 $x^2-1=0$ 的解集为 ____。\n"
                "## 能力觉醒\n"
                "1 若 $1 \\in \\{a, a^2\\}$，则 $a = $ ____。\n",
                encoding="utf-8",
            )
            a_md = staging / "answers.md"
            a_md.write_text("# 答案\n", encoding="utf-8")

            profile_path = staging / "profile.json"
            profile = {
                "schema_version": 1,
                "profile_id": "test-qtype-hierarchy",
                "title": "Test",
                "source_format": "exercise-bank",
                "paths": {
                    "vault_root": str(vault),
                    "graph_root": str(graph_root),
                    "staging_root": str(staging),
                    "question_id_registry": str(staging / "qid-reg.json"),
                },
                "sources": [
                    {
                        "role": "questions",
                        "kind": "markdown",
                        "path": str(q_md),
                        "markdown_path": str(q_md),
                        "sha256": sha256_file(q_md),
                    },
                    {
                        "role": "answers",
                        "kind": "markdown",
                        "path": str(a_md),
                        "markdown_path": str(a_md),
                        "sha256": sha256_file(a_md),
                    },
                ],
                "answers": {"mode": "unavailable"},
            }
            write_json_atomic(profile_path, profile, overwrite=True)

            adapter_path = staging / "adapter.json"
            profile["format"] = {"adapter": str(adapter_path)}
            write_json_atomic(profile_path, profile, overwrite=True)
            adapter = {
                "schema_version": 1,
                "status": "passed",
                "reviewer_confirmed": True,
                "output_policy": {"generate_index": True, "generate_canvas": False},
                "profile": str(profile_path),
                "hierarchy": {
                    "source_role": "questions",
                    "root_output": "index.md",
                    "question_ownership_policy": "non-structural",
                    "no_toc_authority": {
                        "status": "passed",
                        "reviewer_confirmed": True,
                        "reason": "test",
                    },
                    "entries": [
                        {
                            "key": "ch-1",
                            "title": "01_第一章_集合",
                            "level": 1,
                            "structural_only": True,
                            "output": "01_第一章_集合/01_第一章_集合.md",
                            "body_anchor": {"kind": "reviewed-boundary", "start_line": 1, "evidence": "ch1", "reviewer_confirmed": True},
                        },
                        {
                            "key": "sec-1-1",
                            "title": "1_1_集合的概念",
                            "level": 2,
                            "structural_only": True,
                            "output": "01_第一章_集合/1_1_集合的概念/1_1_集合的概念.md",
                            "body_anchor": {"kind": "reviewed-boundary", "start_line": 2, "evidence": "sec1", "reviewer_confirmed": True},
                        },
                        {
                            "key": "band-tx",
                            "title": "题型觉醒",
                            "level": 3,
                            "structural_only": True,
                            "output": "01_第一章_集合/1_1_集合的概念/题型觉醒/题型觉醒.md",
                            "body_anchor": {"kind": "reviewed-boundary", "start_line": 3, "evidence": "tx", "reviewer_confirmed": True},
                        },
                        {
                            "key": "qt-1",
                            "title": "题型一 集合的判断",
                            "question_type": "集合的判断",
                            "question_type_provenance": "source",
                            "level": 4,
                            "output": "01_第一章_集合/1_1_集合的概念/题型觉醒/题型一_集合的判断/题型一_集合的判断.md",
                            "body_anchor": {"kind": "reviewed-boundary", "start_line": 4, "evidence": "qt1", "reviewer_confirmed": True},
                            "emit_title": True,
                        },
                        {
                            "key": "qt-2",
                            "title": "题型二 集合的表示方法",
                            "question_type": "集合的表示方法",
                            "question_type_provenance": "source",
                            "level": 4,
                            "output": "01_第一章_集合/1_1_集合的概念/题型觉醒/题型二_集合的表示方法/题型二_集合的表示方法.md",
                            "body_anchor": {"kind": "reviewed-boundary", "start_line": 7, "evidence": "qt2", "reviewer_confirmed": True},
                            "emit_title": True,
                        },
                        {
                            "key": "band-nl",
                            "title": "能力觉醒",
                            "level": 3,
                            "output": "01_第一章_集合/1_1_集合的概念/能力觉醒/能力觉醒.md",
                            "body_anchor": {"kind": "reviewed-boundary", "start_line": 9, "evidence": "nl", "reviewer_confirmed": True},
                            "emit_title": True,
                        },
                    ],
                },
                "content": {
                    "unknown_label_policy": "retain",
                    "question_folder": "questions",
                    "roles": [],
                    "require_question_type": True,
                    "question_patterns": [r"^(?P<number>\d+)\s+"],
                    "question_kind_rules": [
                        {
                            "kind": "practice",
                            "pattern": r"^(?P<number>\d+)\s+",
                            "answer_handling": "unavailable",
                            "sequence_policy": "none",
                        }
                    ],
                    "reviewed_question_types": {
                        "band-nl:1": {
                            "所属题型": "互异性在求参中的应用",
                            "source": "llm-inferred",
                            "reason": "由元素1属于含参数集合利用互异性求a",
                        }
                    },
                },
            }
            write_json_atomic(adapter_path, adapter, overwrite=True)

            h_manifest = plan_hierarchy(profile_path, adapter_path)
            self.assertEqual(h_manifest["status"], "passed", h_manifest.get("review_items"))
            h_path = staging / "hierarchy-manifest.json"
            write_json_atomic(h_path, h_manifest, overwrite=True)
            cov = apply_hierarchy(profile_path, adapter_path, h_path, overwrite=True)
            cov_path = staging / "hierarchy-coverage-manifest.json"
            write_json_atomic(cov_path, cov, overwrite=True)

            c_manifest = plan_content(profile_path, adapter_path, cov_path)
            self.assertEqual(c_manifest["status"], "passed", c_manifest.get("review_items"))
            c_path = staging / "content-manifest.json"
            write_json_atomic(c_path, c_manifest, overwrite=True)
            apply_content(profile_path, adapter_path, c_path, overwrite=True)

            # Verify independent leaf folders and 所属题型 frontmatter
            qt1_q = list((graph_root / "01_第一章_集合/1_1_集合的概念/题型觉醒/题型一_集合的判断/questions").glob("Q*.md"))
            qt2_q = list((graph_root / "01_第一章_集合/1_1_集合的概念/题型觉醒/题型二_集合的表示方法/questions").glob("Q*.md"))
            nl_q = list((graph_root / "01_第一章_集合/1_1_集合的概念/能力觉醒/questions").glob("Q*.md"))
            self.assertEqual(len(qt1_q), 1)
            self.assertEqual(len(qt2_q), 1)
            self.assertEqual(len(nl_q), 1)
            self.assertIn('所属题型: "集合的判断"', qt1_q[0].read_text(encoding="utf-8"))
            self.assertIn('所属题型: "集合的表示方法"', qt2_q[0].read_text(encoding="utf-8"))
            self.assertIn('所属题型: "互异性在求参中的应用"', nl_q[0].read_text(encoding="utf-8"))
            # Question 1 must NOT swallow ## 题型二 heading
            self.assertNotIn("题型二", qt1_q[0].read_text(encoding="utf-8"))

            audit = audit_graph(profile_path, cov_path, c_path, None, None)
            self.assertEqual(audit["status"], "passed", audit.get("errors"))

            # Verify root 题型清单.md generation & audit compatibility
            inv_data, inv_path = write_question_type_inventory(profile_path, cov_path, c_path)
            self.assertTrue(inv_path.is_file())
            self.assertEqual(inv_data["unique_question_type_count"], 3)
            self.assertEqual(inv_data["leaf_organizer_count"], 3)
            inv_text = inv_path.read_text(encoding="utf-8")
            self.assertIn("集合的判断", inv_text)
            self.assertIn("互异性在求参中的应用", inv_text)
            audit_with_inv = audit_graph(profile_path, cov_path, c_path, None, None)
            self.assertEqual(audit_with_inv["status"], "passed", audit_with_inv.get("errors"))

            # Verify audit blocks if require_question_type is enabled and a question misses 所属题型
            del adapter["content"]["reviewed_question_types"]["band-nl:1"]
            write_json_atomic(adapter_path, adapter, overwrite=True)
            c2 = plan_content(profile_path, adapter_path, cov_path)
            write_json_atomic(c_path, c2, overwrite=True)
            apply_content(profile_path, adapter_path, c_path, overwrite=True)
            audit_bad = audit_graph(profile_path, cov_path, c_path, None, None)
            self.assertEqual(audit_bad["status"], "failed")
            self.assertTrue(any(e["kind"] == "missing-question-type" for e in audit_bad["errors"]))
