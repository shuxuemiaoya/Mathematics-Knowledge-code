#!/usr/bin/env python3
"""Prepare a PENDING exercise-tree review. Never approves semantics or imports."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import unquote

from import_book_graph import body, json_bytes
from mathmap_registry import sha256_bytes, sha256_text
from source_inventory import inventory_digest
from subject_profiles import subject_identity, subject_profile, vault_subject


def prepare(vault, source, sid, label, system, handoff_report=None, mapping_review=None):
    vault, source = Path(vault).resolve(), Path(source).resolve()
    inputs = {p.relative_to(source).as_posix():p.read_bytes() for p in sorted(source.rglob("*"))
              if p.is_file() and not any(part.startswith(".") for part in p.relative_to(source).parts)}
    md = {f:body(raw.decode("utf-8-sig")) for f,raw in inputs.items() if f.endswith(".md") and Path(f).stem != "题型清单"}
    org_files = {f for f in md if not re.fullmatch(r"(?:Q\d+(?:A\d+)?|A\d+)",Path(f).stem)}
    def key(prefix, filename):
        return prefix + "-" + sha256_text(filename)[:16]
    by_dir = {Path(f).parent.as_posix():f for f in org_files}
    if len(by_dir) != len(org_files) or "." not in by_dir:
        raise ValueError("每个来源组织目录须有唯一入口，全书根目录须有入口")
    def owner(f):
        d = Path(f).parent
        while d.as_posix() not in by_dir:
            if d == d.parent: raise ValueError("来源文件没有组织归属")
            d = d.parent
        return by_dir[d.as_posix()]
    def resolve(raw, f):
        raw = unquote(raw.split("|",1)[0].split("#",1)[0])
        for p in (source/Path(f).parent/raw, vault/raw, source/raw):
            p=p.resolve()
            if p.is_relative_to(source) and p.relative_to(source).as_posix() in md:
                return p.relative_to(source).as_posix()
        raise ValueError(f"无法解析来源组织链接: {f} → {raw}")
    links = {f:[resolve(m[1],f) for m in re.finditer(r"!\[\[([^\]]+)\]\]",t)] for f,t in md.items()}
    organizers = {}
    for f in org_files:
        parts = Path(f).parts
        parent = None if len(parts)==1 else key("org",owner(Path(f).parent.parent/"ignored.md"))
        role = {1:"book",2:"volume",3:"chapter",4:"section"}.get(len(parts),"type")
        title = Path(f).stem
        title = re.sub(r"^(第[一二三四五六七八九十百\d]+[章节])_",r"\1 ",title)
        title = re.sub(r"^([一二三四五六七八九十]+)_",r"\1、",title).replace("_"," ")
        organizers[f]={"key":key("org",f),"filename":f,"layer":"organizer","title":title,
            "parent_key":parent,"children":[],"role":role,"review_candidate":len(parts)>=4,
            "order_evidence":{"file":f,"sha256":sha256_bytes(inputs[f]),
                              "reason":"待审核：来源嵌入顺序；未嵌入文件须检查原题号与原文位置。"}}
    atoms={f:{"key":key("text",f),"filename":f,"layer":"atom","title":Path(f).stem,
              "parent_key":key("org",owner(f)),"children":[]} for f in md}
    for f,node in organizers.items():
        children=[atoms[f]["key"]]
        for target in links[f]:
            child=organizers[target]["key"] if target in organizers else atoms[target]["key"]
            actual=organizers[target] if target in organizers else atoms[target]
            if actual["parent_key"]==node["key"] and child not in children:children.append(child)
        # Answer order follows its explicit question embed, never its filename.
        for target in links[f]:
            if target in organizers:continue
            for answer in links[target]:
                child=atoms[answer]
                if child["parent_key"]==node["key"] and child["key"] not in children:children.append(child["key"])
        leftovers=[a for a in atoms.values() if a["parent_key"]==node["key"] and a["key"] not in children]
        leftovers += [a for a in organizers.values() if a["parent_key"]==node["key"] and a["key"] not in children]
        node["unembedded_children"]=[a["filename"] for a in leftovers]
        node["children"]=children+[a["key"] for a in sorted(leftovers,key=lambda a:a["filename"])]
    by_key={n["key"]:n for n in [*organizers.values(),*atoms.values()]}
    ordered=[]
    def visit(k):
        n=by_key[k];ordered.append(n)
        for c in n["children"]:visit(c)
    root=organizers[by_dir["."]];visit(root["key"])
    if len(ordered)!=len(by_key):raise ValueError("来源结构有不可达节点")
    for i,n in enumerate(ordered):n["source_range"]=[i,i]
    result = {"status":"pending","source_id":sid,"source_label":label,"system_name":system,
            "source_format":"exercise-tree","atom_contract":"source-independent/v2",
            "inventory_sha256":inventory_digest({p:sha256_bytes(b) for p,b in inputs.items()}),
            "source_structure":{"status":"pending","reason":"待审核正文与组织顺序。","graph":{"nodes":ordered}},
            "nodes":{f:{"sha256":sha256_bytes(inputs[f]),"status":"pending","reason":"待逐段分类","pieces":[]} for f in md},
            "question_type_review":{},"question_type_links":[],"knowledge_bindings":{},"external_knowledge":{},"relations":[]}
    subject = vault_subject(vault)
    if subject != "math":
        result.update(subject_profile=subject_identity(subject), subject_code=subject_profile(subject)["code"])
    if handoff_report is not None:
        hdata = json.loads(Path(handoff_report).read_text(encoding="utf-8-sig"))
        result["qtg_handoff"] = {
            "schema_version": hdata.get("schema_version"),
            "canvas_included": hdata.get("canvas_included", False),
            "inventory_sha256": hdata.get("inventory_sha256"),
            "summary": hdata.get("summary", {}),
            "quality_audit": hdata.get("quality_audit", {}),
        }
    if mapping_review is not None:
        mdata = json.loads(Path(mapping_review).read_text(encoding="utf-8-sig"))
        if mdata.get("user_approved") is not True or mdata.get("reviewer_confirmed") is not True:
            raise ValueError("入库前题型清单与知识点清单匹配结果尚未经用户审核通过 (user_approved=true)")
        result["pre_import_mapping_review"] = {
            "schema_version": mdata.get("schema_version"),
            "status": mdata.get("status"),
            "user_approved": True,
            "reviewer_confirmed": True,
            "approved_by": mdata.get("approved_by"),
            "approved_at": mdata.get("approved_at"),
            "summary": mdata.get("summary", {}),
        }
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("vault");p.add_argument("source");p.add_argument("--source-id",required=True)
    p.add_argument("--label",required=True);p.add_argument("--system",required=True);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--handoff",type=Path,help="Optional Question Type Graph handoff-report.json")
    p.add_argument("--mapping-review",type=Path,help="Approved pre-import type-knowledge-mapping.json")
    a=p.parse_args();result=prepare(a.vault,a.source,a.source_id,a.label,a.system,handoff_report=a.handoff,mapping_review=a.mapping_review)
    if a.out.exists():raise ValueError("待审清单已存在，拒绝覆盖")
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_bytes(json_bytes(result))
    print(json.dumps({"status":"pending","markdown":len(result['nodes']),"out":str(a.out)},ensure_ascii=False))


if __name__=="__main__":main()
