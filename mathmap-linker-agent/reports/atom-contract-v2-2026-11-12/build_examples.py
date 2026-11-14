"""Create an isolated formatting example, never touching the user's vault."""
from pathlib import Path
import json
import sys

RUN = Path(__file__).resolve().parent
sys.path.insert(0, str(RUN.parents[1] / "scripts"))
from import_book_graph import BookImport, body, json_bytes
from source_inventory import inventory_files, inventory_digest
from mathmap_registry import sha256_bytes, sha256_text
from audit_book_import import audit

root = RUN / "examples"
source, vault = root / "source", root / "vault"
source.mkdir(parents=True, exist_ok=True)
vault.mkdir(parents=True, exist_ok=True)
contents = {
    "组织层/排版样例/排版样例.md": "排版验证样例：按书的节次组织练习，未提供按题型分类。",
    "原子层/知识点/并集.md": "由所有属于集合A或属于集合B的元素组成的集合，叫做A与B的并集，记作 $A\\cup B$。",
    "原子层/概念/集合.md": "把研究对象统称为元素，一些确定的元素组成的总体叫做集合。",
    "原子层/情景引入/集合的含义.md": "思考：全班学生能否组成集合？其中的元素是什么？",
    "原子层/例题/求并集.md": "设 $A=\\{1,2\\}$，$B=\\{2,3\\}$，求 $A\\cup B$。\n\n解法一：逐一列出属于A或B的元素，得到 $A\\cup B=\\{1,2,3\\}$。\n\n解法二：把两个集合的元素合并后去重，得到 $A\\cup B=\\{1,2,3\\}$。",
}
for filename, text in contents.items():
    path = source / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text() != text:
        raise ValueError("示例目录已有不同内容")
    path.write_text(text)
nodes = [{"key": "book", "title": "排版样例", "layer": "organizer", "parent_key": None,
    "filename": "组织层/排版样例/排版样例.md", "children": ["k", "c", "p", "q"]}]
definitions = [("k", "原子层/知识点/并集.md", "knowledge", "并集的定义"),
    ("c", "原子层/概念/集合.md", "concept_formula", "集合"),
    ("p", "原子层/情景引入/集合的含义.md", "problem", "思考-集合的含义"),
    ("q", "原子层/例题/求并集.md", "question", "求两个集合的并集")]
review = {"status": "passed", "source_id": "format-demo", "source_label": "排版验证样例（非教材数据）",
    "system_name": "排版样例", "nodes": {}, "problem_organization": {"status": "not-in-source", "reason": "没有思想问题归类。"},
    "exercise_organization": {"chapter": {"status": "passed", "reason": "样例明确按节次组织。", "organizers": ["book"],
        "memberships": {"q": ["book"]}, "evidence": {"file": "组织层/排版样例/排版样例.md"}},
        "question_type": {"status": "not-in-source", "reason": "样例没有按题型的组织。"}}}
for index, (key, filename, kind, title) in enumerate(definitions, 1):
    nodes.append({"key": key, "title": title, "filename": filename, "layer": "atom", "category": kind,
        "parent_key": "book", "source_range": [index, index]})
    text = body(contents[filename])
    pieces = [{"start": 0, "end": len(text), "group": key, "kind": kind, "title": title}]
    if kind == "question":
        one, two = text.index("解法一"), text.index("解法二")
        pieces = [{"start": 0, "end": one, "group": "q", "kind": "question", "title": title},
            {"start": one, "end": two, "group": "answer-one", "kind": "answer", "title": "列举法", "question": "q"},
            {"start": two, "end": len(text), "group": "answer-two", "kind": "answer", "title": "合并去重法", "question": "q"}]
    if kind == "knowledge":
        pieces[0]["learning_objective"] = "理解并集的定义并求简单有限集合的并集。"
    review["nodes"][filename] = {"sha256": sha256_bytes(contents[filename].encode()), "reason": "完整样例原文、功能与区间已核对。", "pieces": pieces}
(source / "book-graph.json").write_bytes(json_bytes({"nodes": nodes, "derived_indexes": []}))
review["inventory_sha256"] = inventory_digest(inventory_files(source))
(root / "review.json").write_bytes(json_bytes(review))
plan = BookImport(vault, source, review).finalize()
assert not plan.errors and not plan.conflicts
result = plan.apply()
(root / "result.json").write_bytes(json_bytes(result))
checked = audit(vault, "format-demo", source=source)
assert checked["passed"], checked["errors"]
(root / "audit.json").write_bytes(json_bytes(checked))
again = BookImport(vault, source, review).finalize().report()
assert not again["changes"]
(root / "idempotence.json").write_bytes(json_bytes(again))
print(json.dumps({"example_root": str(root), "audit": checked["summary"], "idempotence_changes": 0}, ensure_ascii=False))
