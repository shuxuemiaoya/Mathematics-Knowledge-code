"""Comprehensive offline unit tests for materials-acquisition-orchestrator."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import acceptance_gate as gate
import intake_router as router
import pipeline_state as pstate
import whw_catalog_sync as catsync
import whw_guard as guard
import whw_inventory_audit as audit
import whw_organizer as org


VALID_PDF = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
VALID_ZIP = b"PK\x03\x04dummyzipcontent"


def _build_mock_whw(tmp: Path) -> tuple[Path, Path]:
    vol = tmp / "Whw"
    lib = vol / "数学妙呀资料"
    for rel in (
        "$RECYCLE.BIN/trash",
        "2026.5.4",
        "视频",
        "数学妙呀资料/小学/课本/人教版",
        "数学妙呀资料/初中/总复习/二轮",
        "数学妙呀资料/初中/总复习/二轮复习",
        "数学妙呀资料/初中/课堂同步/教辅/万维",
        "数学妙呀资料/高中/课本",
        "数学妙呀资料/其他/未分类",
    ):
        (vol / rel).mkdir(parents=True, exist_ok=True)
    return vol, lib


class TestGuardAndRouter(unittest.TestCase):
    def test_protected_zones_and_mount_fence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vol, lib = _build_mock_whw(Path(td))
            status = guard.check_volume(vol, allow_non_mount=True)
            self.assertTrue(status["ok"])
            self.assertIn("2026.5.4", status["zones"]["personal_protected"])
            self.assertIn("$RECYCLE.BIN", status["zones"]["system_protected"])

            # Without allow_non_mount, non-mount directory MUST be blocked (anti-ghost-dir guard)
            unmounted = guard.check_volume(vol, allow_non_mount=False)
            self.assertFalse(unmounted["ok"])

            # Writing into protected personal/system zones MUST raise GuardError
            with self.assertRaises(guard.GuardError):
                guard.assert_safe_write_target(vol / "2026.5.4" / "a.pdf", volume_root=vol, allow_non_mount=True)
            with self.assertRaises(guard.GuardError):
                guard.assert_safe_write_target(vol / "$RECYCLE.BIN" / "x", volume_root=vol, allow_non_mount=True)

            # Writing inside 数学妙呀资料 passes
            guard.assert_safe_write_target(lib / "小学" / "课本" / "a.pdf", volume_root=vol, allow_non_mount=True)

    def test_intake_router_all_routes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vol, _ = _build_mock_whw(Path(td))
            r_pan = router.route_request("整理这个夸克网盘链接 https://pan.quark.cn/s/abc123", volume_root=vol, allow_non_mount=True)
            self.assertEqual(r_pan["subagent"], "pan-materials-agent")
            self.assertEqual(r_pan["route"], "pan-materials")

            r_tb = router.route_request("下载小学北师大版数学电子课本", volume_root=vol, allow_non_mount=True)
            self.assertEqual(r_tb["subagent"], "data-acquisition-agent")
            self.assertEqual(r_tb["recommended_skill"], "textbook-downloader")

            r_se = router.route_request("抓取智慧平台同步练习题库", volume_root=vol, allow_non_mount=True)
            self.assertEqual(r_se["subagent"], "data-acquisition-agent")
            self.assertEqual(r_se["recommended_skill"], "smartedu-downloader")

            r_aud = router.route_request("对 /Volumes/Whw 做盘点体检", volume_root=vol, allow_non_mount=True)
            self.assertIsNone(r_aud["subagent"])
            self.assertEqual(r_aud["route"], "whw-audit-organize")

            # 夸克网盘内存量整理（未分类/其他归位）应识别为 in-place-organize，而非分享转存下载
            r_qorg = router.route_request("开始整理夸克网盘未分类和其他中的文件", volume_root=vol, allow_non_mount=True)
            self.assertEqual(r_qorg["route"], "pan-materials")
            self.assertEqual(r_qorg["subagent"], "pan-materials-agent")
            self.assertEqual(r_qorg["pan_task_kind"], "in-place-organize")
            self.assertIn("quarkclouddrive", r_qorg["recommended_skill"])
            self.assertNotIn("pan-materials-downloader", r_qorg["recommended_skill"])

            # 带分享链接仍走分享转存
            self.assertEqual(r_pan["pan_task_kind"], "share-save")


class TestPipelineStateAndRework(unittest.TestCase):
    def test_stage_transitions_and_bounded_rework(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "run-001"
            st = pstate.init_run(run_dir, route="web-textbook", source="ChinaTextbook", target="/Volumes/Whw/数学妙呀资料")
            self.assertEqual(st["current_stage"], "stage1_subagent_acquisition")

            st = pstate.advance_stage(run_dir, "stage1_subagent_acquisition", artifact="/tmp/staging")
            self.assertEqual(st["current_stage"], "stage2_gate1_acquisition_qa")

            # Reject 3 times (within bound), 4th time escalates
            for r in (1, 2, 3):
                tk = pstate.reject_stage(
                    run_dir,
                    stage="stage2_gate1_acquisition_qa",
                    agent="data-acquisition-agent",
                    reason="PDF 损坏",
                    scope="a.pdf",
                    criteria="通过 Gate 1",
                )
                self.assertEqual(tk["round"], r)
                self.assertFalse(tk["escalated"])

            tk4 = pstate.reject_stage(
                run_dir,
                stage="stage2_gate1_acquisition_qa",
                agent="data-acquisition-agent",
                reason="仍损坏",
                scope="a.pdf",
                criteria="通过 Gate 1",
            )
            self.assertTrue(tk4["escalated"])
            self.assertEqual(pstate.load_state(run_dir)["status"], "escalated")


class TestAuditOrganizerAndGates(unittest.TestCase):
    def test_gate1_acquisition_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            staging = Path(td) / "staging"
            staging.mkdir()
            ok_pdf = staging / "一年级上册.pdf"
            ok_pdf.write_bytes(VALID_PDF)
            manifest = {
                "books": [
                    {
                        "relative_path": "一年级上册.pdf",
                        "status": "downloaded",
                        "bytes": len(VALID_PDF),
                        "sha256": hashlib.sha256(VALID_PDF).hexdigest(),
                    }
                ]
            }
            (staging / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            res_ok = gate.gate1_acquisition(staging)
            self.assertTrue(res_ok["passed"])

            # Introduce forbidden .canvas + unmerged split part -> must FAIL
            (staging / "bad.canvas").write_text("{}", encoding="utf-8")
            (staging / "book.pdf.1").write_bytes(b"chunk")
            res_fail = gate.gate1_acquisition(staging)
            self.assertFalse(res_fail["passed"])
            codes = {b["code"] for b in res_fail["blocking"]}
            self.assertIn("forbidden_canvas_file", codes)
            self.assertIn("unmerged_split_pdf_part", codes)

    def test_organizer_atomic_unit_plan_apply_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vol, lib = _build_mock_whw(root)

            staging = root / "staging"
            # 1. Atomic textbook directory
            atomic_dir = staging / "小学北师大版数学课本"
            atomic_dir.mkdir(parents=True)
            (atomic_dir / "义务教育教科书·数学一年级上册.pdf").write_bytes(VALID_PDF)
            (atomic_dir / "义务教育教科书·数学一年级下册.pdf").write_bytes(b"%PDF-1.7\n%vol2\n%%EOF\n")

            # 2. Ambiguous file -> needs_review
            (staging / "杂项笔记.pdf").write_bytes(VALID_PDF)

            # 3. Forbidden .canvas -> blocked
            (staging / "illegal.canvas").write_text("{}", encoding="utf-8")

            plan = org.create_plan(
                source=staging,
                library_root=lib,
                volume_root=vol,
                mode="move",
                allow_non_mount=True,
            )
            self.assertEqual(plan["summary"]["ready"], 1)
            self.assertEqual(plan["summary"]["needs_review"], 1)
            self.assertEqual(plan["summary"]["blocked"], 1)

            ready_act = next(a for a in plan["actions"] if a["status"] == "ready")
            self.assertEqual(ready_act["unit_type"], "atomic_dir")
            self.assertEqual(ready_act["relative_dir"], "小学/课本/北师大版")

            journal_path = root / "move-journal.json"
            journal = org.apply_plan(plan, journal_path=journal_path, allow_non_mount=True)
            self.assertEqual(journal["executed_count"], 1)

            moved_dir = lib / "小学" / "课本" / "北师大版" / "小学北师大版数学课本"
            self.assertTrue(moved_dir.is_dir())
            self.assertTrue((moved_dir / "义务教育教科书·数学一年级上册.pdf").is_file())
            self.assertFalse(atomic_dir.exists())

            # Gate 3 final acceptance on moved scope -> 100/100 PASS
            g3 = gate.gate3_final(moved_dir, volume_root=vol, allow_non_mount=True)
            self.assertTrue(g3["passed"])
            self.assertEqual(g3["score"], 100)

            # Rollback restores atomic directory back to staging cleanly
            rb = org.rollback_journal(journal_path, allow_non_mount=True)
            self.assertEqual(rb["restored_count"], 1)
            self.assertEqual(rb["error_count"], 0)
            self.assertTrue(atomic_dir.is_dir())
            self.assertFalse(moved_dir.exists())

    def test_organizer_single_copy_dedup_and_default_move(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vol, lib = _build_mock_whw(root)
            existing = lib / "高中" / "公式总结" / "2026高中知识清单数学.pdf"
            existing.parent.mkdir(parents=True, exist_ok=True)
            existing.write_bytes(VALID_PDF)

            staging = root / "staging"
            staging.mkdir(parents=True)
            dup_src = staging / "2026高中知识清单数学.pdf"
            dup_src.write_bytes(VALID_PDF)

            # Default mode MUST be move (single copy policy)
            plan = org.create_plan(source=dup_src, library_root=lib, volume_root=vol, allow_non_mount=True)
            self.assertEqual(plan["mode"], "move")
            self.assertEqual(plan["summary"]["duplicate"], 1)
            self.assertEqual(plan["summary"]["conflict"], 0)

            journal_path = root / "dedup-journal.json"
            journal = org.apply_plan(plan, journal_path=journal_path, allow_non_mount=True)
            self.assertEqual(journal["executed_count"], 1)
            self.assertTrue(existing.is_file())
            self.assertFalse(dup_src.exists())

            # Rollback restores the removed duplicate back to staging
            rb = org.rollback_journal(journal_path, allow_non_mount=True)
            self.assertEqual(rb["restored_count"], 1)
            self.assertEqual(rb["error_count"], 0)
            self.assertTrue(dup_src.is_file())

    def test_gate1_blocks_suspected_preview_sample_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            staging = Path(td) / "staging"
            staging.mkdir()
            # Build a >= 1MB PDF with only 50 pages -> suspected preview/sample of full book
            padding = b"0" * (1100 * 1024)
            preview_pdf = b"%PDF-1.7\n" + (b"1 0 obj << /Type /Page >> endobj\n" * 50) + padding + b"\n%%EOF\n"
            (staging / "教材帮 高中数学 必修第一册（人教A版）.pdf").write_bytes(preview_pdf)

            res_block = gate.gate1_acquisition(staging)
            self.assertFalse(res_block["passed"])
            codes = {b["code"] for b in res_block["blocking"]}
            self.assertIn("suspected_preview_sample_pdf", codes)
            self.assertEqual(res_block["stats"]["pdf_page_estimates"]["教材帮 高中数学 必修第一册（人教A版）.pdf"], 50)

            # Replace with a 120-page full book PDF -> MUST PASS
            full_pdf = b"%PDF-1.7\n" + (b"1 0 obj << /Type /Page >> endobj\n" * 120) + padding + b"\n%%EOF\n"
            (staging / "教材帮 高中数学 必修第一册（人教A版）.pdf").write_bytes(full_pdf)
            res_ok = gate.gate1_acquisition(staging)
            self.assertTrue(res_ok["passed"])
            self.assertEqual(res_ok["stats"]["pdf_page_estimates"]["教材帮 高中数学 必修第一册（人教A版）.pdf"], 120)

    def test_organizer_recognizes_primary_wangchaoxia_and_zhishiqingdan(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vol, lib = _build_mock_whw(root)
            staging = root / "staging"
            wcx_dir = staging / "2026《王朝霞•少而精期末活页卷》（1-6年级上）（数学）（北师版）"
            (wcx_dir / "1上").mkdir(parents=True)
            (wcx_dir / "1上" / "活页卷BS1上.pdf").write_bytes(VALID_PDF)
            zsqd = staging / "2026版53初中知识清单-数学.pdf"
            zsqd.write_bytes(VALID_PDF)

            plan = org.create_plan(source=staging, library_root=lib, volume_root=vol, allow_non_mount=True)
            self.assertEqual(plan["summary"]["ready"], 2)
            self.assertEqual(plan["summary"]["needs_review"], 0)
            by_src = {Path(a["source"]).name: a for a in plan["actions"]}
            self.assertEqual(by_src[wcx_dir.name]["relative_dir"], "小学/课堂同步/教辅/王朝霞")
            self.assertEqual(by_src[wcx_dir.name]["unit_type"], "atomic_dir")
            self.assertEqual(by_src[zsqd.name]["relative_dir"], "初中/公式总结")

    def test_organizer_dir_duplicate_and_merge_missing_with_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vol, lib = _build_mock_whw(root)

            # Existing library dirs with wording variants ("下册" / "北师大版")
            lib_dup = lib / "小学" / "课堂同步" / "教辅" / "王朝霞" / "2026《王朝霞•少而精单元活页卷》（1-6年级下册）（数学）（北师大版）"
            lib_dup.mkdir(parents=True)
            (lib_dup / "一下数学北师.pdf").write_bytes(VALID_PDF)

            lib_merge = lib / "小学" / "课堂同步" / "教辅" / "王朝霞" / "2026《王朝霞•少而精活页计算》（1-6年级下册）（数学）（北师大版）"
            lib_merge.mkdir(parents=True)
            (lib_merge / "五年级下.pdf").write_bytes(VALID_PDF)

            staging = root / "staging"
            src_dup = staging / "2026《王朝霞•少而精单元活页卷》（1-6年级下）（数学）（北师版）"
            src_dup.mkdir(parents=True)
            (src_dup / "一下数学北师.pdf").write_bytes(VALID_PDF)

            src_merge = staging / "2026《王朝霞•少而精活页计算》（1-6年级下）（数学）（北师版）"
            src_merge.mkdir(parents=True)
            (src_merge / "五年级下.pdf").write_bytes(VALID_PDF)
            (src_merge / "一年级下.pdf").write_bytes(VALID_PDF + b"\n%grade1")

            plan = org.create_plan(source=staging, library_root=lib, volume_root=vol, allow_non_mount=True)
            self.assertEqual(plan["summary"]["duplicate"], 1)
            self.assertEqual(plan["summary"]["merge_missing"], 1)
            self.assertEqual(plan["summary"]["conflict"], 0)

            journal_path = root / "dir-merge-journal.json"
            journal = org.apply_plan(plan, journal_path=journal_path, allow_non_mount=True)
            self.assertEqual(journal["executed_count"], 2)
            self.assertFalse(src_dup.exists())
            self.assertFalse(src_merge.exists())
            self.assertTrue((lib_merge / "一年级下.pdf").is_file())
            self.assertTrue((lib_merge / "五年级下.pdf").is_file())

            # Full rollback restores both source dirs cleanly and removes merged file from library
            rb = org.rollback_journal(journal_path, allow_non_mount=True)
            self.assertEqual(rb["restored_count"], 2)
            self.assertEqual(rb["error_count"], 0)
            self.assertTrue((src_dup / "一下数学北师.pdf").is_file())
            self.assertTrue((src_merge / "一年级下.pdf").is_file())
            self.assertTrue((src_merge / "五年级下.pdf").is_file())
            self.assertFalse((lib_merge / "一年级下.pdf").exists())

    def test_organizer_pdf_conflict_includes_page_comparison(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vol, lib = _build_mock_whw(root)
            existing = lib / "高中" / "公式总结" / "2026高中知识清单数学.pdf"
            existing.parent.mkdir(parents=True, exist_ok=True)
            existing.write_bytes(b"%PDF-1.7\n" + (b"1 0 obj << /Type /Page >> endobj\n" * 100) + b"%%EOF\n")

            src = root / "2026高中知识清单数学.pdf"
            src.write_bytes(b"%PDF-1.7\n" + (b"1 0 obj << /Type /Page >> endobj\n" * 100) + b"%diff\n%%EOF\n")

            plan = org.create_plan(source=src, library_root=lib, volume_root=vol, allow_non_mount=True)
            self.assertEqual(plan["summary"]["conflict"], 1)
            act = plan["actions"][0]
            self.assertEqual(act["comparison"]["source_pages"], 100)
            self.assertEqual(act["comparison"]["target_pages"], 100)
            self.assertIn("只保留一份", act["comparison"]["recommendation"])

    def test_organizer_normalize_names_reads_first_pages_and_shortens_folder(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vol, lib = _build_mock_whw(root)
            staging = root / "staging"
            staging.mkdir(parents=True)

            import docx
            raw_doc = staging / "简陋命名_选必一.docx"
            d = docx.Document()
            d.add_paragraph("2026-2027学年 教材帮 高中数学 选择性必修第一册 人教A版")
            d.save(str(raw_doc))

            book_dir = staging / "2027版《天星教育•一遍过》高中数学 必修第一册（人教A版）"
            book_dir.mkdir(parents=True)
            (book_dir / "主书.pdf").write_bytes(VALID_PDF)

            plan = org.create_plan(
                source=staging,
                library_root=lib,
                volume_root=vol,
                allow_non_mount=True,
                normalize_names=True,
            )
            by_src = {Path(a["source"]).name: a for a in plan["actions"]}
            self.assertEqual(
                Path(by_src[raw_doc.name]["target"]).name,
                "2026-2027 教材帮 高中数学 选择性必修第一册（人教A版）.docx",
            )
            self.assertEqual(
                Path(by_src[book_dir.name]["target"]).name,
                "2026-2027 一遍过",
            )

    def test_inventory_audit_catches_real_world_defects(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vol, lib = _build_mock_whw(Path(td))
            # Misplaced high-school book inside 初中/总复习
            misplaced = lib / "初中" / "总复习" / "2026版高中《一遍过》数学（人教A版）"
            misplaced.mkdir(parents=True)
            (misplaced / "book.pdf").write_bytes(VALID_PDF)
            # Duplicate file in another path
            (lib / "高中" / "课本" / "dup.pdf").write_bytes(VALID_PDF)
            # Cross-subject physics inside 初中/奥数
            phys = lib / "初中" / "奥数" / "【绿皮书】初中物理竞赛教程"
            phys.mkdir(parents=True)
            (phys / "p.pdf").write_bytes(VALID_PDF)
            # Legitimate 初升高衔接 & 中小学智慧平台题 should NOT trigger cross-stage false positives
            bridge = lib / "初中" / "奥数" / "名校《强基计划》初升高数学衔接讲义"
            bridge.mkdir(parents=True)
            (bridge / "b.pdf").write_bytes(VALID_PDF + b"\n%unique")
            k12_platform = lib / "高中" / "课堂同步" / "教辅" / "中小学智慧平台题"
            k12_platform.mkdir(parents=True)
            (k12_platform / "k.pdf").write_bytes(VALID_PDF + b"\n%k12")

            rep = audit.audit_library(
                volume_root=vol,
                check_magic=True,
                find_duplicates=True,
                allow_non_mount=True,
            )
            c = rep["counts"]
            self.assertEqual(c["cross_stage_misplacements"], 1)
            self.assertEqual(c["cross_subject_contaminations"], 1)
            self.assertEqual(c["duplicate_submodule_aliases"], 1)  # 二轮复习 -> 二轮
            self.assertEqual(c["brand_spelling_drifts"], 1)        # 万维 -> 万唯
            self.assertGreaterEqual(c["exact_duplicate_groups"], 1)


class TestCatalogSync(unittest.TestCase):
    def test_catalog_sync_matches_miaomathmap_without_false_positives(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vol, lib = _build_mock_whw(root)

            # Textbooks in library
            (lib / "高中" / "课本" / "【人教版】高中必修 第一册数学电子课本.pdf").write_bytes(VALID_PDF)
            (lib / "高中" / "课本" / "【人教版】高中选择性必修 第二册数学电子课本.pdf").write_bytes(VALID_PDF)
            # Exercise book with same volume name MUST NOT be falsely marked converted!
            ex_dir = lib / "高中" / "课堂同步" / "教辅" / "必刷题" / "2026版高中必刷题数学必修第一册"
            ex_dir.mkdir(parents=True)
            (ex_dir / "正文.pdf").write_bytes(VALID_PDF)

            # Mock miaomathmap with rja-required-1 converted
            miao = root / "miaomathmap"
            src_dir = miao / "Mathmap" / ".mathmap-linker" / "sources"
            src_dir.mkdir(parents=True)
            (src_dir / "rja-required-1.json").write_text(
                json.dumps(
                    {
                        "source_id": "rja-required-1",
                        "source": "人教A版高中数学·必修第一册",
                        "system_name": "人教A-必修第一册",
                        "source_format": "book-chunks-v2",
                        "lessons": [{"chapter": "第一章 集合"}],
                        "exercise_pages": [{"page_key": "ex-1.1"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (miao / "高中" / "课本" / "【人教版】高中必修 第一册数学电子课本").mkdir(parents=True)

            cat = catsync.build_catalog(library_root=lib, miaomathmap_root=miao)
            by_name = {it["name"]: it for it in cat["items"]}

            self.assertEqual(
                by_name["【人教版】高中必修 第一册数学电子课本.pdf"]["miaomathmap_status"],
                "converted",
            )
            self.assertEqual(
                by_name["【人教版】高中必修 第一册数学电子课本.pdf"]["miaomathmap_source_id"],
                "rja-required-1",
            )
            self.assertEqual(
                by_name["【人教版】高中选择性必修 第二册数学电子课本.pdf"]["miaomathmap_status"],
                "unconverted",
            )
            # Anti-false-positive check: exercise book for 必修第一册 remains unconverted
            self.assertEqual(
                by_name["2026版高中必刷题数学必修第一册"]["miaomathmap_status"],
                "unconverted",
            )

            out_dir = lib / "文件清单目录"
            res = catsync.write_catalog_dir(cat, output_dir=out_dir, volume_root=vol, allow_non_mount=True)
            self.assertEqual(len(res["files_written"]), 8)
            self.assertTrue((out_dir / "README.md").is_file())
            self.assertTrue((out_dir / "资料总清单.md").is_file())
            self.assertTrue((out_dir / "资料总清单.csv").is_file())
            self.assertTrue((out_dir / "资料总清单.json").is_file())
            self.assertEqual(list(out_dir.rglob("*.canvas")), [])

            # Audit must NOT flag 文件清单目录 as legacy top dir
            aud = audit.audit_library(volume_root=vol, allow_non_mount=True)
            self.assertNotIn("文件清单目录", aud["findings"]["legacy_top_dirs"])


if __name__ == "__main__":
    unittest.main()
