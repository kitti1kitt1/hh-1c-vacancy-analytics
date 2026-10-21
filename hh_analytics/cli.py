"""CLI для всех этапов домашнего задания. Пример: python -m hh_analytics.cli --help"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from .common import ROOT, client, schema, settings, write_csv_rows


def list_csv(path):
    return path.parent / path.name


def s3_upload_path(local_dir: Path, key_prefix: str):
    s = settings()
    store = client()
    for p in sorted(local_dir.glob('*')):
        if p.is_file() and p.suffix in ('.csv', '.json'):
            key = f'{key_prefix.rstrip("/")}/{p.name}'
            store.upload_file(str(p), s['bucket'], key)
            print(f'UPLOADED s3://{s["bucket"]}/{key}')


def cmd_inspect(args):
    """Инспекция локального CSV до настройки SQL, без анализа данных."""
    p = Path(args.path)
    cfg = schema()
    print('FILE:', p.resolve(), 'BYTES:', p.stat().st_size)
    with p.open('r', encoding='utf-8-sig', newline='') as f:
        first = f.read(200_000)
        try:
            guess = csv.Sniffer().sniff(first, delimiters=',;\t|')
            print('DETECTED DELIMITER:', repr(guess.delimiter))
        except csv.Error:
            print('SNIFFER FAILED; try explicit delimiter')
        f.seek(0)
        r = csv.DictReader(f, delimiter=args.delimiter or cfg['delimiter'])
        print('COLUMNS:', json.dumps(r.fieldnames, ensure_ascii=False, indent=2))
        for i, row in zip(range(args.rows), r):
            value = {k: str(v)[:220] for k, v in row.items()}
            print('ROW',i+1,json.dumps(value,ensure_ascii=False))
    print('ВНИМАНИЕ: значения полей/колонок выше помогут правильно заполнить schema.json.')



def cmd_preview(args):
    """Потоковый просмотр примеров и доли вакансий своего варианта в CSV."""
    cfg = schema()
    required = [cfg['columns'][key] for key in ('role', 'title', 'skills', 'region')]
    from .common import is_variant, get_skills
    total = selected = with_skills = 0
    examples = []
    with Path(args.path).open('r', encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f, delimiter=cfg['delimiter'])
        missing = sorted(set(required) - set(reader.fieldnames or []))
        if missing:
            raise ValueError(f'В CSV отсутствуют столбцы {missing}. Исправьте schema.json.')
        for row in reader:
            total += 1
            if is_variant(row, cfg):
                selected += 1
                if get_skills(row, cfg):
                    with_skills += 1
                if len(examples) < args.samples:
                    examples.append({
                        'vacancy_id': row.get('vacancy_id', ''),
                        'role': row[cfg['columns']['role']],
                        'name': row[cfg['columns']['title']],
                        'area': row[cfg['columns']['region']],
                        'key_skills': row[cfg['columns']['skills']][:160]
                    })
            if args.limit > 0 and total >= args.limit:
                break
    print(json.dumps({
        'scanned_rows': total, 'selected_vacancies': selected,
        'selected_with_skills': with_skills,
        'selected_share_pct': round(selected * 100 / total, 3) if total else 0,
        'examples': examples,
        'NOTE': 'Если указан --limit, это только часть CSV, не итоговый подсчёт.'
    }, ensure_ascii=False, indent=2))


def cmd_upload(args):
    s3 = client()
    s = settings()
    exists = [b['Name'] for b in s3.list_buckets().get('Buckets', [])]
    if s['bucket'] not in exists:
        s3.create_bucket(Bucket=s['bucket'])
        print('BUCKET CREATED:',s['bucket'])
    from boto3.s3.transfer import TransferConfig
    p = Path(args.path)
    local_bytes = p.stat().st_size
    s3.upload_file(str(p), s['bucket'], s['key'], Config=TransferConfig(
        multipart_threshold=16*1024*1024, multipart_chunksize=16*1024*1024, max_concurrency=4))
    obj = s3.head_object(Bucket=s['bucket'],Key=s['key'])
    assert local_bytes == obj['ContentLength'], 'Размер объекта не совпал!'
    print(json.dumps({'bucket':s['bucket'],'object':s['key'],
          'bytes_local':local_bytes,'bytes_s3':obj['ContentLength'],
          'etag':obj['ETag'],'status':'MATCH'},ensure_ascii=False,indent=2))


def cmd_prove(args):
    s3 = client()
    s = settings()
    for x in s3.list_objects_v2(Bucket=s['bucket'], Prefix=args.prefix).get('Contents', []):
        print(x['Key'], x['Size'], 'bytes')
    obj = s3.head_object(Bucket=s['bucket'],Key=s['key'])
    print('RAW OBJECT size=',obj['ContentLength'],'etag=',obj['ETag'])
    fragment = s3.get_object(Bucket=s['bucket'],Key=s['key'],Range='bytes=0-255')['Body'].read()
    print('S3 RANGE GET:',len(fragment),'bytes, first bytes:',repr(fragment[:100]))


def cmd_mr(args):
    from .mapreduce import run_mapreduce
    folder = 'all' if args.stack==0 else str(args.stack)
    out = ROOT/'results'/'mapreduce'/f'stack_{folder}'
    out.mkdir(parents=True,exist_ok=True)
    totals=run_mapreduce(out,args.stack,args.batch_rows,args.workers,args.byte_chunk,
                           args.simulate_failure, reduce_mode=args.reduce_mode)
    s3_upload_path(out,f'results/mapreduce/stack_{folder}')
    print(json.dumps(totals,ensure_ascii=False,indent=2))


def cmd_duck(args):
    from .duck import duck_counts
    folder = 'all' if args.stack==0 else str(args.stack)
    out = ROOT/'results'/'duckdb'/f'stack_{folder}'
    out.mkdir(parents=True,exist_ok=True)
    totals=duck_counts(out,args.stack,args.memory,args.threads)
    s3_upload_path(out,f'results/duckdb/stack_{folder}')
    print(json.dumps(totals,ensure_ascii=False,indent=2))


def cmd_verify(args):
    from .verify import verify
    folder = 'all' if args.stack==0 else str(args.stack)
    report = verify(ROOT/'results'/'mapreduce'/f'stack_{folder}',
                    ROOT/'results'/'duckdb'/f'stack_{folder}')
    path = ROOT/'results'/f'verification_stack_{folder}.json'
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    s = settings()
    client().upload_file(str(path), s['bucket'],f'results/verification/stack_{folder}.json')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['matched']:
        raise SystemExit(1)


def cmd_analyze(args):
    from .analysis import run_analysis
    out = ROOT/'results'/'analysis'
    output = run_analysis(out,args.memory,args.threads)
    s3_upload_path(out,'results/analysis')
    print(json.dumps(output,ensure_ascii=False,indent=2))


def cmd_benchmark(args):
    import psutil
    import threading
    cfg = ROOT/'results'/'benchmark.csv'
    cfg.parent.mkdir(exist_ok=True)
    stacks = [int(x) for x in args.stacks.split(',')]
    out = []
    for stack in stacks:
        for method in ('mapreduce','duckdb'):
            for trial in range(1,args.trials+1):
                cmd = [sys.executable,'-m','hh_analytics.cli',method,'--stack',str(stack)]
                cmd += (['--workers',str(args.workers),'--batch-rows',str(args.batch_rows)]
                        if method == 'mapreduce' else ['--threads',str(args.threads),'--memory',args.memory])
                logfile = ROOT/'results'/f'bench_{method}_{stack}_{trial}.log'
                t0=time.perf_counter()
                with logfile.open('w',encoding='utf-8') as log:
                    proc=subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
                    parent=psutil.Process(proc.pid)
                    peak=0
                    while proc.poll() is None:
                        try:
                            processes=[parent]+parent.children(recursive=True)
                            rss=sum(p.memory_info().rss for p in processes if p.is_running())
                            peak=max(peak,rss)
                        except (psutil.NoSuchProcess,psutil.AccessDenied):
                            pass
                        time.sleep(0.1)
                    returncode=proc.wait()
                secs=round(time.perf_counter()-t0,3)
                entry=[method,stack,trial,secs,round(peak/1024**2,2),returncode,str(logfile.relative_to(ROOT))]
                out.append(entry)
                print('BENCHMARK',entry,flush=True)
                write_csv_rows(cfg,['method','stack_size','trial','seconds','peak_rss_mb','returncode','log'],out)
                if returncode:
                    raise RuntimeError(f'{method} failed on stack={stack}, trial={trial}; inspect {logfile}')
    s=settings();client().upload_file(str(cfg),s['bucket'],'results/profiling/benchmark.csv')
    print('Benchmark uploaded: s3://'+s['bucket']+'/results/profiling/benchmark.csv')


def cmd_optimize(args):
    """Compare identical input/stack with controlled mapper workers and batch size."""
    import psutil
    import statistics

    # Separate experiment names prevent overwriting earlier trial evidence.
    name = args.name
    if not name.replace('_', '').replace('-', '').isalnum():
        raise ValueError('--name должен содержать только буквы, цифры, _ или -')
    out_file = ROOT / 'results' / f'optimization_{name}.csv'
    out_file.parent.mkdir(parents=True, exist_ok=True)
    configs = [
        ('baseline', args.before_workers, args.before_batch_rows or args.batch_rows, args.before_reduce_mode),
        ('optimized', args.after_workers, args.after_batch_rows or args.batch_rows, args.after_reduce_mode),
    ]
    records = []
    # Alternate order to reduce bias from warm-up, background load or thermal drift.
    for trial in range(1, args.trials + 1):
        trial_configs = configs if trial % 2 else list(reversed(configs))
        for label, workers, batch_rows, reduce_mode in trial_configs:
            if workers < 1 or batch_rows < 1:
                raise ValueError('workers и batch_rows должны быть положительными')
            cmd = [sys.executable, '-m', 'hh_analytics.cli', 'mapreduce',
                   '--stack', str(args.stack), '--workers', str(workers),
                   '--batch-rows', str(batch_rows), '--reduce-mode', reduce_mode]
            logpath = ROOT / 'results' / f'optimization_{name}_{label}_trial{trial}.log'
            with logpath.open('w', encoding='utf-8') as log:
                start = time.perf_counter()
                proc = subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
                parent = psutil.Process(proc.pid)
                peak = 0
                while proc.poll() is None:
                    try:
                        items = [parent] + parent.children(recursive=True)
                        peak = max(peak, sum(x.memory_info().rss for x in items if x.is_running()))
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                    time.sleep(0.1)
                rc = proc.wait()
                seconds = round(time.perf_counter() - start, 3)
            row = [label, workers, batch_rows, reduce_mode, args.stack, trial,
                   seconds, round(peak / 1024**2, 2), rc]
            records.append(row)
            write_csv_rows(out_file,
                ['configuration', 'workers', 'batch_rows', 'reduce_mode', 'stack_size',
                 'trial', 'seconds', 'peak_rss_mb', 'returncode'], records)
            print('OPTIMIZATION', row, flush=True)
            if rc:
                raise RuntimeError(f'Failed optimization run; check {logpath}')
    s = settings()
    key = f'results/profiling/optimization_{name}.csv'
    client().upload_file(str(out_file), s['bucket'], key)
    print('Uploaded: s3://' + s['bucket'] + '/' + key)
    stats = {}
    for label, _, _, _ in configs:
        rows = [row for row in records if row[0] == label]
        stats[label] = {
            'median_seconds': round(statistics.median(row[6] for row in rows), 3),
            'median_peak_rss_mb': round(statistics.median(row[7] for row in rows), 2),
        }
    before = stats['baseline']['median_seconds']
    after = stats['optimized']['median_seconds']
    stats['speedup'] = round(before / after, 3)
    stats['time_change_pct'] = round(100 * (after / before - 1), 2)
    stats['improved'] = after < before
    print('COMPARISON:', json.dumps(stats, ensure_ascii=False, indent=2))


def cmd_report(args):
    from .report import generate_pdf
    path = (ROOT / 'results' / 'report.pdf')
    print('PDF CREATED:', generate_pdf(path))


def make_parser():
    p=argparse.ArgumentParser(description='HH 1C Variant 8 analytics pipeline')
    sub=p.add_subparsers(dest='action',required=True)
    a=sub.add_parser('inspect');a.add_argument('path');a.add_argument('--rows',type=int,default=3);a.add_argument('--delimiter')
    a=sub.add_parser('preview');a.add_argument('path');a.add_argument('--limit',type=int,default=100000);a.add_argument('--samples',type=int,default=6)
    a=sub.add_parser('upload');a.add_argument('path')
    a=sub.add_parser('prove');a.add_argument('--prefix',default='')
    for name in ('mapreduce','duckdb','verify'):
        a=sub.add_parser(name);a.add_argument('--stack',type=int,default=0)
        if name == 'mapreduce':
            a.add_argument('--batch-rows',type=int,default=250)
            a.add_argument('--workers',type=int,default=2)
            a.add_argument('--byte-chunk',type=int,default=1024*1024)
            a.add_argument('--reduce-mode',choices=['sqlite','memory'],default='sqlite')
            a.add_argument('--simulate-failure',type=int)
        elif name=='duckdb':
            a.add_argument('--memory',default='2GB')
            a.add_argument('--threads',type=int,default=4)
    a=sub.add_parser('analyze');a.add_argument('--memory',default='2GB');a.add_argument('--threads',type=int,default=4)
    a=sub.add_parser('report')
    a=sub.add_parser('optimize')
    a.add_argument('--stack',type=int,default=10)
    a.add_argument('--before-workers',type=int,default=1)
    a.add_argument('--after-workers',type=int,default=2)
    a.add_argument('--batch-rows',type=int,default=250)
    a.add_argument('--before-batch-rows',type=int)
    a.add_argument('--after-batch-rows',type=int)
    a.add_argument('--before-reduce-mode',choices=['sqlite','memory'],default='sqlite')
    a.add_argument('--after-reduce-mode',choices=['sqlite','memory'],default='sqlite')
    a.add_argument('--name',default='workers')
    a.add_argument('--trials',type=int,default=3)
    a=sub.add_parser('benchmark')
    a.add_argument('--stacks',default='5,10,20');a.add_argument('--trials',type=int,default=3)
    a.add_argument('--workers',type=int,default=2);a.add_argument('--batch-rows',type=int,default=250)
    a.add_argument('--threads',type=int,default=4);a.add_argument('--memory',default='2GB')
    return p


def main():
    args=make_parser().parse_args()
    {'inspect':cmd_inspect,'preview':cmd_preview,'upload':cmd_upload,'prove':cmd_prove,
     'mapreduce':cmd_mr,'duckdb':cmd_duck,'verify':cmd_verify,
     'analyze':cmd_analyze,'benchmark':cmd_benchmark,'report':cmd_report,'optimize':cmd_optimize}[args.action](args)

if __name__=='__main__':
    main()
