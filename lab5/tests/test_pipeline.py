import csv
import io
import json
from pathlib import Path
from collections import Counter

from hh_analytics.common import iter_decoded_lines, skills_from_raw, schema, is_variant, csv_rows_from_s3
from hh_analytics.mapreduce import map_batch, _reduce, _create_db

CFG = schema()


def fixture_rows():
    with (Path(__file__).parent/'fixture.csv').open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def test_skills_deduplicated():
    assert skills_from_raw('SQL;Git;SQL; 1С ',CFG)==['1с','git','sql']
    assert skills_from_raw('SQL;Git;SQL; 1С ',CFG,2)==['1с','git']


def test_combinatorics_and_variant():
    rows=fixture_rows()
    _,freq,stats=map_batch((0,rows,CFG,0,0,None))
    assert stats['selected_vacancies']==4
    assert stats['single_occurrences']==10
    assert stats['pair_occurrences']==8
    assert stats['triple_occurrences']==2
    assert freq[0][('1с',)]==4
    assert freq[1][('1с','sql')]==3
    assert freq[2][('1с','git','sql')]==2


def test_mapper_injected_failure_and_retry():
    rows=fixture_rows()
    try:
        map_batch((0,rows,CFG,0,0,0))
        assert False, 'Expected simulated failure'
    except RuntimeError as e:
        assert 'Имитирован отказ' in str(e)
    _,_,st=map_batch((0,rows,CFG,0,1,0))
    assert st['selected_vacancies']==4


def test_reduce_aggregates(tmp_path):
    rows=fixture_rows()
    _,cnt1,_=map_batch((0,rows[:2],CFG,0,0,None))
    _,cnt2,_=map_batch((1,rows[2:],CFG,0,0,None))
    con=_create_db(tmp_path/'test.sqlite')
    _reduce(con,cnt1)
    _reduce(con,cnt2)
    assert con.execute('SELECT n FROM freq WHERE size=1 AND skill1="1с"').fetchone()[0]==4
    con.close()


def test_utf8_across_chunks_and_multiline_csv():
    content='skills,role\n"SQL;1С","Программист,\n разработчик"\n'
    buf=content.encode('utf-8-sig')
    chunks=(buf[i:i+2] for i in range(0,len(buf),2))
    rows=list(csv.DictReader(iter_decoded_lines(chunks)))
    assert rows[0]['skills']=='SQL;1С'
    assert rows[0]['role']=='Программист,\n разработчик'


def test_actual_variant_filter_role_and_title():
    rows = fixture_rows()
    assert [is_variant(r, CFG) for r in rows] == [True, True, True, True, False, False, False]
