#!/usr/bin/env python3
"""Unit tests for the 4D multi-table scripts/knowledge_catalog.py generator."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ORCH_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(ORCH_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(ORCH_SCRIPTS))

from knowledge_catalog import sync_catalog


class TestKnowledgeCatalog(unittest.TestCase):
    def test_root_catalogs_follow_series_tables_and_keep_pending_separate(self):
        from urllib.parse import quote
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            (vault / ".kg-vault.json").write_text(json.dumps(
                {"content_directory": "KnowledgeGraph", "direct_summaries_only": True}))
            root = vault / "KnowledgeGraph"
            k = "讲解性知识点/知识点-集合.md"
            s = "总结性知识点/总结-集合.md"
            wait = "总结性知识点/总结-待补.md"
            unit = "知识串联/教材/集合.md"
            view = "知识串联/教材/片段.md"
            records = {
                k: 'id: "K1"\ntitle: "集合"\nkind: "knowledge"\nknowledge_number: 1',
                s: f'id: "S1"\ntitle: "集合"\nsummarizes: ["[[KnowledgeGraph/{k}]]"]',
                wait: 'id: "S2"\ntitle: "待补"\nlink_status: "pending"',
                unit: 'id: "U1"\ntitle: "集合单元"\nknowledge_ids: ["K1"]',
                view: 'id: "V1"\norganizer_role: "source-exposition-view"\nknowledge_ids: ["K1"]',
                "问题袋/思考.md": f'id: "P1"\n被引用: ["[[KnowledgeGraph/{unit}]]"]',
                "小提示/提示.md": f'id: "T1"\n来源知识点: ["[[{s}]]"]',
            }
            for rel, data in records.items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text("---\n" + data + "\n---\n", encoding="utf-8")
            sync_catalog(vault)
            summary = (root / "总结性知识清单.md").read_text()
            held, active = summary.split("## 已关联讲解")
            self.assertIn(quote(wait), held)
            self.assertNotIn(quote(k), held)
            self.assertNotIn(quote(unit), held)
            self.assertNotIn(quote(wait), active)
            explanation = (root / "讲解性知识清单.md").read_text()
            for page in (active, explanation):
                for rel in (s, k, unit):
                    self.assertIn(quote(rel), page)
                self.assertNotIn(quote(view), page)
                self.assertIn("表2·1", page)
            self.assertNotIn(quote(wait), explanation)
            self.assertIn(quote(s), (root / "小提示清单.md").read_text())
            self.assertIn(quote(unit), (root / "问题袋清单.md").read_text())
            self.assertFalse(sync_catalog(vault, dry_run=True)["changed"])

    def test_checklist_map_coverage_and_readable_links(self):
        from knowledge_catalog import build_full_vault_inventory
        from urllib.parse import quote
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            (vault / ".kg-vault.json").write_text(json.dumps(
                {"content_directory": "KnowledgeGraph", "direct_summaries_only": True}))
            kg = vault / "KnowledgeGraph"
            target = "总结性知识点/总结-统计.md"
            overview = "知识图谱/知识图谱-统计.md"
            for rel, props in [
                (target, 'id: "S1"\nkind: "summary_knowledge"\ntitle: "统计"'),
                (overview, 'id: "G1"\ntitle: "全章"\n覆盖知识点: ["[[' + target + ']]"]'),
            ]:
                (kg / rel).parent.mkdir(parents=True)
                (kg / rel).write_text('---\n' + props + '\n来源: ["清单"]\n---\n', encoding="utf-8")
            files, _ = build_full_vault_inventory(vault, output_dir="KnowledgeGraph")
            inv = next(json.loads(v) for k, v in files.items() if k.endswith("/vault-inventory.json"))
            item = next(r for r in inv["items"] if r["rel_path"] == overview)
            self.assertEqual(item["hosts"], ["[[" + target + "]]"])
            self.assertIn("[统计](../" + quote(target) + ")", files["清单/认知与方法清单.md"])

    def test_direct_catalog_keeps_book_order_gaps_and_unit_links(self):
        from knowledge_catalog import _md_link, _summary_policy
        from urllib.parse import quote
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            book = "组织层/总书.md"
            unit = "知识串联/统计/小结（学习单元）.md"
            first, second = "总结性知识点/乙.md", "总结性知识点/甲.md"
            target = "讲解性知识点/统计.md"
            (root / book).parent.mkdir()
            (root / book).write_text(
                f"## 第一章\n![](../{quote(first)})\n## 第二章\n![](../{quote(second)})\n",
                encoding="utf-8")
            items = [
                dict(category="组织层", kind="book_index", rel_path=book),
                dict(category="总结性知识点", rel_path=second, title="待补", targets=[], sources=[]),
                dict(category="总结性知识点", rel_path=first, title="总结[统计]",
                     targets=[f"[[KnowledgeGraph/{target}]]"]),
                dict(category="讲解性知识点", rel_path=target, title="统计", series_links=[unit]),
            ]
            outputs = {}
            _summary_policy.summary_catalogs(outputs, items, "KnowledgeGraph", _md_link, root)
            direct = outputs["清单/总结性知识点与缺口清单.md"]
            pending = outputs["清单/待补讲解性知识点的总结卡.md"]
            self.assertIn(r"| 1 | [总结\[统计\]]", direct)
            self.assertIn(quote(unit), direct)
            self.assertNotIn(quote(second), direct)
            self.assertIn("| 2 | [待补]", pending)
            self.assertIn("第二章", pending)
            self.assertNotIn(quote(target), pending)
            again = {}
            _summary_policy.summary_catalogs(again, items[::-1], "KnowledgeGraph", _md_link, root)
            self.assertEqual(outputs, again)

    def test_source_views_and_retained_legacy_notes_are_not_extra_teaching_units(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            mm = vault / "Mathmap"
            series = mm / "知识串联/测试体系"
            series.mkdir(parents=True)
            for name, role in [("正式课时", "lesson-unit"), ("保留旧页", "lesson-unit"),
                               ("教学片段", "source-exposition-view")]:
                (series / (name + ".md")).write_text(
                    '---\nsource_id: "source-a"\norganizer_role: "' + role +
                    '"\nknowledge_id: "K1"\ntitle: "' + name + '"\n---\n', encoding="utf-8")
            sources = mm / ".mathmap-linker/sources"
            sources.mkdir(parents=True)
            (sources / "source-a.json").write_text(json.dumps({
                "source_id": "source-a", "source_format": "book-chunks-v2",
                "active_lessons": [{"path": "Mathmap/知识串联/测试体系/正式课时.md"}],
            }, ensure_ascii=False), encoding="utf-8")
            result = sync_catalog(vault)
            text = (mm / "知识点清单.md").read_text(encoding="utf-8")
            self.assertEqual(result["summary"]["total_units"], 1)
            self.assertIn("正式课时", text)
            self.assertNotIn("保留旧页", text)
            self.assertNotIn("教学片段", text)
            self.assertTrue((series / "保留旧页.md").is_file())
            self.assertFalse(sync_catalog(vault)["changed"])

    def test_catalog_lists_knowledge_series_only_and_preserves_org_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            mm = vault / "Mathmap"
            (mm / "知识点").mkdir(parents=True)
            (mm / "概念或公式/概念").mkdir(parents=True)
            (mm / "组织层").mkdir(parents=True)
            (mm / "题型/按章节分类/人教A-必修第一册/第一章").mkdir(parents=True)
            (mm / "知识串联/人教A-必修第一册/第一章/1.1 集合").mkdir(parents=True)
            (mm / "canvas/四层/人教A-必修第一册").mkdir(parents=True)

            # Atom-layer notes that MUST NOT appear as catalog items
            (mm / "知识点/知识点-只属于原子层.md").write_text("---\nid: K1\n---\n正文\n", encoding="utf-8")
            (mm / "概念或公式/概念/概念-原子概念.md").write_text("---\nid: C1\n---\n定义\n", encoding="utf-8")

            # Two lessons where alphabetical order differs from textbook order
            (mm / "知识串联/人教A-必修第一册/第一章/1.1 集合/集合的表示方法.md").write_text(
                '---\n'
                'id: "book:lesson-1.1.2:unit"\n'
                'organizer_role: "lesson-unit"\n'
                'source: "测试教材"\n'
                'source_organizer_key: "lesson-1.1.2"\n'
                'knowledge_id: "K2"\n'
                'knowledge_ids: ["K2"]\n'
                'title: "集合的表示方法"\n'
                'learning_objective: "掌握列举法与描述法。"\n'
                '相关练习组织: ["[[Mathmap/题型/按章节分类/人教A-必修第一册/第一章/集合的表示方法练习.md]]"]\n'
                'canvas: ["[[Mathmap/canvas/四层/人教A-必修第一册/canvas-集合的表示方法.canvas]]"]\n'
                '---\n',
                encoding="utf-8",
            )
            (mm / "知识串联/人教A-必修第一册/第一章/1.1 集合/集合的含义.md").write_text(
                '---\n'
                'id: "book:lesson-1.1.1:unit"\n'
                'organizer_role: "lesson-unit"\n'
                'source: "测试教材"\n'
                'source_organizer_key: "lesson-1.1.1"\n'
                'knowledge_id: "K1"\n'
                'title: "集合的含义"\n'
                'learning_objective: "理解元素与集合。"\n'
                '---\n',
                encoding="utf-8",
            )
            (mm / "题型/按章节分类/人教A-必修第一册/第一章/集合的表示方法练习.md").write_text(
                "# 练习\n", encoding="utf-8"
            )
            (mm / "canvas/四层/人教A-必修第一册/canvas-集合的表示方法.canvas").write_text(
                json.dumps({"nodes": [], "edges": []}), encoding="utf-8"
            )
            (mm / "组织层/人教A-必修第一册.md").write_text(
                "# 测试教材\n\n## 第一章\n\n### 1.1 集合\n\n"
                "- [集合的含义](../知识串联/人教A-必修第一册/第一章/1.1%20集合/集合的含义.md)\n"
                "- [集合的表示方法](../知识串联/人教A-必修第一册/第一章/1.1%20集合/集合的表示方法.md)\n",
                encoding="utf-8",
            )

            res = sync_catalog(vault)
            self.assertEqual(res["status"], "updated")
            self.assertEqual(res["summary"]["total_units"], 2)
            self.assertEqual(res["summary"]["table_count"], 4)

            text = (mm / "知识点清单.md").read_text(encoding="utf-8")
            self.assertIn("[[Mathmap/知识串联/人教A-必修第一册/第一章/1.1 集合/集合的含义.md]]", text)
            self.assertIn("[[Mathmap/知识串联/人教A-必修第一册/第一章/1.1 集合/集合的表示方法.md]]", text)
            self.assertNotIn("知识点-只属于原子层", text)
            self.assertNotIn("概念-原子概念", text)
            self.assertLess(text.index("集合的含义"), text.index("集合的表示方法"))

            # Idempotent re-run
            rep = sync_catalog(vault)
            self.assertEqual(rep["status"], "up_to_date")
            self.assertFalse(rep["changed"])

    def test_four_dim_five_tables_no_chapter_grouping_and_lossless_relations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            mm = vault / "Mathmap"
            (mm / ".mathmap-linker").mkdir(parents=True)
            (mm / "知识点").mkdir(parents=True)
            (mm / "组织层").mkdir(parents=True)
            (mm / "题型/按章节分类/书A/第一章 集合").mkdir(parents=True)
            (mm / "题型/按题型分类/集合综合/来源说明/某教辅").mkdir(parents=True)
            (mm / "知识串联/书A/第一章 集合/1.1 集合").mkdir(parents=True)
            (mm / "知识串联/书B/第一章 集合/1.1 集合").mkdir(parents=True)
            (mm / "canvas/三层/书A").mkdir(parents=True)
            (mm / "canvas/四层/书A").mkdir(parents=True)

            # Atomic file must never be linked or listed
            (mm / "知识点/知识点-禁止列出.md").write_text("---\nid: K105\n---\n正文\n", encoding="utf-8")

            # Ledger numbering
            (mm / ".mathmap-linker/knowledge-number-ledger.json").write_text(
                json.dumps(
                    {
                        "assignments": {
                            "K101": {"number": 1, "status": "active"},
                            "K102": {"number": 2, "status": "active"},
                            "K103": {"number": 3, "status": "active"},
                            "K104": {"number": 4, "status": "active"},
                            "K105": {"number": 5, "status": "active"},
                            "K106": {"number": 6, "status": "active"},
                            "K107": {"number": 7, "status": "active"},
                        }
                    }
                ),
                encoding="utf-8",
            )

            # Lesson with 5 KIDs + direct + scope exercise + topic exercise
            (mm / "知识串联/书A/第一章 集合/1.1 集合/集合概念.md").write_text(
                '---\n'
                'id: "bookA:lesson-1.1.1:unit"\n'
                'organizer_role: "lesson-unit"\n'
                'source: "教材A"\n'
                'source_organizer_key: "lesson-1.1.1"\n'
                'knowledge_id: "K101"\n'
                'knowledge_ids: ["K101", "K102", "K103", "K104", "K105"]\n'
                'title: "集合概念"\n'
                'learning_objective: "理解集合概念与性质。"\n'
                '相关练习组织: ["[[Mathmap/题型/按章节分类/书A/第一章 集合/集合概念练习.md]]"]\n'
                '相关练习组织（范围关联）: ["[[Mathmap/题型/按章节分类/书A/第一章 集合/习题1.1.md]]"]\n'
                '被题型引用: ["[[Mathmap/题型/按题型分类/集合综合/元素与集合专题.md]]"]\n'
                'canvas: ["[[Mathmap/canvas/四层/书A/canvas-集合概念.canvas]]"]\n'
                '---\n',
                encoding="utf-8",
            )
            # Modeling lesson + Reading extension + Summary unit
            (mm / "知识串联/书A/第一章 集合/数学建模活动（学习单元）.md").write_text(
                '---\n'
                'id: "bookA:lesson-modeling-1:unit"\n'
                'organizer_role: "lesson-unit"\n'
                'source: "教材A"\n'
                'source_organizer_key: "lesson-modeling-1"\n'
                'knowledge_id: "K106"\n'
                'knowledge_ids: ["K106"]\n'
                'title: "数学建模实例"\n'
                'learning_objective: "体验函数建模全过程。"\n'
                '---\n',
                encoding="utf-8",
            )
            (mm / "知识串联/书A/第一章 集合/阅读与思考 集合基数（学习单元）.md").write_text(
                '---\n'
                'id: "bookA:ext-1-card:unit"\n'
                'organizer_role: "lesson-unit"\n'
                'source: "教材A"\n'
                'source_organizer_key: "ext-1-card"\n'
                'knowledge_id: "K107"\n'
                'knowledge_ids: ["K107"]\n'
                'title: "阅读与思考 集合基数"\n'
                'learning_objective: "了解有限集基数。"\n'
                'canvas: ["[[Mathmap/canvas/三层/书A/canvas-阅读与思考 集合基数.canvas]]"]\n'
                '---\n',
                encoding="utf-8",
            )
            (mm / "知识串联/书A/第一章 集合/小结（学习单元）.md").write_text(
                '---\n'
                'id: "bookA:ext-1-summary:unit"\n'
                'organizer_role: "lesson-unit"\n'
                'source: "教材A"\n'
                'source_organizer_key: "ext-1-summary"\n'
                'knowledge_id: "K101"\n'
                'knowledge_ids: ["K101"]\n'
                'title: "小结"\n'
                'learning_objective: "梳理全章知识框架。"\n'
                '---\n',
                encoding="utf-8",
            )
            # Book B shares K102 (M:N cross-system mapping in Table 5)
            (mm / "知识串联/书B/第一章 集合/1.1 集合/集合初识.md").write_text(
                '---\n'
                'id: "bookB:lesson-1.1.1:unit"\n'
                'organizer_role: "lesson-unit"\n'
                'source: "教材B"\n'
                'source_organizer_key: "lesson-1.1.1"\n'
                'knowledge_id: "K102"\n'
                'knowledge_ids: ["K102"]\n'
                'title: "集合初识"\n'
                'learning_objective: "认识集合含义。"\n'
                '---\n',
                encoding="utf-8",
            )

            # Exercise pages across mount statuses
            (mm / "题型/按章节分类/书A/第一章 集合/集合概念练习.md").write_text(
                '---\ntitle: "集合概念练习"\n---\n', encoding="utf-8"
            )
            (mm / "题型/按章节分类/书A/第一章 集合/习题1.1.md").write_text(
                '---\ntitle: "习题1.1"\n---\n', encoding="utf-8"
            )
            (mm / "题型/按章节分类/书A/第一章 集合/复习参考题1.md").write_text(
                '---\ntitle: "复习参考题1"\n---\n', encoding="utf-8"
            )
            (mm / "题型/按题型分类/集合综合/元素与集合专题.md").write_text(
                '---\ntitle: "元素与集合专题"\nsystem_id: "guide-set"\n---\n', encoding="utf-8"
            )
            # Source overview doc under 来源说明 must be excluded from mountable Table 4
            (mm / "题型/按题型分类/集合综合/来源说明/某教辅/来源与整理说明.md").write_text(
                '---\ntitle: "来源与整理说明"\norganizer_role: "source-overview"\n---\n', encoding="utf-8"
            )
            (mm / "canvas/四层/书A/canvas-集合概念.canvas").write_text('{"nodes":[],"edges":[]}', encoding="utf-8")
            (mm / "canvas/三层/书A/canvas-阅读与思考 集合基数.canvas").write_text('{"nodes":[],"edges":[]}', encoding="utf-8")
            (mm / "组织层/书A.md").write_text(
                "# 教材A\n\n## 第一章 集合\n\n### 1.1 集合\n\n"
                "- [集合概念](../知识串联/书A/第一章%20集合/1.1%20集合/集合概念.md)\n"
                "- [数学建模实例](../知识串联/书A/第一章%20集合/数学建模活动（学习单元）.md)\n"
                "- [阅读与思考 集合基数](../知识串联/书A/第一章%20集合/阅读与思考%20集合基数（学习单元）.md)\n"
                "- [小结](../知识串联/书A/第一章%20集合/小结（学习单元）.md)\n",
                encoding="utf-8",
            )

            res = sync_catalog(vault)
            self.assertEqual(res["status"], "updated")
            self.assertEqual(res["summary"]["total_units"], 5)
            self.assertEqual(res["summary"]["lesson_units"], 2)
            self.assertEqual(res["summary"]["modeling_and_ext_units"], 2)
            self.assertEqual(res["summary"]["summary_units"], 1)
            self.assertEqual(res["summary"]["unique_kids"], 7)

            text = (mm / "知识点清单.md").read_text(encoding="utf-8")

            # Must have the 4 知识串联 tables and ZERO 题型/ exercise rows or chapter classification headings
            for h in ("## 表 1：", "## 表 2：", "## 表 3：", "## 表 4："):
                self.assertIn(h, text)
            self.assertNotIn("## 表 5：", text)
            self.assertNotIn("#### 第一章", text)
            self.assertNotIn("##### 1.1", text)
            self.assertNotIn("| 所属章节 |", text)

            # Must never list/link atom files or 题型/ files
            self.assertNotIn("知识点-禁止列出", text)
            for excluded in ("复习参考题1", "元素与集合专题", "习题1.1", "集合概念练习", "来源与整理说明", "%E9%A2%98%E5%9E%8B/"):
                self.assertNotIn(excluded, text)

            # Split into sections to assert table-level separation
            t2_start = text.index("## 表 2：")
            t3_start = text.index("## 表 3：")
            t4_start = text.index("## 表 4：")
            t2 = text[t2_start:t3_start]
            t3 = text[t3_start:t4_start]
            t4 = text[t4_start:]

            # Table 2 holds core lessons only
            self.assertIn("集合概念", t2)
            self.assertIn("集合初识", t2)
            self.assertNotIn("数学建模实例", t2)
            self.assertNotIn("阅读与思考 集合基数", t2)
            self.assertEqual(t2.count("| # | 体系 | 单元代码 |"), 1)

            # Table 3 holds summary, modeling & extension ordered by role: 小结 -> 建模 -> 阅读
            t3_rows = t3[t3.index("\n| 1 |"):]
            self.assertIn("小结", t3_rows)
            self.assertIn("数学建模实例", t3_rows)
            self.assertIn("阅读与思考 集合基数", t3_rows)
            self.assertLess(t3_rows.index("章末小结"), t3_rows.index("数学建模"))
            self.assertLess(t3_rows.index("数学建模"), t3_rows.index("阅读与思考"))

            # Table 4 preserves all 5 KIDs on 集合概念 without truncation + M:N shared K102
            for k in ("K101", "K102", "K103", "K104", "K105", "K106", "K107"):
                self.assertIn(f"`{k}`", t4)
            k102_line = next(line for line in t4.splitlines() if "`K102`" in line)
            self.assertIn("集合概念", k102_line)
            self.assertIn("集合初识", k102_line)
            self.assertIn("K#2", k102_line)

    def test_cross_day_idempotency_and_exact_system_canvas_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            mm = vault / "Mathmap"
            for sys_name in ("人教A-必修一", "人教A-必修一拓展"):
                (mm / f"知识串联/{sys_name}").mkdir(parents=True)
                (mm / f"知识串联/{sys_name}/第1课.md").write_text(
                    f'---\norganizer_role: "lesson-unit"\ntitle: "第1课"\nknowledge_id: "K1"\n---\n',
                    encoding="utf-8",
                )
            (mm / "canvas/一层").mkdir(parents=True)
            (mm / "canvas/一层/canvas-人教A-必修一.canvas").write_text('{"nodes":[],"edges":[]}', encoding="utf-8")
            (mm / "canvas/一层/canvas-人教A-必修一拓展.canvas").write_text('{"nodes":[],"edges":[]}', encoding="utf-8")
            (mm / "canvas/二层/人教A-必修一拓展").mkdir(parents=True)
            (mm / "canvas/二层/人教A-必修一拓展/canvas-章1.canvas").write_text('{"nodes":[],"edges":[]}', encoding="utf-8")
            (mm / "canvas/五层/人教A-必修一").mkdir(parents=True)
            (mm / "canvas/五层/人教A-必修一/canvas-深层.canvas").write_text('{"nodes":[],"edges":[]}', encoding="utf-8")

            sync_catalog(vault)
            text = (mm / "知识点清单.md").read_text(encoding="utf-8")
            # No volatile YYYY-MM-DD wall-clock header that would break cross-day idempotency
            self.assertIn("> **定位与四维模型**：", text)
            # Exact matching: 人教A-必修一 has 2 canvases (L1 + L5), NOT polluted by 人教A-必修一拓展!
            row_base = next(ln for ln in text.splitlines() if ln.startswith("| `人教A-必修一` |"))
            row_ext = next(ln for ln in text.splitlines() if ln.startswith("| `人教A-必修一拓展` |"))
            self.assertTrue(row_base.rstrip().endswith("| 2 |"), row_base)
            self.assertTrue(row_ext.rstrip().endswith("| 2 |"), row_ext)

    def test_full_vault_comparison_inventory_and_knowledgegraph_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            (vault / ".kg-vault.json").write_text(
                json.dumps({"subject": "math", "content_directory": "KnowledgeGraph"}),
                encoding="utf-8",
            )
            kg = vault / "KnowledgeGraph"
            for d in (
                "讲解性知识点/多源讲解",
                "总结性知识点",
                "二次理解",
                "使用方法",
                "知识图谱",
                "题型/按题型分类/函数综合",
                "习题/解析",
                "知识串联/人教A-必修一/第一章",
                ".kg-linker",
            ):
                (kg / d).mkdir(parents=True, exist_ok=True)

            (kg / "讲解性知识点/知识点-余弦定理.md").write_text(
                '---\nid: "K001"\nkind: "knowledge"\ntitle: "余弦定理"\nknowledge_number: 1\n'
                'learning_objective: "理解并运用余弦定理。"\n'
                '来源讲解: ["[[KnowledgeGraph/讲解性知识点/多源讲解/讲解-余弦定理（北师大）.md]]"]\n'
                '来源总结: ["[[KnowledgeGraph/总结性知识点/总结-余弦定理（2026知识清单）.md]]"]\n'
                '---\n正文\n',
                encoding="utf-8",
            )
            (kg / "讲解性知识点/多源讲解/讲解-余弦定理（北师大）.md").write_text(
                '---\nid: "E001"\nkind: "source_explanation"\ntitle: "余弦定理"\n'
                'explains: ["[[KnowledgeGraph/讲解性知识点/知识点-余弦定理.md]]"]\n'
                'focus: "向量数量积推导"\n来源: ["北师大版必修二"]\n---\n推导\n',
                encoding="utf-8",
            )
            (kg / "总结性知识点/总结-余弦定理（2026知识清单）.md").write_text(
                '---\nid: "S001"\nkind: "summary_knowledge"\ntitle: "余弦定理"\n'
                'summarizes: ["[[KnowledgeGraph/讲解性知识点/知识点-余弦定理.md]]"]\n'
                '来源: ["2026高中知识清单"]\n---\n公式表\n',
                encoding="utf-8",
            )
            (kg / "使用方法/使用方法-边角互化.md").write_text(
                '---\nid: "U001"\nkind: "使用方法"\ntitle: "边角互化"\n'
                '应用知识点: ["[[KnowledgeGraph/总结性知识点/总结-余弦定理（2026知识清单）.md]]"]\n'
                '来源: ["2026高中知识清单"]\n---\n步骤\n',
                encoding="utf-8",
            )
            (kg / "题型/按题型分类/函数综合/母题-单调性判别.md").write_text(
                '---\ntitle: "母题-单调性判别"\nevolves_to: ["[[变式-含参单调性]]"]\n---\n题型\n',
                encoding="utf-8",
            )
            (kg / "习题/Q070000000001.md").write_text(
                '---\nid: "Q070000000001"\nkind: "question"\nanswer_ids: ["A070000000001-01", "A070000000001-02"]\n'
                '来源: ["教材A", "教辅B"]\n---\n求 $x^2-1=0$ 的解。\n',
                encoding="utf-8",
            )
            (kg / ".kg-linker/pending-knowledge-gaps.json").write_text(
                json.dumps(
                    {
                        "version": 1,
                        "gaps": [
                            {
                                "source_id": "zhishiqingdan-2026",
                                "source_label": "2026高中知识清单",
                                "summary_title": "极值点偏移",
                                "missing_topic": "极值点偏移",
                                "disposition": "DEFER_HOLD_OUT",
                                "reason": "库内尚无独立讲解知识点",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            res = sync_catalog(vault)
            self.assertEqual(res["status"], "updated")
            inv = res["inventory_summary"]
            self.assertEqual(inv["explanatory_knowledge_count"], 1)
            self.assertEqual(inv["multi_source_explanations_count"], 1)
            self.assertEqual(inv["summary_knowledge_count"], 1)
            self.assertEqual(inv["cognition_and_method_count"], 1)
            self.assertEqual(inv["problem_type_pages_count"], 1)
            self.assertEqual(inv["questions_count"], 1)
            self.assertEqual(inv["pending_gaps_count"], 1)

            self.assertTrue((kg / "知识库总清单.md").is_file())
            self.assertIn("余弦定理", (kg / "清单/讲解性知识点清单.md").read_text(encoding="utf-8"))
            self.assertIn("向量数量积推导", (kg / "清单/多源讲解清单.md").read_text(encoding="utf-8"))
            self.assertIn("极值点偏移", (kg / "清单/总结性知识点与缺口清单.md").read_text(encoding="utf-8"))
            self.assertIn("边角互化", (kg / "清单/认知与方法清单.md").read_text(encoding="utf-8"))
            self.assertIn("允许", (kg / "清单/题型与习题清单.md").read_text(encoding="utf-8"))

            vjson = json.loads((kg / ".kg-linker/vault-inventory.json").read_text(encoding="utf-8"))
            self.assertEqual(vjson["content_directory"], "KnowledgeGraph")
            self.assertTrue(any(it.get("question_fingerprint") for it in vjson["items"]))

            # Strictly idempotent re-run
            rep = sync_catalog(vault)
            self.assertEqual(rep["status"], "up_to_date")
            self.assertFalse(rep["changed"])


if __name__ == "__main__":
    unittest.main()
