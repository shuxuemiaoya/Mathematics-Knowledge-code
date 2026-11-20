"""Semantic-review interfaces for cross-source knowledge and exercise organizers."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

from mathmap_registry import sha256_bytes, sha256_text
from source_inventory import local_path
import knowledge_contributions as contributions


def evidence(plan, values):
    if not isinstance(values, list) or not values:
        raise ValueError("题型融合缺少范围证据")
    for value in values:
        text = plan.text.get(value.get("file"))
        a, b = value.get("start"), value.get("end")
        if (text is None or type(a) is not int or type(b) is not int or not 0 <= a < b <= len(text)
                or sha256_text(text[a:b]) != value.get("sha256")):
            raise ValueError("题型融合的来源范围已过期")


def bind_knowledge(plan):
    from generate_organization_layer import note_properties
    bindings = plan.review.get("knowledge_bindings", {})
    external = plan.review.get("external_knowledge", {})
    if set(bindings) & set(external):
        raise ValueError("知识绑定与外部引用身份重复")
    for group, binding in {**bindings, **external}.items():
        if not binding.get("reason"):
            raise ValueError("复用已有知识缺少语义审核理由")
        evidence(plan, binding.get("evidence"))
        path = binding["destination"]
        absolute = local_path(plan.vault, path)
        if absolute.parent != plan.target / "知识点" or path not in plan.state["files"]:
            raise ValueError("只能绑定已登记的知识原子")
        raw = absolute.read_bytes()
        if sha256_bytes(raw) != plan.state["files"][path]:
            raise ValueError("绑定知识存在手工修改: " + path)
        base = contributions.verified_base(plan.vault, plan.output, path, raw, plan.contributions)
        prior = plan.contributions["pages"].get(path, {}).get("contributions", {}).get(plan.sid)
        if sha256_bytes(raw) != binding.get("sha256"):
            if (not prior or prior.get("binding_sha256") != binding.get("sha256")
                    or prior.get("base_sha256") != sha256_bytes(base)):
                raise ValueError("绑定知识的审核快照已过期: " + path)
        props = note_properties(absolute)
        if props.get("kind") != "knowledge" or props.get("id") != binding.get("id"):
            raise ValueError("绑定知识身份或类型不一致")
        if group in external:
            if group in plan.units:
                raise ValueError("外部知识引用不能替代本次来源原子")
            plan.units[group] = {"group": group, "kind": "knowledge", "pieces": [], "owners": [],
                                 "sources": [], "question": None, "external": True}
        unit = plan.units.get(group)
        if not unit or unit["kind"] != "knowledge":
            raise ValueError("知识绑定必须指向知识讲解")
        unit.update(id=props["id"], title=props["title"], destination=path,
                    knowledge_number=props.get("knowledge_number"), knowledge_binding=binding)
        plan.external_expected[path] = sha256_bytes(raw)
    ids = [u["id"] for u in plan.units.values()]
    if len(ids) != len(set(ids)):
        raise ValueError("多个来源组绑定同一知识，请先审核为同一 group")
    for key, groups in plan.source_groups.items():
        plan.source_mapping[key] = [plan.units[g]["destination"] for g in groups]


def integrate(plan):
    from import_book_graph import frontmatter, link, json_bytes
    decisions = plan.review.get("question_type_review", {})
    candidate_keys = {n["key"] for n in plan.nodes.values()
                      if n["layer"] == "organizer" and n.get("review_candidate")}
    if set(decisions) != candidate_keys:
        raise ValueError("必须逐项审核全部题型候选")
    for key, decision in decisions.items():
        if decision.get("kind") not in {"type", "navigation", "knowledge"} or not decision.get("reason"):
            raise ValueError("题型候选审核不完整")
        evidence(plan, decision.get("evidence"))
        node = plan.nodes[key]
        queue, seen, owns_question = list(node.get('children', [])), set(), False
        while queue:
            child = queue.pop()
            if child in seen:
                continue
            seen.add(child)
            candidate = plan.nodes[child]
            if candidate['layer'] == 'organizer':
                queue.extend(candidate.get('children', []))
            elif any(plan.units[group]['kind'] == 'question'
                     for group in plan.source_groups[child]):
                owns_question = True
        if (decision['kind'] == 'navigation'
                and node.get('role') == 'type'
                and owns_question):
            raise ValueError('含原子题的独立题型不能以导航跳过知识挂载: ' + key)
    types = {k for k, d in decisions.items() if d["kind"] == "type"}
    links = plan.review.get("question_type_links", [])
    if {e["organizer"] for e in links} != types or len(links) != len(types):
        raise ValueError("每个确认题型必须恰好有一份知识挂载审核")
    mounts = defaultdict(list)
    ordered = {k: i for i, k in enumerate(plan.nodes)}
    for edge in sorted(links, key=lambda e: ordered[e["organizer"]]):
        key, primary = edge["organizer"], edge["primary"]
        related = edge.get("related", [])
        if not edge.get("reason") or len(related) != len(set(related)) or primary in related:
            raise ValueError("题型知识归属缺少理由或存在重复")
        evidence(plan, edge.get("evidence"))
        for g in [primary] + related:
            if g not in plan.units or plan.units[g]["kind"] != "knowledge":
                raise ValueError("题型必须挂载真实知识身份")
        view = plan.views.get((key, "question_type"))
        if not view:
            # A method-only organizer is still a substantive type. It must have
            # real source method content, never an empty placeholder.
            if not edge.get("content_groups"):
                raise ValueError("题型没有题目组织或真实方法讲解")
            view = plan._org_path(key, "question_type")
            plan.views[(key, "question_type")] = view
            plan.view_members[(key, "question_type")] = []
        node = plan.nodes[key]
        props = {"id": f"{plan.sid}:{key}:question_type", "node_type": "organizer", "view": "question_type",
                 "system_id": plan.sid, "source_id": plan.sid, "source": plan.label,
                 "source_file": node["filename"], "source_organizer_key": key,
                 "parent_source_key": node.get("parent_key"), "source_children": node.get("children", []),
                 "view_label": "按题型分类", "classification_dimension": "question_type",
                 "source_order_preserved": True, "primary_knowledge_id": plan.units[primary]["id"],
                 "related_knowledge_ids": [plan.units[g]["id"] for g in related]}
        content = f"# {plan._org_title(key, 'question_type')}\n\n## 知识与方法依据\n\n"
        content += "主要知识：" + link(view, plan.units[primary]["destination"], plan.units[primary]["title"]) + "\n\n"
        if related:
            content += "关联知识：" + "；".join(link(view, plan.units[g]["destination"], plan.units[g]["title"]) for g in related) + "\n\n"
        for group in edge.get("content_groups", []):
            if group not in plan.units or plan.units[group]["kind"] not in {"knowledge", "guide"} or not plan.units[group]["pieces"]:
                raise ValueError("题型讲解投影必须指向真实来源讲解")
            projected = dict(plan.units[group], destination=view)
            content += plan._render_pieces(projected) + "\n\n"
        content += "## 例题与训练\n\n"
        question_paths = {u["destination"]: u for u in plan.units.values() if u["kind"] == "question"}
        members = plan.view_members[(key, "question_type")]
        props["member_atom_ids"] = [question_paths[p]["id"] for p, _ in members if p in question_paths]
        for path, title in members:
            if path in question_paths:
                if content.endswith("\n") and not content.endswith("\n\n"):
                    content += "\n"
                content += link(view, path, "", embed=True) + "\n\n"
            else:
                content += "- " + link(view, path, title) + "\n"
        parent = node.get("parent_key")
        while parent and (parent, "question_type") not in plan.views:
            parent = plan.nodes[parent].get("parent_key")
        if (parent, "question_type") in plan.views:
            content += "\n上级：" + link(view, plan.views[(parent, "question_type")], plan._org_title(parent, 'question_type')) + "\n"
        content += f"\n> 来源：{plan.label}\n"
        plan.outputs[view] = (frontmatter(props) + content).encode()
        mounts[primary].append((key, view, True))
        for g in related:
            mounts[g].append((key, view, False))
    # New methods must connect to the pre-existing corpus via reviewed semantic
    # relations. Merely sharing a chapter, or mounting each other, is insufficient.
    adjacent = defaultdict(set)
    for edge in plan.review.get("relations", []):
        a, b = edge["from"], edge["to"]
        if plan.units[a]["kind"] == plan.units[b]["kind"] == "knowledge":
            evidence(plan, edge.get("evidence"))
            adjacent[a].add(b); adjacent[b].add(a)
    reached = {g for g, u in plan.units.items() if u.get("knowledge_binding")}
    queue = list(reached)
    while queue:
        for g in adjacent[queue.pop()]:
            if g not in reached:
                reached.add(g); queue.append(g)
    if any(u["kind"] == "knowledge" and not u.get("external") and g not in reached for g, u in plan.units.items()):
        raise ValueError("新增方法知识尚未接入现有知识网络")
    # Render mounts in source order, grouped by actual volume/chapter/section.
    def mount_text(group):
        owner = plan.units[group]["destination"]
        rows = [f"## 题型训练 · {plan.label}", ""]
        previous = None
        for key, path, primary in mounts.get(group, []):
            lineage, cursor = [], key
            while cursor:
                n = plan.nodes[cursor]
                if n.get("role") in {"chapter", "section"}:
                    lineage.append(plan._org_title(cursor, 'question_type'))
                cursor = n.get("parent_key")
            section = " / ".join(reversed(lineage))
            if section != previous:
                rows += [f"### {section}", ""]; previous = section
            title = plan.nodes[key]["title"].replace("\n", " ")
            if primary:
                rows += [f"> [!example]- {title}", "> " + link(owner, path, "", embed=True), ""]
            else:
                rows += ["- " + link(owner, path, title) + "（关联题型）", ""]
        return "\n".join(rows).rstrip() + "\n" if mounts.get(group) else ""
    for group, unit in plan.units.items():
        if unit["kind"] != "knowledge":
            continue
        destination = unit["destination"]
        if unit.get("knowledge_binding"):
            if unit.get("external") and not mounts.get(group):
                # An external relation endpoint has no contribution to append.
                continue
            current = local_path(plan.vault, destination).read_bytes()
            base = contributions.verified_base(plan.vault, plan.output, destination, current, plan.contributions)
            page = plan.contributions["pages"].setdefault(destination, {"base": base.decode(), "base_sha256": sha256_bytes(base), "contributions": {}})
            markdown = ""
            if not unit.get("external"):
                markdown = f"## {plan.label}\n\n" + plan._render_pieces(unit).rstrip() + "\n\n"
            markdown += mount_text(group)
            page["contributions"][plan.sid] = {"markdown": markdown, "sha256": sha256_text(markdown),
                "base_sha256": page["base_sha256"], "binding_sha256": unit["knowledge_binding"]["sha256"]}
            rendered = contributions.render(page)
            page["rendered_sha256"] = sha256_bytes(rendered)
            plan.outputs[destination] = rendered
            plan.reviewed_shared_paths.add(destination)
        elif mounts.get(group):
            plan.outputs[destination] = plan.outputs[destination].rstrip() + b"\n\n" + mount_text(group).encode()
    if plan.reviewed_shared_paths:
        plan.outputs[plan.contribution_path] = json_bytes(plan.contributions)
    record_path = f"{plan.output}/.mathmap-linker/sources/{plan.sid}.json"
    record = json.loads(plan.outputs[record_path])
    record.update(units=plan.units, assets=plan.assets,
                  source_structure=plan.graph,
                  organization_targets={k: [p for (key, _), p in plan.views.items() if key == k]
                                        for k, n in plan.nodes.items() if n["layer"] == "organizer"},
                  question_type_links=links,
                  integration_summary={"candidates": len(decisions), "types": len(types), "linked_types": len(links),
                      "reused_knowledge": len(plan.review.get("knowledge_bindings", {})),
                      "new_knowledge": sum(u["kind"] == "knowledge" and not u.get("knowledge_binding") for u in plan.units.values())})
    plan.outputs[record_path] = json_bytes(record)


def audit_integration(vault, output, record, original, check):
    """Independently check persisted evidence, source order and both link ends."""
    from types import SimpleNamespace
    from import_book_graph import body, link
    from exercise_source import archived_graph, navigation_only
    from generate_organization_layer import note_properties
    graph = archived_graph(record, original)
    check(graph == record['source_structure'], 'exercise_structure_changed')
    projection = record['review'].get('question_type_projection', {})
    if projection:
        unified = bool(record.get('unified_type_migration'))
        topic = projection['name']
        type_root = f'{output}/题型/按题型分类/' if unified else f'{output}/题型/按题型分类/{topic}/'
        graph_nodes = {node['key']: node for node in graph['nodes']}
        for paths in record.get('organization_targets', {}).values():
            for path in paths:
                props = note_properties(local_path(vault, path))
                if props.get('view') == 'question_type':
                    check(path.startswith(type_root), 'exercise_type_outside_topic', path=path)
                    check(not any(f'/{name}/' in path for name in ('上册', '下册')),
                          'exercise_volume_in_type_path', path=path)
                    keys = props.get('source_organizer_keys', {}).get(record['source_id'], []) if unified else [props['source_organizer_key']]
                    if not keys:
                        check(False, 'exercise_unified_source_key_missing', path=path)
                        continue
                    node = graph_nodes[keys[0]]
                    if (projection.get('collapse_single_file_leaves')
                            and node.get('parent_key')
                            and not any(graph_nodes[child]['layer'] == 'organizer'
                                        for child in node.get('children', []))
                            and sum(other['layer'] == 'organizer' and
                                    Path(other['filename']).parent == Path(node['filename']).parent
                                    for other in graph_nodes.values()) == 1):
                        check(Path(path).parent.name != Path(node['filename']).parent.name,
                              'exercise_redundant_leaf_folder', path=path)
                if record['review']['exercise_organization']['chapter']['status'] == 'not-in-source':
                    check(props.get('view') != 'question', 'exercise_invented_chapter_view', path=path)
        if record['review']['exercise_organization']['chapter']['status'] == 'not-in-source':
            for unit in record['units'].values():
                if unit['kind'] == 'question':
                    props = note_properties(local_path(vault, unit['destination']))
                    check(props.get('chapter_classifications') == [], 'exercise_invented_chapter_membership',
                          id=unit['id'])
    context = SimpleNamespace(text={f:body(b.decode('utf-8-sig')) for f,b in original.items() if f.endswith('.md')})
    decisions = record['review']['question_type_review']
    check(set(decisions) == {n['key'] for n in graph['nodes'] if n.get('review_candidate')}, 'exercise_candidate_coverage')
    types = {k for k,d in decisions.items() if d['kind'] == 'type'}
    edges = record['question_type_links']
    check(edges == record['review']['question_type_links'] and len(edges)==len(types)
          and {e['organizer'] for e in edges} == types, 'exercise_type_coverage')
    for decision in decisions.values():
        evidence(context, decision['evidence'])
    for f, item in record['coverage'].items():
        for p in item.get('parts', []):
            if p['kind'] == 'navigation':
                check(navigation_only(context.text[f][p['start']:p['end']]),'exercise_substantive_navigation',path=f)
    for edge in record['review'].get('relations', []):
        evidence(context, edge['evidence'])
    contributions_state = contributions.load(vault, output)
    for unit in record['units'].values():
        if unit.get('knowledge_binding'):
            binding=unit['knowledge_binding']; evidence(context,binding['evidence'])
            path=local_path(vault,unit['destination'])
            props=note_properties(path)
            check(props.get('id')==unit['id'] and props.get('kind')=='knowledge','exercise_knowledge_identity',id=unit['id'])
            contributions.verified_base(vault,output,unit['destination'],path.read_bytes(),contributions_state)
    order={n['filename']:n.get('source_range',[0])[0] for n in graph['nodes'] if n['layer']=='atom'}
    for edge in edges:
        evidence(context,edge['evidence'])
        key=edge['organizer']
        candidates=record['organization_targets'][key]
        view=next(p for p in candidates if note_properties(local_path(vault,p)).get('view')=='question_type')
        text=local_path(vault,view).read_text()
        props=note_properties(local_path(vault,view))
        primary=record['units'][edge['primary']]
        check(props['primary_knowledge_id']==primary['id'],'exercise_primary_knowledge',organizer=key)
        check(link(view,primary['destination'],primary['title']) in text,'exercise_type_knowledge_link',organizer=key)
        content=local_path(vault,primary['destination']).read_text()
        embed=link(primary['destination'],view,'',embed=True)
        check(embed in content and '> [!example]- ' in content,'exercise_knowledge_type_embed',organizer=key)
        for g in edge.get('related',[]):
            unit=record['units'][g]
            check(link(unit['destination'],view,props.get('title') or next(n['title'] for n in graph['nodes'] if n['key']==key))
                  in local_path(vault,unit['destination']).read_text(),'exercise_related_backlink',organizer=key)
        members=[]
        for group,owners in record['exercise_organization']['question_type']['memberships'].items():
            if key in owners:
                u=record['units'][group]
                members.append((min((order[p['file']],p['start']) for p in u['pieces']),u))
        expected=[u['id'] for _,u in sorted(members,key=lambda x:(x[0],x[1]['id']))]
        check(props.get('member_atom_ids')==expected,'exercise_question_order',organizer=key)
        positions=[text.find(link(view,u['destination'],'',embed=True)) for _,u in sorted(members,key=lambda x:(x[0],x[1]['id']))]
        check(all(p>=0 for p in positions) and positions==sorted(positions),'exercise_question_embeds',organizer=key)
