#!/usr/bin/env python3
"""Unit tests for scripts/github_worklog.py."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ORCH_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(ORCH_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(ORCH_SCRIPTS))

from github_worklog import push_and_sync, sync_worklog
from pipeline_state import advance_stage, configure_github_publish, init_run


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


class TestGithubWorklog(unittest.TestCase):
    def _init_vault_and_remote(self, root: Path) -> tuple[Path, Path]:
        remote = root / "remote.git"
        subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
        vault = root / "vault"
        vault.mkdir()
        _git(vault, "init", "-b", "main")
        _git(vault, "config", "user.name", "Test")
        _git(vault, "config", "user.email", "test@example.com")
        _git(vault, "remote", "add", "origin", str(remote))
        (vault / "Mathmap/知识点").mkdir(parents=True)
        (vault / "Mathmap/工作记录.md").write_text("stale local-only text\n", encoding="utf-8")
        return vault, remote

    def test_unpushed_commits_are_excluded_from_worklog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            (vault / "Mathmap/知识点/知识点-集合的概念.md").write_text("# 集合\n", encoding="utf-8")
            _git(vault, "add", "-A")
            _git(vault, "commit", "-m", "local unpushed commit")

            res = sync_worklog(vault, branch="main")
            self.assertEqual(res["status"], "cleared_unpushed")
            self.assertIsNone(res["remote_sha"])
            text = (vault / "Mathmap/工作记录.md").read_text(encoding="utf-8")
            self.assertIn("暂无已上传 GitHub 的同步记录", text)
            self.assertNotIn("local unpushed commit", text)
            self.assertNotIn("知识点-集合的概念", text)

    def test_push_syncs_only_pushed_commits_and_tracks_deltas_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            (vault / "Mathmap/知识点/知识点-集合的概念.md").write_text("定义\n", encoding="utf-8")
            (vault / "Mathmap/概念或公式/概念").mkdir(parents=True)
            (vault / "Mathmap/概念或公式/概念/概念-集合.md").write_text("总体\n", encoding="utf-8")
            _git(vault, "add", "-A")
            _git(vault, "commit", "-m", "feat: add chapter 1 sets")

            # Push commit 1 -> updates 工作记录.md
            res1 = push_and_sync(vault, branch="main", note="首次上传第一章")
            self.assertEqual(res1["status"], "synced")
            self.assertTrue(res1["push_succeeded"])
            self.assertEqual(res1["recorded_entries"], 1)
            wl1 = (vault / "Mathmap/工作记录.md").read_text(encoding="utf-8")
            self.assertIn("上传批次 #001", wl1)
            self.assertIn("feat: add chapter 1 sets", wl1)
            self.assertIn("首次上传第一章", wl1)
            self.assertIn("知识点-集合的概念.md", wl1)

            # Repeat sync -> strictly idempotent
            rep1 = sync_worklog(vault, branch="main")
            self.assertEqual(rep1["status"], "up_to_date")
            self.assertFalse(rep1["updated"])

            # Make two local commits, push ONLY the first one (create an unpushed second commit ahead of remote)
            (vault / "Mathmap/知识点/知识点-函数概念.md").write_text("函数\n", encoding="utf-8")
            _git(vault, "add", "Mathmap/知识点/知识点-函数概念.md")
            _git(vault, "commit", "-m", "feat: add ch3 function")
            pushed_sha2 = _git(vault, "rev-parse", "HEAD")

            (vault / "Mathmap/知识点/知识点-未推送三角函数.md").write_text("未推送\n", encoding="utf-8")
            _git(vault, "add", "Mathmap/知识点/知识点-未推送三角函数.md")
            _git(vault, "commit", "-m", "feat: unpushed ch5 trig")

            # Push ONLY pushed_sha2 to origin/main, leaving unpushed commit local
            _git(vault, "push", "origin", f"{pushed_sha2}:refs/heads/main")

            res2 = sync_worklog(vault, branch="main")
            self.assertEqual(res2["status"], "synced")
            self.assertEqual(res2["remote_sha"], pushed_sha2)
            self.assertEqual(res2["recorded_entries"], 2)
            wl2 = (vault / "Mathmap/工作记录.md").read_text(encoding="utf-8")
            self.assertIn("上传批次 #002", wl2)
            self.assertIn("feat: add ch3 function", wl2)
            self.assertIn("知识点-函数概念.md", wl2)
            self.assertNotIn("unpushed ch5 trig", wl2)
            self.assertNotIn("知识点-未推送三角函数", wl2)

    def test_push_failure_does_not_modify_worklog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp) / "vault"
            vault.mkdir()
            _git(vault, "init", "-b", "main")
            _git(vault, "config", "user.name", "Test")
            _git(vault, "config", "user.email", "test@example.com")
            _git(vault, "remote", "add", "origin", "/nonexistent/missing-remote.git")
            (vault / "Mathmap").mkdir()
            (vault / "Mathmap/工作记录.md").write_text("INITIAL_SENTINEL\n", encoding="utf-8")
            _git(vault, "add", "-A")
            _git(vault, "commit", "-m", "local")

            with self.assertRaises(RuntimeError):
                push_and_sync(vault, branch="main")
            self.assertEqual((vault / "Mathmap/工作记录.md").read_text(encoding="utf-8"), "INITIAL_SENTINEL\n")

    def test_auto_commit_and_push_worklog_clean_tree_and_stage8(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault, remote = self._init_vault_and_remote(root)
            run_dir = root / "orch_run"
            init_run(run_dir, source="book.md", route="textbook-knowledge", target_vault=str(vault))
            for st in ("stage0_triage", "stage1_upstream_cut", "stage2_gate1_chunks", "stage3_linker_import", "stage4_gate2_linker", "stage5_curator_govern", "stage6_gate3_final"):
                advance_stage(run_dir, st)

            # Uncommitted changes in working tree -> push_and_sync auto-commits, pushes, updates 工作记录.md, and pushes worklog commit cleanly
            (vault / "Mathmap/知识点/知识点-诱导公式一.md").write_text("诱导公式一正文。\n", encoding="utf-8")
            res = push_and_sync(vault, branch="main", commit_message="feat: add formula 1", auto_commit=True, push_worklog=True)
            self.assertTrue(res["push_succeeded"])
            self.assertIn("auto_committed_sha", res)
            self.assertIn("worklog_pushed_sha", res)
            self.assertEqual(_git(vault, "status", "--porcelain"), "")

            # Remote itself contains updated 工作记录.md without creating infinite loop on repeat sync
            remote_wl = _git(vault, "show", "origin/main:Mathmap/工作记录.md")
            self.assertIn("上传批次 #001", remote_wl)
            self.assertIn("知识点-诱导公式一.md", remote_wl)

            rep = sync_worklog(vault, branch="main")
            self.assertEqual(rep["status"], "up_to_date")
            self.assertFalse(rep["updated"])

            pub_state = configure_github_publish(run_dir, enabled=True, artifact="push.json")
            self.assertEqual(pub_state["stages"]["stage8_github_publish"]["status"], "passed")
            self.assertEqual(pub_state["status"], "completed")

    def test_preflight_blocks_unexpected_deletions_and_forbidden_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            kp = vault / "Mathmap/知识点/知识点-集合.md"
            kp.write_text("定义\n", encoding="utf-8")
            _git(vault, "add", "-A")
            _git(vault, "commit", "-m", "init")
            push_and_sync(vault, branch="main")

            # 1. Deleting a tracked file without planned_deletions MUST block pre-push auto-commit
            kp.unlink()
            with self.assertRaises(RuntimeError) as ctx:
                push_and_sync(vault, branch="main")
            self.assertIn("unexpected deletions", str(ctx.exception))

            # Allowing the exact planned deletion succeeds cleanly
            res = push_and_sync(vault, branch="main", planned_deletions=["Mathmap/知识点/知识点-集合.md"])
            self.assertTrue(res["push_succeeded"])

            # 2. Leaked .mathmap-runs/ cache file MUST block pre-push auto-commit
            leak = vault / ".mathmap-runs/run-1/state.json"
            leak.parent.mkdir(parents=True)
            leak.write_text("{}", encoding="utf-8")
            with self.assertRaises(RuntimeError) as ctx2:
                push_and_sync(vault, branch="main")
            self.assertIn("forbidden staging/secret files", str(ctx2.exception))

    def test_worklog_followup_push_failure_rolls_back_local_worklog_commit(self) -> None:
        from unittest.mock import patch
        import github_worklog as gw

        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            (vault / "Mathmap/知识点/知识点-函数.md").write_text("函数\n", encoding="utf-8")

            real_push = gw._git_push_non_interactive
            call_count = {"n": 0}

            def flaky_push(v: Path, remote: str, branch: str, *, dry_run: bool = False):
                call_count["n"] += 1
                if call_count["n"] == 1:
                    return real_push(v, remote, branch, dry_run=dry_run)
                return subprocess.CompletedProcess([], 1, stdout="", stderr="simulated network failure")

            with patch.object(gw, "_git_push_non_interactive", side_effect=flaky_push):
                with self.assertRaises(RuntimeError) as ctx:
                    push_and_sync(vault, branch="main")
            self.assertIn("rolled back local worklog commit", str(ctx.exception))
            # Local HEAD must still be the pushed business commit (not an unpushed docs(worklog) commit)
            head_msg = _git(vault, "log", "-1", "--pretty=%s")
            self.assertNotIn("docs(worklog)", head_msg)
            self.assertEqual((vault / "Mathmap/工作记录.md").read_text(encoding="utf-8"), "stale local-only text\n")

    def test_snapshot_counts_global_miaomathmap_canvas_as_canvas_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            master = vault / "Mathmap/canvas/miaomathmap.canvas"
            master.parent.mkdir(parents=True, exist_ok=True)
            master.write_text('{"nodes":[],"edges":[]}\n', encoding="utf-8")
            res = push_and_sync(vault, branch="main")
            self.assertTrue(res["push_succeeded"])
            self.assertEqual(res["snapshot"]["canvas_root"], 1)
            self.assertGreaterEqual(res["snapshot"]["canvas_total"], 1)
            wl_text = (vault / "Mathmap/工作记录.md").read_text(encoding="utf-8")
            self.assertIn("总图 `1`", wl_text)


if __name__ == "__main__":
    unittest.main()
