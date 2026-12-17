"""Conservative identity checks for published question stems.

Only the question body participates.  Answers, source labels and graph links do
not define a question; an image reference does, because two diagrams can change
the problem even when the surrounding words are identical.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote

from atom_contract import clean_question_stem
from import_book_graph import body
from mathmap_dedup import normalize_latex


_LEADING_NUMBER = re.compile(r"^\s*(?:\d+[.、．](?!\d)|例\s*\d+[.、．]?)\s*")
_EMBED = re.compile(r"^!\[\]\([^\n]*A\d{12}\.md\)\s*$", re.M)
_IMAGE = re.compile(r"!\[[^]]*\]\(([^)]+)\)")


def stem(markdown: str) -> str:
    """Extract the visible problem, stopping before generated solution embeds."""
    content = clean_question_stem(body(markdown))
    return _LEADING_NUMBER.sub("", content.strip(), count=1).strip()


def signature(markdown: str, path: Path | None = None, staged: dict[Path, bytes] | None = None) -> str | None:
    """Return a strict content hash, or None when a diagram cannot be verified."""
    value = stem(markdown)
    if not value:
        return None
    images = list(_IMAGE.finditer(value))
    if images and path is None:
        return None
    for match in reversed(images):
        target = (path.parent / unquote(match.group(1)).split("#", 1)[0]).resolve()
        raw = (staged or {}).get(target)
        if raw is None and target.is_file():
            raw = target.read_bytes()
        if raw is None:
            return None
        digest = hashlib.sha256(raw).hexdigest()
        value = value[:match.start()] + f"[image:{digest}]" + value[match.end():]
    # Presentation-only whitespace and punctuation changes; all mathematical
    # symbols, words, numbers and option content remain significant.
    value = normalize_latex(value).replace('．', '.')
    return hashlib.sha256(value.encode()).hexdigest()


def duplicates(pages: dict[str, str], root: Path) -> list[list[str]]:
    groups = defaultdict(list)
    for relative, markdown in pages.items():
        digest = signature(markdown, root / relative)
        if digest:
            groups[digest].append(relative)
    return [sorted(paths) for paths in groups.values() if len(paths) > 1]
