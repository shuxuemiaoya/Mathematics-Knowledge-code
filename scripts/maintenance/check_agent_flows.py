#!/usr/bin/env python3
"""Require a visible Mermaid edit for each changed agent in the Git snapshot."""
import argparse
import re
import subprocess
import sys
from pathlib import PurePosixPath

INDEX = "docs/agent-flows/README.md"
PAGES = PurePosixPath(INDEX).parent
EXTERNAL_OWNERS = {
    "scripts/qq_quark_inbox": "pan-materials-organizer",
    "scripts/quark_intake": "pan-materials-organizer",
}
SHARED_OWNERS = {
    "plugins/mathmap": "mathmap-pipeline-orchestrator",
    "plugins/materials-acquisition": "materials-acquisition-orchestrator",
}


def git(*args):
    return subprocess.check_output(["git", *args])


def names(*args):
    return {p.decode("utf-8", "surrogateescape") for p in git(*args).split(b"\0") if p}


def plugins_at(revision):
    if revision is None:
        files = names("ls-files", "-z", "--", "plugins")
    else:
        files = names("ls-tree", "-rz", "--name-only", revision, "--", "plugins")
    return {p.rsplit("/", 1)[0] for p in files if
            p.count("/") == 3 and p.endswith("/plugin.json") and not p.startswith("plugins/弃用/")}


def read_file(revision, path):
    spec = f"{revision or ''}:{path}"
    result = subprocess.run(["git", "show", spec], capture_output=True)
    return result.stdout.decode("utf-8") if result.returncode == 0 else ""


def diagrams(markdown):
    # Ignore comments, blank lines and indentation. Editing prose cannot satisfy the check.
    result = []
    for block in re.findall(r"^```mermaid[ \t]*\r?\n(.*?)^```[ \t]*\r?$",
                            markdown, re.MULTILINE | re.DOTALL):
        lines = [line.strip() for line in block.splitlines()
                 if line.strip() and not line.lstrip().startswith("%%")]
        if len(lines) >= 2:
            result.append("\n".join(lines))
    return result


def check(base, head):
    diff_target = ["--cached", base] if head is None else [base, head]
    changed = names("diff", "--no-renames", "--name-only", "-z", *diff_target, "--")
    before, after = plugins_at(base), plugins_at(head)
    affected = set()
    for path in changed:
        if path.startswith("plugins/弃用/") or path.startswith(f"{PAGES}/弃用/"):
            continue
        parts = path.split("/")
        root = "/".join(parts[:3])
        group = "/".join(parts[:2])
        if root in before | after:
            if parts[3:4] != ["reports"]:
                affected.add(parts[2])
        elif group in SHARED_OWNERS:
            affected.add(SHARED_OWNERS[group])
        elif group in EXTERNAL_OWNERS:
            if parts[2:3] not in (["inbox"], ["sample"]):
                affected.add(EXTERNAL_OWNERS[group])

    if not affected and not any(p.startswith(f"{PAGES}/") for p in changed):
        return []

    errors = []
    index = read_file(head, INDEX)
    if not diagrams(index):
        errors.append(f"缺少仓库总图：{INDEX}")
    if before != after and diagrams(index) == diagrams(read_file(base, INDEX)):
        errors.append(f"插件增删或改名须更新总图：{INDEX}")
    for root in sorted(after):
        name = root.split("/")[-1]
        page = f"{PAGES}/{name}.md"
        graph = diagrams(read_file(head, page))
        if not graph or f"]({name}.md)" not in index:
            errors.append(f"请补全 {page} 的 Mermaid 图与总览入口")
        elif name in affected and graph == diagrams(read_file(base, page)):
            errors.append(f"{name} 有变更，请同步修改并暂存分图：{page}")
    for root in sorted(before - after):
        name = root.split("/")[-1]
        if not any(p.endswith("/" + name) for p in after):
            if read_file(head, f"{PAGES}/{name}.md") or f"]({name}.md)" in index:
                errors.append(f"请同步移除已删除插件 {name} 的分图与入口")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--staged", action="store_true", help="检查暂存区与 HEAD")
    group.add_argument("--base", help="比较起始 Git 版本")
    parser.add_argument("--head", default="HEAD", help="比较结束 Git 版本")
    args = parser.parse_args()
    if args.staged:
        exists = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"],
                                stdout=subprocess.DEVNULL).returncode == 0
        base = "HEAD" if exists else subprocess.check_output(
            ["git", "hash-object", "-w", "-t", "tree", "--stdin"], input=b"").decode().strip()
        errors = check(base, None)
    else:
        errors = check(args.base, args.head)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("Agent 流程图同步检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
