#!/usr/bin/env python3
"""Render a local Canvas geometry preview (Pillow optional; not an Obsidian screenshot)."""
from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path


FONT_CANDIDATES = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.otf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def discover_font(explicit: Path | None = None) -> Path:
    candidates = ([explicit] if explicit is not None else []) + [Path(item) for item in FONT_CANDIDATES]
    for candidate in candidates:
        if candidate is not None and candidate.is_file():
            return candidate
    raise RuntimeError("PNG Canvas preview needs a readable font; pass --font or install a CJK-capable font")


def render_payload(payload: dict, output: Path, font: Path | None = None, width: int = 2400,
                   max_height: int = 12000, viewport: tuple[int, int, int, int] | None = None) -> dict[str, int]:
    from PIL import Image, ImageDraw, ImageFont
    data = payload
    nodes = data["nodes"]
    if not nodes:
        raise ValueError("Canvas has no nodes")
    by_id = {node["id"]:node for node in nodes}
    if viewport is None:
        x0,y0 = min(n['x'] for n in nodes)-80,min(n['y'] for n in nodes)-80
        x1,y1 = max(n['x']+n['width'] for n in nodes)+80,max(n['y']+n['height'] for n in nodes)+80
    else:
        x0, y0, view_width, view_height = viewport
        if view_width <= 0 or view_height <= 0:
            raise ValueError("Viewport width and height must be positive")
        x1, y1 = x0 + view_width, y0 + view_height
    scale = min(width / max(1, x1-x0), max_height / max(1, y1-y0))
    image_width = max(1, math.ceil((x1-x0)*scale))
    image_height = max(1, math.ceil((y1-y0)*scale))
    image = Image.new('RGB',(image_width,image_height), '#202122')
    draw = ImageDraw.Draw(image)
    colors = {'1':'#c86e75','2':'#c19e59','3':'#aaa45e','4':'#6ca58a','5':'#6ba6b4','6':'#a989bb'}
    def pt(x,y): return ((x-x0)*scale,(y-y0)*scale)
    font_path = discover_font(font)
    def face(size): return ImageFont.truetype(str(font_path), max(9,round(size*scale)))
    def label(node):
        text = node.get('label',node.get('text',''))
        text = re.sub(r'\[([^\]]+)\]\([^)]*\)',r'\1',text)
        text = text.replace('**', '').replace('✦', '*').replace('⌕', '').replace('§', '')
        return [line.lstrip('# ').strip() for line in text.splitlines() if line.strip()]
    for node in nodes:
        if node['type'] != 'group': continue
        a,b=pt(node['x'],node['y']),pt(node['x']+node['width'],node['y']+node['height'])
        draw.rounded_rectangle([a,b],radius=5,fill='#252627',outline='#626469',width=max(1,round(scale)))
        draw.text(pt(node['x']+12,node['y']+12),' '.join(label(node)),font=face(23),fill='#c5c6c8')
    def endpoint(node,side):
        x,y,w,h=node['x'],node['y'],node['width'],node['height']
        return {'right':(x+w,y+h/2),'left':(x,y+h/2),'top':(x+w/2,y),'bottom':(x+w/2,y+h)}[side]
    for edge in data['edges']:
        a,b=by_id[edge['fromNode']],by_id[edge['toNode']]
        p,q=endpoint(a,edge['fromSide']),endpoint(b,edge['toSide'])
        amount=min(160,max(70,math.dist(p,q)*.3))
        vectors={'right':(amount,0),'left':(-amount,0),'top':(0,-amount),'bottom':(0,amount)}
        u,v=vectors[edge['fromSide']],vectors[edge['toSide']]
        c=(p[0]+u[0],p[1]+u[1]);d=(q[0]+v[0],q[1]+v[1])
        points=[]
        for step in range(41):
            t=step/40;s=1-t
            points.append(pt(s**3*p[0]+3*s*s*t*c[0]+3*s*t*t*d[0]+t**3*q[0],s**3*p[1]+3*s*s*t*c[1]+3*s*t*t*d[1]+t**3*q[1]))
        color=colors.get(edge.get('color'),edge.get('color','#999999'))
        draw.line(points,fill=color,width=max(1,round(2*scale)))
        if edge.get('toEnd','arrow')!='none':
            angle=math.atan2(points[-1][1]-points[-2][1],points[-1][0]-points[-2][0]);size=max(4,7*scale)
            draw.polygon([points[-1],(points[-1][0]-size*math.cos(angle-.5),points[-1][1]-size*math.sin(angle-.5)),(points[-1][0]-size*math.cos(angle+.5),points[-1][1]-size*math.sin(angle+.5))],fill=color)
        text=edge.get('label','').replace('主线 · ','')
        if text:
            middle=points[len(points)//2]; f=face(14)
            bb=draw.textbbox(middle,text,font=f);draw.rectangle(bb,fill='#252627');draw.text(middle,text,font=f,fill='#c5c6c8')
    for node in nodes:
        if node['type']=='group':continue
        a,b=pt(node['x'],node['y']),pt(node['x']+node['width'],node['y']+node['height'])
        color=colors.get(node.get('color'),'#686a6d')
        draw.rounded_rectangle([a,b],radius=max(2,round(6*scale)),fill='#292725' if node.get('color')=='2' else '#242628',outline=color,width=max(1,round(2*scale)))
        f=face(17)
        max_width=(node['width']-20)*scale
        max_lines=max(1,int((node['height']-12)/22))
        lines=[]
        for text in label(node):
            while text and len(lines) <= max_lines:
                count=1
                while count < len(text) and draw.textlength(text[:count+1],font=f) <= max_width:
                    count+=1
                lines.append(text[:count])
                text=text[count:]
        if len(lines) > max_lines:
            lines=lines[:max_lines]
            last=lines[-1]
            while last and draw.textlength(last+'…',font=f)>max_width:
                last=last[:-1]
            lines[-1]=last+'…'
        start_y=node['y']+(node['height']-22*len(lines))/2
        for i,line in enumerate(lines):
            draw.text(pt(node['x']+10,start_y+22*i),line,font=f,fill='#c5b4ec')
    output.parent.mkdir(parents=True,exist_ok=True)
    image.save(output)
    return {"width": image_width, "height": image_height}


def render(canvas: Path, output: Path, font: Path | None = None, width: int = 2400,
           viewport: tuple[int, int, int, int] | None = None) -> dict[str, int]:
    return render_payload(json.loads(canvas.read_text(encoding="utf-8")), output, font, width, viewport=viewport)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("canvas", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--font", type=Path)
    parser.add_argument("--width", type=int, default=2400)
    parser.add_argument("--viewport", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
    args = parser.parse_args()
    render(args.canvas, args.output, args.font, args.width, args.viewport)
