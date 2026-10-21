"""Независимые SQL-подсчёты из ИСХОДНОГО CSV в RustFS через DuckDB httpfs."""
from __future__ import annotations
import json
from pathlib import Path
from urllib.parse import urlsplit
from .common import settings, schema


def qi(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def qs(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def duck_connection(memory_limit='2GB', threads=4):
    import duckdb
    cfg = schema()
    if cfg['skills_format'] != 'delimited':
        raise ValueError('Текущая SQL-реализация поддерживает skills_format=delimited. '
                         'Для JSON/Python-массивов необходимо адаптировать SQL-парсер по реальной схеме CSV.')
    s = settings()
    con = duckdb.connect(':memory:')
    con.execute(f"SET threads={int(threads)}")
    con.execute(f"SET memory_limit={qs(memory_limit)}")
    con.execute('SET preserve_insertion_order=false')
    (Path('results/duckdb_tmp')).mkdir(parents=True, exist_ok=True)
    con.execute("SET temp_directory='results/duckdb_tmp'")
    try:
        con.execute('LOAD httpfs')
    except Exception:
        con.execute('INSTALL httpfs')
        con.execute('LOAD httpfs')
    url = urlsplit(s['endpoint'])
    if not url.netloc or url.path not in ('', '/'):
        raise ValueError('RUSTFS_ENDPOINT должен быть http://host:port без пути')
    if not s['access'] or not s['secret']:
        raise ValueError('Задайте ключи RustFS в .env')
    secret = f"""CREATE OR REPLACE SECRET rustfs_credentials (
        TYPE s3, PROVIDER config, KEY_ID {qs(s['access'])}, SECRET {qs(s['secret'])},
        REGION {qs(s['region'])}, ENDPOINT {qs(url.netloc)},
        URL_STYLE 'path', USE_SSL {str(url.scheme == 'https').lower()})"""
    con.execute(secret)
    return con


def raw_expression(cfg: dict) -> str:
    s = settings()
    path = f"s3://{s['bucket']}/{s['key']}"
    return f"read_csv_auto({qs(path)}, all_varchar=true, header=true, delim={qs(cfg['delimiter'])})"


def prepare_tables(con, stack_size=0, salary=False):
    cfg = schema()
    c = cfg['columns']
    required = ['role', 'skills'] + (['title'] if cfg.get('title_1c_pattern') else []) + (['region', 'salary_from', 'salary_to'] if salary else [])
    cols = [r[0] for r in con.execute('DESCRIBE SELECT * FROM ' + raw_expression(cfg)).fetchall()]
    missing = [c[k] for k in required if c.get(k) and c[k] not in cols]
    if missing:
        raise ValueError(f'Неизвестные столбцы CSV: {missing}. Есть: {cols}; исправьте schema.json')
    if salary and c.get('salary_currency') and c['salary_currency'] not in cols:
        raise ValueError(f'В CSV нет salary_currency колонки {c["salary_currency"]!r}')
    role_filter = f"strpos(lower(coalesce({qi(c['role'])}, '')), lower({qs(cfg['role_value'])})) > 0"
    if cfg.get('role_match') == 'exact':
        role_filter = f"lower(trim(coalesce({qi(c['role'])}, ''))) = lower({qs(cfg['role_value'])})"
    # Важно: тот же вариант фильтрации, что в Python MapReduce.
    # regexp_matches в DuckDB использует RE2, поэтому здесь только совместимые шаблоны.
    if cfg.get('title_1c_pattern'):
        title_expr = f"lower(coalesce({qi(c['title'])}, ''))"
        role_filter = f"({role_filter}) AND regexp_matches({title_expr}, {qs(cfg['title_1c_pattern'])})"
        if cfg.get('title_exclude_pattern'):
            role_filter += f" AND NOT regexp_matches({title_expr}, {qs(cfg['title_exclude_pattern'])})"
    raw_skills = f"coalesce({qi(c['skills'])}, '')"
    raw_skills = (f"CASE WHEN lower(trim({raw_skills})) IN ('nan','null','none','[]')"
                  f" THEN '' ELSE {raw_skills} END")
    sep = qs(cfg['skills_separator'])
    normalized = (f"list_sort(list_distinct(list_filter("
                  f"list_transform(string_split({raw_skills}, {sep}), x -> lower(trim(x))),"
                  f" x -> x <> ''))) ")
    selected = f"list_slice({normalized}, 1, {int(stack_size)})" if stack_size else normalized
    other = ''
    if salary:
        col_region = qi(c['region'])
        col_currency = qi(c['salary_currency']) if c.get('salary_currency') else None
        def salary_col(col):
            if not col:
                return 'NULL::DOUBLE'
            return f"try_cast(replace(replace({qi(col)}, ' ', ''), ' ', '') as DOUBLE)"
        lo, hi = salary_col(c.get('salary_from')), salary_col(c.get('salary_to'))
        # Если известны обе границы -> середина, иначе -> известная граница.
        sal = f"CASE WHEN {lo} IS NOT NULL AND {hi} IS NOT NULL THEN ({lo}+{hi})/2 ELSE coalesce({lo},{hi}) END"
        if col_currency:
            vals = ','.join(qs(x.lower()) for x in cfg['currency_values_rub'])
            sal = f"CASE WHEN lower(trim(coalesce({col_currency},''))) IN ({vals}) THEN {sal} ELSE NULL END"
        other = f', coalesce({col_region}, \'Не указан\') AS region, {sal} AS salary_rub'
    con.execute(f"""CREATE OR REPLACE TEMP TABLE vac AS
        SELECT row_number() OVER () AS id, {selected} AS skills {other}
        FROM {raw_expression(cfg)} WHERE {role_filter}""")
    con.execute('''CREATE OR REPLACE TEMP TABLE skill_rows AS
        SELECT id, skill, row_number() OVER(PARTITION BY id ORDER BY skill) AS pos
        FROM vac, UNNEST(skills) AS u(skill)''')
    con.execute('''CREATE OR REPLACE TEMP VIEW pair_rows AS
        SELECT a.id, a.skill AS a, b.skill AS b FROM skill_rows a
        JOIN skill_rows b ON a.id=b.id AND a.pos < b.pos''')
    con.execute('''CREATE OR REPLACE TEMP VIEW triple_rows AS
        SELECT a.id, a.skill AS a, b.skill AS b, c.skill AS c
        FROM skill_rows a JOIN skill_rows b ON a.id=b.id AND a.pos < b.pos
        JOIN skill_rows c ON b.id=c.id AND b.pos < c.pos''')


def duck_counts(out_dir: Path, stack_size: int, memory_limit='2GB', threads=4):
    import time
    out_dir.mkdir(parents=True, exist_ok=True)
    t = time.perf_counter()
    con = duck_connection(memory_limit, threads)
    try:
        prepare_tables(con, stack_size)
        counts = {
            1: 'SELECT skill AS skill_1, \'\' AS skill_2, \'\' AS skill_3, count(*) frequency FROM skill_rows GROUP BY 1',
            2: "SELECT a AS skill_1,b AS skill_2,'' AS skill_3,count(*) frequency FROM pair_rows GROUP BY 1,2",
            3: 'SELECT a AS skill_1,b AS skill_2,c AS skill_3,count(*) frequency FROM triple_rows GROUP BY 1,2,3'
        }
        summary = {'stack_size':stack_size, 'selected_vacancies':con.execute('SELECT count(*) FROM vac').fetchone()[0],
                   'vacancies_with_skills':con.execute('SELECT count(*) FROM vac WHERE len(skills)>0').fetchone()[0]}
        for k, sql in counts.items():
            cur = con.execute(sql)
            # COPY заново исполняет запрос, но не загружает все результаты в Python RAM.
            sql2 = f'SELECT * FROM ({sql}) ORDER BY skill_1,skill_2,skill_3'
            out = (out_dir / f'skills_{k}.csv').resolve()
            con.execute(f'COPY ({sql2}) TO {qs(str(out))} (HEADER, DELIMITER \',\')')
            summary[f'distinct_{k}'] = con.execute(f'SELECT count(*) FROM ({sql})').fetchone()[0]
            summary[('single', 'pair', 'triple')[k-1]+'_occurrences'] = con.execute(f'SELECT coalesce(sum(frequency),0) FROM ({sql})').fetchone()[0]
        summary['calculation_seconds'] = round(time.perf_counter()-t, 3)
        (out_dir / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
        return summary
    finally:
        con.close()
