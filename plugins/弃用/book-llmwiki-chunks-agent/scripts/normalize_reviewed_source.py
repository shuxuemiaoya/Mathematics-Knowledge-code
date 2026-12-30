"""Apply explicit, evidence-bound LLM OCR corrections without inferring source order."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path


def normalize(source: Path, review_path: Path, output: Path) -> dict:
    raw = source.read_bytes()
    review = json.loads(review_path.read_text(encoding="utf-8"))
    if review.get("review_method") != "llm" or review.get("source_sha256") != hashlib.sha256(raw).hexdigest():
        raise ValueError("Normalization requires an LLM review bound to the immutable OCR source")
    lines = raw.decode("utf-8-sig").splitlines()
    claimed, rendered, changes = set(), [], []
    for block in review["blocks"]:
        span = block.get("source_range")
        original = ""
        if span:
            lo, hi = span
            if not 1 <= lo <= hi <= len(lines) or claimed.intersection(range(lo, hi + 1)):
                raise ValueError("Invalid or duplicate normalization source span")
            claimed.update(range(lo, hi + 1))
            original = "\n".join(lines[lo - 1:hi])
        if "text" in block:
            if not block.get("reason") or not block.get("evidence"):
                raise ValueError("Every correction/addition requires a reason and original-page evidence")
            text = block["text"]
            changes.append({"source_range": span, "reason": block["reason"], "evidence": block["evidence"],
                            "before": original, "after": text})
        else:
            if not span:
                raise ValueError("A verbatim block requires a source range")
            text = original
        rendered.append(text)
    if claimed != set(range(1, len(lines) + 1)):
        raise ValueError("Normalization must account for every original OCR line exactly once")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(rendered).rstrip() + "\n", encoding="utf-8")
    if (source.parent / "images").is_dir() and (source.parent / "images").resolve() != (output.parent / "images").resolve():
        shutil.copytree(source.parent / "images", output.parent / "images", dirs_exist_ok=True)
    audit = {"status": "passed", "source": str(source.resolve()), "source_sha256": hashlib.sha256(raw).hexdigest(),
             "review_sha256": hashlib.sha256(review_path.read_bytes()).hexdigest(), "output": str(output.resolve()),
             "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(), "original_lines": len(lines),
             "accounted_lines": len(claimed), "changes": changes, "provenance": review.get("provenance", {})}
    output.with_suffix(".normalization.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return audit


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = normalize(args.source, args.review, args.output)
    print(json.dumps({key: value for key, value in result.items() if key != "changes"}, ensure_ascii=False, indent=2))
