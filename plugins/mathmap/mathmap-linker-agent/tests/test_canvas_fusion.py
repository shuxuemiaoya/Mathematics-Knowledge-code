#!/usr/bin/env python3
"""Unit tests for fuse_master_canvas.py (global miaomathmap.canvas fusion & audit)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fuse_master_canvas import audit_master_canvas, fuse_master_canvas, collect_vault_knowledge_points


class TestCanvasFusion(unittest.TestCase):
    def test_parent_knowledge_presented_by_views_is_not_lost_or_counted_as_another_lesson(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._build_two_book_vault(root)
            mm = root / "Mathmap"
            lesson = mm / "知识串联/人教A-必修第一册/第一章 集合/1.1 集合/集合的概念.md"
            lesson.write_text('---\norganizer_role: "lesson-unit"\nknowledge_ids: ["K001", "K002"]\n---\n![](片段.md)\n')
            (lesson.parent / "片段.md").write_text('---\norganizer_role: "source-exposition-view"\nknowledge_id: "K002"\nknowledge_ids: ["K002"]\n---\n教材的原文片段。\n')
            result = collect_vault_knowledge_points(root)
            self.assertEqual(result["lesson_kp_count"], 5)
            fuse_master_canvas(root, apply=True)
            self.assertTrue(audit_master_canvas(root)["gate_passed"])
    def test_physics_draws_only_reviewed_relationships_and_allows_isolated_cards(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._build_two_book_vault(root)
            mm = root / "Mathmap"
            (root / ".mathmap-vault.json").write_text('{"subject":"physics"}')
            invented = {"type": "prerequisite", "from_id": "K003", "to_id": "K004", "evidence": {}}
            reviewed = {"type": "derives", "from_id": "K001", "to_id": "K002", "evidence": {"rationale": "教材证据"}}
            records = mm / ".mathmap-linker/sources"
            records.mkdir()
            (records / "sample.json").write_text(json.dumps(
                {"subject_profile": {"key": "physics"}, "relations": [invented, reviewed]}, ensure_ascii=False))
            fuse_master_canvas(root, apply=True)
            data = json.loads((mm / "canvas/miaophysicsmap.canvas").read_text())
            by_id = {node["id"]: node.get("mathmap_atom_id") for node in data["nodes"]}
            self.assertEqual([(by_id[e["fromNode"]], by_id[e["toNode"]], e["label"]) for e in data["edges"]],
                             [("K001", "K002", "推导")])
            self.assertTrue(audit_master_canvas(root)["gate_passed"])

    def _build_two_book_vault(self, root: Path) -> Path:
        mm = root / "Mathmap"
        for sub in (
            "知识点",
            "知识串联/人教A-必修第一册/第一章 集合/1.1 集合",
            "知识串联/人教A-必修第一册/第五章 三角函数/5.6 变换",
            "知识串联/人教A-必修第二册/第六章 平面向量/6.1 向量",
            "canvas/一层",
            "canvas/二层/人教A-必修第一册",
            "canvas/三层/人教A-必修第一册",
            ".mathmap-linker",
        ):
            (mm / sub).mkdir(parents=True, exist_ok=True)

        kps = [
            ("K001", "知识点-集合的概念.md", "集合的概念"),
            ("K002", "知识点-集合的表示方法.md", "集合的表示方法"),
            ("K003", "知识点-函数y=Asin(ωx+φ)的图象变换.md", "函数y=Asin(ωx+φ)的图象变换"),
            ("K004", "知识点-利用单位圆画正弦函数在[0,2π]上的图象.md", "利用单位圆画正弦函数在[0,2π]上的图象"),
            ("K005", "知识点-平面向量的概念.md", "平面向量的概念"),
            ("K006", "知识点-量词的概念与作用.md", "量词的概念与作用"),
        ]
        for kid, fname, title in kps:
            (mm / "知识点" / fname).write_text(f"---\nid: {kid}\ntitle: {title}\n---\n正文。\n", encoding="utf-8")

        def _md_link(fname: str) -> str:
            return f"![](../../../../知识点/{quote(fname)})"

        (mm / "知识串联/人教A-必修第一册/第一章 集合/1.1 集合/集合的概念.md").write_text(
            f"---\ntitle: 集合的概念\n---\n{_md_link('知识点-集合的概念.md')}\n{_md_link('知识点-集合的表示方法.md')}\n",
            encoding="utf-8",
        )
        (mm / "知识串联/人教A-必修第一册/第五章 三角函数/5.6 变换/图象变换.md").write_text(
            f"---\ntitle: 图象变换\n---\n{_md_link('知识点-函数y=Asin(ωx+φ)的图象变换.md')}\n"
            f"{_md_link('知识点-利用单位圆画正弦函数在[0,2π]上的图象.md')}\n",
            encoding="utf-8",
        )
        (mm / "知识串联/人教A-必修第二册/第六章 平面向量/6.1 向量/向量概念.md").write_text(
            f"---\ntitle: 向量概念\n---\n{_md_link('知识点-平面向量的概念.md')}\n",
            encoding="utf-8",
        )

        # Single-source reference canvases with edges, short alias, and 1 canvas-only foundational KP
        (mm / "canvas/一层/canvas-人教A-必修第一册.canvas").write_text('{"nodes":[],"edges":[]}\n', encoding="utf-8")
        (mm / "canvas/二层/人教A-必修第一册/canvas-集合.canvas").write_text(
            json.dumps(
                {
                    "nodes": [
                        {
                            "id": "l2n1",
                            "type": "text",
                            "text": "[[Mathmap/知识点/知识点-集合的概念|集合含义]]",
                            "x": 0,
                            "y": 0,
                            "width": 160,
                            "height": 56,
                        }
                    ],
                    "edges": [],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (mm / "canvas/三层/人教A-必修第一册/canvas-集合.canvas").write_text(
            json.dumps(
                {
                    "nodes": [
                        {"id": "n1", "type": "text", "text": "[[Mathmap/知识点/知识点-集合的概念]]", "x": 0, "y": 0, "width": 260, "height": 60},
                        {"id": "n2", "type": "text", "text": "[[Mathmap/知识点/知识点-集合的表示方法]]", "x": 400, "y": 0, "width": 260, "height": 60},
                        {"id": "n3", "type": "text", "text": "![[Mathmap/知识点/知识点-量词的概念与作用]]", "x": 0, "y": 200, "width": 260, "height": 60},
                    ],
                    "edges": [
                        {"id": "e1", "fromNode": "n1", "fromSide": "right", "toNode": "n2", "toSide": "left", "label": "刻画表示"}
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        spec = {
            "schema_version": "miaomathmap-fusion-spec/v1",
            "domains": [
                {"id": "sets", "title": "集合与逻辑", "subtitle": "数学语言", "chapter_keywords": ["集合"]},
                {"id": "trig", "title": "三角函数", "subtitle": "周期函数", "chapter_keywords": ["三角函数"]},
                {"id": "vec", "title": "平面向量", "subtitle": "数形桥梁", "chapter_keywords": ["平面向量"]},
            ],
            "cross_domain_edges": [
                {"from_kp": "知识点-集合的概念.md", "to_kp": "知识点-平面向量的概念.md", "label": "数学对象抽象", "color": "4"}
            ],
        }
        (mm / ".mathmap-linker/miaomathmap-fusion-spec.json").write_text(
            json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return root

    def test_fuse_all_kps_including_parens_brackets_edges_and_idempotence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault = self._build_two_book_vault(Path(td))
            dry = fuse_master_canvas(vault, apply=False)
            self.assertEqual(dry["status"], "dry_run")
            # Strictly 知识串联/ KPs only (5 KPs; canvas-only KP K006 is excluded by default)
            self.assertEqual(dry["kp_total"], 5)
            self.assertEqual(dry["lesson_kp_count"], 5)
            self.assertEqual(dry["canvas_only_kps"], [])

            res = fuse_master_canvas(vault, apply=True)
            self.assertTrue(res["applied"])
            master = vault / "Mathmap/canvas/miaomathmap.canvas"
            self.assertTrue(master.is_file())
            data = json.loads(master.read_text(encoding="utf-8"))

            # Nested groups present; short alias from L2 preserved; canvas-only KP excluded
            self.assertTrue(any(n.get("type") == "group" for n in data["nodes"]))
            texts = [n.get("text", "") for n in data["nodes"]]
            self.assertTrue(any("|集合含义]]" in t for t in texts))
            self.assertTrue(any("函数y=Asin(ωx+φ)" in t for t in texts))
            self.assertTrue(any("[0,2π]" in t for t in texts))
            self.assertFalse(any("量词的概念与作用" in t for t in texts))
            edge_labels = {e.get("label", "") for e in data["edges"]}
            self.assertIn("刻画表示", edge_labels)
            self.assertIn("数学对象抽象", edge_labels)

            # Audit passes 100% with 0 isolated KPs and 0 non-lesson KPs
            audit = audit_master_canvas(vault)
            self.assertTrue(audit["gate_passed"], audit)
            self.assertEqual(audit["kp_expected"], 5)
            self.assertEqual(audit["kp_covered"], 5)
            self.assertEqual(audit["isolated_kps"], 0)
            self.assertEqual(audit["coverage_ratio"], 1.0)

            # Strictly idempotent repeat dry-run
            repeat = fuse_master_canvas(vault, apply=False)
            self.assertEqual(repeat["status"], "no_changes")

    def test_incremental_fusion_preserves_manual_positions_and_audit_catches_defects(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault = self._build_two_book_vault(Path(td))
            fuse_master_canvas(vault, apply=True)
            master = vault / "Mathmap/canvas/miaomathmap.canvas"
            data = json.loads(master.read_text(encoding="utf-8"))

            # User drags first KP node manually
            kp_node = next(n for n in data["nodes"] if "知识点-集合的概念" in n.get("text", ""))
            kp_node["x"] = -777
            kp_node["y"] = 888
            kp_id = kp_node["id"]
            master.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            # New book adds a brand new KP in 知识串联
            mm = vault / "Mathmap"
            (mm / "知识点/知识点-复数的概念.md").write_text("---\nid: K007\ntitle: 复数的概念\n---\n复数。\n", encoding="utf-8")
            (mm / "知识串联/人教A-必修第二册/第七章 复数/7.1 复数").mkdir(parents=True, exist_ok=True)
            (mm / "知识串联/人教A-必修第二册/第七章 复数/7.1 复数/复数概念.md").write_text(
                "---\ntitle: 复数概念\n---\n![](../../../../知识点/知识点-复数的概念.md)\n",
                encoding="utf-8",
            )

            # Before incremental fuse, audit flags missing KP
            pre_audit = audit_master_canvas(vault)
            self.assertFalse(pre_audit["gate_passed"])
            self.assertTrue(any(i["code"] == "missing_knowledge_points" for i in pre_audit["issues"]))

            # Incremental fuse adds only the new KP while preserving dragged node exact position
            inc = fuse_master_canvas(vault, apply=True)
            self.assertTrue(inc["applied"])
            data2 = json.loads(master.read_text(encoding="utf-8"))
            same_kp = next(n for n in data2["nodes"] if n["id"] == kp_id)
            self.assertEqual((same_kp["x"], same_kp["y"]), (-777, 888))

            post_audit = audit_master_canvas(vault)
            self.assertTrue(post_audit["gate_passed"], post_audit)
            self.assertEqual(post_audit["kp_covered"], 6)

            # Injecting a non-知识串联 KP onto miaomathmap.canvas MUST fail audit
            data2["nodes"].append(
                {
                    "id": "rogue-non-lesson-kp",
                    "type": "text",
                    "text": "[[Mathmap/知识点/知识点-量词的概念与作用|量词]]",
                    "x": -9999,
                    "y": -9999,
                    "width": 240,
                    "height": 60,
                }
            )
            master.write_text(json.dumps(data2, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            bad_audit = audit_master_canvas(vault)
            self.assertFalse(bad_audit["gate_passed"])
            self.assertTrue(any(i["code"] == "non_lesson_kp_forbidden" for i in bad_audit["issues"]))

    def test_knowledge_graph_explanatory_dir_and_spec_normalization(self) -> None:
        from fuse_master_canvas import _normalize_fusion_spec_kp_paths

        norm = _normalize_fusion_spec_kp_paths(
            {
                "logic_edges": [
                    {
                        "from_kp": "知识点/知识点-甲.md",
                        "to_kp": "讲解性知识点/知识点-乙.md",
                        "bindings": [{"path": "知识点/知识点-甲.md"}],
                    }
                ]
            },
            "讲解性知识点",
        )
        edge = norm["logic_edges"][0]
        self.assertEqual(edge["from_kp"], "讲解性知识点/知识点-甲.md")
        self.assertEqual(edge["to_kp"], "讲解性知识点/知识点-乙.md")
        self.assertEqual(edge["bindings"][0]["path"], "讲解性知识点/知识点-甲.md")

        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            kg = vault / "KnowledgeGraph"
            (kg / "讲解性知识点").mkdir(parents=True)
            (kg / "知识串联/人教A/第一章").mkdir(parents=True)
            (kg / "canvas").mkdir(parents=True)
            (kg / "讲解性知识点/知识点-甲.md").write_text(
                '---\nid: "K1"\ntitle: "甲"\n---\n正文甲。\n', encoding="utf-8"
            )
            (kg / "讲解性知识点/知识点-乙.md").write_text(
                '---\nid: "K2"\ntitle: "乙"\n---\n正文乙。\n', encoding="utf-8"
            )
            (kg / "知识串联/人教A/第一章/课时.md").write_text(
                '---\norganizer_role: "lesson-unit"\nknowledge_ids: ["K1", "K2"]\n---\n'
                "![](../../../讲解性知识点/知识点-甲.md)\n"
                "![](../../../讲解性知识点/知识点-乙.md)\n",
                encoding="utf-8",
            )
            collected = collect_vault_knowledge_points(vault, output_dir="KnowledgeGraph")
            self.assertEqual(
                set(collected["kps"].keys()),
                {"讲解性知识点/知识点-甲.md", "讲解性知识点/知识点-乙.md"},
            )
            spec_file = kg / "fusion-spec.json"
            spec_file.write_text(
                json.dumps(
                    {
                        "disciplines": [
                            {
                                "id": "d1",
                                "label": "代数",
                                "topics": [{"id": "t1", "label": "第一章", "kps": ["知识点/知识点-甲.md", "讲解性知识点/知识点-乙.md"]}],
                            }
                        ],
                        "logic_edges": [
                            {"from_kp": "知识点/知识点-甲.md", "to_kp": "讲解性知识点/知识点-乙.md", "label": "推导"}
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            res = fuse_master_canvas(vault, output_dir="KnowledgeGraph", fusion_spec_path=spec_file, apply=True)
            self.assertTrue(res["applied"])
            aud = audit_master_canvas(vault, output_dir="KnowledgeGraph")
            self.assertTrue(aud["gate_passed"], aud)
            self.assertEqual(aud["lesson_covered"], 1)


if __name__ == "__main__":
    unittest.main()
