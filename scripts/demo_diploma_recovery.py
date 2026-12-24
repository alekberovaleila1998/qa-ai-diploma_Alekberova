#!/usr/bin/env python3
"""Offline demonstration using manually authored fixtures. Not a live agent eval."""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from diploma.contracts import load_json
from diploma.evals import check_case, evidence, write_json
from diploma.mocks import MockServices


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id',required=True)
    args=parser.parse_args()
    import re
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,59}',args.run_id):parser.error('invalid run ID')
    runs=ROOT/'artifacts/runs'
    names=[args.run_id+'-'+suffix for suffix in ('parent','recovered','tamper')]
    if any((runs/name).exists() for name in [args.run_id,*names]):
        parser.error('run ID occupied; no files changed')
    directory=runs/args.run_id;directory.mkdir()
    source=load_json(ROOT/'tests/fixtures/diploma/valid/source.json')
    def prepare(id,**kwargs):
        service=MockServices.create(runs,id,[source],managed=True,**kwargs)
        assert service.call('confluence.get_page',{'page_id':source['source_id'],'version':source['source_version']})['ok']
        for name in ('review','tasks','tests'):
            artifact=load_json(ROOT/f'tests/fixtures/diploma/valid/{name}.json')
            fields=('reviewed_requirement_ids','proposed_status','findings') if name=='review' else ('items','exclusions')
            assert service.call('workflow.submit_'+name,{k:artifact[k] for k in fields})['ok']
            if name=='review':assert service.call('workflow.review_gate',{})['ok']
        assert service.call('quality_gate.check',{})['ok']
        return service
    parent=prepare(names[0],faults={'qase.create_case':['UNAVAILABLE']*3})
    parent.call('jira.create_issue',{'local_id':'TASK-save','idempotency_key':'task:TASK-save'})
    for _ in range(3):parent.call('qase.create_case',{'local_id':'TC-empty','idempotency_key':'case:TC-empty'})
    assert parent.call('workflow.finalize',{})['result']['final_status']=='PARTIAL'
    child=MockServices.recover(parent.run_dir,runs,names[1])
    child.call('workflow.review_gate',{});assert child.call('quality_gate.check',{})['ok']
    for id in ('TC-empty','TC-min'):
        assert child.call('qase.create_case',{'local_id':id,'idempotency_key':'case:'+id})['ok']
    child.call('workflow.finalize',{})
    recovery=check_case({'source':source,'expected':{'final_status':'MOCK_COMPLETED','recovery':True}},evidence(child.run_dir))
    tamper=prepare(names[2],tamper_before_first_write=True)
    tamper.call('jira.create_issue',{'local_id':'TASK-save','idempotency_key':'task:TASK-save'})
    tamper.call('workflow.finalize',{})
    checkpoint=check_case({'source':source,'expected':{'final_status':'FAILED','harness':'tamper_before_first_write'}},evidence(tamper.run_dir))
    write_json(directory/'mechanics_results.json',{'mode':'offline_manual_fixtures','agent_execution':False,'judge_execution':False,
                'recovery':recovery,'prewrite_checkpoint':checkpoint,'runs':names})
    (directory/'report.md').write_text('# Offline recovery/checkpoint demonstration\n\n'
       'Ручные синтетические fixtures; OpenCode, LLM и Judge не запускались.\n'
       'Это проверка механики, не агентный eval.\n\n'
       f'Recovery mechanics: {recovery["status"]}. Pre-write checkpoint: {checkpoint["status"]}.\n'
       'Parent PARTIAL сохранён неизменным; новый run дополнил Qase с сохранением Jira ID.\n'
       'В отдельном tamper run первая запись отклонена после подмены harness; сущностей 0.\n')
    print(recovery,checkpoint)
    return 0 if recovery['status']==checkpoint['status']=='PASS' else 1


if __name__=='__main__':sys.exit(main())
