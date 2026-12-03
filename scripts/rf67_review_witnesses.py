import sys,json,hashlib
from copy import deepcopy
from pathlib import Path
from rf67_audit import audit_attempt,read_report
from rf67_campaign import ledger,sealed_read,flat_counters
from verify_native_graph_input import load
root,review=map(Path,sys.argv[1:3])
plan=sealed_read(root/'plan.json')
listed=load(review/'mutations.json')
resource=load(review/'resource-mutation.json')
for name,spec in [(r['name'],listed['case']) for r in listed['results']]+[('prefix_repeated_id',resource['spec'])]:
    phase=root/spec['phase']
    i,row=next((i,row) for i,row in enumerate(ledger(phase/'attempts.jsonl')) if row['spec']==spec)
    folder=phase/f'{i:05d}'
    raw=read_report(row)
    report=json.loads(raw)
    copy=deepcopy(row)
    work=load(Path(plan['cases'][spec['case']]['path']))
    audit_attempt(plan,row,spec,folder,work,semantic=True)
    if name=='inflated_outer_wall':
        copy['wall_ns']*=100
        mutation={'original':row['wall_ns'],'mutated':copy['wall_ns']}
    else:
        if name=='wrong_requested_nlf':
            report['requested_nlf_mode']='residual'
            mutation={'requested_nlf_mode':'residual'}
        elif name=='success_with_failure_root':
            mutation={'first_failure_category':'PROVENANCE_ERROR','first_failing_step_index':0}
            report.update(mutation)
        else:
            assert i==resource['ordinal'] and report['execution']['committed_steps']==32
            field=resource['field']
            report['steps'][0][field].append([99999999]*len(report['query_canonical_order']))
            mutation={'step':0,field:report['steps'][0][field][-1]}
        raw=json.dumps(report).encode()
        copy.update(report_sha256=hashlib.sha256(raw).hexdigest(),report_bytes=len(raw))
        if spec['phase']=='screen':
            copy['metrics']=flat_counters(report)
    try:
        audit_attempt(plan,copy,spec,folder,work,report_data=raw,semantic=True)
        verdict='FALSE_ACCEPTANCE'
    except ValueError as exc:
        verdict=str(exc)
    print(json.dumps(dict(name=name,spec=spec,ordinal=i,verdict=verdict,mutation=mutation,
        original_hash=row['report_sha256'],original_path=row['report'],mutated_hash=copy['report_sha256'],
        wall_ns=row['wall_ns'],start_ns=row['start_ns'],end_ns=row['end_ns'],
        receipt=(folder/'time.txt').read_text())))
