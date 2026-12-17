"""Subject selection and target/artifact identity shared by MathMap plugins."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path


PROFILE_FILE = Path(__file__).resolve().parent / "mathmap-pipeline-orchestrator/contracts/subjects.json"
VAULT_MARKER = ".mathmap-vault.json"


def subject_keys() -> tuple[str, ...]:
    profiles = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
    codes = []
    for key, profile in profiles.items():
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", key) or not re.fullmatch(r"[0-9]{3}", profile.get("code", "")):
            raise ValueError(f"无效的学科注册项: {key}")
        codes.append(profile["code"])
    if len(codes) != len(set(codes)):
        raise ValueError("学科码必须唯一")
    return tuple(profiles)


def subject_profile(subject: str = "math") -> dict:
    subject_keys()
    profiles = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
    if subject not in profiles:
        raise ValueError(f"未知学科配置: {subject}")
    return profiles[subject]


def subject_identity(subject: str) -> dict[str, str]:
    profile = json.dumps(subject_profile(subject), ensure_ascii=False, sort_keys=True)
    return {"key": subject, "sha256": hashlib.sha256(profile.encode("utf-8")).hexdigest()}


def vault_subject(vault: Path) -> str:
    marker = Path(vault) / VAULT_MARKER
    if not marker.is_file():
        return "math"
    subject = json.loads(marker.read_text(encoding="utf-8"))["subject"]
    subject_profile(subject)
    return subject


def artifact_subject(book: dict, *, expected: str | None = None) -> str:
    identity = book.get("subject_profile")
    subject = identity["key"] if identity else "math"
    if expected is not None and subject != expected:
        raise ValueError(f"来源学科 {subject} 与目标学科 {expected} 不一致")
    if identity and identity != subject_identity(subject):
        raise ValueError("来源使用的学科配置已变化，需要重新审核交接包")
    if subject != "math" and book.get("subject_code") != subject_profile(subject)["code"]:
        raise ValueError("来源学科码与学科配置不一致")
    if subject == "math" and book.get("subject_code") in {subject_profile(k)["code"] for k in subject_keys() if k != "math"}:
        raise ValueError("非数学资料必须声明学科配置")
    return subject


def master_canvas_rel(vault: Path) -> str:
    return "canvas/" + subject_profile(vault_subject(vault))["master_canvas"]


def content_directory(vault: Path, requested: str = "Mathmap") -> str:
    marker = Path(vault) / VAULT_MARKER
    if requested != "Mathmap" or not marker.is_file():
        return requested
    directory = json.loads(marker.read_text(encoding="utf-8")).get("content_directory", requested)
    if not isinstance(directory, str) or directory in {".", ".."} or not directory.strip() or "/" in directory or "\\" in directory:
        raise ValueError("未知知识图谱目录")
    return directory
