"""Собственная реализация map / shuffle / reduce с повторами упавших задач.

Map: для каждой вакансии перечисляет сочетания навыков длины 1,2,3.
Shuffle: стандартные Counter по сочетаниям. Reduce: SQLite на диске с UPSERT.
Параллелизм: ограниченный ProcessPoolExecutor, один читатель RustFS.
"""
from __future__ import annotations
import csv
import json
import sqlite3
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from itertools import combinations
from pathlib import Path
from .common import csv_rows_from_s3, get_skills, is_variant, schema, settings, client


FIELDS = ['skill_1', 'skill_2', 'skill_3', 'frequency']


def map_batch(payload):
    chunk_id, rows, cfg, stack_size, attempt, inject_failure = payload
    if inject_failure == chunk_id and attempt == 0:
        raise RuntimeError(f'Имитирован отказ маппера для chunk={chunk_id}')
    counters = (Counter(), Counter(), Counter())
    totals = dict(input_rows=len(rows), selected_vacancies=0, vacancies_with_skills=0,
                  single_occurrences=0, pair_occurrences=0, triple_occurrences=0)
    for row in rows:
        if not is_variant(row, cfg):
            continue
        totals['selected_vacancies'] += 1
        skills = get_skills(row, cfg, stack_size)
        if skills:
            totals['vacancies_with_skills'] += 1
        for k in (1, 2, 3):
            for combo in combinations(skills, k):
                counters[k-1][combo] += 1
                totals[('single', 'pair', 'triple')[k-1] + '_occurrences'] += 1
    return chunk_id, counters, totals


def _create_db(path: Path):
    db = sqlite3.connect(path)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=NORMAL')
    db.execute('''CREATE TABLE IF NOT EXISTS freq (
        size INTEGER NOT NULL, skill1 TEXT NOT NULL, skill2 TEXT NOT NULL,
        skill3 TEXT NOT NULL, n INTEGER NOT NULL,
        PRIMARY KEY(size, skill1, skill2, skill3))''')
    return db


def _reduce(db, counters):
    with db:
        for size, counter in enumerate(counters, start=1):
            records = ((size, *(list(c) + [''] * (3-size)), n)
                       for c, n in counter.items())
            db.executemany('''INSERT INTO freq(size,skill1,skill2,skill3,n)
                VALUES(?,?,?,?,?) ON CONFLICT(size,skill1,skill2,skill3)
                DO UPDATE SET n=n+excluded.n''', records)


def _get_batches(row_iter, size):
    batch = []
    for row in row_iter:
        batch.append(row)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _write_output(db, out_dir: Path, totals, stack_size):
    out_dir.mkdir(parents=True, exist_ok=True)
    for k in (1, 2, 3):
        with (out_dir / f'skills_{k}.csv').open('w', encoding='utf-8', newline='') as f:
            w = csv.writer(f)
            w.writerow(FIELDS)
            cur = db.execute('''SELECT skill1,skill2,skill3,n FROM freq WHERE size=?
                                ORDER BY skill1,skill2,skill3''', (k,))
            for record in cur:
                w.writerow(record)
    for k in (1, 2, 3):
        totals[f'distinct_{k}'] = db.execute('SELECT count(*) FROM freq WHERE size=?', (k,)).fetchone()[0]
    totals['stack_size'] = stack_size
    (out_dir / 'summary.json').write_text(json.dumps(totals, ensure_ascii=False, indent=2), encoding='utf-8')


def run_mapreduce(out_dir: Path, stack_size: int, batch_rows: int, workers: int,
                  byte_chunk: int, simulate_failure: int | None = None,
                  reduce_mode: str = "sqlite"):
    if workers < 1 or batch_rows < 1:
        raise ValueError('workers и batch_rows должны быть положительными')
    if reduce_mode not in ('sqlite', 'memory'):
        raise ValueError('reduce_mode must be sqlite or memory')
    cfg = schema()
    s = settings()
    s3 = client()
    metadata = s3.head_object(Bucket=s['bucket'], Key=s['key'])
    started = time.perf_counter()
    totals = dict(input_rows=0, selected_vacancies=0, vacancies_with_skills=0,
                  single_occurrences=0, pair_occurrences=0, triple_occurrences=0,
                  retried_chunks=0, mapper_chunks=0,
                  s3_content_length=metadata['ContentLength'],
                  s3_etag=metadata.get('ETag', ''))
    with tempfile.TemporaryDirectory(prefix='hh_reduce_') as tmp:
        db = _create_db(Path(tmp) / 'reduce.sqlite')
        # Optimization: aggregate Counters in RAM and write once to SQLite.
        # The mapper, input stream, combinatorics and output schema are unchanged.
        all_counters = (Counter(), Counter(), Counter()) if reduce_mode == 'memory' else None
        # Чтение исходных байт идет непосредственно из RustFS, чанками byte_chunk.
        rows = csv_rows_from_s3(s3, s['bucket'], s['key'], cfg, byte_chunk)
        try:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                pending = {}
                def submit(chunk_id, batch, attempt=0):
                    payload = (chunk_id, batch, cfg, stack_size, attempt, simulate_failure)
                    pending[pool.submit(map_batch, payload)] = (chunk_id, batch, attempt)
                def collect_one():
                    finished, _ = wait(pending, return_when=FIRST_COMPLETED)
                    for fut in finished:
                        chunk_id, batch, attempt = pending.pop(fut)
                        try:
                            _, counters, st = fut.result()
                        except Exception:
                            if attempt >= 2:
                                raise
                            totals['retried_chunks'] += 1
                            print(f'MAPPER FAILED: chunk={chunk_id}, attempt={attempt}; retrying', flush=True)
                            submit(chunk_id, batch, attempt + 1)
                        else:
                            if all_counters is None:
                                _reduce(db, counters)
                            else:
                                for i in range(3):
                                    all_counters[i].update(counters[i])
                            for k, v in st.items():
                                totals[k] += v
                            totals['mapper_chunks'] += 1
                for chunk_id, batch in enumerate(_get_batches(rows, batch_rows)):
                    submit(chunk_id, batch)
                    if len(pending) >= 2 * workers:
                        collect_one()
                while pending:
                    collect_one()
        finally:
            rows.close()
        if all_counters is not None:
            _reduce(db, all_counters)
        totals['calculation_seconds'] = round(time.perf_counter() - started, 3)
        _write_output(db, out_dir, totals, stack_size)
        db.close()
    return totals
