"""Independent reproduction of HW3 salary rules for the 30 archived top-frequency stacks."""
import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'reference'))
import hw3_common as old

p=argparse.ArgumentParser()
p.add_argument('csv',type=Path)
a=p.parse_args()
cfg=json.loads((ROOT/'schema.json').read_text(encoding='utf-8'))
records=[]
samples={}
summary=[]
for k in (1,2,3):
    values=json.loads((ROOT/'results'/f'top10_reference_compare_{k}.json').read_text(encoding='utf-8'))
    for r in values:
        key=tuple(r['skill_'+str(i)] for i in range(1,k+1))
        samples[key]=[]
        records.append(dict(stack_size=k,**r))
with a.csv.open(encoding='utf-8-sig',newline='') as stream:
    for row in csv.DictReader(stream):
        if not old.is_variant(row,cfg):continue
        salary=old.salary_rub(row,cfg)
        if salary is None or salary<=0:continue
        skills=set(old.get_skills(row,cfg))
        for key in samples:
            if all(s in skills for s in key):samples[key].append(salary)
for r in records:
    key=tuple(r['skill_'+str(i)] for i in range(1,r['stack_size']+1))
    r['hw3_median_reproduced']=statistics.median(samples[key]) if samples[key] else None
    r['hw3_paid_count_reproduced']=len(samples[key])
    r['frequency_changed']=r['reference_frequency']!=r['vacancy_count']
    r['median_changed']=r['hw3_median_reproduced']!=r['net_median']
for k in (1,2,3):
    values=[r for r in records if r['stack_size']==k]
    summary.append({'stack_size':k,'compared':len(values),
        'frequency_changes':sum(r['frequency_changed'] for r in values),
        'median_changes':sum(r['median_changed'] for r in values)})
out=ROOT/'results'
(out/'top10_hw3_salary_comparison.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
(out/'top10_comparison_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
with (out/'top10_hw3_salary_comparison.csv').open('w',encoding='utf-8',newline='') as f:
    w=csv.DictWriter(f,fieldnames=records[0].keys());w.writeheader();w.writerows(records)
print(json.dumps(summary,ensure_ascii=False))
