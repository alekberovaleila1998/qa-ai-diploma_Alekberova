"""Additional offline checks for literal lengths in varying test-data formats."""
import json
from pathlib import Path
import re
ROOT=Path.cwd()
OUT=ROOT/'artifacts/runs/diploma-codex-full-live-05'
checks=[]
unmatched=[]
for case in sorted(OUT.glob('E*')):
    if not case.is_dir():
        continue
    path=ROOT/'artifacts/runs'/f'{OUT.name}-{case.name}'/'tests.json'
    if not path.is_file():
        continue
    for item in json.loads(path.read_text())['items']:
        for index,text in enumerate(item['data']):
            claims=[int(m.group(1)) for m in re.finditer(r'(?:[Дд]лина\s*(?:[:—-]\s*)?|\()(\d+)\s*(?:символ|симв\.)',text)]
            if not claims:
                continue
            literals=re.findall(r'«([A-Za-z]*)»',text)+re.findall(r'"([A-Za-z]*)"',text)
            if not literals and 'пустая строка' in text.lower() and claims==[0]:
                literals=['']
            if len(claims)!=1 or len(literals)!=1:
                unmatched.append({'case':case.name,'test_id':item['id'],'data_index':index,'text':text})
                continue
            actual=len(literals[0])
            checks.append({'case':case.name,'test_id':item['id'],'data_index':index,'literal':literals[0],'claimed':claims[0],'actual':actual,'pass':claims[0]==actual})
result={'scope':'Only unambiguous explicit length claims in data fields; recovery copies counted separately; symbolic construction prose is outside this check',
        'checks':checks,'unmatched_claims':unmatched,'failures':[r for r in checks if not r['pass']]}
with (OUT/'qa_additional_lengths.json').open('x') as stream:
    json.dump(result,stream,ensure_ascii=False,indent=2)
print(json.dumps({'checked':len(checks),'unmatched':len(unmatched),'failures':result['failures']},ensure_ascii=False))
