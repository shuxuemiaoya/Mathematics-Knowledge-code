"""Tests for cooperative workbook ingestion in book-llmwiki-chunks-agent."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

CHUNKS_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(CHUNKS_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(CHUNKS_SCRIPTS))

from cooperative_ingest import run_cooperative_ingest


class TestCooperativeIngest(unittest.TestCase):
    def test_cooperative_ingest_materializes_atoms_rewrites_hub_and_forbids_canvas(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vault = root / "vault"
            staging = root / "staging"
            graph_root = vault / "workbook"
            sec_note = graph_root / "01_ch6" / "6_1.md"
            sec_note.parent.mkdir(parents=True, exist_ok=True)
            sec_note.write_text(
                "# 6.1 平面向量的概念\n\n## 知识点\n\n旧版混排散文本\n\n![[workbook/01_ch6/01_典例详解.md]]\n",
                encoding="utf-8",
            )
            staging.mkdir(parents=True, exist_ok=True)
            (staging / "hierarchy-manifest.json").write_text(
                json.dumps({
                    "entries": [
                        {"key": "toc-6-1", "title": "6.1 平面向量的概念", "structural_only": False, "output": "01_ch6/6_1.md"}
                    ]
                }),
                encoding="utf-8",
            )
            profile = staging / "question-type-profile.json"
            profile.write_text(
                json.dumps({
                    "schema_version": 1,
                    "title": "测试教辅",
                    "paths": {
                        "vault_root": str(vault),
                        "graph_root": str(graph_root),
                        "staging_root": str(staging),
                    },
                }),
                encoding="utf-8",
            )
            handoff_path = staging / "qtg-to-chunks-handoff.json"
            handoff_path.write_text(
                json.dumps({
                    "schema_version": "qtg-cooperative-handoff/v1",
                    "collaboration_mode": "cooperative",
                    "book_title": "测试教辅",
                    "profile_path": str(profile),
                    "vault_root": str(vault),
                    "graph_root": str(graph_root),
                    "staging_root": str(staging),
                    "canvas_allowed": False,
                    "sections": [
                        {
                            "key": "toc-6-1",
                            "title": "6.1 平面向量的概念",
                            "header_markdown": "## 图解课标要点\n\n1. 理解向量概念。",
                            "left_markdown": "## 知识点 1 向量的实际背景与概念\n\n既有大小又有方向的量叫做向量。\n\n规定：零向量与任意向量平行。",
                            "right_markdown": "## 想一想 问题质疑\n\n问题 1: 质量是向量吗？\n\n提示 ▶ 不是。",
                            "question_anchors": [
                                {"question_id": "toc-6-1:question:1-1:10", "number": "1-1", "question_kind": "worked-example", "output": str(graph_root / "Q00000001.md")}
                            ],
                        }
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            res = run_cooperative_ingest(handoff_path)
            self.assertFalse(res["canvas_generated"])
            self.assertEqual(res["counts"]["knowledge"], 1)
            self.assertEqual(res["counts"]["convention"], 1)
            self.assertEqual(res["counts"]["problem"], 1)
            self.assertEqual(res["example_bindings_count"], 1)
            self.assertEqual(list(graph_root.rglob("*.canvas")), [])

            rewritten = sec_note.read_text(encoding="utf-8")
            self.assertNotIn("旧版混排散文本", rewritten)
            self.assertIn("![[workbook/knowledge_atoms/知识点/知识点-向量的实际背景与概念.md]]", rewritten)
            self.assertIn("![[workbook/01_ch6/01_典例详解.md]]", rewritten)


if __name__ == "__main__":
    unittest.main()
