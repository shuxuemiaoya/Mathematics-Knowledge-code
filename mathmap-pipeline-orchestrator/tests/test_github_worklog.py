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

            # One push carries commit 1 and its work record together.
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

            # Uncommitted work and its worklog are committed and pushed together.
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

    def test_work_and_log_exist_in_same_commit_before_one_push(self) -> None:
        from unittest.mock import patch
        import github_worklog as gw
        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            (vault / "Mathmap/知识点/知识点-函数.md").write_text("函数正文。\n", encoding="utf-8")
            real_push = gw._git_push_non_interactive
            def inspect_then_push(v, remote, branch, **kwargs):
                head_log = _git(v, "show", "HEAD:Mathmap/工作记录.md")
                self.assertIn("完成函数入库，门禁通过", head_log)
                self.assertIn("知识点-函数.md", head_log)
                self.assertEqual(_git(v, "show", "HEAD:Mathmap/知识点/知识点-函数.md"), "函数正文。")
                return real_push(v, remote, branch, **kwargs)
            with patch.object(gw, "_git_push_non_interactive", side_effect=inspect_then_push) as push:
                res = push_and_sync(vault, note="完成函数入库，门禁通过")
            self.assertEqual(push.call_count, 1)
            self.assertTrue(res["combined_upload"])
            self.assertEqual(res["push_count"], 1)
            self.assertEqual(_git(vault, "rev-list", "--count", "HEAD"), "1")
            self.assertEqual(_git(vault, "rev-parse", "HEAD"), _git(vault, "rev-parse", "origin/main"))
            self.assertEqual(_git(vault, "status", "--porcelain"), "")

    def test_failed_push_retains_combined_batch_and_retry_does_not_duplicate_it(self) -> None:
        from unittest.mock import patch
        import github_worklog as gw
        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            (vault / "Mathmap/知识点/知识点-函数.md").write_text("函数\n", encoding="utf-8")
            failure = subprocess.CompletedProcess([], 1, stdout="", stderr="simulated network failure")
            with patch.object(gw, "_git_push_non_interactive", return_value=failure) as push:
                with self.assertRaisesRegex(RuntimeError, "remain together in local commit"):
                    push_and_sync(vault, note="完成函数入库")
            self.assertEqual(push.call_count, 1)
            head = _git(vault, "rev-parse", "HEAD")
            log = (vault / "Mathmap/工作记录.md").read_bytes()
            self.assertIn("完成函数入库", log.decode())
            self.assertEqual(sync_worklog(vault)["status"], "pending_upload")
            self.assertEqual((vault / "Mathmap/工作记录.md").read_bytes(), log)
            retry = push_and_sync(vault)
            self.assertTrue(retry["push_succeeded"])
            self.assertEqual(retry["recorded_entries"], 1)
            self.assertEqual(_git(vault, "rev-parse", "HEAD"), head)
            self.assertEqual((vault / "Mathmap/工作记录.md").read_bytes(), log)
            self.assertFalse(sync_worklog(vault)["updated"])

    def test_scoped_upload_preserves_unrelated_staging_and_always_includes_worklog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            (vault / "unrelated.md").write_text("其他任务\n", encoding="utf-8")
            _git(vault, "add", "unrelated.md")
            path = "Mathmap/知识点/知识点-函数.md"
            (vault / path).write_text("函数\n", encoding="utf-8")
            res = push_and_sync(vault, paths=[path], note="仅上传函数")
            published = _git(vault, "ls-tree", "-r", "--name-only", res["published_sha"])
            self.assertIn(path, published)
            self.assertIn("Mathmap/工作记录.md", published)
            self.assertNotIn("unrelated.md", published)
            self.assertEqual(_git(vault, "diff", "--cached", "--name-only"), "unrelated.md")
            self.assertNotIn("unrelated.md", (vault / "Mathmap/工作记录.md").read_text())

    def test_second_upload_records_only_new_work_and_repeat_creates_no_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            (vault / "Mathmap/知识点/知识点-集合.md").write_text("集合\n", encoding="utf-8")
            first = push_and_sync(vault, note="集合入库")
            (vault / "Mathmap/知识点/知识点-函数.md").write_text("函数\n", encoding="utf-8")
            second = push_and_sync(vault, note="函数入库")
            self.assertEqual(second["recorded_entries"], 2)
            self.assertEqual(_git(vault, "rev-list", "--count", "HEAD"), "2")
            self.assertEqual(second["snapshot"]["knowledge"], 2)
            before = (vault / "Mathmap/工作记录.md").read_bytes()
            repeat = push_and_sync(vault)
            self.assertEqual(repeat["recorded_entries"], 2)
            self.assertEqual(repeat["published_sha"], second["published_sha"])
            self.assertEqual((vault / "Mathmap/工作记录.md").read_bytes(), before)
            self.assertNotEqual(first["published_sha"], second["published_sha"])

    def test_commit_failure_restores_log_and_keeps_original_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            kp = "Mathmap/知识点/知识点-集合.md"
            (vault / kp).write_text("集合\n", encoding="utf-8")
            _git(vault, "add", kp)
            before = (vault / "Mathmap/工作记录.md").read_bytes()
            hook = vault / ".git/hooks/pre-commit"
            hook.write_text("#!/bin/sh\nexit 1\n")
            hook.chmod(0o755)
            with self.assertRaises(subprocess.CalledProcessError):
                push_and_sync(vault)
            self.assertEqual((vault / "Mathmap/工作记录.md").read_bytes(), before)
            self.assertEqual(_git(vault, "diff", "--cached", "--name-only"), kp)

    def test_dry_run_does_not_record_stage_commit_or_push(self) -> None:
        from unittest.mock import patch
        import github_worklog as gw
        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            (vault / "Mathmap/知识点/知识点-集合.md").write_text("集合\n", encoding="utf-8")
            before = (vault / "Mathmap/工作记录.md").read_bytes()
            with patch.object(gw, "_git_push_non_interactive") as push:
                result = push_and_sync(vault, dry_run=True)
            self.assertEqual(result["status"], "dry_run")
            push.assert_not_called()
            self.assertEqual((vault / "Mathmap/工作记录.md").read_bytes(), before)
            self.assertEqual(_git(vault, "diff", "--cached", "--name-only"), "")

    def test_separate_worklog_upload_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault, _ = self._init_vault_and_remote(Path(tmp))
            with self.assertRaisesRegex(ValueError, "uploaded together"):
                push_and_sync(vault, push_worklog=False)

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

    def test_cli_saves_complete_receipt_and_prints_only_a_summary(self) -> None:
        import contextlib
        import io
        import json
        from github_worklog import main
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault, _ = self._init_vault_and_remote(root)
            (vault/'Mathmap/知识点/知识点-集合.md').write_text('集合\n', encoding='utf-8')
            report = root/'push-result.json'
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(['push',str(vault),'--note','已完成集合入库','--out',str(report)])
            self.assertEqual(code,0)
            self.assertTrue(json.loads(report.read_text())['push_succeeded'])
            summary = json.loads(output.getvalue())
            self.assertNotIn('preflight',summary)
            self.assertIn('report',summary)


if __name__ == "__main__":
    unittest.main()
