from pathlib import Path
import hashlib,json,shutil,sys,tempfile
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from generate_canvas_layer import CanvasPlan, encoded
V=Path('/Users/oven/Documents/ovenmathmap');OUT=Path(__file__).parent
stage=Path(tempfile.mkdtemp(prefix='mathmap-canvas-rehearsal-'))
shutil.copytree(V/'Mathmap',stage/'Mathmap',ignore=shutil.ignore_patterns('backups'))
plan=CanvasPlan(stage);report=plan.report();(OUT/'staging-plan.json').write_bytes(encoded(report));result=plan.apply();(OUT/'staging-result.json').write_bytes(encoded(result))
repeat=CanvasPlan(stage);assert not repeat.report()['changes'],repeat.report();(OUT/'staging-repeat.json').write_bytes(encoded(repeat.report()))
(OUT/'rehearsal.json').write_bytes(encoded({'vault':str(stage),'output_hashes':{p:hashlib.sha256(b).hexdigest() for p,b in plan.outputs.items()},'levels':report['levels']}))
# Render one representative map of each level with the existing local geometry
# previewer. This is a geometry preview, not an Obsidian application screenshot.
sys.path.insert(0,str(ROOT.parent/'book-to-wiki-graph/skills/book-to-wiki-graph/scripts'))
from preview_canvas import render_payload
previews=[]
for level in ('一层','二层','三层'):
 names=[p for p in plan.outputs if f'/canvas/{level}/' in p]
 names=sorted(names,key=lambda p:(('rja' not in p and '人教' not in p),len(json.loads(plan.outputs[p])['nodes']),p))
 name=next((p for p in names if 5<=len(json.loads(plan.outputs[p])['nodes'])<=20),names[0])
 dest=OUT/(level+'-preview.png');dims=render_payload(json.loads(plan.outputs[name]),dest,width=1800);previews.append({'level':level,'source_canvas':name,'image':str(dest.resolve()),'dimensions':dims})
(OUT/'previews.json').write_bytes(encoded(previews));print(json.dumps({'stage':str(stage),'levels':report['levels'],'repeat_changes':len(repeat.report()['changes']),'previews':previews},ensure_ascii=False))
