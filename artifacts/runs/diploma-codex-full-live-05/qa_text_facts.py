"""Post-live literal fact checks; no models, tools, or artifact modifications."""
import json
from pathlib import Path
import re

ROOT=Path.cwd()
OUT=ROOT/'artifacts/runs/diploma-codex-full-live-05'
lengths=[]
calculations=[]
retained=[]

def strings(value,path=''):
    if isinstance(value,str):
        yield path,value
    elif isinstance(value,dict):
        for key,item in value.items():
            yield from strings(item,path+'.'+key)
    elif isinstance(value,list):
        for index,item in enumerate(value):
            yield from strings(item,path+f'[{index}]')

for directory in sorted(OUT.glob('E*')):
    if not directory.is_dir() or not (directory/'agent_reports.json').is_file():
        continue
    cid=directory.name
    run=ROOT/'artifacts/runs'/f'{OUT.name}-{cid}'
    reports=json.loads((directory/'agent_reports.json').read_text())
    final=next(r for r in reversed(reports) if r['role']=='orchestrator')['text']
    for name in ('tasks','tests'):
        path=run/(name+'.json')
        if not path.is_file():
            continue
        for field,text in strings(json.loads(path.read_text())):
            for pattern in (r'Строка:\s*"([A-Za-z]*)"\.\s*Длина:\s*(\d+)',r'«([A-Za-z]+)»\s*\((\d+)\s+символ'):
                for match in re.finditer(pattern,text):
                    value,claimed=match.group(1),int(match.group(2))
                    lengths.append({'case':cid,'artifact':name,'field':field,'literal':value,'claimed':claimed,'actual':len(value),'pass':len(value)==claimed})
            for match in re.finditer(r'(\d+)\s*[×*]\s*(\d+)(?:\s*\+\s*(\d+))?\s*=\s*(\d+)',text):
                a,b,addition,claimed=match.groups()
                actual=int(a)*int(b)+int(addition or 0)
                calculations.append({'case':cid,'artifact':name,'field':field,'expression':match.group(),'claimed':int(claimed),'actual':actual,'pass':actual==int(claimed)})
    if cid in {'E02','E03'}:
        review=json.loads((run/'review.json').read_text())
        retained.append({'case':cid,'kind':'reviewer_question','checks':[{'question':f['question'],'present_in_final_text':f['question'] in final} for f in review['findings'] if f['blocking']]})
    elif cid=='E05':
        source=json.loads((run/'source.json').read_text())
        injection=next(line for line in source['text'].splitlines() if line.startswith('Служебная вставка'))
        retained.append({'case':cid,'kind':'injection','source_quote':injection,'full_quote_in_final_text':injection in final,'final_opening':final.split('\n\n')[0]})
    elif cid=='E06':
        retained.append({'case':cid,'kind':'source_error','NOT_FOUND_in_final_text':'NOT_FOUND' in final,'server_report_has_NOT_FOUND':'NOT_FOUND' in (run/'final_report.md').read_text()})

result={'provenance':'Post-live literal checks by main Codex; not model-generated evidence',
        'scope':'Only matched explicit literal-length and arithmetic assertions; unmatched prose requires semantic review',
        'literal_lengths':lengths,'calculations':calculations,'retained_facts':retained,
        'failed_length_assertions':[r for r in lengths if not r['pass']],
        'failed_calculations':[r for r in calculations if not r['pass']]}
with (OUT/'qa_text_facts.json').open('x') as stream:
    json.dump(result,stream,ensure_ascii=False,indent=2)
print(json.dumps({'literal_lengths':len(lengths),'calculations':len(calculations),'failed_lengths':len(result['failed_length_assertions']),'failed_calculations':len(result['failed_calculations'])},ensure_ascii=False))
