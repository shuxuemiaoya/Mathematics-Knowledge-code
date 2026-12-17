"""Profile-selected discipline review; the common pipeline owns no subject branch."""
from __future__ import annotations

import importlib
from pathlib import Path
from subject_profiles import subject_profile

ROOT = Path(__file__).resolve().parent


def _hook(name):
    module, function = name.split(":", 1)
    return getattr(importlib.import_module(module), function)


def review_payload(artifact):
    current, legacy = artifact.get("subject_review"), artifact.get("physics_review")
    if current is not None and legacy is not None and current != legacy:
        raise ValueError("subject_review 与旧学科审核字段冲突")
    return current if current is not None else (legacy or {})


def validate_review(subject, artifact, bodies, concepts, book):
    profile = subject_profile(subject)
    payload = review_payload(artifact)
    if profile.get("reviewer"):
        return _hook(profile["reviewer"])(payload, bodies, concepts, book)
    if payload:
        raise ValueError(f"学科 {subject} 尚未配置扩展审核器")
    return {}


def render_card(subject, card):
    renderer = subject_profile(subject).get("card_renderer")
    if not renderer:
        raise ValueError(f"学科 {subject} 尚未配置扩展原子呈现器")
    return _hook(renderer)(card)


def prompt_context(subject):
    profile = subject_profile(subject)
    paths = [ROOT / p for p in profile.get("prompt_overlays", [])]
    if any(not p.resolve().is_relative_to(ROOT) or not p.is_file() for p in paths):
        raise ValueError("学科提示词必须存在于公共插件内")
    return {"subject_key": subject, "subject_rules": "\n\n".join(p.read_text(encoding="utf-8") for p in paths)}
