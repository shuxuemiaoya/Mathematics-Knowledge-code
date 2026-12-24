from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote, unquote


class GraphError(RuntimeError):
    """Base error for deterministic pipeline failures."""


class ConfigurationError(GraphError):
    """Raised when a frozen interface is missing or inconsistent."""


class ReviewRequired(GraphError):
    """Raised when a semantic choice has not been reviewed."""


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_text(value: str) -> str:
    return sha256_bytes(value.encode("utf-8"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise ConfigurationError(f"Cannot read JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ConfigurationError(f"JSON root must be an object: {path}")
    return value


def write_text_atomic(path: Path, text: str, overwrite: bool = False) -> None:
    path = path.resolve()
    if path.exists() and not overwrite:
        raise ConfigurationError(f"Output exists; explicit overwrite required: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def write_json_atomic(path: Path, value: dict[str, Any], overwrite: bool = False) -> None:
    write_text_atomic(
        path,
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        overwrite=overwrite,
    )


def pdf_page_count(path: Path) -> int:
    try:
        import pymupdf
        return pymupdf.open(str(path)).page_count
    except Exception:
        pass
    try:
        import fitz
        return fitz.open(str(path)).page_count
    except Exception:
        pass
    try:
        from pypdf import PdfReader
        count = len(PdfReader(str(path)).pages)
    except Exception as exc:
        raise ConfigurationError(f"Cannot inspect PDF {path}: {exc}") from exc
    if count < 1:
        raise ConfigurationError(f"PDF has no pages: {path}")
    return count



def resolve_inside(root: Path, relative: str | Path) -> Path:
    root = root.resolve()
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ConfigurationError(f"Path escapes root {root}: {relative}") from exc
    return candidate


def safe_name(value: str, fallback: str = "node", max_chars: int = 36) -> str:
    """Normalize one generated path component to the vault filename policy.

    Generated titles may contain only Unicode letters, Unicode digits, and
    underscores.  A conventional alphanumeric file suffix is preserved so
    that Markdown, JSON, Canvas, and image artifacts remain usable.
    The filename is capped to max_chars (default 36) to prevent Windows
    MAX_PATH and git clone/checkout failures.
    """

    def split_suffix(raw: str) -> tuple[str, str]:
        suffix = Path(raw).suffix
        if suffix and re.fullmatch(r"\.[A-Za-z0-9]{1,10}", suffix):
            return raw[: -len(suffix)].rstrip(". "), suffix
        return raw.rstrip(". "), ""

    def normalize_stem(raw: str) -> str:
        return "".join(character if character == "_" or character.isalnum() else "_" for character in raw)

    stem, suffix = split_suffix(str(value))
    normalized = normalize_stem(stem)
    if not normalized.strip("_"):
        fallback_stem, fallback_suffix = split_suffix(str(fallback))
        normalized = normalize_stem(fallback_stem).strip("_") or "node"
        if not suffix:
            suffix = fallback_suffix
    budget = max(1, max_chars - len(suffix))
    trimmed = normalized[:budget].rstrip(". ") or "node"
    return f"{trimmed}{suffix}"


def prune_empty_directories(root: Path) -> list[str]:
    """Remove empty generated directories below ``root`` without deleting files."""
    root = root.resolve()
    if not root.is_dir():
        return []
    removed: list[str] = []
    directories = sorted(
        (path for path in root.rglob("*") if path.is_dir() and not path.is_symlink()),
        key=lambda path: len(path.parts),
        reverse=True,
    )
    for directory in directories:
        try:
            directory.rmdir()
        except OSError:
            continue
        removed.append(str(directory.resolve()))
    return removed


def bounded_output_path(root: Path, desired: Path, max_length: int, identity: str) -> Path:
    """Keep generated paths inside the graph and below a conservative Windows budget."""
    root = root.resolve()
    desired = desired.resolve()
    try:
        desired.relative_to(root)
    except ValueError as exc:
        raise ConfigurationError("Generated output escaped graph root") from exc
    if max_length < 160 or max_length > 320:
        raise ConfigurationError("content.max_path_length must be between 160 and 320")
    if len(str(desired)) <= max_length:
        return desired
    suffix = desired.suffix or ".md"
    digest = sha256_text(f"{identity}\n{desired}")[:16]
    compact = (root / "_compact" / f"{digest}{suffix}").resolve()
    if len(str(compact)) > max_length:
        raise ConfigurationError(f"Graph root leaves no safe output-path budget: {root}")
    return compact


def markdown_target(from_note: Path, to_note: Path) -> str:
    relative = os.path.relpath(to_note, from_note.parent).replace("\\", "/")
    return quote(relative, safe="/%._-~")


def markdown_link(label: str, from_note: Path, to_note: Path) -> str:
    return f"[{label}]({markdown_target(from_note, to_note)})"


def obsidian_target(to_note: Path, vault_root: Path) -> str:
    target = to_note.resolve()
    root = vault_root.resolve()
    try:
        return target.relative_to(root).as_posix()
    except ValueError as exc:
        raise ConfigurationError(f"Obsidian embed target is outside the vault: {target}") from exc


def obsidian_embed(to_note: Path, vault_root: Path) -> str:
    return f"![[{obsidian_target(to_note, vault_root)}]]"


MARKDOWN_LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(([^)]+)\)")
IMAGE_LINK_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
OBSIDIAN_EMBED_RE = re.compile(r"!\[\[([^\]]+)\]\]")
ALL_MARKDOWN_LINK_RE = re.compile(r"(!?\[[^\]]*\]\()([^)]+)(\))")
HTML_IMAGE_RE = re.compile(r"(<img\b[^>]*?\bsrc=[\"'])([^\"']+)([\"'])", re.IGNORECASE)


def rebase_local_links(
    text: str,
    from_note: Path,
    to_note: Path,
    relocations: list[tuple[Path, Path]] | None = None,
) -> str:
    """Keep local link identity while making it resolve from a moved note."""
    roots = [(source.resolve(), target.resolve()) for source, target in (relocations or [])]

    def destination(value: str) -> str | None:
        clean = value.strip().strip("<>")
        if not clean or clean.startswith(("http://", "https://", "data:", "#")):
            return None
        anchor = ""
        if "#" in clean:
            clean, fragment = clean.split("#", 1)
            anchor = f"#{fragment}"
        target = (from_note.parent / unquote(clean)).resolve()
        for source_root, target_root in roots:
            try:
                relative = target.relative_to(source_root)
            except ValueError:
                continue
            target = target_root / relative
            break
        if not target.exists():
            return None
        return f"{markdown_target(to_note, target)}{anchor}"

    def replace_markdown(match: re.Match[str]) -> str:
        rewritten = destination(match.group(2))
        return match.group(0) if rewritten is None else f"{match.group(1)}{rewritten}{match.group(3)}"

    def replace_html(match: re.Match[str]) -> str:
        rewritten = destination(match.group(2))
        return match.group(0) if rewritten is None else f"{match.group(1)}{rewritten}{match.group(3)}"

    return HTML_IMAGE_RE.sub(replace_html, ALL_MARKDOWN_LINK_RE.sub(replace_markdown, text))


def normalize_anchor_image_links(text: str) -> str:
    """Normalize local image destinations to basenames so rebased relative paths don't break anchors."""
    def _norm_md(match: re.Match[str]) -> str:
        prefix, dest, suffix = match.group(1), match.group(2).strip(), match.group(3)
        if not dest or dest.startswith(("http://", "https://", "data:", "#")):
            return match.group(0)
        base = Path(unquote(dest.split("#", 1)[0])).name
        return f"{prefix}{base}{suffix}" if base else match.group(0)

    def _norm_html(match: re.Match[str]) -> str:
        prefix, dest, suffix = match.group(1), match.group(2).strip(), match.group(3)
        if not dest or dest.startswith(("http://", "https://", "data:", "#")):
            return match.group(0)
        base = Path(unquote(dest.split("#", 1)[0])).name
        return f"{prefix}{base}{suffix}" if base else match.group(0)

    out = re.sub(r"(!\[[^\]]*\]\()([^)]+)(\))", _norm_md, text)
    return HTML_IMAGE_RE.sub(_norm_html, out)


def anchor_text_matches(actual_line: str, expected_anchor: str) -> bool:
    """Compare a source line to a drift anchor, tolerating rebased local image paths."""
    actual = str(actual_line).strip()
    expected = str(expected_anchor).strip()
    if actual == expected:
        return True
    if ("![" in actual or "<img" in actual.lower()) and (
        "![" in expected or "<img" in expected.lower()
    ):
        return normalize_anchor_image_links(actual) == normalize_anchor_image_links(expected)
    return False


def local_markdown_destinations(text: str) -> Iterable[str]:
    for pattern in (MARKDOWN_LINK_RE, IMAGE_LINK_RE):
        for match in pattern.finditer(text):
            value = match.group(1).strip().strip("<>")
            if not value or value.startswith(("http://", "https://", "#", "data:")):
                continue
            yield unquote(value.split("#", 1)[0])


def obsidian_embed_destinations(text: str) -> Iterable[str]:
    for match in OBSIDIAN_EMBED_RE.finditer(text):
        value = match.group(1).strip()
        if not value:
            continue
        value = value.split("|", 1)[0].split("#", 1)[0].strip()
        if value:
            yield value


def lexical_signature(text: str) -> str:
    """Hash lexical content while allowing Markdown-only presentation changes."""
    text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.DOTALL)
    text = re.sub(r"<!--\s*(?:question|answer)-source:(?:start|end)\s*-->", "", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"(?m)^\s*(?:#{1,6}|>|[-+*])\s*", "", text)
    return sha256_text(re.sub(r"\s+", "", text))


def resolve_profile_path(path: Path) -> Path:
    """Resolve either a profile JSON file or a staging directory containing question-type-profile.json/profile.json."""
    resolved = path.expanduser().resolve()
    if resolved.is_dir():
        for cand_name in ("question-type-profile.json", "profile.json"):
            cand = resolved / cand_name
            if cand.is_file():
                return cand
    if not resolved.is_file() and resolved.name == "profile.json":
        alt = resolved.with_name("question-type-profile.json")
        if alt.is_file():
            return alt
    return resolved


def load_profile(path: Path, verify_sources: bool = True) -> dict[str, Any]:
    path = resolve_profile_path(path)
    profile = load_json(path)
    if profile.get("schema_version") != 1:
        raise ConfigurationError("question-type-profile schema_version must be 1")
    if not isinstance(profile.get("sources"), list) or not profile["sources"]:
        raise ConfigurationError("profile.sources must be a non-empty list")
    if verify_sources:
        for source in profile["sources"]:
            source_path = Path(str(source.get("path", ""))).resolve()
            if source_path.is_file() and source.get("sha256"):
                if sha256_file(source_path) != source.get("sha256"):
                    raise ConfigurationError(f"Frozen source changed: {source_path}")
        preset = profile.get("format", {}).get("preset")
        if preset:
            preset_path = Path(str(preset.get("path", ""))).resolve()
            if not preset_path.is_file():
                raise ConfigurationError(f"Frozen format preset is missing: {preset_path}")
            if sha256_file(preset_path) != preset.get("sha256"):
                raise ConfigurationError(f"Frozen format preset changed: {preset_path}")
    profile["_profile_path"] = str(path)
    return profile


def compile_number_patterns(
    values: Any,
    field: str,
    *,
    required: bool = True,
) -> list[re.Pattern[str]]:
    if values is None:
        values = []
    if not isinstance(values, list) or any(
        not isinstance(value, str) or not value for value in values
    ):
        raise ConfigurationError(f"{field} must be a list of non-empty regex strings")
    if required and not values:
        raise ConfigurationError(f"{field} is required")
    compiled: list[re.Pattern[str]] = []
    for index, value in enumerate(values):
        try:
            pattern = re.compile(value)
        except re.error as exc:
            raise ConfigurationError(f"Invalid regex in {field}[{index}]: {exc}") from exc
        if "number" not in pattern.groupindex:
            raise ConfigurationError(
                f"Every pattern in {field} requires a named 'number' group"
            )
        if pattern.search("") is not None:
            raise ConfigurationError(f"{field}[{index}] must not match an empty string")
        compiled.append(pattern)
    return compiled


def _validate_regex(value: Any, field: str, *, allow_empty_match: bool = False) -> None:
    if not isinstance(value, str) or not value:
        raise ConfigurationError(f"{field} must be a non-empty regex string")
    try:
        pattern = re.compile(value)
    except re.error as exc:
        raise ConfigurationError(f"Invalid regex in {field}: {exc}") from exc
    if not allow_empty_match and pattern.search("") is not None:
        raise ConfigurationError(f"{field} must not match an empty string")


def _validate_optional_bbox(value: Any, field: str) -> None:
    if value is None:
        return
    if not (
        isinstance(value, list)
        and len(value) == 4
        and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value)
        and value[0] <= value[2]
        and value[1] <= value[3]
    ):
        raise ConfigurationError(f"{field} must be [x0, y0, x1, y1]")


def validate_adapter_contract(adapter: dict[str, Any], profile: dict[str, Any]) -> None:
    """Validate the executable v1 adapter contract before any stage uses it."""
    output_policy = adapter.get("output_policy", {})
    if not isinstance(output_policy, dict):
        raise ConfigurationError("format-adapter.output_policy must be an object")
    for key in ("generate_index", "generate_canvas"):
        if key in output_policy and not isinstance(output_policy[key], bool):
            raise ConfigurationError(
                f"format-adapter.output_policy.{key} must be boolean"
            )
    filename_policy = adapter.get("filename_policy")
    if filename_policy is not None and (
        not isinstance(filename_policy, dict)
        or filename_policy.get("colon_replacement") != "_"
    ):
        raise ConfigurationError(
            "format-adapter.filename_policy.colon_replacement must be '_'"
        )
    for field in ("hierarchy", "content"):
        if not isinstance(adapter.get(field), dict):
            raise ConfigurationError(f"format-adapter.{field} must be an object")

    hierarchy = adapter["hierarchy"]
    if not isinstance(hierarchy.get("source_role"), str) or not hierarchy[
        "source_role"
    ].strip():
        raise ConfigurationError("format-adapter.hierarchy.source_role is required")
    root_output = hierarchy.get("root_output")
    if not isinstance(root_output, str) or not root_output.endswith(".md"):
        raise ConfigurationError(
            "format-adapter.hierarchy.root_output must be a Markdown path"
        )
    entries = hierarchy.get("entries")
    if not isinstance(entries, list):
        raise ConfigurationError("format-adapter.hierarchy.entries must be a list")
    keys: set[str] = set()
    for index, item in enumerate(entries):
        if not isinstance(item, dict):
            raise ConfigurationError(
                f"format-adapter.hierarchy.entries[{index}] must be an object"
            )
        key = str(item.get("key", "")).strip()
        if not key or key in keys:
            raise ConfigurationError(
                "format-adapter hierarchy entry keys must be non-empty and unique"
            )
        keys.add(key)
        if item.get("match_pattern") is not None:
            _validate_regex(
                item["match_pattern"], f"hierarchy.entries[{index}].match_pattern"
            )
    question_ownership_policy = str(
        hierarchy.get("question_ownership_policy", "non-structural")
    )
    if question_ownership_policy not in {"non-structural", "leaf-only"}:
        raise ConfigurationError(
            "hierarchy.question_ownership_policy must be 'non-structural' or 'leaf-only'"
        )
    has_primary = isinstance(hierarchy.get("primary_authority"), dict)
    has_no_toc = isinstance(hierarchy.get("no_toc_authority"), dict)
    if has_primary == has_no_toc:
        raise ConfigurationError(
            "format-adapter.hierarchy requires exactly one of primary_authority or no_toc_authority"
        )

    content = adapter["content"]
    if content.get("unknown_label_policy", "review") not in {"review", "retain"}:
        raise ConfigurationError(
            "content.unknown_label_policy must be 'review' or 'retain'"
        )
    compile_number_patterns(
        content.get("question_patterns"), "content.question_patterns"
    )
    if "inline_question_patterns" in content:
        compile_number_patterns(
            content.get("inline_question_patterns"),
            "content.inline_question_patterns",
            required=False,
        )
    question_kind_rules = content.get("question_kind_rules", [])
    if not isinstance(question_kind_rules, list):
        raise ConfigurationError("content.question_kind_rules must be a list")
    legacy_solution_patterns = content.get("worked_example_solution_patterns", [])
    if not isinstance(legacy_solution_patterns, list):
        raise ConfigurationError(
            "content.worked_example_solution_patterns must be a list"
        )
    for index, pattern in enumerate(legacy_solution_patterns):
        _validate_regex(
            pattern, f"content.worked_example_solution_patterns[{index}]"
        )
    configured_kinds = {"exercise"}
    for index, rule in enumerate(question_kind_rules):
        if not isinstance(rule, dict) or not str(rule.get("kind", "")).strip():
            raise ConfigurationError(
                f"content.question_kind_rules[{index}] requires a non-empty kind"
            )
        configured_kinds.add(str(rule["kind"]))
        _validate_regex(
            rule.get("pattern"), f"content.question_kind_rules[{index}].pattern"
        )
        handling = str(
            rule.get(
                "answer_handling",
                "separate-authoritative" if str(rule["kind"]) == "worked-example" else "external",
            )
        )
        if handling not in {"external", "separate-authoritative", "unavailable"}:
            raise ConfigurationError(
                f"content.question_kind_rules[{index}].answer_handling is invalid"
            )
        solution_layout = str(rule.get("solution_layout", "tail"))
        if solution_layout not in {"tail", "interleaved"}:
            raise ConfigurationError(
                f"content.question_kind_rules[{index}].solution_layout is invalid"
            )
        answer_shape = str(rule.get("answer_shape", "auto"))
        if answer_shape not in {"auto", "composite"}:
            raise ConfigurationError(
                f"content.question_kind_rules[{index}].answer_shape is invalid"
            )
        atomize = rule.get("atomize_interleaved_subquestions", False)
        if not isinstance(atomize, bool):
            raise ConfigurationError(
                f"content.question_kind_rules[{index}].atomize_interleaved_subquestions must be boolean"
            )
        atomized_patterns = rule.get("atomized_subquestion_patterns", [])
        if atomize:
            if solution_layout != "interleaved":
                raise ConfigurationError(
                    f"content.question_kind_rules[{index}] atomization requires interleaved layout"
                )
            if not isinstance(atomized_patterns, list) or not atomized_patterns:
                raise ConfigurationError(
                    f"content.question_kind_rules[{index}] atomization requires atomized_subquestion_patterns"
                )
            for pattern_index, pattern in enumerate(atomized_patterns):
                _validate_regex(
                    pattern,
                    f"content.question_kind_rules[{index}].atomized_subquestion_patterns[{pattern_index}]",
                )
                compiled = re.compile(pattern)
                if "part" not in compiled.groupindex:
                    raise ConfigurationError(
                        f"content.question_kind_rules[{index}].atomized_subquestion_patterns[{pattern_index}] requires a named part group"
                    )
            template = str(rule.get("atomized_number_template", "{number}({part})"))
            if "{part}" not in template:
                raise ConfigurationError(
                    f"content.question_kind_rules[{index}].atomized_number_template requires {{part}}"
                )
        sequence_policy = str(rule.get("sequence_policy", "none"))
        if sequence_policy not in {"none", "continuous"}:
            raise ConfigurationError(
                f"content.question_kind_rules[{index}].sequence_policy is invalid"
            )
        start_patterns = rule.get("solution_start_patterns", [])
        resume_patterns = rule.get("solution_resume_patterns", [])
        for field, values in (
            ("solution_start_patterns", start_patterns),
            ("solution_resume_patterns", resume_patterns),
        ):
            if not isinstance(values, list) or any(
                not isinstance(value, str) or not value for value in values
            ):
                raise ConfigurationError(
                    f"content.question_kind_rules[{index}].{field} must be a list of non-empty regex strings"
                )
            for pattern_index, pattern in enumerate(values):
                _validate_regex(
                    pattern,
                    f"content.question_kind_rules[{index}].{field}[{pattern_index}]",
                )
        if handling == "separate-authoritative":
            if not start_patterns and not legacy_solution_patterns:
                raise ConfigurationError(
                    f"content.question_kind_rules[{index}] requires solution_start_patterns for separate-authoritative answers"
                )
            if solution_layout == "interleaved" and not resume_patterns:
                raise ConfigurationError(
                    f"content.question_kind_rules[{index}] requires solution_resume_patterns for interleaved answers"
                )
        if "authoritative_callout_title" in rule and not str(
            rule["authoritative_callout_title"]
        ).strip():
            raise ConfigurationError(
                f"content.question_kind_rules[{index}].authoritative_callout_title must be non-empty"
            )
        if "preserve_internal_headings" in rule and not isinstance(
            rule["preserve_internal_headings"], bool
        ):
            raise ConfigurationError(
                f"content.question_kind_rules[{index}].preserve_internal_headings must be boolean"
            )
        if "folder" in rule and not str(rule["folder"]).strip():
            raise ConfigurationError(
                f"content.question_kind_rules[{index}].folder must be non-empty"
            )
    count_expectations = content.get("question_count_expectations", [])
    if not isinstance(count_expectations, list):
        raise ConfigurationError("content.question_count_expectations must be a list")
    seen_count_expectations: set[tuple[str, str]] = set()
    for index, item in enumerate(count_expectations):
        if not isinstance(item, dict):
            raise ConfigurationError(
                f"content.question_count_expectations[{index}] must be an object"
            )
        context = str(item.get("context", "")).strip()
        kind = str(item.get("kind", "")).strip()
        count = item.get("count")
        key = (context, kind)
        problems: list[str] = []
        if not context:
            problems.append("context (required non-empty string)")
        if kind not in configured_kinds:
            problems.append(f"kind ({kind!r} not in {sorted(configured_kinds)})")
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            problems.append("count (required non-negative integer)")
        if item.get("reviewer_confirmed") is not True:
            problems.append("reviewer_confirmed (must be true)")
        if not str(item.get("evidence", "")).strip():
            problems.append("evidence (required non-empty string)")
        if key in seen_count_expectations:
            problems.append(f"duplicate (context, kind)={key}")
        if problems:
            raise ConfigurationError(
                f"Invalid content.question_count_expectations[{index}]: {'; '.join(problems)}"
            )
        seen_count_expectations.add(key)
    if "worked_example_solution_backtrack_fence" in content and not isinstance(
        content["worked_example_solution_backtrack_fence"], bool
    ):
        raise ConfigurationError(
            "content.worked_example_solution_backtrack_fence must be boolean"
        )
    if content.get("answer_callout_layout_version", 2) != 2:
        raise ConfigurationError(
            "content.answer_callout_layout_version must be 2"
        )
    roles = content.get("roles")
    if not isinstance(roles, list):
        raise ConfigurationError("format-adapter.content.roles must be a list")
    for index, rule in enumerate(roles):
        if not isinstance(rule, dict) or not str(rule.get("role", "")).strip():
            raise ConfigurationError(
                f"content.roles[{index}] requires a non-empty role"
            )
        try:
            depth = int(rule.get("depth"))
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"content.roles[{index}].depth must be an integer"
            ) from exc
        if depth < 0:
            raise ConfigurationError(
                f"content.roles[{index}].depth must be non-negative"
            )
        _validate_regex(rule.get("pattern"), f"content.roles[{index}].pattern")
        if "heading_only" in rule and not isinstance(rule["heading_only"], bool):
            raise ConfigurationError(
                f"content.roles[{index}].heading_only must be boolean"
            )
    question_scopes = content.get("question_scopes")
    if question_scopes is not None:
        if not isinstance(question_scopes, list) or not question_scopes:
            raise ConfigurationError("content.question_scopes must be a non-empty list")
        configured_roles = {str(rule.get("role")) for rule in roles}
        for index, scope in enumerate(question_scopes):
            if not isinstance(scope, dict):
                raise ConfigurationError(f"content.question_scopes[{index}] must be an object")
            if not any(
                key in scope for key in ("context", "contexts", "roles", "kinds", "start_line", "end_line")
            ):
                raise ConfigurationError(
                    f"content.question_scopes[{index}] requires a context, role, or line range"
                )
            contexts = scope.get("contexts")
            if contexts is not None and (
                not isinstance(contexts, list)
                or not contexts
                or any(not str(value).strip() for value in contexts)
            ):
                raise ConfigurationError(
                    f"content.question_scopes[{index}].contexts must be a non-empty list"
                )
            scoped_roles = scope.get("roles")
            if scoped_roles is not None and (
                not isinstance(scoped_roles, list)
                or not scoped_roles
                or any(str(value) not in configured_roles for value in scoped_roles)
            ):
                raise ConfigurationError(
                    f"content.question_scopes[{index}].roles must name configured roles"
                )
            scoped_kinds = scope.get("kinds")
            if scoped_kinds is not None and (
                not isinstance(scoped_kinds, list)
                or not scoped_kinds
                or any(str(value) not in configured_kinds for value in scoped_kinds)
            ):
                raise ConfigurationError(
                    f"content.question_scopes[{index}].kinds must name configured question kinds"
                )
            for key in ("start_line", "end_line"):
                if key in scope and (
                    not isinstance(scope[key], int) or isinstance(scope[key], bool) or scope[key] < 1
                ):
                    raise ConfigurationError(
                        f"content.question_scopes[{index}].{key} must be a positive integer"
                    )
            if (
                scope.get("start_line") is not None
                and scope.get("end_line") is not None
                and int(scope["start_line"]) > int(scope["end_line"])
            ):
                raise ConfigurationError(
                    f"content.question_scopes[{index}] line range is reversed"
                )
    if question_ownership_policy == "leaf-only":
        stack: list[tuple[int, str]] = []
        parent_keys: set[str] = set()
        entry_keys: set[str] = set()
        for item in entries:
            key = str(item.get("key", "")).strip()
            level = int(item.get("level", 0))
            while stack and stack[-1][0] >= level:
                stack.pop()
            if stack:
                parent_keys.add(stack[-1][1])
            stack.append((level, key))
            entry_keys.add(key)
        leaf_keys = entry_keys - parent_keys
        expected_count_pairs = {
            (context, kind)
            for context in leaf_keys
            for kind in configured_kinds
        }
        if seen_count_expectations != expected_count_pairs:
            missing = sorted(expected_count_pairs - seen_count_expectations)
            extra = sorted(seen_count_expectations - expected_count_pairs)
            raise ConfigurationError(
                "leaf-only hierarchy requires a complete leaf/kind question-count "
                f"matrix, including zeroes; missing={missing[:10]}, extra={extra[:10]}"
            )
        if not isinstance(question_scopes, list):
            raise ConfigurationError(
                "leaf-only hierarchy requires explicit leaf question_scopes"
            )
        scoped_contexts: set[str] = set()
        for scope in question_scopes:
            if scope.get("context") is not None:
                scoped_contexts.add(str(scope["context"]))
            scoped_contexts.update(str(value) for value in scope.get("contexts", []))
        if scoped_contexts != leaf_keys:
            missing = sorted(leaf_keys - scoped_contexts)
            extra = sorted(scoped_contexts - leaf_keys)
            raise ConfigurationError(
                "leaf-only hierarchy requires question_scopes to cover exactly every "
                f"leaf context; missing={missing[:10]}, extra={extra[:10]}"
            )
    question_overrides = content.get("question_number_overrides", [])
    if not isinstance(question_overrides, list):
        raise ConfigurationError("content.question_number_overrides must be a list")
    override_keys: set[tuple[str, int, int]] = set()
    for index, item in enumerate(question_overrides):
        if not isinstance(item, dict):
            raise ConfigurationError(
                f"content.question_number_overrides[{index}] must be an object"
            )
        context = str(item.get("context", "")).strip()
        number = str(item.get("number", "")).strip()
        try:
            start_line = int(item.get("start_line"))
            raw_column = int(item.get("raw_column", 1))
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"content.question_number_overrides[{index}] coordinates must be positive integers"
            ) from exc
        key = (context, start_line, raw_column)
        problems = []
        if not context:
            problems.append("context (required non-empty string)")
        if not number:
            problems.append("number (required non-empty string)")
        if start_line < 1:
            problems.append("start_line (must be >= 1)")
        if raw_column < 1:
            problems.append("raw_column (must be >= 1)")
        if key in override_keys:
            problems.append(f"duplicate identity {key}")
        if problems:
            raise ConfigurationError(
                f"Invalid content.question_number_overrides[{index}] "
                f"(question number override identity must be complete, positive, and unique): "
                f"{'; '.join(problems)}"
            )
        override_keys.add(key)
        if not str(item.get("anchor_text", "")).strip() and not item.get("anchor_pattern"):
            raise ConfigurationError(
                f"content.question_number_overrides[{index}] requires a drift anchor"
            )
        if item.get("anchor_pattern") is not None:
            _validate_regex(
                item["anchor_pattern"],
                f"content.question_number_overrides[{index}].anchor_pattern",
                allow_empty_match=True,
            )

    recovered_questions = content.get("recovered_questions", [])
    if not isinstance(recovered_questions, list):
        raise ConfigurationError("content.recovered_questions must be a list")
    recovered_keys: set[tuple[str, str]] = set()
    for index, item in enumerate(recovered_questions):
        if not isinstance(item, dict):
            raise ConfigurationError(f"content.recovered_questions[{index}] must be an object")
        context = str(item.get("context", "")).strip()
        number = str(item.get("number", "")).strip()
        body = str(item.get("body", "")).strip()
        source_page = str(item.get("source_page", "")).strip()
        try:
            after_line = int(item.get("after_line"))
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"content.recovered_questions[{index}].after_line must be positive"
            ) from exc
        identity = (context, number)
        problems = []
        if not context:
            problems.append("context (required non-empty string)")
        if not number:
            problems.append("number (required non-empty string)")
        if not body:
            problems.append("body (required non-empty string)")
        if not source_page:
            problems.append("source_page (required non-empty page provenance)")
        if after_line < 1:
            problems.append("after_line (must be >= 1)")
        if identity in recovered_keys:
            problems.append(f"duplicate (context, number)={identity}")
        if item.get("reviewer_confirmed") is not True:
            problems.append("reviewer_confirmed (must be true)")
        if problems:
            raise ConfigurationError(
                f"Invalid content.recovered_questions[{index}] "
                f"(recovered question identity, body, page provenance, anchor, and review are required): "
                f"{'; '.join(problems)}"
            )
        recovered_keys.add(identity)
        _validate_optional_bbox(
            item.get("source_bbox"),
            f"content.recovered_questions[{index}].source_bbox",
        )
        if not str(item.get("anchor_text", "")).strip() and not item.get("anchor_pattern"):
            raise ConfigurationError(f"content.recovered_questions[{index}] requires a drift anchor")
        if item.get("anchor_pattern") is not None:
            _validate_regex(
                item["anchor_pattern"],
                f"content.recovered_questions[{index}].anchor_pattern",
                allow_empty_match=True,
            )

    recovered_fragments = content.get("recovered_question_fragments", [])
    if not isinstance(recovered_fragments, list):
        raise ConfigurationError(
            "content.recovered_question_fragments must be a list"
        )
    fragment_keys: set[tuple[str, int, int, str]] = set()
    for index, item in enumerate(recovered_fragments):
        if not isinstance(item, dict):
            raise ConfigurationError(
                f"content.recovered_question_fragments[{index}] must be an object"
            )
        context = str(item.get("context", "")).strip()
        text = str(item.get("text", ""))
        position = str(item.get("position", ""))
        source_page = str(item.get("source_page", "")).strip()
        try:
            raw_line = int(item.get("raw_line"))
            raw_column = int(item.get("raw_column"))
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"content.recovered_question_fragments[{index}] coordinates must be positive integers"
            ) from exc
        identity = (context, raw_line, raw_column, position)
        problems = []
        if not context:
            problems.append("context (required non-empty string)")
        if not text:
            problems.append("text (required non-empty string)")
        if position not in {"before", "after"}:
            problems.append("position (must be 'before' or 'after')")
        if not source_page:
            problems.append("source_page (required non-empty page provenance)")
        if raw_line < 1:
            problems.append("raw_line (must be >= 1)")
        if raw_column < 1:
            problems.append("raw_column (must be >= 1)")
        if identity in fragment_keys:
            problems.append(f"duplicate identity {identity}")
        if item.get("reviewer_confirmed") is not True:
            problems.append("reviewer_confirmed (must be true)")
        if problems:
            raise ConfigurationError(
                f"Invalid content.recovered_question_fragments[{index}] "
                f"(recovered question fragment identity, text, position, page provenance, and review are required): "
                f"{'; '.join(problems)}"
            )
        fragment_keys.add(identity)
        _validate_optional_bbox(
            item.get("source_bbox"),
            f"content.recovered_question_fragments[{index}].source_bbox",
        )
        if not str(item.get("anchor_text", "")).strip() and not item.get(
            "anchor_pattern"
        ):
            raise ConfigurationError(
                f"content.recovered_question_fragments[{index}] requires a drift anchor"
            )
        if item.get("anchor_pattern") is not None:
            _validate_regex(
                item["anchor_pattern"],
                f"content.recovered_question_fragments[{index}].anchor_pattern",
                allow_empty_match=True,
            )

    semantic_exclusions = content.get(
        "reviewed_semantic_line_exclusions", []
    )
    if not isinstance(semantic_exclusions, list):
        raise ConfigurationError(
            "content.reviewed_semantic_line_exclusions must be a list"
        )
    exclusion_keys: set[tuple[str, int, int]] = set()
    for index, item in enumerate(semantic_exclusions):
        if not isinstance(item, dict):
            raise ConfigurationError(
                f"content.reviewed_semantic_line_exclusions[{index}] must be an object"
            )
        context = str(item.get("context", "")).strip()
        source_page = str(item.get("source_page", "")).strip()
        reason = str(item.get("reason", "")).strip()
        try:
            raw_line = int(item.get("raw_line"))
            raw_column = int(item.get("raw_column", 0))
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"content.reviewed_semantic_line_exclusions[{index}].raw_line must be positive"
            ) from exc
        identity = (context, raw_line, raw_column)
        problems = []
        if not context:
            problems.append("context (required non-empty string)")
        if raw_line < 1:
            problems.append("raw_line (must be >= 1)")
        if raw_column < 0:
            problems.append("raw_column (must be >= 0)")
        if not source_page:
            problems.append("source_page (required non-empty page provenance)")
        if not reason:
            problems.append("reason (required non-empty string)")
        if identity in exclusion_keys:
            problems.append(f"duplicate identity {identity}")
        if item.get("reviewer_confirmed") is not True:
            problems.append("reviewer_confirmed (must be true)")
        if problems:
            raise ConfigurationError(
                f"Invalid content.reviewed_semantic_line_exclusions[{index}]: {'; '.join(problems)}"
            )
        exclusion_keys.add(identity)
        _validate_optional_bbox(
            item.get("source_bbox"),
            f"content.reviewed_semantic_line_exclusions[{index}].source_bbox",
        )
        if not str(item.get("anchor_text", "")).strip() and not item.get(
            "anchor_pattern"
        ):
            raise ConfigurationError(
                f"content.reviewed_semantic_line_exclusions[{index}] requires a drift anchor"
            )
        if item.get("anchor_pattern") is not None:
            _validate_regex(
                item["anchor_pattern"],
                f"content.reviewed_semantic_line_exclusions[{index}].anchor_pattern",
                allow_empty_match=True,
            )

    semantic_splits = content.get("reviewed_semantic_line_splits", [])
    if not isinstance(semantic_splits, list):
        raise ConfigurationError(
            "content.reviewed_semantic_line_splits must be a list"
        )
    split_keys: set[tuple[str, int]] = set()
    for index, item in enumerate(semantic_splits):
        if not isinstance(item, dict):
            raise ConfigurationError(
                f"content.reviewed_semantic_line_splits[{index}] must be an object"
            )
        context = str(item.get("context", "")).strip()
        source_page = str(item.get("source_page", "")).strip()
        reason = str(item.get("reason", "")).strip()
        try:
            raw_line = int(item.get("raw_line"))
            raw_columns = [int(value) for value in item.get("raw_columns", [])]
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"content.reviewed_semantic_line_splits[{index}] coordinates must be positive integers"
            ) from exc
        identity = (context, raw_line)
        problems = []
        if not context:
            problems.append("context (required non-empty string)")
        if raw_line < 1:
            problems.append("raw_line (must be >= 1)")
        if not raw_columns:
            problems.append("raw_columns (required non-empty list of ints >= 2)")
        elif any(value < 2 for value in raw_columns):
            problems.append("raw_columns (every column must be >= 2)")
        elif len(set(raw_columns)) != len(raw_columns):
            problems.append("raw_columns (columns must be unique)")
        if not source_page:
            problems.append("source_page (required non-empty page provenance)")
        if not reason:
            problems.append("reason (required non-empty string)")
        if identity in split_keys:
            problems.append(f"duplicate identity {identity}")
        if item.get("reviewer_confirmed") is not True:
            problems.append("reviewer_confirmed (must be true)")
        if problems:
            raise ConfigurationError(
                f"Invalid content.reviewed_semantic_line_splits[{index}]: {'; '.join(problems)}"
            )
        split_keys.add(identity)
        _validate_optional_bbox(
            item.get("source_bbox"),
            f"content.reviewed_semantic_line_splits[{index}].source_bbox",
        )
        if not str(item.get("anchor_text", "")).strip() and not item.get(
            "anchor_pattern"
        ):
            raise ConfigurationError(
                f"content.reviewed_semantic_line_splits[{index}] requires a drift anchor"
            )
        if item.get("anchor_pattern") is not None:
            _validate_regex(
                item["anchor_pattern"],
                f"content.reviewed_semantic_line_splits[{index}].anchor_pattern",
                allow_empty_match=True,
            )

    relocations = content.get("virtual_span_relocations", [])
    if not isinstance(relocations, list):
        raise ConfigurationError("content.virtual_span_relocations must be a list")
    relocation_keys: set[tuple[str, int, int]] = set()
    for index, item in enumerate(relocations):
        if not isinstance(item, dict):
            raise ConfigurationError(
                f"content.virtual_span_relocations[{index}] must be an object"
            )
        context = str(item.get("context", "")).strip()
        try:
            start_line = int(item.get("start_line"))
            start_column = int(item.get("start_column", 1))
            end_before_line = int(item.get("end_before_line"))
            end_before_column = int(item.get("end_before_column", 1))
            before_line = int(item.get("before_line"))
            before_column = int(item.get("before_column", 1))
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"content.virtual_span_relocations[{index}] coordinates must be positive integers"
            ) from exc
        key = (context, start_line, start_column)
        problems = []
        if not context:
            problems.append("context (required non-empty string)")
        if min(start_line, start_column, end_before_line, end_before_column, before_line, before_column) < 1:
            problems.append("coordinates (start/end_before/before line and column must be >= 1)")
        if key in relocation_keys:
            problems.append(f"duplicate identity {key}")
        if item.get("reviewer_confirmed") is not True:
            problems.append("reviewer_confirmed (must be true)")
        if problems:
            raise ConfigurationError(
                f"Invalid content.virtual_span_relocations[{index}] "
                f"(virtual span relocation identity, coordinates, and review must be complete and unique): "
                f"{'; '.join(problems)}"
            )
        relocation_keys.add(key)
        if not str(item.get("anchor_text", "")).strip() and not item.get("anchor_pattern"):
            raise ConfigurationError(
                f"content.virtual_span_relocations[{index}] requires a start drift anchor"
            )
        for pattern_key in (
            "anchor_pattern",
            "end_anchor_pattern",
            "before_anchor_pattern",
        ):
            if item.get(pattern_key) is not None:
                _validate_regex(
                    item[pattern_key],
                    f"content.virtual_span_relocations[{index}].{pattern_key}",
                    allow_empty_match=True,
                )

    for section_name, items in (
        ("content.question_number_shift_ranges", content.get("question_number_shift_ranges", [])),
        (
            "answers.answer_number_shift_ranges",
            (adapter.get("answers") or {}).get("answer_number_shift_ranges", []),
        ),
    ):
        if not isinstance(items, list):
            raise ConfigurationError(f"{section_name} must be a list")
        seen_ranges: set[tuple[str, int, int, int, int]] = set()
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise ConfigurationError(f"{section_name}[{index}] must be an object")
            context = str(item.get("context", "")).strip()
            try:
                start_line = int(item.get("start_line"))
                start_column = int(item.get("start_column", 1))
                end_line = int(item.get("end_line"))
                end_column = int(item.get("end_column", 2**31 - 1))
                offset = int(item.get("offset"))
            except (TypeError, ValueError) as exc:
                raise ConfigurationError(f"{section_name}[{index}] has invalid coordinates or offset") from exc
            identity = (context, start_line, start_column, end_line, end_column)
            problems = []
            if not context:
                problems.append("context (required non-empty string)")
            if min(start_line, start_column, end_line, end_column) < 1:
                problems.append("coordinates (start/end line and column must be >= 1)")
            if (start_line, start_column) > (end_line, end_column):
                problems.append("range (start coordinate must be <= end coordinate)")
            if offset == 0:
                problems.append("offset (must be non-zero)")
            if identity in seen_ranges:
                problems.append(f"duplicate range {identity}")
            if item.get("reviewer_confirmed") is not True:
                problems.append("reviewer_confirmed (must be true)")
            if problems:
                raise ConfigurationError(
                    f"{section_name}[{index}] must be reviewed, non-empty, ordered, and unique: "
                    f"{'; '.join(problems)}"
                )
            seen_ranges.add(identity)
            if not str(item.get("anchor_text", "")).strip() and not item.get("anchor_pattern"):
                raise ConfigurationError(f"{section_name}[{index}] requires a start drift anchor")
            if not str(item.get("end_anchor_text", "")).strip() and not item.get("end_anchor_pattern"):
                raise ConfigurationError(f"{section_name}[{index}] requires an end drift anchor")
            for pattern_key in ("anchor_pattern", "end_anchor_pattern"):
                if item.get(pattern_key) is not None:
                    _validate_regex(
                        item[pattern_key],
                        f"{section_name}[{index}].{pattern_key}",
                        allow_empty_match=True,
                    )

    if profile.get("answers", {}).get("mode") == "unavailable":
        return
    answers = adapter.get("answers")
    if not isinstance(answers, dict):
        raise ConfigurationError(
            "format-adapter.answers must be an object when answers are enabled"
        )
    compile_number_patterns(answers.get("answer_patterns"), "answers.answer_patterns")
    if "inline_answer_patterns" in answers:
        compile_number_patterns(
            answers.get("inline_answer_patterns"),
            "answers.inline_answer_patterns",
            required=False,
        )
    contexts = answers.get("contexts", [])
    if not isinstance(contexts, list):
        raise ConfigurationError("answers.contexts must be a list")
    context_keys: set[str] = set()
    for index, item in enumerate(contexts):
        if not isinstance(item, dict):
            raise ConfigurationError(f"answers.contexts[{index}] must be an object")
        key = str(item.get("key", "")).strip()
        if not key or key in context_keys:
            raise ConfigurationError(
                "answers context keys must be non-empty and unique"
            )
        context_keys.add(key)
        if item.get("pattern") is not None:
            _validate_regex(item["pattern"], f"answers.contexts[{index}].pattern")
        if item.get("anchor_pattern") is not None:
            _validate_regex(
                item["anchor_pattern"],
                f"answers.contexts[{index}].anchor_pattern",
                allow_empty_match=True,
            )
        try:
            if item.get("start_line") is not None and int(item["start_line"]) < 1:
                raise ConfigurationError(
                    f"answers.contexts[{index}].start_line must be positive"
                )
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"answers.contexts[{index}].start_line must be a positive integer"
            ) from exc
    recovered_answers = answers.get("recovered_answers", [])
    if not isinstance(recovered_answers, list):
        raise ConfigurationError("answers.recovered_answers must be a list")
    recovered_answer_keys: set[tuple[str, str]] = set()
    for index, item in enumerate(recovered_answers):
        if not isinstance(item, dict):
            raise ConfigurationError(f"answers.recovered_answers[{index}] must be an object")
        context = str(item.get("context", "")).strip()
        number = str(item.get("number", "")).strip()
        body = str(item.get("body", "")).strip()
        source_page = str(item.get("source_page", "")).strip()
        try:
            after_line = int(item.get("after_line"))
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"answers.recovered_answers[{index}].after_line must be positive"
            ) from exc
        identity = (context, number)
        problems = []
        if not context:
            problems.append("context (required non-empty string)")
        if not number:
            problems.append("number (required non-empty string)")
        if not body:
            problems.append("body (required non-empty string)")
        if not source_page:
            problems.append("source_page (required non-empty page provenance)")
        if after_line < 1:
            problems.append("after_line (must be >= 1)")
        if identity in recovered_answer_keys:
            problems.append(f"duplicate (context, number)={identity}")
        if item.get("reviewer_confirmed") is not True:
            problems.append("reviewer_confirmed (must be true)")
        if problems:
            raise ConfigurationError(
                f"Invalid answers.recovered_answers[{index}] "
                f"(recovered answer identity, body, page provenance, anchor, and review are required): "
                f"{'; '.join(problems)}"
            )
        recovered_answer_keys.add(identity)
        _validate_optional_bbox(
            item.get("source_bbox"),
            f"answers.recovered_answers[{index}].source_bbox",
        )
        if not str(item.get("anchor_text", "")).strip() and not item.get("anchor_pattern"):
            raise ConfigurationError(f"answers.recovered_answers[{index}] requires a drift anchor")
        if item.get("anchor_pattern") is not None:
            _validate_regex(
                item["anchor_pattern"],
                f"answers.recovered_answers[{index}].anchor_pattern",
                allow_empty_match=True,
            )
    implicit = answers.get("implicit_answers", [])
    if not isinstance(implicit, list):
        raise ConfigurationError("answers.implicit_answers must be a list")
    implicit_keys: set[tuple[str, str, int, int]] = set()
    for index, item in enumerate(implicit):
        if not isinstance(item, dict):
            raise ConfigurationError(
                f"answers.implicit_answers[{index}] must be an object"
            )
        context = str(item.get("context", "")).strip()
        number = str(item.get("number", "")).strip()
        try:
            start_line = int(item.get("start_line"))
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"answers.implicit_answers[{index}].start_line must be a positive integer"
            ) from exc
        try:
            raw_column = int(item.get("raw_column", 1))
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"answers.implicit_answers[{index}].raw_column must be a positive integer"
            ) from exc
        key = (context, number, start_line, raw_column)
        problems = []
        if not context:
            problems.append("context (required non-empty string)")
        if not number:
            problems.append("number (required non-empty string)")
        if start_line < 1:
            problems.append("start_line (must be >= 1)")
        if raw_column < 1:
            problems.append("raw_column (must be >= 1)")
        if key in implicit_keys:
            problems.append(f"duplicate identity {key}")
        if problems:
            raise ConfigurationError(
                f"Invalid answers.implicit_answers[{index}] "
                f"(implicit answer identity must be complete, positive, and unique): "
                f"{'; '.join(problems)}"
            )
        implicit_keys.add(key)
        if not str(item.get("anchor_text", "")).strip() and not item.get(
            "anchor_pattern"
        ):
            raise ConfigurationError(
                f"answers.implicit_answers[{index}] requires a drift anchor"
            )
        if item.get("anchor_pattern") is not None:
            _validate_regex(
                item["anchor_pattern"],
                f"answers.implicit_answers[{index}].anchor_pattern",
                allow_empty_match=True,
            )
    choice_overrides = answers.get("choice_answer_overrides", [])
    if not isinstance(choice_overrides, list):
        raise ConfigurationError("answers.choice_answer_overrides must be a list")
    override_keys: set[tuple[str, str, int]] = set()
    for index, item in enumerate(choice_overrides):
        if not isinstance(item, dict):
            raise ConfigurationError(
                f"answers.choice_answer_overrides[{index}] must be an object"
            )
        context = str(item.get("context", "")).strip()
        number = str(item.get("number", "")).strip()
        answer = str(item.get("answer", "")).strip().upper()
        try:
            start_line = int(item.get("start_line"))
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"answers.choice_answer_overrides[{index}].start_line must be a positive integer"
            ) from exc
        key = (context, number, start_line)
        problems = []
        if not context:
            problems.append("context (required non-empty string)")
        if not number:
            problems.append("number (required non-empty string)")
        if start_line < 1:
            problems.append("start_line (must be >= 1)")
        if not re.fullmatch(r"[A-F]+", answer):
            problems.append(f"answer ({answer!r} must match [A-F]+)")
        if key in override_keys:
            problems.append(f"duplicate identity {key}")
        if problems:
            raise ConfigurationError(
                f"Invalid answers.choice_answer_overrides[{index}] "
                f"(choice answer override identity and A-F answer must be complete and unique): "
                f"{'; '.join(problems)}"
            )
        override_keys.add(key)
        if not str(item.get("anchor_text", "")).strip() and not item.get(
            "anchor_pattern"
        ):
            raise ConfigurationError(
                f"answers.choice_answer_overrides[{index}] requires a drift anchor"
            )
        if item.get("anchor_pattern") is not None:
            _validate_regex(
                item["anchor_pattern"],
                f"answers.choice_answer_overrides[{index}].anchor_pattern",
                allow_empty_match=True,
            )
    short_answer_overrides = answers.get("short_answer_overrides", [])
    if not isinstance(short_answer_overrides, list):
        raise ConfigurationError("answers.short_answer_overrides must be a list")
    short_override_keys: set[tuple[str, str, int]] = set()
    for index, item in enumerate(short_answer_overrides):
        if not isinstance(item, dict):
            raise ConfigurationError(
                f"answers.short_answer_overrides[{index}] must be an object"
            )
        context = str(item.get("context", "")).strip()
        number = str(item.get("number", "")).strip()
        answer = str(item.get("answer", "")).strip()
        try:
            start_line = int(item.get("start_line"))
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"answers.short_answer_overrides[{index}].start_line must be a positive integer"
            ) from exc
        key = (context, number, start_line)
        problems = []
        if not context:
            problems.append("context (required non-empty string)")
        if not number:
            problems.append("number (required non-empty string)")
        if not answer:
            problems.append("answer (required non-empty string)")
        if start_line < 1:
            problems.append("start_line (must be >= 1)")
        if key in short_override_keys:
            problems.append(f"duplicate identity {key}")
        if problems:
            raise ConfigurationError(
                f"Invalid answers.short_answer_overrides[{index}] "
                f"(short answer override identity and answer must be complete and unique): "
                f"{'; '.join(problems)}"
            )
        short_override_keys.add(key)
        if not str(item.get("anchor_text", "")).strip() and not item.get(
            "anchor_pattern"
        ):
            raise ConfigurationError(
                f"answers.short_answer_overrides[{index}] requires a drift anchor"
            )
        if item.get("anchor_pattern") is not None:
            _validate_regex(
                item["anchor_pattern"],
                f"answers.short_answer_overrides[{index}].anchor_pattern",
                allow_empty_match=True,
            )


def adapter_output_policy(adapter: dict[str, Any]) -> dict[str, bool]:
    """Resolve optional adapter output switches with backward-compatible defaults."""
    configured = adapter.get("output_policy") or {}
    return {
        "generate_index": configured.get("generate_index", True) is True,
        "generate_canvas": configured.get("generate_canvas", True) is True,
    }


def require_reviewed_adapter(profile: dict[str, Any], adapter_path: Path) -> dict[str, Any]:
    adapter = load_json(adapter_path.resolve())
    if adapter.get("schema_version") != 1:
        raise ConfigurationError("format-adapter schema_version must be 1")
    if adapter.get("status") != "passed" or adapter.get("reviewer_confirmed") is not True:
        raise ReviewRequired("format-adapter must be passed and reviewer_confirmed")
    expected = adapter.get("profile")
    if expected and Path(str(expected)).resolve() != Path(profile["_profile_path"]).resolve():
        raise ConfigurationError("format-adapter is bound to another profile")
    validate_adapter_contract(adapter, profile)
    return adapter


def _recheck_adapter_anchors(profile: dict[str, Any], adapter: dict[str, Any]) -> dict[str, Any]:
    """Verify row-level drift anchors in adapter against current hierarchy-corpus and raw answers."""
    staging = Path(profile["paths"]["staging_root"])
    coverage_path = staging / "hierarchy-coverage-manifest.json"
    checked = 0
    drifted: list[dict[str, Any]] = []
    skipped_reasons: list[str] = []

    corpus_by_context: dict[str, list[str]] = {}
    if coverage_path.is_file():
        coverage = load_json(coverage_path)
        for note in coverage.get("notes", []):
            src = Path(str(note.get("content_source") or note.get("path") or ""))
            if not src.is_file():
                continue
            lines = src.read_text(encoding="utf-8-sig").splitlines()
            for key_field in ("key", "answer_context"):
                k = str(note.get(key_field) or "").strip()
                if k:
                    corpus_by_context.setdefault(k, lines)
    else:
        skipped_reasons.append(f"hierarchy-coverage-manifest.json not found: {coverage_path}")

    def _check_one(
        section: str,
        index: int,
        context: str,
        line_no: int,
        lines: list[str] | None,
        anchor_text: str,
        anchor_pattern: str | None,
    ) -> None:
        nonlocal checked
        if lines is None:
            drifted.append(
                {
                    "section": section,
                    "index": index,
                    "context": context,
                    "line": line_no,
                    "reason": "context-not-found-in-corpus",
                }
            )
            return
        checked += 1
        if line_no < 1 or line_no > len(lines):
            drifted.append(
                {
                    "section": section,
                    "index": index,
                    "context": context,
                    "line": line_no,
                    "reason": f"line-out-of-range (1..{len(lines)})",
                }
            )
            return
        actual = lines[line_no - 1]
        if anchor_text and not anchor_text_matches(actual, anchor_text):
            drifted.append(
                {
                    "section": section,
                    "index": index,
                    "context": context,
                    "line": line_no,
                    "reason": "anchor_text-drifted",
                    "expected": anchor_text[:120],
                    "actual": actual.strip()[:120],
                }
            )
        elif anchor_pattern and not re.search(anchor_pattern, actual):
            drifted.append(
                {
                    "section": section,
                    "index": index,
                    "context": context,
                    "line": line_no,
                    "reason": "anchor_pattern-drifted",
                    "pattern": anchor_pattern,
                    "actual": actual.strip()[:120],
                }
            )

    content = adapter.get("content") or {}
    if corpus_by_context:
        for section, line_key in (
            ("content.reviewed_semantic_line_exclusions", "raw_line"),
            ("content.reviewed_semantic_line_splits", "raw_line"),
            ("content.recovered_questions", "after_line"),
            ("content.recovered_question_fragments", "raw_line"),
            ("content.question_number_overrides", "start_line"),
            ("content.virtual_span_relocations", "start_line"),
        ):
            for idx, item in enumerate(content.get(section.split(".", 1)[1]) or []):
                ctx = str(item.get("context") or "").strip()
                ln = int(item.get(line_key) or 0)
                _check_one(
                    section,
                    idx,
                    ctx,
                    ln,
                    corpus_by_context.get(ctx),
                    str(item.get("anchor_text") or "").strip(),
                    item.get("anchor_pattern"),
                )

    answers_cfg = adapter.get("answers") or {}
    if profile.get("answers", {}).get("mode") != "unavailable" and answers_cfg:
        role = str(
            answers_cfg.get("source_role")
            or ("combined" if profile.get("answers", {}).get("mode") == "embedded" else "answers")
        )
        ans_sources = [s for s in profile.get("sources", []) if s.get("role") == role]
        ans_md = Path(ans_sources[0]["markdown_path"]) if ans_sources else None
        if ans_md and ans_md.is_file():
            ans_lines = ans_md.read_text(encoding="utf-8-sig").splitlines()
            for section, line_key in (
                ("answers.implicit_answers", "start_line"),
                ("answers.choice_answer_overrides", "start_line"),
                ("answers.short_answer_overrides", "start_line"),
                ("answers.recovered_answers", "after_line"),
            ):
                for idx, item in enumerate(answers_cfg.get(section.split(".", 1)[1]) or []):
                    ctx = str(item.get("context") or "").strip()
                    ln = int(item.get(line_key) or 0)
                    _check_one(
                        section,
                        idx,
                        ctx,
                        ln,
                        ans_lines,
                        str(item.get("anchor_text") or "").strip(),
                        item.get("anchor_pattern"),
                    )
        else:
            skipped_reasons.append(f"answer markdown not found for role {role!r}")

    return {
        "checked": checked,
        "drifted_count": len(drifted),
        "drifted": drifted,
        "skipped_reasons": skipped_reasons,
    }


def validate_adapter_file(
    profile_path: Path,
    adapter_path: Path | None = None,
    *,
    allow_unreviewed: bool = False,
    recheck_anchors: bool = False,
) -> dict[str, Any]:
    """Dry-run validate a format-adapter JSON against the profile without running pipeline stages."""
    profile = load_profile(profile_path, verify_sources=False)
    resolved_adapter = (adapter_path or Path(profile["format"]["adapter"])).resolve()
    if not resolved_adapter.is_file():
        raise ConfigurationError(f"format-adapter file not found: {resolved_adapter}")
    adapter = load_json(resolved_adapter)
    warnings: list[str] = []
    if adapter.get("schema_version") != 1:
        raise ConfigurationError("format-adapter schema_version must be 1")
    expected = adapter.get("profile")
    if expected and Path(str(expected)).resolve() != Path(profile["_profile_path"]).resolve():
        raise ConfigurationError(
            f"format-adapter is bound to another profile: {expected} != {profile['_profile_path']}"
        )
    if adapter.get("status") != "passed" or adapter.get("reviewer_confirmed") is not True:
        if allow_unreviewed:
            warnings.append(
                f"adapter is not yet reviewed/passed (status={adapter.get('status')!r}, "
                f"reviewer_confirmed={adapter.get('reviewer_confirmed')!r})"
            )
        else:
            raise ReviewRequired("format-adapter must be passed and reviewer_confirmed")
    validate_adapter_contract(adapter, profile)
    anchor_check: dict[str, Any] | None = None
    if recheck_anchors:
        anchor_check = _recheck_adapter_anchors(profile, adapter)
    content = adapter.get("content") or {}
    answers = adapter.get("answers") or {}
    status = "failed" if (anchor_check and anchor_check["drifted_count"] > 0) else "passed"
    return {
        "schema_version": 1,
        "stage": "validate-adapter",
        "status": status,
        "profile": profile["_profile_path"],
        "adapter": str(resolved_adapter),
        "warnings": warnings,
        **({"anchor_check": anchor_check} if anchor_check is not None else {}),
        "summary": {
            "hierarchy_entries": len((adapter.get("hierarchy") or {}).get("entries") or []),
            "question_patterns": len(content.get("question_patterns") or []),
            "inline_question_patterns": len(content.get("inline_question_patterns") or []),
            "question_scopes": len(content.get("question_scopes") or []),
            "recovered_questions": len(content.get("recovered_questions") or []),
            "reviewed_semantic_line_exclusions": len(content.get("reviewed_semantic_line_exclusions") or []),
            "reviewed_semantic_line_splits": len(content.get("reviewed_semantic_line_splits") or []),
            "answer_contexts": len(answers.get("contexts") or []),
            "choice_answer_overrides": len(answers.get("choice_answer_overrides") or []),
        },
    }
