"""Offline tests for quark-pan-organizer classifier_engine rules, placement & folder gate."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "skills" / "quark-pan-organizer" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import classifier_engine as ce


def _sample_scan_state() -> dict:
    """Construct a realistic Quark scan_state fixture mirroring live Pan directories."""
    return {
        "browsed": {
            "fid_gz": {
                "path": "高中",
                "subdirs": [{"fid": "fid_gz_sx", "name": "数学"}],
                "files": [],
            },
            "fid_gz_sx": {
                "path": "高中/数学",
                "subdirs": [
                    {"fid": "fid_gz_sx_kb", "name": "课本"},
                    {"fid": "fid_gz_sx_tb", "name": "课堂同步"},
                    {"fid": "fid_gz_sx_zf", "name": "总复习"},
                    {"fid": "fid_gz_sx_gs", "name": "公式总结"},
                ],
                "files": [],
            },
            "fid_gz_sx_kb": {
                "path": "高中/数学/课本",
                "subdirs": [{"fid": "fid_gz_sx_kb_rja", "name": "人教A版"}],
                "files": [],
            },
            "fid_gz_sx_kb_rja": {
                "path": "高中/数学/课本/人教A版",
                "subdirs": [],
                "files": [{"fid": "f_kb1", "filename": "人教A版必修第二册.pdf", "size": 50_000_000}],
            },
            "fid_gz_sx_tb": {
                "path": "高中/数学/课堂同步",
                "subdirs": [
                    {"fid": "fid_gz_sx_tb_jf", "name": "教辅"},
                    {"fid": "fid_gz_sx_tb_sj", "name": "试卷"},
                    {"fid": "fid_gz_sx_tb_zt", "name": "专题"},
                    {"fid": "fid_gz_sx_tb_jy", "name": "讲义"},
                ],
                "files": [],
            },
            "fid_gz_sx_tb_jf": {
                "path": "高中/数学/课堂同步/教辅",
                "subdirs": [{"fid": "fid_gz_book_ys", "name": "一数常规版2026电子版"}],
                "files": [],
            },
            "fid_gz_sx_tb_sj": {
                "path": "高中/数学/课堂同步/试卷",
                "subdirs": [],
                "files": [{"fid": "f_sj1", "filename": "2026高一上期中测试卷.pdf", "size": 2_000_000}],
            },
            "fid_gz_sx_tb_zt": {
                "path": "高中/数学/课堂同步/专题",
                "subdirs": [],
                "files": [{"fid": "f_zt1", "filename": "导数单调性微专题.pdf", "size": 1_500_000}],
            },
            "fid_gz_sx_tb_jy": {
                "path": "高中/数学/课堂同步/讲义",
                "subdirs": [],
                "files": [{"fid": "f_jy1", "filename": "高一暑假班讲义.pdf", "size": 3_000_000}],
            },
            "fid_gz_sx_zf": {
                "path": "高中/数学/总复习",
                "subdirs": [
                    {"fid": "fid_gz_sx_zf_yl", "name": "一轮"},
                    {"fid": "fid_gz_sx_zf_jf", "name": "教辅"},
                ],
                "files": [],
            },
            "fid_gz_sx_zf_yl": {
                "path": "高中/数学/总复习/一轮",
                "subdirs": [{"fid": "fid_gz_book_hz", "name": "2026版《衡中学案》高考一轮总复习（数学）"}],
                "files": [],
            },
            "fid_gz_sx_gs": {
                "path": "高中/数学/公式总结",
                "subdirs": [{"fid": "fid_gz_gs_2j", "name": "高中数学二级结论（2024冲刺版）"}],
                "files": [],
            },
            "fid_cz": {
                "path": "初中",
                "subdirs": [{"fid": "fid_cz_sx", "name": "数学"}],
                "files": [],
            },
            "fid_cz_sx": {
                "path": "初中/数学",
                "subdirs": [
                    {"fid": "fid_cz_sx_tb", "name": "课堂同步"},
                    {"fid": "fid_cz_sx_zf", "name": "总复习"},
                ],
                "files": [],
            },
            "fid_cz_sx_tb": {
                "path": "初中/数学/课堂同步",
                "subdirs": [{"fid": "fid_cz_sx_tb_jf", "name": "教辅"}],
                "files": [],
            },
            "fid_cz_sx_tb_jf": {
                "path": "初中/数学/课堂同步/教辅",
                "subdirs": [{"fid": "fid_cz_book_bst", "name": "2026版《初中必刷题》数学 RJ 7上"}],
                "files": [],
            },
            "fid_cz_book_bst": {
                "path": "初中/数学/课堂同步/教辅/2026版《初中必刷题》数学 RJ 7上",
                "subdirs": [],
                "files": [{"fid": "f_bst_main", "filename": "2026版《初中必刷题》数学 RJ 7上 主书.pdf", "size": 90_000_000}],
            },
            "fid_cz_sx_zf": {
                "path": "初中/数学/总复习",
                "subdirs": [{"fid": "fid_cz_sx_zf_er", "name": "二轮复习"}],
                "files": [],
            },
        }
    }


class TestClassifierSubjectRules(unittest.TestCase):
    def test_science_keyword_does_not_swallow_politics_biology_english(self) -> None:
        r = ce.match_taxonomy_rules("高中 科学思维观念 讲义")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "思想政治")
        r = ce.match_taxonomy_rules("高中 社会主义从空想到科学的发展 讲义")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "思想政治")
        r = ce.match_taxonomy_rules("高中 科学思维和逻辑思维 专题")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "思想政治")
        r = ce.match_taxonomy_rules("高中 生命科学合格考模拟卷")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "生物")
        r = ce.match_taxonomy_rules("高中英语 长难句 专题")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "英语")

    def test_ambiguous_science_returns_none_instead_of_physics(self) -> None:
        self.assertIsNone(ce.match_taxonomy_rules("高中 科学 综合"))
        r = ce.match_taxonomy_rules("高中 物理 学科素养聚焦 专题")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "物理")

    def test_workbook_target_is_flat_without_brand_directory(self) -> None:
        r = ce.match_taxonomy_rules("高中 数学 53 高考总复习")
        self.assertIsNotNone(r)
        self.assertEqual(r["target_path"], "高中/数学/总复习/教辅")
        self.assertEqual(r["brand_hint"], "53")
        self.assertNotIn("教辅/53", r["target_path"])

        r_prefixed = ce.match_taxonomy_rules("高中 数学 53 高考总复习", include_root_prefix=True)
        self.assertEqual(r_prefixed["target_path"], "全部文件/高中/数学/总复习/教辅")

        r = ce.match_taxonomy_rules("初中 数学 2026版《初中必刷题》7上")
        self.assertIsNotNone(r)
        self.assertTrue(r["target_path"].endswith("/课堂同步/教辅"))
        self.assertEqual(r["brand_hint"], "必刷题")


class TestPlacementAndFolderCreation(unittest.TestCase):
    def setUp(self) -> None:
        self.tree = ce.build_tree_index(_sample_scan_state())

    def test_reuse_existing_folder_no_new_folders(self) -> None:
        dec = ce.confirm_placement(
            item_name="2027版《步步高》高中数学选择性必修第一册",
            item_type="folder",
            existing_tree=self.tree,
        )
        self.assertEqual(dec["action"], "move_to_existing")
        self.assertEqual(dec["target_parent_path"], "高中/数学/课堂同步/教辅")
        self.assertEqual(dec["target_parent_fid"], "fid_gz_sx_tb_jf")
        self.assertFalse(dec["should_create_folder"])
        self.assertEqual(dec["new_folders_needed"], [])
        self.assertEqual(dec["folder_rule"], "C2_atomic_folder")

    def test_workbook_plan_checks_both_source_and_final_folder_name(self) -> None:
        root = "高中/数学/课堂同步/教辅"
        context = "高中数学课堂同步"
        for label in ("53", "5·3", "五三", "高中曲一线53系列", "2027版必刷题", "53（数学）", "53(1)"):
            with self.subTest(label=label):
                item = {"fid": "shell", "file_type": "0", "filename": label,
                        "parent_context": context, "child_items": [
                            {"filename": "53单元突破卷.pdf"}, {"filename": "53高中知识清单.pdf"}]}
                plan = ce.plan_quark_organize([item], normalize_names=True)
                self.assertEqual(plan["operations"], [])
                self.assertEqual(plan["new_folders"], [])
                self.assertEqual(plan["unplanned"][0]["fid"], "shell")

        tree = ce.build_tree_index([
            {"path": root + "/53", "fid": "brand"},
            {"path": root + "/53/53单元突破卷", "fid": "nested"},
        ])
        for title in ("53高考总复习", "53单元突破卷", "53高中知识清单"):
            with self.subTest(title=title):
                item = {"fid": "book", "file_type": "0", "filename": title,
                        "parent_context": context}
                plan = ce.plan_quark_organize([item])
                self.assertEqual(plan["operations"][0]["items"][0]["origin_name"], title)
                self.assertTrue(plan["decisions"][0]["target_parent_path"].endswith("/教辅"))
                self.assertIsNone(tree.search_existing_subtree("高中", "数学", title + ".pdf"))

    def test_brand_only_loose_file_needs_title_evidence(self) -> None:
        item = {"fid": "f", "filename": "5·3.pdf", "parent_context": "高中数学"}
        self.assertFalse(ce.plan_quark_organize([item], normalize_names=True)["operations"])
        item["first_pages_text"] = "高中数学 《53单元突破卷》"
        plan = ce.plan_quark_organize([item], normalize_names=True)
        self.assertEqual(plan["new_folders"][0]["path"], "高中/数学/课堂同步/教辅/53单元突破卷")
        self.assertEqual(ce.derive_jiaofu_folder_name("53答案.pdf"), ("", "needs_title"))

    def test_alias_folder_reuse_in_existing_tree(self) -> None:
        res = self.tree.resolve_path("初中/数学/总复习/二轮")
        self.assertEqual(res["fid"], "fid_cz_sx_zf_er")
        self.assertEqual(res["resolved_path"], "初中/数学/总复习/二轮复习")
        self.assertEqual(res["matched_via"], "alias")
        self.assertEqual(res["missing_segments"], [])

    def test_single_file_matches_existing_subtree_book_and_topic_folder(self) -> None:
        # 1. 散落的 狂K重点.pdf 命中 教辅/ 下已存在的 必刷题 书夹
        dec1 = ce.confirm_placement(
            item_name="2026版《初中必刷题》数学 RJ 7上 狂K重点.pdf",
            item_type="file",
            existing_tree=self.tree,
        )
        self.assertEqual(dec1["action"], "move_to_existing")
        self.assertEqual(dec1["target_parent_fid"], "fid_cz_book_bst")
        self.assertFalse(dec1["should_create_folder"])
        self.assertEqual(dec1["folder_rule"], "C1_reuse_existing")

        # 2. 命中公式总结下的既有专题夹
        dec2 = ce.confirm_placement(
            item_name="高中数学二级结论（2024冲刺版）答案.pdf",
            item_type="file",
            existing_tree=self.tree,
        )
        self.assertEqual(dec2["action"], "move_to_existing")
        self.assertEqual(dec2["target_parent_fid"], "fid_gz_gs_2j")
        self.assertFalse(dec2["should_create_folder"])

        # 3. 命中已有同类文件但文件名为同一主书 -> 冲突判重而不覆写
        dec3 = ce.confirm_placement(
            item_name="2026版《初中必刷题》数学 RJ 7上 主书.pdf",
            item_type="file",
            existing_tree=self.tree,
        )
        self.assertEqual(dec3["action"], "conflict_review")
        self.assertFalse(dec3["should_create_folder"])

    def test_cross_module_duplicate_blocks_new_folder(self) -> None:
        # 现有树中 总复习/一轮 下已有 2026版《衡中学案》高考一轮总复习（数学）
        # 假设某条输入未触发总复习词而试图往课堂同步落位时，跨模块守卫应阻止重复建夹
        cross = self.tree.detect_cross_module_duplicate(
            "高中",
            "数学",
            ce.extract_book_identity("2026版《衡中学案》高考一轮总复习（数学）", is_folder=True)["book_key"],
            "高中/数学/课堂同步/教辅",
        )
        self.assertIsNotNone(cross)
        self.assertEqual(cross["existing_fid"], "fid_gz_book_hz")

    def test_companion_loose_files_grouped_into_single_new_book_folder(self) -> None:
        items = [
            {"fid": "f1", "parent_fid": "wf_root", "filename": "2027高中数学《一遍过》必修第一册 主书.pdf", "file_type": "1"},
            {"fid": "f2", "parent_fid": "wf_root", "filename": "2027高中数学《一遍过》必修第一册 答案解析.pdf", "file_type": "1"},
            {"fid": "f3", "parent_fid": "wf_root", "filename": "2027高中数学《一遍过》必修第一册 狂K重点.pdf", "file_type": "1"},
        ]
        plan = ce.plan_quark_organize(items, existing_tree=self.tree)
        self.assertEqual(plan["version"], 4)
        self.assertEqual(len(plan["new_folders"]), 1)
        self.assertEqual(plan["new_folders"][0]["parent_fid"], "fid_gz_sx_tb_jf")
        self.assertEqual(plan["new_folders"][0]["path"], "2027高中数学《一遍过》必修第一册")
        self.assertEqual(len(plan["operations"]), 1)
        self.assertEqual(len(plan["operations"][0]["items"]), 3)
        self.assertTrue(all(d["folder_rule"] == "C3_companion_group" for d in plan["decisions"]))

    def test_lone_exam_or_handout_inherits_flat_convention_without_wrapper_folder(self) -> None:
        dec_exam = ce.confirm_placement(
            item_name="2026年高一下数学期末模拟试卷.pdf",
            item_type="file",
            existing_tree=self.tree,
        )
        self.assertEqual(dec_exam["action"], "move_to_existing")
        self.assertEqual(dec_exam["target_parent_fid"], "fid_gz_sx_tb_sj")
        self.assertFalse(dec_exam["should_create_folder"])
        self.assertEqual(dec_exam["folder_rule"], "C4_leaf_direct")

        dec_handout = ce.confirm_placement(
            item_name="高一数学函数单调性名师讲义.docx",
            item_type="file",
            existing_tree=self.tree,
        )
        self.assertEqual(dec_handout["action"], "move_to_existing")
        self.assertEqual(dec_handout["target_parent_fid"], "fid_gz_sx_tb_jy")
        self.assertFalse(dec_handout["should_create_folder"])

    def test_lone_workbook_and_textbook_folder_policies(self) -> None:
        dec_wb = ce.confirm_placement(
            item_name="2027高考数学知识清单（53）.pdf",
            item_type="file",
            existing_tree=self.tree,
        )
        self.assertEqual(dec_wb["action"], "create_and_move")
        self.assertTrue(dec_wb["should_create_folder"])
        self.assertEqual(dec_wb["folder_rule"], "C4_workbook_book_folder")
        self.assertTrue(dec_wb["target_folder_path"].startswith("高中/数学/总复习/教辅/"))

        dec_tb = ce.confirm_placement(
            item_name="人教A版高中数学必修第一册电子课本.pdf",
            item_type="file",
            existing_tree=self.tree,
        )
        self.assertEqual(dec_tb["action"], "move_to_existing")
        self.assertEqual(dec_tb["target_parent_fid"], "fid_gz_sx_kb_rja")
        self.assertFalse(dec_tb["should_create_folder"])

    def test_ambiguous_needs_summary_and_comma_rename_and_llm_prompt_includes_tree(self) -> None:
        dec_ambig = ce.confirm_placement(
            item_name="资料包_2026_第1讲,重点.pdf",
            item_type="file",
            existing_tree=self.tree,
        )
        self.assertEqual(dec_ambig["action"], "needs_summary")
        self.assertEqual(dec_ambig["suggested_rename"], "资料包_2026_第1讲，重点.pdf")

        prompt = ce.build_llm_classification_prompt(
            item_name="资料包_2026_第1讲,重点.pdf",
            parent_folder="未分类",
            sample_children=[],
            existing_tree=self.tree,
            summary_text="高一数学必修第一册函数专题讲义",
            stage_hint="高中",
            subject_hint="数学",
        )
        self.assertIn("高中/数学/公式总结", prompt)
        self.assertIn("高一数学必修第一册函数专题讲义", prompt)

    def test_short_folder_matching_and_plan_with_normalize_names(self) -> None:
        # 现有树中已存在极简短名文件夹 "2026-2027 教材帮"
        tree_short = ce.build_tree_index([
            {"path": "高中/数学/课堂同步/教辅", "fid": "fid_jf", "subdirs": [{"fid": "fid_jcb", "name": "2026-2027 教材帮"}], "files": []},
            {"path": "高中/数学/课堂同步/教辅/2026-2027 教材帮", "fid": "fid_jcb", "subdirs": [], "files": []},
        ])
        dec = ce.confirm_placement(
            item_name="选必一数学.pdf",
            item_type="file",
            first_pages_text="2026-2027学年 教材帮 高中数学 选择性必修第一册 人教A版",
            existing_tree=tree_short,
            normalize_names=True,
        )
        self.assertEqual(dec["action"], "move_to_existing")
        self.assertEqual(dec["target_parent_fid"], "fid_jcb")
        self.assertEqual(
            dec["suggested_rename"],
            "2026-2027 教材帮 高中数学 选择性必修第一册（人教A版）.pdf",
        )

        # 批量同伴文件建夹时使用极简短文件夹名，文件本身写入规范 new_name
        plan = ce.plan_quark_organize(
            [
                {
                    "fid": "f_main",
                    "parent_fid": "wf",
                    "filename": "高一必刷题主书.pdf",
                    "file_type": "1",
                    "first_pages_text": "2026-2027学年 必刷题 高中数学 必修第一册 人教A版",
                },
                {
                    "fid": "f_ans",
                    "parent_fid": "wf",
                    "filename": "高一必刷题答案.pdf",
                    "file_type": "1",
                    "first_pages_text": "2026-2027学年 必刷题 高中数学 必修第一册 人教A版 答案解析",
                },
            ],
            existing_tree=tree_short,
            normalize_names=True,
        )
        self.assertEqual(len(plan["new_folders"]), 1)
        self.assertEqual(plan["new_folders"][0]["path"], "2026-2027 必刷题 高中数学 必修第一册（人教A版）")
        moved_names = [it["new_name"] for op in plan["operations"] for it in op["items"]]
        self.assertIn("2026-2027 必刷题 高中数学 必修第一册（人教A版）.pdf", moved_names)
        self.assertIn("2026-2027 必刷题 高中数学 必修第一册（人教A版） 答案解析.pdf", moved_names)


class TestDuplicatePolicy(unittest.TestCase):
    def test_more_pages_wins_over_larger_size(self) -> None:
        cands = [
            {"name": "a", "pages": 100, "size": 300_000_000},
            {"name": "b", "pages": 180, "size": 120_000_000},
        ]
        keep = ce.choose_duplicate_keeper(cands)
        self.assertIsNotNone(keep)
        self.assertEqual(keep["name"], "b")
        self.assertEqual(keep["keep_reason"], "more_pages")

    def test_equal_pages_prefers_larger_size(self) -> None:
        cands = [
            {"name": "small", "pages": 120, "size": 80_000_000},
            {"name": "large", "pages": 120, "size": 160_000_000},
        ]
        keep = ce.choose_duplicate_keeper(cands)
        self.assertEqual(keep["name"], "large")
        self.assertEqual(keep["keep_reason"], "larger_size")

    def test_unknown_pages_falls_back_to_size(self) -> None:
        cands = [
            {"name": "x", "size": 10_000_000},
            {"name": "y", "size": 50_000_000},
        ]
        keep = ce.choose_duplicate_keeper(cands)
        self.assertEqual(keep["name"], "y")
        self.assertEqual(keep["keep_reason"], "larger_size")

    def test_known_pages_beats_unknown_pages(self) -> None:
        cands = [
            {"name": "no_pages", "size": 900_000_000},
            {"name": "with_pages", "pages": 20, "size": 5_000_000},
        ]
        keep = ce.choose_duplicate_keeper(cands)
        self.assertEqual(keep["name"], "with_pages")
        self.assertEqual(keep["keep_reason"], "more_pages")

    def test_rank_order_and_empty(self) -> None:
        cands = [
            {"name": "a", "pages": 10, "size": 100},
            {"name": "b", "pages": 10, "size": 200},
            {"name": "c", "pages": 20, "size": 50},
        ]
        ranked = ce.rank_duplicate_candidates(cands)
        self.assertEqual([c["name"] for c in ranked], ["c", "b", "a"])
        self.assertIsNone(ce.choose_duplicate_keeper([]))


class TestJiaofuFlatten(unittest.TestCase):
    """教辅/ 零品牌容器层：容器判定与散文件归套命名。"""

    def test_brand_and_series_dirs_are_containers(self) -> None:
        for name in ("53", "天星教育", "必刷题", "一本", "腾远", "其他精品"):
            self.assertTrue(ce.is_container_layer(name, [], at_root=True), name)
        self.assertTrue(ce.is_container_layer(
            "2026版高中【必刷题】系列合集",
            ["2026版理想树《必刷题•上分攻略》高考数学", "2026《高中必刷题》数学选修一RJA"]))

    def test_atomic_book_and_resource_dirs_are_never_containers(self) -> None:
        for name in (
            "2026《高中必刷题》英语选修一二RJ",
            "1_习题WORD",
            "2_讲解PPT",
            "专题十一人类与地理环境的协调发展",
            "考前突击专题过关讲义",
            "必修一",
            "教师用书配套课件",
        ):
            self.assertFalse(ce.is_container_layer(name, [], at_root=True), name)

    def test_series_container_requires_book_like_children(self) -> None:
        self.assertFalse(ce.is_container_layer(
            "应用文写作优质课件", ["【1】建议信优质课件", "【2】邀请信优质课件"]))

    def test_generic_short_container_only_inside_chain(self) -> None:
        self.assertTrue(ce.is_container_layer("英语", []))
        self.assertFalse(ce.is_container_layer("英语", [], at_root=True))
        self.assertTrue(ce.is_container_layer("2026版英语(1)", []))

    def test_book_group_merges_companion_files(self) -> None:
        a, ka = ce.derive_jiaofu_folder_name("2026《高中必刷题》英语必修三RJ.pdf")
        b, kb = ce.derive_jiaofu_folder_name("2026《高中必刷题》英语必修三RJ答案解析(1).pdf")
        self.assertEqual((a, ka), ("2026《高中必刷题》英语必修三RJ", "single"))
        self.assertEqual((b, kb), (a, "single"))

    def test_no_brand_keyword_grouping_and_single_file_folder(self) -> None:
        name, kind = ce.derive_jiaofu_folder_name("6维解析册英语-52.pdf")
        self.assertEqual(kind, "single")
        self.assertEqual(name, "6维解析册英语")
        self.assertNotIn("53（英语）", name)

    def test_reuse_existing_unit_name(self) -> None:
        unit = "2026《天星教育•单元双测卷》数学选修一"
        name, kind = ce.derive_jiaofu_folder_name(
            "2026《天星教育•单元双测卷》数学选修一答案解析.pdf", [unit])
        self.assertEqual(kind, "unit-match")
        self.assertEqual(name, unit)

    def test_live_brand_and_collection_shells_are_containers(self) -> None:
        """R26 回流的品牌/全科套系容器必须被拆解，不能当作单本教辅。"""
        for name in (
            "53", "高中曲一线53系列", "53和一数", "全品学练考", "一数核心数学",
            "必刷题", "2027版必刷题", "2027版53全优卷", "2027版53拔尖特训",
            "天星教育", "全品", "小题狂做", "天利38套",
            "2026版高中必刷题各科各本全套",
            "2026版高中【5年高考3年模拟】高考一轮复习（全科全版本）A+B版",
            "2026版高中【53高考精讲精练】（通用版）系列合集",
            "2026版高考必刷题《600分考点700分考法》9科全套",
        ):
            self.assertTrue(ce.is_container_layer(name, [], at_root=True), name)

    def test_live_atomic_book_and_resource_packages_are_preserved(self) -> None:
        """具体单本教辅与完整资源包只做极简改名，严禁拆散内部文件。"""
        for name in (
            "作业帮-名师敲重点-高中数学",
            "高途高考基础2000题 数学",
            "2026版【金考卷】45套优秀模拟试题汇编（数学）",
            "2026《高中必刷题》英语选修一二RJ",
            "2026版高中《53单元突破卷》一轮复习核心考点（数学）",
            "2025《举一反三系列》高一数学(人教A版第一册)",
            "新人教版高中数学五本书全套PPT教学课件和配套讲义(2026步步高标准版)",
            "新人教版高中数学五本书全套GGB素材",
            "罗建勇高中数学五本书全套培优",
            "高中数学五本书全套精美课件",
        ):
            self.assertFalse(ce.is_container_layer(name, [], at_root=True), name)


if __name__ == "__main__":
    unittest.main()
