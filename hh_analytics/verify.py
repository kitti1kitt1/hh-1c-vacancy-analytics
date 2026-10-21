"""Посрочная независимая сверка потоков CSV в сортировке по ключу."""
from __future__ import annotations
import csv
import json
from pathlib import Path


def verify(mr: Path, sql: Path):
    mismatches=[]
    checks=[]
    for k in (1,2,3):
        p,q=mr/f'skills_{k}.csv',sql/f'skills_{k}.csv'
        with p.open(encoding='utf-8',newline='') as fm, q.open(encoding='utf-8',newline='') as fd:
            a,b=csv.DictReader(fm),csv.DictReader(fd)
            na=nb=0
            equal=True
            from itertools import zip_longest
            for i,(x,y) in enumerate(zip_longest(a,b),1):
                if x is not None: na+=1
                if y is not None: nb+=1
                if x != y:
                    equal=False
                    if len(mismatches)<20:
                        mismatches.append({'k':k,'line':i,'mapreduce':x,'duckdb':y})
            checks.append({'k':k,'mapreduce_rows':na,'duckdb_rows':nb,'equal':equal and na==nb})
    sm=json.loads((mr/'summary.json').read_text(encoding='utf-8'))
    sd=json.loads((sql/'summary.json').read_text(encoding='utf-8'))
    for x in ('selected_vacancies','vacancies_with_skills','single_occurrences','pair_occurrences','triple_occurrences'):
        if sm[x]!=sd[x]:
            mismatches.append({'summary_field':x,'mapreduce':sm[x],'duckdb':sd[x]})
    return {'matched':not mismatches and all(x['equal'] for x in checks),
            'checks':checks,'mismatches_sample':mismatches,
            'selected_vacancies':sm['selected_vacancies']}
