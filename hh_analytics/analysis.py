"""Зарплаты: медиана и прибавка относительно наиболее частого навыка.
Региональные таблицы: сводка + востребованные навыки, пары и тройки.
"""
from __future__ import annotations
import json
from pathlib import Path
from .common import schema
from .duck import duck_connection, prepare_tables, qs


def _copy(con, sql: str, path: Path):
    con.execute(f"COPY ({sql}) TO {qs(str(path.resolve()))} (HEADER, DELIMITER ',')")


def run_analysis(out_dir: Path, memory_limit='2GB', threads=4):
    out_dir.mkdir(parents=True, exist_ok=True)
    con = duck_connection(memory_limit, threads)
    try:
        prepare_tables(con, stack_size=0, salary=True)
        con.execute('''CREATE TEMP TABLE paid AS SELECT * FROM vac WHERE salary_rub IS NOT NULL
                       AND salary_rub > 0''')
        con.execute('''CREATE TEMP TABLE paid_skills AS SELECT a.id,a.salary_rub,s.skill,
                    s.pos FROM paid a JOIN skill_rows s USING(id)''')
        con.execute('''CREATE TEMP TABLE base AS SELECT skill, count(*) n,
                    median(salary_rub) base_median FROM paid_skills GROUP BY skill''')
        con.execute('''CREATE TEMP VIEW paid_pairs AS SELECT p.id,p.a,p.b,v.salary_rub
                       FROM pair_rows p JOIN paid v ON p.id=v.id''')
        con.execute('''CREATE TEMP VIEW paid_triples AS SELECT p.id,p.a,p.b,p.c,v.salary_rub
                       FROM triple_rows p JOIN paid v ON p.id=v.id''')
        min_n = max(1, int(schema().get('min_paid_combination', 20)))
        pair_sql = f'''
            WITH combos AS (
               SELECT a,b,count(*) n, median(salary_rub) combo_median
               FROM paid_pairs GROUP BY a,b HAVING count(*) >= {min_n}
            ), baseline AS (
               SELECT p.*, CASE WHEN x.n >= y.n THEN p.a ELSE p.b END AS base_skill,
                   CASE WHEN x.n >= y.n THEN x.base_median ELSE y.base_median END AS base_median,
                   CASE WHEN x.n >= y.n THEN x.n ELSE y.n END AS base_support
               FROM combos p JOIN base x ON p.a=x.skill JOIN base y ON p.b=y.skill
            ) SELECT a AS skill_1,b AS skill_2,n,base_skill,base_support,
              round(base_median,2) base_median,round(combo_median,2) combo_median,
              round(combo_median-base_median,2) delta_rub,
              round((combo_median-base_median)/nullif(base_median,0)*100,2) delta_pct
              FROM baseline'''
        triple_sql = f'''
            WITH combos AS (
                SELECT a,b,c,count(*) n,median(salary_rub) combo_median
                FROM paid_triples GROUP BY a,b,c HAVING count(*) >= {min_n}
            ), baseline AS (
                SELECT p.*, CASE WHEN x.n >= y.n AND x.n >= z.n THEN p.a
                        WHEN y.n >= x.n AND y.n >= z.n THEN p.b ELSE p.c END base_skill,
                    CASE WHEN x.n >= y.n AND x.n >= z.n THEN x.base_median
                        WHEN y.n >= x.n AND y.n >= z.n THEN y.base_median ELSE z.base_median END base_median,
                    greatest(x.n,y.n,z.n) base_support
                FROM combos p JOIN base x ON p.a=x.skill
                JOIN base y ON p.b=y.skill JOIN base z ON p.c=z.skill
            ) SELECT a AS skill_1,b AS skill_2,c AS skill_3,n,base_skill,base_support,
              round(base_median,2) base_median,round(combo_median,2) combo_median,
              round(combo_median-base_median,2) delta_rub,
              round((combo_median-base_median)/nullif(base_median,0)*100,2) delta_pct
              FROM baseline'''
        for typ, sql in [('pairs',pair_sql),('triples',triple_sql)]:
            _copy(con, f'SELECT * FROM ({sql}) ORDER BY delta_rub DESC LIMIT 20', out_dir / f'salary_{typ}_increase.csv')
            _copy(con, f'SELECT * FROM ({sql}) ORDER BY delta_rub ASC LIMIT 20', out_dir / f'salary_{typ}_decrease.csv')
        # Доля вакансий без зарплаты обязательна для корректной интерпретации.
        overall = con.execute('''SELECT count(*) total, count(salary_rub) with_salary,
             median(salary_rub) median_rub FROM vac''').fetchone()
        summary = {'variant_vacancies':overall[0], 'vacancies_with_rub_salary':overall[1],
                   'median_rub':overall[2], 'paid_combination_min_support':min_n}
        # Регионы выбираем на основе фактических данных, чтобы не получить пустые таблицы.
        regions = [r[0] for r in con.execute('''SELECT region FROM vac
                    WHERE trim(region) <> '' AND lower(trim(region)) NOT IN ('не указан','unknown','none','nan')
                    GROUP BY region ORDER BY count(*) DESC,region LIMIT 3''').fetchall()]
        if len(regions) < 3:
            raise RuntimeError(f'В файле найдено менее трёх регионов: {regions}')
        region_list = ','.join(qs(x) for x in regions)
        _copy(con, f'''SELECT region,count(*) vacancies,count(salary_rub) salary_known,
                   round(100.0*count(salary_rub)/count(*),2) salary_coverage_pct,
                   round(median(salary_rub),2) median_salary_rub,
                   round(avg(salary_rub),2) mean_salary_rub,
                   round(avg(len(skills)),2) avg_skills
                   FROM vac WHERE region IN ({region_list}) GROUP BY region ORDER BY vacancies DESC''',
              out_dir/'regions_summary.csv')
        _copy(con, f'''WITH totals AS (SELECT region,count(*) total FROM vac GROUP BY region),
                   counts AS (SELECT v.region,s.skill,count(*) vacancies
                       FROM vac v JOIN skill_rows s USING(id)
                       WHERE v.region IN ({region_list}) GROUP BY v.region,s.skill),
                   ranked AS (SELECT c.*,round(100.0*c.vacancies/t.total,2) share_pct,
                       row_number() OVER(PARTITION BY c.region ORDER BY c.vacancies DESC,c.skill) rnk
                       FROM counts c JOIN totals t USING(region))
                   SELECT region,skill,vacancies,share_pct FROM ranked WHERE rnk<=15
                   ORDER BY region,vacancies DESC,skill''', out_dir/'regions_top_skills.csv')
        for table, columns, name in [('pair_rows','p.a,p.b','pairs'),('triple_rows','p.a,p.b,p.c','triples')]:
            _copy(con, f'''WITH counts AS (SELECT v.region,{columns},count(*) vacancies
                      FROM vac v JOIN {table} p USING(id)
                      WHERE v.region IN ({region_list})
                      GROUP BY v.region,{columns}),
                  ranked AS (SELECT *,row_number() OVER
                      (PARTITION BY region ORDER BY vacancies DESC) rnk FROM counts)
                  SELECT * EXCLUDE(rnk) FROM ranked WHERE rnk<=15
                  ORDER BY region,vacancies DESC''', out_dir/f'regions_top_{name}.csv')
        summary['three_regions'] = regions
        (out_dir/'analysis_summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
        return summary
    finally:
        con.close()
