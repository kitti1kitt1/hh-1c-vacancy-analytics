"""Kubernetes adapter for the unchanged Lab 3 calculation."""
import argparse
import csv
import hashlib
import io
import json
import os
import resource
import time
from collections import Counter
from itertools import combinations
from pathlib import Path

print('LAB5 worker started', flush=True)
from hh_analytics.common import client, csv_rows_from_s3, get_skills, is_variant, schema, settings
from hh_analytics.mapreduce import run_mapreduce


def memory():
    result = {'self_maxrss_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              'children_maxrss_kib': resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss}
    for name in ('memory.peak', 'memory.current', 'memory.events'):
        path = Path('/sys/fs/cgroup') / name
        if path.exists():
            value = path.read_text().strip()
            result[name] = int(value) if value.isdigit() else value
    return result


def upload(path, key):
    client().upload_file(str(path), settings()['bucket'], key)


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def original(args):
    out = Path('/tmp/result')
    stats = run_mapreduce(out, args.stack, 250, 2, 1024 * 1024)
    stats['memory'] = memory()
    save_json(out / 'summary.json', stats)
    for path in out.iterdir():
        upload(path, f'lab5/{args.run}/{path.name}')
    print(json.dumps(stats, ensure_ascii=False, indent=2), flush=True)


def shard(args):
    index = int(os.environ.get('JOB_COMPLETION_INDEX', '0'))
    key = f'lab5/input/part-{index:03d}.csv'
    cfg, s, s3 = schema(), settings(), client()
    counts = Counter()
    rows = selected = 0
    start = time.monotonic()
    for row in csv_rows_from_s3(s3, s['bucket'], key, cfg):
        rows += 1
        if is_variant(row, cfg):
            selected += 1
            counts.update(combinations(get_skills(row, cfg, args.stack), 2))
    out = Path('/tmp/result')
    out.mkdir(exist_ok=True)
    with (out / 'pairs.csv').open('w', encoding='utf-8', newline='') as stream:
        w = csv.writer(stream)
        w.writerow(['skill_1', 'skill_2', 'skill_3', 'frequency'])
        w.writerows((a, b, '', n) for (a, b), n in sorted(counts.items()))
    stats = {'index': index, 'input_rows': rows, 'selected_vacancies': selected,
             'distinct_pairs': len(counts), 'seconds': round(time.monotonic() - start, 3),
             'memory': memory(), 'source_key': key, 'stack_size': args.stack}
    save_json(out / 'summary.json', stats)
    for path in out.iterdir():
        upload(path, f'lab5/shards/{index:03d}/{path.name}')
    print(json.dumps(stats, ensure_ascii=False, indent=2), flush=True)


def reduce(args):
    s, s3 = settings(), client()
    counts = Counter()
    summaries = []
    for index in range(args.parts):
        key = f'lab5/shards/{index:03d}/pairs.csv'
        body = s3.get_object(Bucket=s['bucket'], Key=key)['Body']
        with io.TextIOWrapper(body, encoding='utf-8', newline='') as stream:
            for row in csv.DictReader(stream):
                counts[(row['skill_1'], row['skill_2'])] += int(row['frequency'])
        body = s3.get_object(Bucket=s['bucket'], Key=f'lab5/shards/{index:03d}/summary.json')['Body']
        summaries.append(json.loads(body.read()))
        body.close()
    out = Path('/tmp/result')
    out.mkdir(exist_ok=True)
    with (out / 'skills_2.csv').open('w', encoding='utf-8', newline='') as stream:
        w = csv.writer(stream)
        w.writerow(['skill_1', 'skill_2', 'skill_3', 'frequency'])
        w.writerows((a, b, '', n) for (a, b), n in sorted(counts.items()))
    top = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:10]
    with (out / 'top10.csv').open('w', encoding='utf-8', newline='') as stream:
        w = csv.writer(stream)
        w.writerow(['skill_1', 'skill_2', 'frequency'])
        w.writerows((a, b, n) for (a, b), n in top)
    stats = {'input_rows': sum(x['input_rows'] for x in summaries),
             'selected_vacancies': sum(x['selected_vacancies'] for x in summaries),
             'distinct_pairs': len(counts), 'parts': summaries, 'memory': memory(),
             'pairs_sha256': hashlib.sha256((out / 'skills_2.csv').read_bytes()).hexdigest()}
    save_json(out / 'summary.json', stats)
    for path in out.iterdir():
        upload(path, f'lab5/parallel/{path.name}')
    print(json.dumps(stats, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('mode', choices=['original', 'shard', 'reduce'])
    p.add_argument('--stack', type=int, default=20)
    p.add_argument('--run', default='profile')
    p.add_argument('--parts', type=int, default=4)
    args = p.parse_args()
    {'original': original, 'shard': shard, 'reduce': reduce}[args.mode](args)
