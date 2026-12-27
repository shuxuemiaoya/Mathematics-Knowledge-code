"""Unit tests for repo-master-orchestrator: routing, global impact sync, flowchart governor, and post-task retro."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from dispatch_router import route_task
from flow_governor import audit_flowcharts, scaffold_flowchart
from impact_analyzer import analyze_impact
from post_task_retro import generate_retrospective, render_retro_markdown


class TestRepoMasterOrchestrator(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name).resolve()

    def _build_mini_repo(self) -> None:
        # Create two active plugins + repo-master-orchestrator + docs/agent-flows
        p1 = self.repo / "plugins/mathmap/mathmap-pipeline-orchestrator"
        p2 = self.repo / "plugins/mathmap/book-cardification"
        p3 = self.repo / "plugins/platform/repo-master-orchestrator"
        for d, name in (
            (p1, "mathmap-pipeline-orchestrator"),
            (p2, "book-cardification"),
            (p3, "repo-master-orchestrator"),
        ):
            (d / "scripts").mkdir(parents=True)
            (d / "tests").mkdir(parents=True)
            (d / "plugin.json").write_text(
                json.dumps({"name": name, "description": f"desc {name}"}), encoding="utf-8"
            )
            (d / "tests" / f"test_{name.replace('-', '_')}.py").write_text(
                "import unittest\n", encoding="utf-8"
            )
        (p1 / "scripts/intake_triage.py").write_text(
            'def triage_source():\n    return "orchestrator-triage/v3"\n', encoding="utf-8"
        )
        (p2 / "scripts/consumer.py").write_text(
            '# consumes orchestrator-triage/v3 and triage_source\n', encoding="utf-8"
        )

        flows = self.repo / "docs/agent-flows"
        flows.mkdir(parents=True)
        (flows / "README.md").write_text(
            "# 总图\n\n```mermaid\nflowchart TB\n    A --> B\n```\n\n"
            "[mathmap-pipeline-orchestrator](mathmap-pipeline-orchestrator.md)\n"
            "[repo-master-orchestrator](repo-master-orchestrator.md)\n",
            encoding="utf-8",
        )
        (flows / "mathmap-pipeline-orchestrator.md").write_text(
            "# Orch\n\n```mermaid\nflowchart TB\n    A --> B\n```\n", encoding="utf-8"
        )
        (flows / "repo-master-orchestrator.md").write_text(
            "# Master\n\n```mermaid\nflowchart TB\n    A --> B\n```\n", encoding="utf-8"
        )

    def test_dispatch_router_covers_single_domain_cross_domain_and_repo_engineering(self) -> None:
        r_mm = route_task("把这本《2026教材帮》切分并入库 Mathmap")
        self.assertEqual(r_mm["route_kind"], "knowledge-production")
        self.assertEqual(r_mm["execution_chain"][0]["agent"], "mathmap-pipeline-orchestrator")
        self.assertEqual(len(r_mm["post_task_governance"]), 3)

        r_acq = route_task("从夸克网盘转存高中数学资料并归档到 /Volumes/Whw")
        self.assertEqual(r_acq["route_kind"], "acquisition-only")
        self.assertEqual(r_acq["execution_chain"][0]["agent"], "materials-acquisition-orchestrator")

        r_chain = route_task("从智慧教育平台下载高一物理电子课本并归档到 /Volumes/Whw，再全流程切分入库 Mathmap")
        self.assertEqual(r_chain["route_kind"], "end-to-end-acquire-and-produce")
        self.assertEqual(
            [s["agent"] for s in r_chain["execution_chain"]],
            ["materials-acquisition-orchestrator", "mathmap-pipeline-orchestrator"],
        )

        r_eng = route_task("修改 mathmap-pipeline-orchestrator 的分类脚本并全局联动更新流程图")
        self.assertEqual(r_eng["route_kind"], "repo-engineering-and-sync")
        self.assertEqual(r_eng["execution_chain"][0]["agent"], "repo-master-orchestrator")

    def test_maintenance_only_wins_over_domain_keywords(self) -> None:
        plan = route_task("夸克网盘归档和转存后教辅目录还有53，找到原因，优化agent，不要执行agent。")
        self.assertEqual(plan["route_kind"], "repo-engineering-and-sync")
        self.assertEqual([step["agent"] for step in plan["execution_chain"]], ["repo-master-orchestrator"])

    def test_deferred_summary_import_is_maintenance(self) -> None:
        source = "/vault/miaomathmap/高中/公式总结/2026高中知识清单数学"
        for request in ("先不执行，先优化agent", "暂不入库，只优化 Agent", "先优化agent，先不执行入库"):
            plan = route_task("进行入库操作，第一次执行总结性知识点为主的教辅入库，" + request, source=source)
            self.assertEqual([s["agent"] for s in plan["execution_chain"]], ["repo-master-orchestrator"])
        self.assertEqual(route_task("现在执行知识清单入库", source=source)["route_kind"], "knowledge-production")

    def test_impact_analyzer_propagates_local_edit_to_downstream_and_cross_refs(self) -> None:
        self._build_mini_repo()
        report = analyze_impact(
            self.repo,
            ["plugins/mathmap/mathmap-pipeline-orchestrator/scripts/intake_triage.py"],
        )
        self.assertEqual(report["directly_changed_plugins"], ["mathmap-pipeline-orchestrator"])
        self.assertIn("book-cardification", report["downstream_impacted_plugins"])
        self.assertIn("book-cardification", report["all_impacted_plugins"])
        self.assertTrue(
            any(
                r["target_plugin"] == "book-cardification" and r["symbol"] == "triage_source"
                for r in report["cross_plugin_references"]
            )
        )
        self.assertIn("docs/agent-flows/mathmap-pipeline-orchestrator.md", report["required_flowchart_updates"])
        self.assertIn("docs/agent-flows/README.md", report["required_flowchart_updates"])
        self.assertGreaterEqual(len(report["required_test_commands"]), 2)

    def test_flow_governor_detects_missing_flowchart_and_scaffolds_cleanly(self) -> None:
        self._build_mini_repo()
        before = audit_flowcharts(self.repo, check_changed_sync=False)
        self.assertFalse(before["passed"])
        codes = {i["code"] for i in before["blocking_issues"]}
        self.assertIn("missing_plugin_flowchart", codes)
        self.assertIn("missing_index_entry", codes)

        out = scaffold_flowchart(self.repo, "book-cardification")
        self.assertTrue(out.is_file())
        readme = self.repo / "docs/agent-flows/README.md"
        readme.write_text(
            readme.read_text(encoding="utf-8") + "\n[book-cardification](book-cardification.md)\n",
            encoding="utf-8",
        )
        after = audit_flowcharts(self.repo, check_changed_sync=False)
        self.assertTrue(after["passed"], after["blocking_issues"])

    def test_post_task_retro_generates_tiered_actions_and_markdown(self) -> None:
        self._build_mini_repo()
        run_log = self.repo / "run_log"
        run_log.mkdir()
        (run_log / "state.json").write_text(
            json.dumps({"status": "failed", "rework_tickets": [{"id": 1}, {"id": 2}]}),
            encoding="utf-8",
        )
        retro = generate_retrospective(
            self.repo,
            task="优化分类器并同步下游",
            changed_files=["plugins/mathmap/mathmap-pipeline-orchestrator/scripts/intake_triage.py"],
            run_log_dir=run_log,
            installed_plugins_dir=None,
        )
        self.assertGreaterEqual(retro["summary"]["tier1_auto_actions"], 2)
        self.assertGreaterEqual(retro["summary"]["tier2_proposal_actions"], 2)
        md = render_retro_markdown(retro)
        self.assertIn("Tier-1 自动优化项", md)
        self.assertIn("Tier-2 架构/流程优化提案", md)


if __name__ == "__main__":
    unittest.main()
