"""Subject selection and target/artifact identity shared by KnowledgeGraph / MathMap plugins."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path


PROFILE_FILE = Path(__file__).resolve().parent / "mathmap-pipeline-orchestrator/contracts/subjects.json"
KG_VAULT_MARKER = ".kg-vault.json"
VAULT_MARKER = ".mathmap-vault.json"
DEFAULT_NEW_CONTENT_DIR = "KnowledgeGraph"
LEGACY_CONTENT_DIR = "Mathmap"


def _read_vault_marker(vault: Path) -> dict:
    v = Path(vault)
    for name in (KG_VAULT_MARKER, VAULT_MARKER):
        marker = v / name
        if marker.is_file():
            return json.loads(marker.read_text(encoding="utf-8"))
    return {}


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
    data = _read_vault_marker(vault)
    if not data or "subject" not in data:
        return "math"
    subject = data["subject"]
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


MATH_VIEW = "BSBSRJA"
MATH_VIEW_ROOT = f"canvas/{MATH_VIEW}"
MATH_VIEW_MASTER = f"{MATH_VIEW_ROOT}/miaomathmap.canvas"


def uses_lesson_canvas(vault: Path, output_dir: str = "Mathmap") -> bool:
    return content_directory(vault, output_dir) == DEFAULT_NEW_CONTENT_DIR and vault_subject(vault) == "math"


def canvas_root_rel(vault: Path, output_dir: str = "Mathmap") -> str:
    return MATH_VIEW_ROOT if uses_lesson_canvas(vault, output_dir) else "canvas"


def master_canvas_rel(vault: Path, output_dir: str = "Mathmap") -> str:
    return canvas_root_rel(vault, output_dir) + "/" + subject_profile(vault_subject(vault))["master_canvas"]


def published_canvas(output_dir: str, root: str, source: str) -> str:
    """Keep package keys unchanged. Only their published destinations are view scoped."""
    parts = Path(source).parts
    if len(parts) < 3 or parts[0] != "canvas" or ".." in parts or not source.endswith(".canvas"):
        raise ValueError("Invalid source canvas path: " + source)
    if root == MATH_VIEW_ROOT and parts[1] not in ("一层", "二层", "三层", "四层"):
        raise ValueError("Invalid BSBSRJA layer: " + source)
    return f"{output_dir}/{root}/" + "/".join(parts[1:])


def canvas_parts(rel: str) -> tuple[str, ...]:
    """Path components used for layer checks on both source and published files."""
    if rel.startswith(MATH_VIEW_ROOT + "/"):
        return ("canvas", *Path(rel).parts[2:])
    return Path(rel).parts


def content_directory(vault: Path, requested: str = "Mathmap") -> str:
    """Resolve the vault's graph content directory.

    Supports both migrated `KnowledgeGraph/` vaults (via `.kg-vault.json` or on-disk presence)
    and existing `Mathmap/` vaults seamlessly without breaking legacy callers.
    """
    v = Path(vault)
    if requested not in {"Mathmap", "auto"}:
        return requested
    data = _read_vault_marker(v)
    if "content_directory" in data:
        directory = data["content_directory"]
        if not isinstance(directory, str) or directory in {".", ".."} or not directory.strip() or "/" in directory or "\\" in directory:
            raise ValueError("未知知识图谱目录")
        return directory
    if (v / DEFAULT_NEW_CONTENT_DIR).is_dir() and not (v / LEGACY_CONTENT_DIR).is_dir():
        return DEFAULT_NEW_CONTENT_DIR
    return LEGACY_CONTENT_DIR if requested == "Mathmap" else DEFAULT_NEW_CONTENT_DIR


def linker_state_dir_name(vault: Path, output_dir: str | None = None) -> str:
    """Return `.kg-linker` for KnowledgeGraph vaults or `.mathmap-linker` when present/legacy."""
    v = Path(vault)
    out = output_dir or content_directory(v)
    root = v / out
    data = _read_vault_marker(v)
    if isinstance(data.get("linker_state_dir"), str) and data["linker_state_dir"].strip():
        return data["linker_state_dir"].strip()
    if (root / ".kg-linker").is_dir() and not (root / ".mathmap-linker").is_dir():
        return ".kg-linker"
    if (root / ".mathmap-linker").is_dir():
        return ".mathmap-linker"
    return ".kg-linker" if out == DEFAULT_NEW_CONTENT_DIR else ".mathmap-linker"


def explanatory_knowledge_dir(vault: Path, output_dir: str | None = None) -> str:
    """Return `讲解性知识点` for upgraded vaults or `知识点` for pre-migration vaults."""
    v = Path(vault)
    out = output_dir or content_directory(v)
    root = v / out
    data = _read_vault_marker(v)
    if isinstance(data.get("explanatory_knowledge_dir"), str) and data["explanatory_knowledge_dir"].strip():
        return data["explanatory_knowledge_dir"].strip()
    if (root / "讲解性知识点").is_dir():
        return "讲解性知识点"
    if (root / "知识点").is_dir():
        return "知识点"
    return "讲解性知识点" if out == DEFAULT_NEW_CONTENT_DIR else "知识点"


def summary_knowledge_dir(vault: Path, output_dir: str | None = None) -> str:
    data = _read_vault_marker(Path(vault))
    if isinstance(data.get("summary_knowledge_dir"), str) and data["summary_knowledge_dir"].strip():
        return data["summary_knowledge_dir"].strip()
    return "总结性知识点"


def multi_source_explanation_dir(vault: Path, output_dir: str | None = None) -> str:
    v = Path(vault)
    out = output_dir or content_directory(v)
    root = v / out
    exp_dir = explanatory_knowledge_dir(v, out)
    if (root / f"{exp_dir}/多源讲解").is_dir():
        return f"{exp_dir}/多源讲解"
    if (root / "知识讲解").is_dir() and exp_dir == "知识点":
        return "知识讲解"
    return f"{exp_dir}/多源讲解"
