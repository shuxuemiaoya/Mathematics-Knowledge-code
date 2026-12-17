#!/usr/bin/env python3
"""Verify a published eight-folder book import against its immutable source archive."""
from __future__ import annotations
import argparse
import json
import os
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from import_book_graph import body, component, json_bytes, POOLS, CONTENT_FOLDERS
from knowledge_number_ledger import LEDGER, validate_ledger
from integrate_sources import MD_RE, HTML_RE, REFERENCE_RE, WIKI_RE, _markdown_destination, _prose_parts
from mathmap_registry import sha256_bytes, sha256_text
from source_inventory import local_path, inventory_digest
from exercise_source import archived_graph
from source_atom_boundaries import review_source_atoms
import knowledge_contributions as contributions
from atom_contract import (VERSION as ATOM_CONTRACT, LEGACY, ATOM_KINDS, NAMED_KINDS, EXERCISE_LEDGER, BOUND_ANSWER_ID,
    EXERCISE_ID, CLASSIFICATION_FIELDS, source_property, validate_content_title, validate_exercise_ledger)
from concept_extraction import validate_concept_definition
from lesson_exercise_organization import audit_lesson_exercise_organization


def audit(vault, source_id, output='Mathmap', source=None):
    vault = Path(vault).resolve()
    target = local_path(vault, output)
    state = json.loads((target / '.mathmap-linker/import-registry.json').read_text())
    record = json.loads((target / f'.mathmap-linker/sources/{source_id}.json').read_text())
    neutral = record.get('atom_contract') == ATOM_CONTRACT
    errors, links = [], 0
    def check(ok, kind, **details):
        if not ok: errors.append(dict(kind=kind, **details))
    owned = [p for p, owners in state['owners'].items() if source_id in owners]
    presentation = record.get('organization_presentation', {})
    for path, entry in presentation.get('pages', {}).items():
        page = local_path(vault, path)
        check(page.is_file() and sha256_bytes(page.read_bytes()) == entry['sha256'],
              'organization_presentation_changed', path=path)
        if page.is_file():
            rendered = body(page.read_text())
            check(not re.search(r'^## (?:所属组织|相关练习组织（范围关联）)\s*$', rendered, re.M),
                  'organization_in_mathematical_body', path=path)
            if path.startswith(output + '/题型/'):
                check(not re.search(r'^上级[：:]|^## (?:同一组织的其他视图|同一章节的其他视图)\s*$', rendered, re.M),
                      'type_unrelated_body_navigation', path=path)
    for path, lesson in record.get('lesson_presentation', {}).get('pages', {}).items():
        page = local_path(vault, path)
        check(path.startswith(output + '/知识串联/') and path in owned,
              'lesson_presentation_scope', path=path)
        check(page.is_file() and sha256_bytes(page.read_bytes()) == lesson['sha256'],
              'lesson_presentation_changed', path=path)
        check(lesson.get('review_method') == 'llm' and bool(lesson.get('reason')),
              'lesson_missing_model_review', path=path)
        if page.is_file():
            text = body(page.read_text())
            check(not re.search(r'^## (?:先修知识|本节例题与练习)\s*$', text, re.M),
                  'lesson_legacy_presentation', path=path)
            explanation = re.search(r'(?ms)^## 知识讲解\n(.*?)(?=^## |^<!-- BEGIN |\Z)', text)
            for example in lesson.get('examples', []):
                relative = quote(os.path.relpath(local_path(vault, example), page.parent), safe='/.-_')
                check(explanation is not None and '![](' + relative + ')' in explanation[1],
                      'lesson_example_outside_explanation', path=path, example=example)
            for ex_err in audit_lesson_exercise_organization(vault, path, output=output):
                errors.append(ex_err)
    if neutral:
        # Check chronological intro placement & exercise organization on all owned 知识串联 lesson units.
        lesson_archive_nodes = None
        unit_by_dest = {u['destination']: u for u in record['units'].values() if u.get('destination')}
        unit_by_id = {u['id']: u for u in record['units'].values() if u.get('id')}
        for path in owned:
            if not path.startswith(output + '/知识串联/') or not path.endswith('.md'):
                continue
            page = local_path(vault, path)
            if not page.is_file():
                continue
            raw_text = page.read_text(encoding='utf-8')
            if 'organizer_role: "lesson-unit"' not in raw_text:
                continue
            for ex_err in audit_lesson_exercise_organization(vault, path, output=output):
                if ex_err not in errors:
                    errors.append(ex_err)
            intro_match = re.search(r'(?ms)^## 情境引入与思考\n(.*?)(?=^## |\Z)', body(raw_text))
            if not intro_match:
                continue
            kid_m = re.search(r'^knowledge_id:\s*"?(K[a-zA-Z0-9]+)"?', raw_text, re.M)
            if not kid_m or kid_m.group(1) not in unit_by_id:
                continue
            if lesson_archive_nodes is None:
                archive_path_tmp = target / f'.mathmap-linker/source-archives/{source_id}.zip'
                if archive_path_tmp.is_file():
                    with zipfile.ZipFile(archive_path_tmp) as zf:
                        if 'book-graph.json' in zf.namelist():
                            g = json.loads(zf.read('book-graph.json'))
                            lesson_archive_nodes = {n.get('filename'): n for n in g.get('nodes', []) if n.get('filename')}
                        else:
                            lesson_archive_nodes = {}
                else:
                    lesson_archive_nodes = {}
            def _primary_start(u):
                pieces = [p for p in (u.get('original_pieces') or u.get('pieces') or []) if isinstance(p, dict) and not p.get('derived')]
                if not pieces:
                    pieces = [p for p in (u.get('original_pieces') or u.get('pieces') or []) if isinstance(p, dict)]
                starts = [lesson_archive_nodes[p['file']]['source_range'][0]
                          for p in pieces
                          if p.get('file') in lesson_archive_nodes and lesson_archive_nodes[p['file']].get('source_range')]
                return min(starts) if starts else None
            k_start = _primary_start(unit_by_id[kid_m.group(1)])
            if k_start is None:
                continue
            for em in re.finditer(r'!\[\]\(([^\n)]+)\)', intro_match.group(1)):
                resolved = (page.parent / unquote(em.group(1)).partition('#')[0]).resolve()
                if not resolved.is_relative_to(vault):
                    continue
                p_rel = resolved.relative_to(vault).as_posix()
                p_unit = unit_by_dest.get(p_rel)
                if p_unit and p_unit.get('kind') == 'problem':
                    p_start = _primary_start(p_unit)
                    if p_start is not None and p_start >= k_start:
                        check(False, 'lesson_misplaced_intro_problem', path=path, problem=p_rel,
                              problem_start=p_start, knowledge_start=k_start)
    for name in CONTENT_FOLDERS:
        check((target/name).is_dir(),'missing_content_folder',path=name)
    for path in owned:
        p = local_path(vault,path)
        check(p.is_file() and sha256_bytes(p.read_bytes()) == state['files'][path], 'published_file_changed',path=path)
        if not p.is_file() or p.suffix != '.md': continue
        text = ''.join(t for protected,t in _prose_parts(p.read_text()) if not protected)
        refs = [(_markdown_destination(m[2])[0],False) for m in MD_RE.finditer(text)]
        refs += [(m[2],False) for m in HTML_RE.finditer(text)]
        refs += [(m[2].strip('<>'),False) for m in REFERENCE_RE.finditer(text)]
        refs += [(m[2].split('|')[0],True) for m in WIKI_RE.finditer(text)]
        for raw,wiki in refs:
            raw = unquote(raw).partition('#')[0]
            if not raw or urlsplit(raw).scheme: continue
            candidates = [(p.parent/raw).resolve()]
            if wiki: candidates.insert(0,(vault/raw).resolve())
            if wiki:
                candidates += [c.with_suffix('.md') for c in list(candidates) if c.suffix != '.md']
            links += 1
            check(any(c.is_relative_to(target) and c.is_file() for c in candidates),'broken_local_link',path=path,target=raw)
    archive_path = target / f'.mathmap-linker/source-archives/{source_id}.zip'
    with zipfile.ZipFile(archive_path) as archive:
        check(len(archive.namelist())==len(set(archive.namelist())),'duplicate_archive_name')
        original = {name:archive.read(name) for name in archive.namelist()}
    inventory = {f:sha256_bytes(data) for f,data in original.items()}
    check(inventory==record['input_inventory'],'source_archive_hashes')
    check(inventory_digest(inventory)==state['sources'][source_id]['inventory_sha256'],'source_inventory_digest')
    book = record.get('book_organization')
    if book:
        structure = book['structure']
        path = local_path(vault, structure['destination'])
        check(book.get('version') == 1 and book.get('source_graph_sha256') == inventory.get('book-graph.json'),
              'book_organization_source_binding')
        check(path.is_file() and structure['destination'] in owned, 'book_organization_destination')
        if path.is_file():
            text = path.read_text()
            headings = set(re.findall(r'^#{1,6} (.+)$', text, re.M))
            expected_headings = {n['heading'] for n in structure['nodes'].values()}
            expected_headings.update(n['heading'] for n in structure['indexes'])
            check(expected_headings <= headings, 'book_organization_incomplete_hierarchy')
            for node in [*structure['nodes'].values(), *structure['indexes']]:
                for item in node['members']:
                    check(local_path(vault, item['destination']).is_file(), 'book_member_missing', target=item['destination'])
        for retired in book.get('retired', {}):
            check(not local_path(vault, retired).exists() and retired not in state['files'],
                  'book_navigation_fragment_restored', path=retired)
    md = {f:body(b.decode('utf-8-sig')) for f,b in original.items() if f.endswith('.md')}
    source_atom_reuse = None
    if record['review'].get('source_format') != 'exercise-tree':
        try:
            graph = archived_graph(record, original)
            source_atom_reuse = review_source_atoms({n['key']: n for n in graph['nodes']}, record['review'], md, inventory,
                require_model_review=record.get('source_atom_reuse', {}).get('model_review_required', False))
            if 'source_atom_reuse' in record:
                check(record['source_atom_reuse'] == source_atom_reuse, 'source_atom_reuse_changed')
                for issue in source_atom_reuse['errors']:
                    check(False, 'source_atom_boundary_change', change=issue)
        except (ValueError, KeyError, TypeError) as exc:
            check(False, 'source_atom_reuse_invalid', detail=str(exc))
    check(set(md)==set(record['coverage']),'unaccounted_markdown')
    partitions = 0
    for f,item in record['coverage'].items():
        if item['disposition'] != 'partitioned': continue
        position=0
        for part in item['parts']:
            check(part['start']==position and part['end']>part['start'],'coverage_gap_or_overlap',path=f)
            position=part['end'];partitions+=1
        check(position==len(md[f]),'incomplete_body',path=f)
        check(sha256_text(md[f])==item['body_sha256'],'body_hash',path=f)
    ids, destinations = [], []
    question_aliases = record.get('question_dedup', {}).get('aliases', {})
    answers_by_question = defaultdict(set)
    for unit in record['units'].values():
        if unit['kind'] == 'answer':
            answers_by_question[unit['question']].add(unit['id'])
    introduced = defaultdict(set)
    refinement = record.get('knowledge_refinement', {})
    for edge in record['review'].get('relations', []):
        if edge['type'] != 'motivates':
            continue
        target_unit = record['units'].get(edge['to'])
        if edge['to'] in refinement.get('group_mapping', {}):
            for kid in refinement.get('group_mapping', {}).get(edge['to'], []):
                introduced[edge['from']].add(refinement['pages'][kid]['destination'])
        elif target_unit and target_unit['kind'] == 'knowledge':
            introduced[edge['from']].add(target_unit['destination'])
    for group,unit in record['units'].items():
        ids.append(unit['id']);destinations.append(unit['destination'])
        if unit.get('external'):
            check(local_path(vault, unit['destination']).is_file(), 'external_knowledge_missing', group=group)
            continue
        if unit['kind'] in POOLS:
            check(Path(unit['destination']).parent==Path(output)/POOLS[unit['kind']],'atom_not_flat',group=group)
        for part in unit['pieces']:
            check(sha256_text(md[part['file']][part['start']:part['end']])==part['sha256'],'unit_source_range',group=group)
        migrated_exercise = unit['kind'] in {'question', 'answer'} and bool(record.get('exercise_identity_migration'))
        if (neutral and unit['kind'] in ATOM_KINDS and not unit.get('knowledge_binding')) or migrated_exercise:
            page=local_path(vault,unit['destination'])
            if page.is_file():
                from generate_organization_layer import note_properties
                props=note_properties(page)
                check(not any(source_property(k) for k in props),'atom_source_bound_property',group=group)
                rendered=body(page.read_text())
                if unit['kind']=='knowledge':
                    check(not re.search(r'^#\s+', rendered, re.M), 'knowledge_body_has_title_heading', group=group)
                    check(not re.search(r'^##\s+' + re.escape(record['source']) + r'\s*$', rendered, re.M),
                          'knowledge_body_has_source_heading', group=group)
                    check('## 定义摘录（来源原文）' not in rendered, 'knowledge_body_has_derived_extract_heading', group=group)
                elif unit['kind']=='concept_formula':
                    if record.get('concept_source_property') == '来源/v1':
                        names = props.get('来源')
                        check(isinstance(names, list) and bool(names) and record['source'] in names,
                              'concept_missing_source_property', group=group)
                else:
                    check(isinstance(props.get('来源'),list) and record['source'] in props['来源'],
                          'atom_missing_source_property',group=group)
                    check(not re.search(r'^>\s*来源：',rendered,re.M),'exercise_body_source_footer',group=group)
                    if unit['kind']=='answer':
                        check(bool(rendered) and rendered.startswith('> [!') and record['source'] in rendered.splitlines()[0]
                              and all(l.startswith('>') for l in rendered.splitlines()),
                              'answer_callout_format',group=group)
                if unit['kind']=='problem':
                    check(not re.search(r'^#\s+', rendered, re.M), 'problem_body_has_title_heading', group=group)
                    check(record['source'] not in rendered, 'problem_body_has_source_heading', group=group)
                    values=props.get('引出知识点')
                    expected={f'[[{p}]]' for p in introduced[group]}
                    check(isinstance(values,list) and len(values)==len(expected)
                          and all(isinstance(v,str) for v in values) and set(values)==expected,
                          'problem_introduced_knowledge_property',group=group)
                    check(all(local_path(vault,p).is_file() for p in introduced[group]),
                          'problem_introduced_knowledge_target',group=group)
                    check(not re.search(r'^## (?:本节相关知识（范围关联）|所属组织|引出的知识|引出知识点|思想、方法与模型归类)\s*$',
                                        rendered,re.M), 'problem_generated_navigation',group=group)
                    check('thought_categories' not in props,'problem_generated_classification_property',group=group)
                if unit['kind'] in NAMED_KINDS:
                    try:
                        validate_content_title(unit['kind'],unit['title'])
                    except ValueError:
                        check(False,'atom_source_coordinate_name',group=group)
                    check(Path(unit['destination']).name==component(unit['title'])+'.md','atom_content_filename',group=group)
                else:
                    subject_code = unit.get('subject_code') or props.get('subject_code')
                    bound = BOUND_ANSWER_ID.fullmatch(unit['id']) if unit['kind'] == 'answer' else None
                    match=EXERCISE_ID.fullmatch(unit['id'])
                    check((bool(bound) and bound[1] == subject_code and props.get('question_id') == 'Q' + bound[1] + bound[2])
                          or (bool(match) and match[1]==('Q' if unit['kind']=='question' else 'A') and match[2]==subject_code),
                          'exercise_identifier_format',group=group)
                    check(Path(unit['destination']).name==unit['id']+'.md','exercise_identifier_filename',group=group)
                    check('title' not in props and not re.search(r'^\s*(?:>\s*)*#{1,6}(?:\s|$)',rendered,re.M)
                          and '## 所属组织' not in rendered and '## 相关知识点' not in rendered
                          and '对应题目：' not in rendered,'exercise_generated_title_or_organization',group=group)
                    if unit['kind']=='question':
                        for field in CLASSIFICATION_FIELDS:
                            membership = props.get(field)
                            if neutral:
                                check(isinstance(membership,list) and (set(unit.get(field, [])) <= set(membership)
                                      if record.get('question_dedup') or unit.get('question_binding') else membership==unit.get(field)),
                                      'question_missing_classification_dimension',group=group,field=field)
                            else:
                                check(isinstance(membership,list),'question_missing_classification_dimension',group=group,field=field)
                        kp_links = props.get('相关知识点')
                        check(isinstance(kp_links,list),'question_missing_knowledge_property',group=group)
                        for kp_link in (kp_links if isinstance(kp_links,list) else []):
                            m_wiki = WIKI_RE.fullmatch(kp_link) if isinstance(kp_link,str) else None
                            target_rel = m_wiki[2].split('|')[0].partition('#')[0] if m_wiki else ''
                            check(bool(target_rel) and local_path(vault,target_rel).is_file(),
                                  'question_broken_knowledge_property_link',group=group,target=kp_link)
                        expected_answers=answers_by_question[group]
                        check(isinstance(props.get('answer_ids'),list) and (expected_answers <= set(props['answer_ids'])
                              if record.get('question_dedup') or unit.get('question_binding') else set(props['answer_ids'])==expected_answers),
                              'question_answer_ids',group=group)
        if unit['kind']=='concept_formula' and record.get('concept_presentation') in {'source-variants-in-body/v1', 'pure-body-multi-source-sections/v2'}:
            page=local_path(vault,unit['destination'])
            if page.is_file():
                rendered=page.read_text()
                front=rendered.split('---',2)[1] if rendered.startswith('---') else ''
                check(not re.search(r'^source(?:_[a-z_]+)?:',front,re.M),'concept_source_bound_property',group=group)
                from generate_organization_layer import note_properties
                names = note_properties(page).get("来源")
                if record.get("concept_source_property") == "来源/v1":
                    check(isinstance(names, list) and bool(names)
                          and all(isinstance(name, str) and bool(name.strip()) for name in names)
                          and len(set(names)) == len(names) and record["source"] in names,
                          "concept_missing_source_property", group=group)
                if record.get('concept_presentation') == 'pure-body-multi-source-sections/v2':
                    c_sources = names if isinstance(names, list) and names else [record['source']]
                    c_issues = validate_concept_definition(unit['title'], body(rendered), c_sources, base_dir=page.parent)
                    check(not c_issues, 'concept_definition_invalid', group=group, issues=c_issues)
                    if len(c_sources) >= 2:
                        check(f"## {record['source']}\n" in rendered, 'concept_missing_source_wording', group=group)
                else:
                    check(f"## {record['source']}\n" in rendered,'concept_missing_source_wording',group=group)
                check(not re.search(r'^## (?:引用本原子|所属组织|相关原子|先修知识|后续知识)\s*$',body(rendered),re.M),'concept_generated_navigation',group=group)
        if unit['kind']=='answer':
            question=record['units'].get(unit['question'])
            check(question is not None and question['kind']=='question','answer_without_question',group=group)
            if question:
                q=local_path(vault,question['destination']);a=local_path(vault,unit['destination'])
                check(quote(os.path.relpath(a,q.parent),safe='/.-_#') in q.read_text(),'missing_question_answer_link',group=group)
                if not neutral and not migrated_exercise:
                    check(quote(os.path.relpath(q,a.parent),safe='/.-_#') in a.read_text(),'missing_answer_question_link',group=group)
                else:
                    front=a.read_text().split('---',2)[1] if a.read_text().startswith('---') else ''
                    check(re.search(rf'^question_id:\s*["\']?{re.escape(question["id"])}["\']?\s*$', front, re.M),
                          'missing_answer_question_id', group=group)
                if neutral or migrated_exercise:
                    embed='![]('+quote(os.path.relpath(a,q.parent),safe='/.-_#')+')'
                    content=body(q.read_text())
                    check(embed in content,'answer_not_embedded_in_question',group=group)
    unique_units = [u for u in record['units'].values() if not u.get('dedup_alias_of')]
    check(len({u['id'] for u in unique_units})==len(unique_units),'duplicate_atom_id')
    check(len({u['destination'] for u in unique_units})==len(unique_units),'duplicate_atom_path')
    knowledge = {u['id']:u for u in record['units'].values() if u['kind']=='knowledge'}
    ledger_file = target / LEDGER
    ledger = None
    if ledger_file.is_file():
        ledger = json.loads(ledger_file.read_bytes())
        try:
            validate_ledger(ledger)
        except ValueError as exc:
            check(False, 'knowledge_number_ledger_invalid', detail=str(exc))
            ledger = None
    for kid,unit in knowledge.items():
        number=unit.get('knowledge_number')
        if number is None: continue  # Published legacy sources remain valid.
        if isinstance(number,bool) or not isinstance(number,int) or number<1:
            check(False,'knowledge_number_invalid',id=kid)
            continue
        entry=(ledger or {}).get('assignments',{}).get(kid,{})
        check(entry.get('status')=='active' and entry.get('number')==number, 'knowledge_number_registry_mismatch', id=kid)
        reviewed_path = record.get('title_updates', {}).get('units', {}).get(kid, {}).get('destination')
        expected_name = (Path(reviewed_path).name if reviewed_path else
                         component(unit['title'])+('.md' if neutral else f'--{number:06d}.md'))
        if not unit.get('knowledge_binding'):
            check(Path(unit['destination']).name==expected_name, 'knowledge_numeric_filename', id=kid)
        page=local_path(vault,unit['destination'])
        if page.is_file():
            text=page.read_text(encoding='utf-8-sig')
            match=re.search(r'^knowledge_number:\s*(\d+)\s*$',text,re.M)
            check(bool(match) and int(match[1])==number,'knowledge_number_property',id=kid)
    if neutral:
        exercises=[u for u in record['units'].values() if u['kind'] in {'question','answer'}]
        if exercises:
            try:
                exercise_ledger=json.loads((target/EXERCISE_LEDGER).read_bytes())
                validate_exercise_ledger(exercise_ledger)
                for unit in exercises:
                    if unit.get('question_binding'):
                        binding = unit['question_binding']
                        check(unit['kind']=='question' and binding.get('id')==unit['id']
                              and binding.get('destination')==unit['destination'],
                              'question_binding_identity',id=unit['id'])
                        continue
                    entry=exercise_ledger['assignments'].get(unit['kind']+':'+unit['group'],{})
                    alias = question_aliases.get(entry.get('id')) if unit['kind']=='question' else None
                    check((entry.get('id')==unit['id'] and entry.get('status')=='active') or
                          (alias==unit['id'] and entry.get('status')=='retired'),
                          'exercise_number_registry_mismatch',id=unit['id'])
            except (OSError,ValueError,KeyError):
                check(False,'exercise_number_ledger_invalid')
        for folder in ('按章节分类','按题型分类'):
            check((target/'题型'/folder).is_dir(),'missing_exercise_dimension_folder',path=folder)
    verified_components=0
    refinement=record.get('knowledge_refinement')
    if refinement:
        check(refinement.get('version')==1 and refinement.get('origin_inventory_sha256')==inventory_digest(inventory),'knowledge_refinement_origin')
        if refinement.get('base_review_sha256'):
            check(refinement['base_review_sha256']==sha256_bytes(json_bytes(record['review'])),'knowledge_refinement_base_review')
        pages=refinement.get('pages',{})
        check(set(pages)==set(knowledge),'knowledge_refinement_identity_coverage')
        graph=archived_graph(record, original)
        from refine_knowledge import teaching_span, teaching_issues
        for kid,page in pages.items():
            unit=knowledge.get(kid,{})
            check(page.get('id')==kid and page.get('destination')==unit.get('destination') and page.get('number')==unit.get('knowledge_number'),'knowledge_refinement_unit',id=kid)
            check(sha256_text(page.get('markdown',''))==page.get('sha256'),'knowledge_refinement_page_digest',id=kid)
            path=local_path(vault,page['destination'])
            try:
                raw=contributions.verified_base(vault,output,page['destination'],path.read_bytes())
                check(sha256_bytes(raw)==page.get('sha256'),'knowledge_refinement_page_changed',id=kid)
            except (ValueError,OSError) as exc:
                check(False,'knowledge_refinement_page_changed',id=kid,detail=str(exc))
            check(bool(page.get('learning_objective')) and bool(page.get('components')),'knowledge_refinement_incomplete',id=kid)
            start,end=teaching_span(page.get('markdown',''))
            check(not teaching_issues(page.get('markdown','')[start:end]),'knowledge_refinement_fragment',id=kid)
            for item in page.get('components',[]):
                try:
                    kind=item['type']
                    if kind=='native':
                        full=md[item['file']]
                    elif kind=='raw':
                        raw_path=Path(item['file']).expanduser().resolve()
                        if raw_path != Path(graph['source_markdown']).expanduser().resolve(): raise ValueError('raw source identity')
                        data=raw_path.read_bytes()
                        if sha256_bytes(data)!=graph['source_markdown_sha256']: raise ValueError('raw source digest')
                        lines=data.decode('utf-8-sig').splitlines()
                        start,end=item['line_range']
                        if any(isinstance(v,bool) or not isinstance(v,int) for v in (start,end)) or not 1<=start<=end<=len(lines): raise ValueError('raw line range')
                        full='\n'.join(lines[start-1:end])
                    elif kind=='current':
                        origin=refinement.get('origin_pages',{}).get(item['id'])
                        if not origin: raise ValueError('missing original teaching evidence')
                        full=origin['teaching_content']
                        if sha256_text(full)!=origin['teaching_sha256']: raise ValueError('original teaching digest')
                    else: raise ValueError('unknown component kind')
                    start,end=item.get('range',[0,len(full)])
                    if any(isinstance(v,bool) or not isinstance(v,int) for v in (start,end)) or not 0<=start<end<=len(full): raise ValueError('character range')
                    check(sha256_text(full[start:end])==item.get('sha256'),'knowledge_component_digest',id=kid)
                    verified_components+=1
                except (KeyError,ValueError,TypeError,OSError) as exc:
                    check(False,'knowledge_component_invalid',id=kid,detail=str(exc))
        mapping=refinement.get('group_mapping',{})
        check(set(mapping)==set(refinement.get('original_knowledge_groups',[])) and all(ids and set(ids).issubset(pages) for ids in mapping.values()),'knowledge_refinement_group_mapping')
        for old,new in refinement.get('redirects',{}).items():
            check(local_path(vault,new).is_file(),'knowledge_redirect_target_missing',path=old,target=new)
    classification=record.get('problem_classification',{})
    formula_organization=record.get('formula_organization')
    if formula_organization and formula_organization.get('status')=='not-in-source':
        prefix=f"{output}/公式总结/{record['review']['system_name']}/"
        check(not any(p.startswith(prefix) for p in owned),'generated_absent_formula_summary')
    problems={g for g,u in record['units'].items() if u['kind']=='problem'}
    classified=classification.get('by_problem',{})
    check(set(classified).issubset(problems),'unknown_classified_problems')
    categories=classification.get('nodes',{})
    organization=record['review'].get('problem_organization',{})
    if organization.get('status')=='not-in-source':
        check(bool(organization.get('reason')) and not classified and not categories and not classification.get('root'),'generated_absent_source_classification')
    elif problems:
        check(organization.get('status')=='passed' and bool(classification.get('root')) and bool(categories),'unreviewed_source_classification')
        if organization.get('origin')=='editorial-inference':
            authorization=organization.get('editorial_authorization',{})
            check(authorization.get('kind')=='explicit-user-request' and bool(authorization.get('request')),'unauthorized_editorial_classification')
        else:
            check(organization.get('origin')=='source' and bool(organization.get('source_evidence')),'missing_source_organization_evidence')
    memberships=0
    for group,members in classified.items():
        if group not in record['units']:continue
        p=local_path(vault,record['units'][group]['destination'])
        check(bool(members),'empty_thought_memberships',group=group)
        for m in members:
            memberships+=1
            check(bool(m.get('rationale')) and bool(m.get('prompt')) and bool(m.get('evidence')),'missing_thought_reason',group=group)
            category=categories.get(m['node'])
            check(bool(category),'unknown_thought_category',group=group)
            if category:
                c=local_path(vault,category)
                check(c.is_relative_to(target/'问题归类'),'classification_outside_thought_folder',path=category)
                if not neutral:
                    check(c.is_file() and quote(os.path.relpath(c,p.parent),safe='/.-_#') in p.read_text(),'missing_problem_classification_backlink',group=group)
                check(c.is_file() and quote(os.path.relpath(p,c.parent),safe='/.-_#') in c.read_text(),'missing_classification_problem_link',group=group)
            for e in m.get('evidence',[]):
                raw=md[e['file']][e['start']:e['end']]
                check(sha256_text(raw)==e['sha256'] and (not e.get('quote') or e['quote'] in raw),'thought_evidence_hash',group=group)
    for path,asset in record['assets'].items():
        p=local_path(vault,path)
        check(p.is_file() and sha256_bytes(p.read_bytes())==asset['sha256'],'asset_hash',path=path)
        check(p.stem==asset['sha256'] and p.parent.name==asset['sha256'][:2],'asset_hash_path',path=path)
        check(bool(asset['used_by']) and bool(asset['source_files']),'asset_without_provenance',path=path)
    if record['review'].get('source_format') == 'exercise-tree':
        from exercise_integration import audit_integration
        try:
            audit_integration(vault, output, record, original, check)
        except (ValueError, KeyError, OSError, TypeError) as exc:
            check(False, 'exercise_integration_invalid', detail=str(exc))
    unchanged=None
    if source:
        root=Path(source).resolve()
        current={p.relative_to(root).as_posix():sha256_bytes(p.read_bytes()) for p in root.rglob('*')
                 if p.is_file() and not any(x.startswith('.') for x in p.relative_to(root).parts)}
        unchanged=current==inventory
        check(unchanged,'current_source_changed')
    return {'source_id':source_id,'atom_contract':record.get('atom_contract',LEGACY),'passed':not errors,'summary':{'owned_files':len(owned),'checked_links':links,
        'archived_files':len(original),'source_markdown':len(md),'verified_primary_parts':partitions,
        'atoms':dict(Counter(u['kind'] for u in record['units'].values())),
        'classified_problems':len(classified),'thought_categories':len(categories),'thought_memberships':memberships,
        'problem_organization_status':organization.get('status'),
        'assets':len(record['assets']),'source_unchanged':unchanged,'knowledge_components':verified_components,'errors':len(errors)},
        'source_atom_reuse':source_atom_reuse,'errors':errors}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('vault');parser.add_argument('source_id');parser.add_argument('--output',default='Mathmap')
    parser.add_argument('--source');parser.add_argument('--report')
    args=parser.parse_args()
    try:
        result=audit(args.vault,args.source_id,args.output,args.source)
        if args.report:Path(args.report).write_bytes(json_bytes(result))
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if not result['passed']:parser.exit(1)
    except (OSError,ValueError,KeyError,zipfile.BadZipFile) as exc:
        parser.exit(2,f'审计失败: {exc}\n')

if __name__=='__main__':main()
