"""Durable, replayable operations for the Whw archive. Paths in records are absolute."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import uuid

from whw_guard import GuardError, compute_sha256


@contextmanager
def journal_lock(path):
    """One writer for apply and rollback, including after the previous worker dies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def sync_dir(path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def save(path, state):
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as stream:
        json.dump(state, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)
    sync_dir(path.parent)


def snapshot(path):
    """Include empty directories and hidden files when checking a complete unit."""
    if path.is_symlink():
        raise GuardError(f"资料含符号链接，需人工核对：{path}")
    if path.is_file():
        return {".": compute_sha256(path)}
    if not path.is_dir():
        raise GuardError(f"文件或目录不可读：{path}")
    entries = {".": None}
    for item in sorted(path.rglob("*")):
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise GuardError(f"特殊条目需人工核对：{item}")
        entries[item.relative_to(path).as_posix()] = None if item.is_dir() else compute_sha256(item)
    return entries


def verify(path, expected):
    if snapshot(path) != expected:
        raise GuardError(f"内容已变化，请核对后恢复：{path}")


def operation(src, dst, kind, content):
    return {"source": str(src), "target": str(dst), "kind": kind, "content": content,
            "token": uuid.uuid4().hex, "phase": "prepared"}


def scratch(path, op):
    side = "src" if path == Path(op["source"]) else "dst"
    return path.with_name(f".whw-{op['token']}-{side}.tmp")


def discard(path):
    if path.is_symlink():
        raise GuardError(f"临时路径变成了符号链接：{path}")
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def copy_file(src, dst):
    # copy2 can fail when it tries to apply macOS flags to an NTFS destination.
    with open(src, "rb") as reader, open(dst, "xb") as writer:
        shutil.copyfileobj(reader, writer, 1024 * 1024)
        writer.flush()
        os.fsync(writer.fileno())
    try:
        st = os.stat(src)
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    except OSError:
        pass
    return dst


def prepare_copy(src, dst, op):
    verify(src, op["content"])
    tmp = scratch(dst, op)
    discard(tmp)  # private to this recorded operation, including interrupted copies
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, tmp, copy_function=copy_file)
        for directory, _, _ in os.walk(tmp, topdown=False):
            sync_dir(directory)
    else:
        copy_file(src, tmp)
    verify(tmp, op["content"])


def publish(dst, op):
    tmp = scratch(dst, op)
    if tmp.exists():
        if os.path.lexists(dst):
            raise GuardError(f"目标已被占用，停止写入：{dst}")
        verify(tmp, op["content"])
        tmp.rename(dst)
        sync_dir(dst.parent)
    verify(dst, op["content"])


def remove_original(path, op):
    # Detach by a same-parent rename. Partial recursive removal only affects the
    # private tree, so a restart never treats a half-removed directory as input.
    tmp = scratch(path, op)
    if os.path.lexists(path):
        if os.path.lexists(tmp):
            raise GuardError(f"源路径与暂存路径同时存在：{path}")
        verify(path, op["content"])
        path.rename(tmp)
        sync_dir(path.parent)
    discard(tmp)
    sync_dir(path.parent)


def advance(op, checkpoint):
    src, dst = Path(op["source"]), Path(op["target"])
    phase = op["phase"]
    if phase == "done":
        return
    if phase == "prepared":
        if op["kind"] == "dedup":
            verify(src, op["content"])
            verify(dst, op["content"])
        else:
            if os.path.lexists(dst):
                raise GuardError(f"目标与预检时不一致：{dst}")
            prepare_copy(src, dst, op)
        op["phase"] = "publishing"
        checkpoint()
    if op["kind"] == "dedup":
        verify(dst, op["content"])
    else:
        publish(dst, op)
    if op["kind"] != "copy":
        remove_original(src, op)
    op["phase"] = "done"
    checkpoint()


def undo(op, checkpoint):
    """Reverse even an operation interrupted between its rename and checkpoint."""
    src, dst = Path(op["source"]), Path(op["target"])
    phase = op["phase"]
    if phase == "undone":
        return
    if phase == "prepared" or (phase == "publishing" and scratch(dst, op).exists()):
        # Record cancellation before removing the only evidence of an unpublished copy.
        op["phase"] = "canceling"
        checkpoint()
    if op["phase"] == "canceling":
        verify(src, op["content"])
        discard(scratch(dst, op))
    else:
        if phase in {"publishing", "done"}:
            verify(dst, op["content"])
            if op["kind"] != "copy":
                if os.path.lexists(src):
                    verify(src, op["content"])
                else:
                    prepare_copy(dst, src, op)
            op["phase"] = "restoring"
            checkpoint()
        if op["phase"] == "restoring":
            if op["kind"] != "copy":
                publish(src, op)
            op["phase"] = "restored"
            checkpoint()
        if op["kind"] != "dedup":
            verify(src, op["content"])
            remove_original(dst, op)
    op["phase"] = "undone"
    checkpoint()
