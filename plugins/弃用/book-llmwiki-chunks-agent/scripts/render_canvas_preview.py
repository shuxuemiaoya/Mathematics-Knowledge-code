"""Render the actual Canvas geometry for offline visual review (not an Obsidian screenshot)."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import unquote

from PIL import Image, ImageDraw, ImageFont


def plain(text):
    text = re.sub(r"!?\[\[([^]|]+)(?:\|([^]]+))?\]\]", lambda m: m[2] or Path(m[1]).stem, text)
    text = re.sub(r"!?\[([^]]*)\]\([^)]+\)", r"\1", text)
    return re.sub(r"[#$*`]+", "", unquote(text)).strip()


def render(canvas: Path, root: Path, output: Path, max_width=2800):
    data = json.loads(canvas.read_text(encoding="utf-8"))
    nodes = data.get("nodes", [])
    if not nodes:
        raise ValueError("Canvas has no nodes")
    left = min(n["x"] for n in nodes) - 45
    top = min(n["y"] for n in nodes) - 45
    width = max(n["x"] + n["width"] for n in nodes) - left + 45
    height = max(n["y"] + n["height"] for n in nodes) - top + 100
    scale = min(1.6, max_width / width)
    im = Image.new("RGB", (int(width * scale), int(height * scale)), "#19191c")
    draw = ImageDraw.Draw(im)
    font_path = next((p for p in ("/System/Library/Fonts/STHeiti Light.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc") if Path(p).is_file()), None)
    if not font_path:
        raise ValueError("A CJK font is required for a truthful Chinese layout preview")
    font = ImageFont.truetype(font_path, max(11, int(18 * scale)))
    title_font = ImageFont.truetype(font_path, max(12, int(21 * scale)))
    xy = lambda x, y: ((x - left) * scale, (y - top) * scale)
    by_id = {n["id"]: n for n in nodes}

    def endpoint(node, side):
        x, y, w, h = (node[k] for k in ("x", "y", "width", "height"))
        return {"left": (x, y + h / 2), "right": (x + w, y + h / 2),
                "top": (x + w / 2, y), "bottom": (x + w / 2, y + h)}[side]

    for edge in data.get("edges", []):
        a, b = by_id[edge["fromNode"]], by_id[edge["toNode"]]
        start = xy(*endpoint(a, edge.get("fromSide", "right")))
        end = xy(*endpoint(b, edge.get("toSide", "left")))
        draw.line([start, end], fill="#b08b64" if edge.get("color") == "2" else "#66666d", width=max(1, int(2 * scale)))
        if edge.get("label"):
            label = plain(edge["label"])
            pos = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 - 14 * scale)
            box = draw.textbbox(pos, label, font=font)
            draw.rectangle(box, fill="#19191c")
            draw.text(pos, label, font=font, fill="#bebec6")
    for n in sorted(nodes, key=lambda n: n["type"] != "group"):
        x, y = xy(n["x"], n["y"])
        w, h = n["width"] * scale, n["height"] * scale
        group = n["type"] == "group"
        draw.rounded_rectangle((x, y, x + w, y + h), radius=max(3, int(6 * scale)),
                               fill=None if group else "#242428", outline="#65656d", width=max(1, int(scale)))
        text = n.get("label", "") if group else n.get("text", n.get("file", ""))
        if not group:
            def embed(match):
                target = unquote((match[1] or match[2]).split("|")[0].split("#")[0])
                candidates = [root / target, canvas.parent / target]
                if not Path(target).suffix:
                    candidates += [Path(str(p) + ".md") for p in candidates]
                path = next((p for p in candidates if p.is_file()), None)
                if path and path.suffix == ".md":
                    body = re.sub(r"\A---\n.*?\n---\n", "", path.read_text(encoding="utf-8"), flags=re.S).strip()
                    return "\n" + plain(body)
                return "\n↳ " + Path(target).stem
            text = re.sub(r"!\[\[([^]]+)\]\]|!\[[^]]*\]\(([^)]+\.md)\)", embed, text)
        text = plain(text)
        cursor = y + 13 * scale
        margin = 13 * scale
        first = True
        for paragraph in text.splitlines():
            current = ""
            for char in paragraph:
                if draw.textlength(current + char, font=title_font if first else font) > w - margin * 2 and current:
                    if cursor + 24 * scale > y + h - margin:
                        break
                    draw.text((x + margin, cursor), current, font=title_font if first else font, fill="#e2e2e8")
                    cursor += 25 * scale
                    current = ""
                    first = False
                current += char
            if cursor + 22 * scale > y + h - margin:
                break
            if current:
                draw.text((x + margin, cursor), current, font=title_font if first else font, fill="#dedee4")
                cursor += 26 * scale
            first = False
    draw.text((18, im.height - 35), "Canvas 布局预览 · 按实际节点坐标绘制 · 非 Obsidian 截图", font=font, fill="#9999a3")
    output.parent.mkdir(parents=True, exist_ok=True)
    im.save(output)
    return {"source": str(canvas.resolve()), "output": str(output.resolve()), "nodes": len(nodes), "size": im.size}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("canvas", type=Path)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(render(args.canvas, args.root, args.output), ensure_ascii=False))
