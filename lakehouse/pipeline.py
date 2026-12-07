"""Bronze/Silver/Gold Iceberg lakehouse. All segment and salary logic runs in Spark."""
import argparse
import csv
import hashlib
import json
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.dataset as pads
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.partitioning import PartitionSpec, PartitionField
from pyiceberg.transforms import MonthTransform
from pyspark.sql import SparkSession, functions as F, Window

P = argparse.ArgumentParser()
P.add_argument('--root', type=Path, default=Path('/lakehouse'))
P.add_argument('--input', type=Path)
P.add_argument('--as-of', default='2026-12-07')
A = P.parse_args()
ROOT = A.root.resolve()
PROJECT = Path(__file__).resolve().parent
RESULT = ROOT / 'results'
RESULT.mkdir(parents=True, exist_ok=True)
STATE = {'status': 'running', 'started_at': datetime.now().astimezone().isoformat(),
         'as_of': A.as_of, 'stages': [], 'tax_model': 'annualized_2023_2024_13pct_15pct_above_5m',
         'spark_master': 'local[2]'}


def dump(name, data):
    (RESULT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding='utf-8')


def stage(name):
    STATE['stages'].append(name)
    dump('run.json', STATE)
    print('STAGE COMPLETE:', name, flush=True)


def rows(df):
    return [r.asDict(recursive=True) for r in df.collect()]


def export(df, name):
    values = rows(df)
    dump(name + '.json', values)
    if values:
        with (RESULT / (name + '.csv')).open('w', encoding='utf-8', newline='') as stream:
            w = csv.DictWriter(stream, fieldnames=values[0].keys())
            w.writeheader()
            w.writerows(values)
    return values


def arrow_stage(df, name):
    location = ROOT / 'staging' / name
    df.write.mode('overwrite').parquet(str(location))
    return pads.dataset(str(location), format='parquet', exclude_invalid_files=True).to_table()


def iceberg_from_df(catalog, ident, df, monthly=False):
    if catalog.table_exists(ident):
        return catalog.load_table(ident)
    arrow = arrow_stage(df, ident.replace('.', '_'))
    table = catalog.create_table(ident, schema=arrow.schema,
                                 properties={'format-version': '2', 'write.parquet.compression-codec': 'zstd'})
    if monthly:
        field = table.schema().find_field('published_at')
        with table.update_spec() as update:
            update.add_field('published_at', MonthTransform(), 'published_month')
    table.append(arrow)
    return table


def stack_rows(df):
    """Native Spark SQL joins; no driver-side itertools or Python UDF."""
    df.createOrReplaceTempView('stack_source')
    e = SPARK.sql('''SELECT vacancy_id,salary_net,salary_rub_hw3,pos,skill
        FROM stack_source LATERAL VIEW posexplode(skills) AS pos,skill''').cache()
    e.createOrReplaceTempView('skill_rows')
    singles = SPARK.sql("""SELECT 1 stack_size,skill skill_1,'' skill_2,'' skill_3,
                         salary_net,salary_rub_hw3 FROM skill_rows""")
    pairs = SPARK.sql("""SELECT 2 stack_size,a.skill skill_1,b.skill skill_2,'' skill_3,
          a.salary_net,a.salary_rub_hw3 FROM skill_rows a JOIN skill_rows b
          ON a.vacancy_id=b.vacancy_id AND a.pos<b.pos""")
    triples = SPARK.sql("""SELECT 3 stack_size,a.skill skill_1,b.skill skill_2,c.skill skill_3,
          a.salary_net,a.salary_rub_hw3 FROM skill_rows a JOIN skill_rows b
          ON a.vacancy_id=b.vacancy_id AND a.pos<b.pos JOIN skill_rows c
          ON b.vacancy_id=c.vacancy_id AND b.pos<c.pos""")
    return singles.unionByName(pairs).unionByName(triples), e


def main():
    global SPARK
    source = A.input or ROOT / 'input/it_vacancies_2024.csv'
    source.parent.mkdir(parents=True, exist_ok=True)
    if not source.exists():
        import boto3
        from botocore.config import Config
        s3 = boto3.client('s3', endpoint_url='http://rustfs.lab5.svc.cluster.local:9000',
                          aws_access_key_id=os.environ['RUSTFS_ACCESS_KEY'],
                          aws_secret_access_key=os.environ['RUSTFS_SECRET_KEY'], region_name='us-east-1',
                          config=Config(s3={'addressing_style': 'path'}))
        s3.download_file('hh-lake', 'raw/it_vacancies_2024.csv', str(source))
    STATE['source_bytes'] = source.stat().st_size
    with source.open('rb') as f:
        digest = hashlib.sha256()
        for chunk in iter(lambda: f.read(4*1024*1024), b''):
            digest.update(chunk)
        STATE['source_sha256'] = digest.hexdigest()
    assert STATE['source_sha256'] == '303db922b541e4440906f5a7e8be32fb55e8808f950ffddb8c272f1548212a65'
    (ROOT / 'catalog').mkdir(exist_ok=True)
    # WAL allows Spark's JDBC read connections and sequential PyIceberg commits
    # to share SQLite without a reader blocking the Python writer.
    with sqlite3.connect(ROOT / 'catalog/catalog.db', timeout=60) as connection:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('PRAGMA busy_timeout=60000')
    catalog = SqlCatalog('lake', uri=f'sqlite:///{ROOT}/catalog/catalog.db',
                         warehouse=f'file://{ROOT}/warehouse')
    for namespace in ('bronze', 'silver', 'gold'):
        catalog.create_namespace_if_not_exists(namespace)
    if catalog.table_exists('bronze.vacancies'):
        bronze = catalog.load_table('bronze.vacancies')
        STATE['bronze_resumed'] = True
    else:
        # Bronze is deliberately untyped: every original CSV column is a string.
        with source.open(encoding='utf-8-sig', newline='') as f:
            names = next(csv.reader(f))
        arrow_schema = pa.schema([pa.field(name, pa.string()) for name in names])
        bronze = catalog.create_table('bronze.vacancies', schema=arrow_schema,
                    properties={'format-version': '2', 'write.parquet.compression-codec': 'zstd'})
        reader = pacsv.open_csv(source,
            read_options=pacsv.ReadOptions(block_size=32*1024*1024),
            parse_options=pacsv.ParseOptions(newlines_in_values=True),
            convert_options=pacsv.ConvertOptions(column_types={n: pa.string() for n in names},
                                                  strings_can_be_null=False))
        count = 0
        for batch in reader:
            bronze.append(pa.Table.from_batches([batch]))
            count += batch.num_rows
            print('BRONZE rows committed:', count, flush=True)
        assert count == 229388
    STATE['bronze'] = {'rows': bronze.scan().count(), 'columns': len(bronze.schema().fields),
                       'schema': str(bronze.schema()), 'snapshot_id': bronze.current_snapshot().snapshot_id}
    stage('bronze')

    jar_dir = Path(os.environ.get('LAKEHOUSE_JARS', str(ROOT / 'jars')))
    jars = ','.join(str(jar_dir / x) for x in ('iceberg.jar', 'sqlite.jar'))
    SPARK = (SparkSession.builder.master('local[2]').appName('HH-1C-Iceberg-Lakehouse')
        .config('spark.driver.memory', '2g').config('spark.sql.shuffle.partitions', '8')
        .config('spark.ui.enabled', 'false').config('spark.sql.session.timeZone', 'UTC')
        .config('spark.sql.ansi.enabled', 'false').config('spark.jars', jars)
        .config('spark.sql.extensions', 'org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions')
        .config('spark.sql.catalog.lake', 'org.apache.iceberg.spark.SparkCatalog')
        .config('spark.sql.catalog.lake.catalog-impl', 'org.apache.iceberg.jdbc.JdbcCatalog')
        .config('spark.sql.catalog.lake.uri', f'jdbc:sqlite:{ROOT}/catalog/catalog.db')
        .config('spark.sql.catalog.lake.jdbc.schema-version', 'V0')
        .config('spark.sql.catalog.lake.jdbc.busy_timeout', '60000')
        .config('spark.sql.catalog.lake.cache-enabled', 'false')
        .config('spark.sql.catalog.lake.warehouse', f'file://{ROOT}/warehouse').getOrCreate())
    SPARK.sparkContext.setLogLevel('WARN')
    STATE['versions'] = {'spark': SPARK.version, 'iceberg_java': '1.10.0', 'pyiceberg': '0.10.0'}
    raw = SPARK.table('lake.bronze.vacancies')
    assert raw.count() == 229388
    # The exact segment semantics are inherited from HW3 (schema.json).
    cfg = json.loads((PROJECT / 'schema.json').read_text(encoding='utf-8'))
    selected = raw.where((F.lower(F.trim('role')) == cfg['role_value'].lower()) &
        F.lower('name').rlike(cfg['title_1c_pattern']) &
        ~F.lower('name').rlike(cfg['title_exclude_pattern']))
    STATE['selected_before_dq'] = selected.count()
    assert STATE['selected_before_dq'] == 21089
    skills = F.array_sort(F.array_distinct(F.filter(
        F.transform(F.split(F.coalesce(F.col('key_skills'), F.lit('')), ';'),
                    lambda s: F.lower(F.regexp_replace(s, r'^[\s\u00a0]+|[\s\u00a0]+$', ''))),
        lambda s: (s != '') & ~s.isin('nan', 'null', 'none', '[]'))))
    lo = F.regexp_replace(F.col('salary_from'), '[ \\u00a0]', '').cast('double')
    hi = F.regexp_replace(F.col('salary_to'), '[ \\u00a0]', '').cast('double')
    d = selected.select('*', lo.alias('salary_lo'), hi.alias('salary_hi'), skills.alias('skills'),
                         F.to_date('published_at').alias('publication_date'),
                         F.to_date('snapshot_date').alias('snapshot_day'),
                         F.col('vacancy_id').cast('long').alias('id_number'),
                         F.lower(F.trim('gross')).alias('gross_text'))
    is_rub = F.lower(F.trim('currency')).isin(*[x.lower() for x in cfg['currency_values_rub']])
    midpoint = F.when(F.col('salary_lo').isNotNull() & F.col('salary_hi').isNotNull(),
                     (F.col('salary_lo') + F.col('salary_hi')) / 2).otherwise(F.coalesce('salary_lo', 'salary_hi'))
    d = d.withColumn('salary_rub_hw3', F.when(is_rub, midpoint))
    annual = F.col('salary_rub_hw3') * 12
    # Salary-to-net model: a constant monthly salary for the full year, tax resident,
    # no deductions or other income. For 2023/2024: 13% up to 5m/year; 15% above.
    # This is an analytical estimate, not the person's actual tax withholding.
    tax = F.least(annual, F.lit(5000000.0)) * .13 + F.greatest(annual-5000000.0, F.lit(0.0)) * .15
    d = d.withColumn('salary_net_estimate', F.when(F.col('gross_text') == 'true',
                    (annual-tax)/12).when(F.col('gross_text') == 'false', F.col('salary_rub_hw3')))
    checks = {}
    # DQ1: missing identity/title/role means that a record cannot be reliably assigned.
    checks['required_fields'] = F.col('id_number').isNull() | (F.trim('name') == '') | (F.trim('role') == '')
    # DQ2: an unparseable publication date prevents correct month partitioning.
    checks['publication_parse'] = F.col('publication_date').isNull()
    # DQ3: future publication dates are impossible at the fixed audit date.
    checks['publication_future'] = F.col('publication_date') > F.lit(A.as_of).cast('date')
    # DQ4: the salary source must be numeric; malformed values must not silently become zero.
    checks['salary_parse'] = ((F.trim('salary_from') != '') & F.col('salary_lo').isNull()) | ((F.trim('salary_to') != '') & F.col('salary_hi').isNull())
    # DQ5: an inverted salary interval is an inconsistent range, not a valid midpoint.
    checks['salary_inverted'] = F.col('salary_lo') > F.col('salary_hi')
    # DQ6: foreign currencies cannot be treated as RUB without dated conversion rates.
    checks['non_rub_salary'] = midpoint.isNotNull() & ~is_rub
    # DQ7: missing/invalid gross flag prevents determining whether tax should be deducted.
    checks['gross_unknown'] = F.col('salary_rub_hw3').isNotNull() & ~F.col('gross_text').isin('true', 'false')
    # DQ8: net salary outside the stated plausibility range is quarantined as a salary,
    # not as an entire vacancy: skill-frequency counts must not lose unpaid vacancies.
    checks['salary_net_range'] = F.col('salary_net_estimate').isNotNull() & ~F.col('salary_net_estimate').between(10000, 2000000)
    # DQ9: each skill must be nonempty/trimmed/lowercase and present only once.
    checks['skills_normalization'] = F.exists('skills', lambda s: (s == '') | (s != F.lower(F.trim(s)))) | (F.size('skills') != F.size(F.array_distinct('skills')))
    quality = {}
    for name, condition in checks.items():
        d = d.withColumn('dq_' + name, F.coalesce(condition, F.lit(False)))
    d = d.cache()
    quality = d.agg(*[F.sum(F.col('dq_'+name).cast('long')).alias(name) for name in checks]).first().asDict()
    # DQ10: duplicate vacancy IDs would multiply every combination. Keep latest snapshot.
    quality['duplicate_ids'] = d.count() - d.select('id_number').distinct().count()
    quality['empty_skills_allowed'] = d.where(F.size('skills') == 0).count()
    fatal = F.col('dq_required_fields') | F.col('dq_publication_parse') | F.col('dq_publication_future')
    quality['quarantined_records'] = d.where(fatal).count()
    salary_bad = F.col('dq_salary_parse') | F.col('dq_salary_inverted') | F.col('dq_non_rub_salary') | F.col('dq_gross_unknown') | F.col('dq_salary_net_range')
    clean = d.where(~fatal).withColumn('salary_net', F.when(~salary_bad, F.round('salary_net_estimate', 2)))
    if quality['duplicate_ids']:
        window = Window.partitionBy('id_number').orderBy(F.col('snapshot_day').desc_nulls_last())
        clean = clean.withColumn('_rn', F.row_number().over(window)).where('_rn=1').drop('_rn')
    assert quality['skills_normalization'] == 0
    clean = clean.select(F.col('id_number').alias('vacancy_id'), 'name', 'role', 'area',
        F.col('employer_id').cast('long').alias('employer_id'),
        F.col('publication_date').alias('published_at'), F.col('snapshot_day').alias('snapshot_date'),
        'salary_lo', 'salary_hi', F.col('gross_text').cast('boolean').alias('gross'),
        'currency', 'salary_rub_hw3', 'salary_net', 'skills',
        *['dq_'+name for name in checks])
    silver = iceberg_from_df(catalog, 'silver.vacancies', clean, monthly=True)
    # External PyIceberg commits require a fresh JDBC catalog/connection snapshot.
    SPARK._jsparkSession.sessionState().catalogManager().reset()
    STATE['quality'] = quality
    STATE['silver'] = {'rows': silver.scan().count(), 'spec': str(silver.spec()),
                       'schema': str(silver.schema()), 'snapshot_id': silver.current_snapshot().snapshot_id}
    export(SPARK.sql('''SELECT date_format(published_at,'yyyy-MM') month,count(*) vacancies,
         count(salary_net) paid FROM lake.silver.vacancies GROUP BY 1 ORDER BY 1'''), 'silver_months')
    export(SPARK.sql('SELECT * FROM lake.silver.vacancies.partitions'), 'silver_partitions')
    d.unpersist()
    stage('silver')

    current = SPARK.table('lake.silver.vacancies').cache()
    all_stacks, expanded = stack_rows(current)
    keys = ['stack_size', 'skill_1', 'skill_2', 'skill_3']
    grouped = all_stacks.groupBy(*keys).agg(F.count('*').alias('vacancy_count'),
        F.count('salary_net').alias('paid_count'), F.median('salary_net').alias('median_net_unmasked'),
        F.count(F.when(F.col('salary_rub_hw3')>0, 1)).alias('legacy_paid_count'),
        F.median(F.when(F.col('salary_rub_hw3')>0, F.col('salary_rub_hw3'))).alias('legacy_median')).cache()
    STATE['groups'] = export(grouped.groupBy('stack_size').agg(F.count('*').alias('groups'),
                         F.sum('vacancy_count').alias('occurrences')).orderBy('stack_size'), 'group_counts')
    gold30 = grouped.select(*keys, 'vacancy_count', 'paid_count',
        F.when(F.col('paid_count')>=30, F.round('median_net_unmasked', 2)).alias('median_salary'),
        F.lit(30).alias('min_paid'))
    gold = iceberg_from_df(catalog, 'gold.skill_salary', gold30)
    prior_tag = gold.snapshot_by_name('hw3')
    old_id = prior_tag.snapshot_id if prior_tag else gold.current_snapshot().snapshot_id
    if not prior_tag:
        gold.manage_snapshots().create_tag(old_id, 'hw3').commit()
    SPARK._jsparkSession.sessionState().catalogManager().reset()
    STATE['hw3_snapshot_id'] = old_id
    for k in (1, 2, 3):
        export(gold30.where(F.col('stack_size')==k).orderBy(F.desc('vacancy_count'), *keys[1:]).limit(10), f'top10_{k}_hw3')
    # Independent check against the actually archived HW3 salary-analysis rows.
    archived = PROJECT / 'reference/analysis'
    salary_checks = []
    for k, kind in ((2, 'pairs'), (3, 'triples')):
        for direction in ('increase', 'decrease'):
            old = SPARK.read.option('header', True).option('escape', '"').option('multiLine', True).csv(str(archived / f'salary_{kind}_{direction}.csv'))
            if k == 2:
                old = old.withColumn('skill_3', F.lit(''))
            old = old.select(*keys[1:], F.col('n').cast('long').alias('reference_n'),
                             F.col('combo_median').cast('double').alias('reference_median'))
            check = grouped.where(F.col('stack_size')==k).join(old, keys[1:], 'inner')
            mismatch = check.where((F.col('legacy_paid_count')!=F.col('reference_n')) |
                                  (F.abs(F.col('legacy_median')-F.col('reference_median'))>0.01)).count()
            record = {'file': f'salary_{kind}_{direction}.csv', 'reference_rows': old.count(),
                      'joined_rows': check.count(), 'mismatches': mismatch}
            assert record['reference_rows'] == record['joined_rows'] and mismatch == 0, record
            salary_checks.append(record)
            export(check.select(*keys, 'reference_n', 'reference_median', 'legacy_median', 'paid_count',
                   F.round('median_net_unmasked',2).alias('new_net_median')).orderBy(*keys), f'compare_{kind}_{direction}')
    STATE['hw3_salary_verification'] = salary_checks
    # HW3 frequency files used stack=20; calculate that same compatibility mode in Spark.
    cap20 = current.withColumn('skills', F.slice('skills', 1, 20))
    cap_rows, cap_expanded = stack_rows(cap20)
    cap_counts = cap_rows.groupBy(*keys).agg(F.count('*').alias('actual_frequency')).cache()
    frequency_checks = []
    for k in (1, 2, 3):
        # HW3 used Python csv.writer: doubled quotes and quoted multiline fields.
        old = SPARK.read.option('header', True).option('escape', '"').option('multiLine', True).csv(str(PROJECT / f'reference/skills_{k}.csv')).na.fill('')
        old = old.select(*keys[1:], F.col('frequency').cast('long').alias('reference_frequency'))
        actual = cap_counts.where(F.col('stack_size')==k)
        check = actual.join(old, keys[1:], 'full')
        bad = check.where(~F.col('actual_frequency').eqNullSafe(F.col('reference_frequency'))).count()
        if bad:
            export(check.where(~F.col('actual_frequency').eqNullSafe(F.col('reference_frequency'))).limit(50), f'frequency_mismatch_{k}')
        assert bad == 0, (k,bad)
        frequency_checks.append({'stack_size': k, 'reference_groups': old.count(), 'mismatches': bad})
        ref_top = old.orderBy(F.desc('reference_frequency'), *keys[1:]).limit(10)
        export(ref_top.join(grouped.where(F.col('stack_size')==k), keys[1:], 'left')
            .select(*keys[1:], 'reference_frequency', 'vacancy_count', 'paid_count',
                    F.round('median_net_unmasked', 2).alias('net_median'))
            .orderBy(F.desc('reference_frequency'), *keys[1:]), f'top10_reference_compare_{k}')
    STATE['hw3_frequency_verification'] = frequency_checks
    cap_counts.unpersist()
    cap_expanded.unpersist()
    stage('gold-hw3-and-verification')

    gold10 = grouped.select(*keys, 'vacancy_count', 'paid_count',
        F.when(F.col('paid_count')>=10, F.round('median_net_unmasked',2)).alias('median_salary'),
        F.lit(10).alias('min_paid'))
    gold10.createOrReplaceTempView('gold_next')
    # Enhancement: overwrite the real Iceberg table directly through Spark SQL/JDBC.
    SPARK.sql('INSERT OVERWRITE lake.gold.skill_salary SELECT * FROM gold_next')
    gold.refresh()
    tagged = gold.snapshot_by_name('hw3')
    assert tagged.snapshot_id == old_id
    assert gold.scan(snapshot_id=tagged.snapshot_id).count() == gold.scan().count()
    SPARK.sql('REFRESH TABLE lake.gold.skill_salary')
    old_sql = SPARK.sql("SELECT * FROM lake.gold.skill_salary VERSION AS OF 'hw3'")
    new_sql = SPARK.table('lake.gold.skill_salary')
    old_sql.createOrReplaceTempView('gold_hw3')
    comparison = SPARK.sql('''SELECT a.stack_size,count(*) groups,
        sum(CASE WHEN a.median_salary IS NOT NULL THEN 1 ELSE 0 END) visible_30,
        sum(CASE WHEN b.median_salary IS NOT NULL THEN 1 ELSE 0 END) visible_10,
        sum(CASE WHEN a.median_salary IS NULL AND b.median_salary IS NOT NULL THEN 1 ELSE 0 END) newly_visible,
        sum(CASE WHEN a.vacancy_count<>b.vacancy_count OR a.paid_count<>b.paid_count THEN 1 ELSE 0 END) count_changes,
        sum(CASE WHEN a.median_salary IS NOT NULL AND a.median_salary<>b.median_salary THEN 1 ELSE 0 END) old_median_changes
        FROM gold_hw3 a JOIN lake.gold.skill_salary b
        USING(stack_size,skill_1,skill_2,skill_3) GROUP BY 1 ORDER BY 1''')
    STATE['version_comparison'] = export(comparison, 'version_comparison')
    assert all(r['count_changes']==0 and r['old_median_changes']==0 for r in STATE['version_comparison'])
    STATE['snapshots'] = export(SPARK.sql('SELECT committed_at,snapshot_id,parent_id,operation,summary FROM lake.gold.skill_salary.snapshots ORDER BY committed_at'), 'snapshots')
    export(SPARK.sql('SELECT * FROM lake.gold.skill_salary.refs'), 'snapshot_refs')
    examples = SPARK.sql('''SELECT b.* FROM lake.gold.skill_salary b JOIN gold_hw3 a
        USING(stack_size,skill_1,skill_2,skill_3) WHERE a.median_salary IS NULL
        AND b.median_salary IS NOT NULL ORDER BY stack_size,paid_count DESC,skill_1,skill_2,skill_3 LIMIT 15''')
    export(examples, 'newly_visible_examples')
    for k in (1,2,3):
        export(new_sql.where(F.col('stack_size')==k).orderBy(F.desc('vacancy_count'),*keys[1:]).limit(10), f'top10_{k}_current')
    STATE['silver_salary'] = rows(current.agg(F.count('*').alias('vacancies'),F.count('salary_net').alias('paid'),
          F.median('salary_net').alias('median_net'),F.median('salary_rub_hw3').alias('median_hw3')))[0]
    STATE['table_files'] = {name: catalog.load_table(name).inspect.files().num_rows
                            for name in ('bronze.vacancies','silver.vacancies','gold.skill_salary')}
    STATE['gold_current_snapshot_id'] = gold.current_snapshot().snapshot_id
    stage('new-version-tag-read-and-snapshots')
    grouped.unpersist()
    expanded.unpersist()
    SPARK.stop()
    STATE['status'] = 'complete'
    STATE['finished_at'] = datetime.now().astimezone().isoformat()
    dump('run.json', STATE)
    print(json.dumps(STATE, ensure_ascii=False, indent=2, default=str), flush=True)
    print('LAKEHOUSE PIPELINE COMPLETE', flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        STATE['status']='failed'
        STATE['error']=repr(exc)
        dump('run.json',STATE)
        if 'SPARK' in globals():
            SPARK.stop()
        raise
