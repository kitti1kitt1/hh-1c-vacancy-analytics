"""Run from a regular Windows terminal; record actual Kubernetes evidence."""
import argparse
import csv
import hashlib
import json
import math
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT.parents[1] / 'work'
LOGS = ROOT / 'logs'
RESULTS = ROOT / 'results'
K8S = ROOT / 'k8s'
CONTEXT = 'kind-lab5'
IMAGE = 'lab5-skills:local'
STATE = {'status': 'running', 'started_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
         'stack': 20, 'parts': 4, 'completed': []}


def persist():
    (RESULTS / 'run.json').write_text(json.dumps(STATE, ensure_ascii=False, indent=2), encoding='utf-8')


def command(args, name=None, check=True, timeout=1800, stdin=None):
    print('>', ' '.join(map(str, args)), flush=True)
    result = subprocess.run(list(map(str, args)), cwd=ROOT, input=stdin,
                            capture_output=True, encoding='utf-8', errors='replace', timeout=timeout)
    if name:
        (LOGS / name).write_text('COMMAND: ' + ' '.join(map(str, args)) + '\n' + result.stdout +
                                result.stderr + f'\nEXIT_CODE: {result.returncode}\n', encoding='utf-8')
    if result.stdout:
        print(result.stdout[-12000:], flush=True)
    if result.stderr:
        print(result.stderr[-6000:], flush=True)
    if check and result.returncode:
        raise RuntimeError(f'Command failed ({result.returncode}): {args}')
    return result


def kubectl(*args, **kwargs):
    return command(['kubectl', '--context', CONTEXT, *args], **kwargs)


def obj(*args):
    return json.loads(kubectl(*args, '-o', 'json').stdout)


def apply(value, filename):
    # JSON is a YAML subset. Keep exact submitted manifests in the repository.
    path = K8S / filename
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return kubectl('apply', '-f', path, name=filename + '.apply.log')


def snapshot(namespace, tag):
    for resource in ('pods', 'jobs', 'events'):
        kubectl('-n', namespace, 'get', resource, '-o', 'json',
                name=f'{tag}-{resource}.json.log', check=False)
    kubectl('-n', namespace, 'describe', 'pods', name=f'{tag}-describe.log', check=False)


def wait_for(predicate, seconds=180):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(3)
    raise TimeoutError('Timed out waiting for Kubernetes condition')


def wait_job(name, success=True):
    def done():
        job = obj('-n', 'lab5', 'get', 'job', name)
        conditions = job.get('status', {}).get('conditions', [])
        return job if any(x['type'] in ('Complete', 'Failed') and x['status'] == 'True'
                          for x in conditions) else None
    job = wait_for(done, 900)
    kubectl('-n', 'lab5', 'logs', f'job/{name}', '--all-containers=true',
            name=f'{name}.log', check=False)
    snapshot('lab5', name)
    if success and not job.get('status', {}).get('succeeded'):
        raise RuntimeError(f'Job {name} failed: see logs/{name}.log')
    return job


def job(name, mode, memory, run=None, parallel=False):
    container = {'name': 'calculation', 'image': IMAGE, 'imagePullPolicy': 'Never',
                 'args': [mode, '--stack', '20'],
                 'envFrom': [{'secretRef': {'name': 's3-credentials'}}],
                 'env': [{'name': 'RUSTFS_ENDPOINT', 'value': 'http://rustfs.lab5.svc.cluster.local:9000'},
                         {'name': 'RUSTFS_BUCKET', 'value': 'hh-lake'},
                         {'name': 'RUSTFS_OBJECT', 'value': 'raw/it_vacancies_2024.csv'}],
                 'resources': {'requests': {'cpu': '250m', 'memory': f'{min(memory,128)}Mi'},
                               'limits': {'cpu': '1', 'memory': f'{memory}Mi'}}}
    if run:
        container['args'] += ['--run', run]
    spec = {'backoffLimit': 0, 'activeDeadlineSeconds': 900,
            'template': {'metadata': {'labels': {'experiment': name}},
                         'spec': {'restartPolicy': 'Never', 'containers': [container]}}}
    if parallel:
        spec.update({'completionMode': 'Indexed', 'completions': 4, 'parallelism': 4})
        container['env'].append({'name': 'JOB_COMPLETION_INDEX', 'valueFrom': {'fieldRef': {
            'fieldPath': "metadata.annotations['batch.kubernetes.io/job-completion-index']"}}})
    value = {'apiVersion': 'batch/v1', 'kind': 'Job',
             'metadata': {'name': name, 'namespace': 'lab5'}, 'spec': spec}
    apply(value, name + '.yaml')
    return wait_job(name, success=not name.startswith('oom-'))


def sleep_pod(name, cpu, priority=None, namespace='lab5-scheduling', memory='32Mi'):
    spec = {'restartPolicy': 'Never', 'terminationGracePeriodSeconds': 1,
            'containers': [{'name': 'sleep', 'image': IMAGE, 'imagePullPolicy': 'Never',
                            'command': ['python', '-c', 'import time; time.sleep(1800)'],
                            'resources': {'requests': {'cpu': cpu, 'memory': memory},
                                          'limits': {'cpu': cpu, 'memory': memory}}}]}
    if priority:
        spec['priorityClassName'] = priority
    return {'apiVersion': 'v1', 'kind': 'Pod', 'metadata': {'name': name, 'namespace': namespace}, 'spec': spec}


def pod_phase(name, namespace='lab5-scheduling'):
    return obj('-n', namespace, 'get', 'pod', name).get('status', {}).get('phase')


def cpu_m(value):
    return math.ceil(float(value[:-1])) if value.endswith('m') else math.ceil(float(value) * 1000)


def prepare_data(s3, args):
    from boto3.s3.transfer import TransferConfig
    transfer = TransferConfig(max_concurrency=2, multipart_chunksize=16 * 1024 * 1024)
    for bucket in ('hh-lake', 'hdfs-hw'):
        existing = [x['Name'] for x in s3.list_buckets().get('Buckets', [])]
        if bucket not in existing:
            s3.create_bucket(Bucket=bucket)
    digest = hashlib.file_digest(args.csv.open('rb'), 'sha256').hexdigest()
    STATE['dataset'] = {'path': str(args.csv), 'bytes': args.csv.stat().st_size, 'sha256': digest}
    print('Uploading original CSV to in-cluster RustFS...', flush=True)
    s3.upload_file(str(args.csv), 'hh-lake', 'raw/it_vacancies_2024.csv', Config=transfer)
    assert s3.head_object(Bucket='hh-lake', Key='raw/it_vacancies_2024.csv')['ContentLength'] == args.csv.stat().st_size
    # Verify a full read, rather than treating multipart ETag as a file checksum.
    body = s3.get_object(Bucket='hh-lake', Key='raw/it_vacancies_2024.csv')['Body']
    remote = hashlib.sha256()
    for chunk in body.iter_chunks(chunk_size=4 * 1024 * 1024):
        remote.update(chunk)
    body.close()
    assert remote.hexdigest() == digest
    STATE['dataset']['s3_sha256'] = remote.hexdigest()
    migrated = []
    for path in sorted(args.lab2_input.glob('*')):
        if path.suffix not in ('.csv', '.json'):
            continue
        s3.upload_file(str(path), 'hdfs-hw', path.name, Config=transfer)
        local_hash = hashlib.file_digest(path.open('rb'), 'sha256').hexdigest()
        body = s3.get_object(Bucket='hdfs-hw', Key=path.name)['Body']
        remote_hash = hashlib.sha256(body.read()).hexdigest()
        body.close()
        assert local_hash == remote_hash
        migrated.append({'name': path.name, 'bytes': path.stat().st_size, 'sha256': local_hash,
                         's3_sha256': remote_hash})
    if len(migrated) != 4:
        raise RuntimeError('Expected the four original Lab 2 objects')
    STATE['lab2_migration'] = migrated
    # Parse complete logical CSV records: byte/line splitting would corrupt quoted newlines.
    parts = WORK / 'parts'
    parts.mkdir(exist_ok=True, parents=True)
    streams = [(parts / f'part-{i:03d}.csv').open('w', encoding='utf-8', newline='') for i in range(4)]
    counts = [0] * 4
    try:
        with args.csv.open('r', encoding='utf-8-sig', newline='') as source:
            reader = csv.reader(source)
            header = next(reader)
            writers = [csv.writer(f) for f in streams]
            for writer in writers:
                writer.writerow(header)
            for index, row in enumerate(reader):
                writers[index % 4].writerow(row)
                counts[index % 4] += 1
    finally:
        for stream in streams:
            stream.close()
    STATE['partition_rows'] = counts
    for path in sorted(parts.glob('part-*.csv')):
        print('Uploading partition', path.name, flush=True)
        s3.upload_file(str(path), 'hh-lake', f'lab5/input/{path.name}', Config=transfer)
    STATE['completed'].append('s3-migration-and-partitioning')
    persist()


def fetch_results(s3, prefix, destination):
    destination.mkdir(parents=True, exist_ok=True)
    for page in s3.get_paginator('list_objects_v2').paginate(Bucket='hh-lake', Prefix=prefix + '/'):
        for item in page.get('Contents', []):
            relative = item['Key'][len(prefix) + 1:]
            path = destination / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file('hh-lake', item['Key'], str(path))


def pairs(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return {(r['skill_1'], r['skill_2']): int(r['frequency']) for r in csv.DictReader(f)}


def main(args):
    import boto3
    from botocore.config import Config
    command(['docker', 'version'], 'docker-version.log')
    kind = args.kind.resolve()
    if not kind.exists():
        raise FileNotFoundError(f'kind binary missing: {kind}')
    command([kind, 'version'], 'kind-version.log')
    clusters = command([kind, 'get', 'clusters']).stdout.splitlines()
    if 'lab5' in clusters:
        raise RuntimeError('Cluster lab5 already exists. Use a fresh cluster or explicitly remove only that lab cluster.')
    command([kind, 'create', 'cluster', '--name', 'lab5', '--config', K8S / 'kind.yaml', '--wait', '300s'],
            'cluster-create.log')
    kubectl('get', 'nodes', '-o', 'wide', name='nodes.log')
    kubectl('version', '-o', 'json', name='kubernetes-version.json.log')
    command(['docker', 'build', '-t', IMAGE, ROOT], 'image-build.log')
    command(['docker', 'image', 'inspect', IMAGE], 'image-inspect.json.log')
    command([kind, 'load', 'docker-image', IMAGE, '--name', 'lab5'], 'image-load.log')
    kubectl('create', 'namespace', 'lab5', name='namespace.log')
    access = 'lab5student'
    secret = secrets.token_urlsafe(30)
    # Submit credentials through stdin. Never write the Secret or actual keys to logs/repository.
    value = {'apiVersion': 'v1', 'kind': 'Secret', 'metadata': {'name': 's3-credentials', 'namespace': 'lab5'},
             'type': 'Opaque', 'stringData': {'RUSTFS_ACCESS_KEY': access, 'RUSTFS_SECRET_KEY': secret}}
    kubectl('apply', '-f', '-', stdin=json.dumps(value), name='secret-created.log')
    kubectl('apply', '-f', K8S / 'storage.yaml', name='storage-apply.log')
    kubectl('-n', 'lab5', 'rollout', 'status', 'deployment/rustfs', '--timeout=600s', name='rustfs-ready.log')
    kubectl('-n', 'lab5', 'get', 'pvc', '-o', 'wide', name='pvc.log')
    kubectl('-n', 'lab5', 'logs', 'deployment/rustfs', name='rustfs-start.log')
    pods = obj('-n', 'lab5', 'get', 'pods', '-l', 'app=rustfs')
    STATE['rustfs_image'] = pods['items'][0]['status']['containerStatuses'][0]['imageID']
    STATE['completed'].append('cluster-and-image')
    persist()
    forward_log = (LOGS / 'port-forward.log').open('w', encoding='utf-8')
    forward = subprocess.Popen(['kubectl', '--context', CONTEXT, '-n', 'lab5', 'port-forward',
                                'service/rustfs', '19000:9000', '--address=127.0.0.1'],
                               stdout=forward_log, stderr=subprocess.STDOUT)
    try:
        s3 = boto3.client('s3', endpoint_url='http://127.0.0.1:19000', region_name='us-east-1',
                          aws_access_key_id=access, aws_secret_access_key=secret,
                          config=Config(s3={'addressing_style': 'path'},
                                        connect_timeout=3, read_timeout=60, retries={'max_attempts': 2}))
        def healthy():
            try:
                s3.list_buckets()
                return True
            except Exception:
                return False
        wait_for(healthy, 180)
        prepare_data(s3, args)
        # A successful run yields a cgroup memory peak for the whole container, including workers.
        profile_memory = 768
        job('profile', 'original', profile_memory, run='profile')
        fetch_results(s3, 'lab5/profile', RESULTS / 'profile')
        profile = json.loads((RESULTS / 'profile/summary.json').read_text(encoding='utf-8'))
        STATE['profile'] = profile
        peak = profile['memory'].get('memory.peak')
        if not isinstance(peak, int):
            raise RuntimeError('cgroup v2 memory.peak is required for a measured limit')
        tuned = math.ceil((peak / 1024 / 1024 * 1.25) / 32) * 32
        tuned = max(tuned, 128)
        STATE['memory_limit_mib'] = tuned
        STATE['memory_formula'] = 'ceil(1.25 * cgroup memory.peak / MiB / 32) * 32; minimum 128 MiB'
        oom_record = None
        for limit in (64, 32, 16):
            name = f'oom-{limit}'
            job(name, 'original', limit, run=name)
            pods = obj('-n', 'lab5', 'get', 'pods', '-l', f'job-name={name}')
            statuses = pods['items'][0]['status'].get('containerStatuses', [])
            term = statuses[0].get('state', {}).get('terminated', {}) if statuses else {}
            if term.get('reason') == 'OOMKilled':
                oom_record = {'limit_mib': limit, 'terminated': term,
                              'pod': pods['items'][0]['metadata']['name']}
                break
        if not oom_record:
            raise RuntimeError('No confirmed OOMKilled; inspect logs before continuing')
        STATE['oom'] = oom_record
        job('tuned', 'original', tuned, run='tuned')
        fetch_results(s3, 'lab5/tuned', RESULTS / 'tuned')
        STATE['tuned'] = json.loads((RESULTS / 'tuned/summary.json').read_text(encoding='utf-8'))
        assert STATE['tuned']['memory']['memory.peak'] <= tuned * 1024 * 1024
        STATE['completed'].append('oom-and-measured-limit')
        persist()
        job('parallel', 'shard', tuned, parallel=True)
        for item in obj('-n', 'lab5', 'get', 'pods', '-l', 'job-name=parallel')['items']:
            pod = item['metadata']['name']
            kubectl('-n', 'lab5', 'logs', pod, name=f'{pod}.log')
        job('reduce', 'reduce', tuned)
        fetch_results(s3, 'lab5/parallel', RESULTS / 'parallel')
        fetch_results(s3, 'lab5/shards', RESULTS / 'shards')
        reference = pairs(ROOT / 'baseline/skills_2.csv')
        reference_summary = json.loads((ROOT / 'baseline/summary.json').read_text(encoding='utf-8'))
        STATE['verification'] = {}
        for method in ('profile', 'tuned', 'parallel'):
            actual = pairs(RESULTS / method / 'skills_2.csv')
            equal = reference == actual
            summary = json.loads((RESULTS / method / 'summary.json').read_text(encoding='utf-8'))
            STATE['verification'][method] = {
                'equal_all_pairs': equal, 'distinct_pairs': len(actual),
                'top10_equal': sorted(actual.items(), key=lambda x: (-x[1], x[0]))[:10] ==
                               sorted(reference.items(), key=lambda x: (-x[1], x[0]))[:10],
                'input_rows': summary['input_rows'], 'selected_vacancies': summary['selected_vacancies']}
            assert equal, f'{method} differs from original Lab 3 calculation'
            assert summary['input_rows'] == reference_summary['input_rows'] == 229388
            assert summary['selected_vacancies'] == reference_summary['selected_vacancies'] == 21089
            assert len(actual) == 32840
        STATE['parallel'] = json.loads((RESULTS / 'parallel/summary.json').read_text(encoding='utf-8'))
        STATE['completed'].append('parallel-and-full-verification')
        persist()
    finally:
        forward.terminate()
        forward.wait(timeout=15)
        forward_log.close()
    # CPU scheduling uses requests, even though sleep consumes almost no CPU.
    kubectl('create', 'namespace', 'lab5-scheduling', name='scheduling-namespace.log')
    kubectl('apply', '-f', K8S / 'priorities.yaml', name='priorities-apply.log')
    node = obj('get', 'node', 'lab5-control-plane')
    allocatable = cpu_m(node['status']['allocatable']['cpu'])
    allocated = 0
    for item in obj('get', 'pods', '-A')['items']:
        if item.get('spec', {}).get('nodeName') != 'lab5-control-plane':
            continue
        if item.get('status', {}).get('phase') in ('Failed', 'Succeeded'):
            continue
        containers = item['spec']['containers']
        allocated += sum(cpu_m(c.get('resources', {}).get('requests', {}).get('cpu', '0')) for c in containers)
    block_cpu = allocatable - allocated - 100
    if block_cpu < 500:
        raise RuntimeError('Not enough allocatable CPU for the controlled experiment')
    STATE['scheduling'] = {'node_allocatable_mcpu': allocatable, 'baseline_requests_mcpu': allocated,
                           'blocker_request_mcpu': block_cpu, 'remaining_mcpu': 100}
    apply(sleep_pod('cpu-blocker', f'{block_cpu}m'), 'cpu-blocker.yaml')
    wait_for(lambda: pod_phase('cpu-blocker') == 'Running')
    apply(sleep_pod('cpu-waiter', '500m'), 'cpu-waiter.yaml')
    def insufficient_cpu():
        pod = obj('-n', 'lab5-scheduling', 'get', 'pod', 'cpu-waiter')
        conditions = pod.get('status', {}).get('conditions', [])
        return next((c for c in conditions if c['type'] == 'PodScheduled' and c['status'] == 'False'
                     and 'Insufficient cpu' in c.get('message', '')), None)
    STATE['scheduling']['pending_condition'] = wait_for(insufficient_cpu)
    snapshot('lab5-scheduling', 'cpu-pending')
    kubectl('-n', 'lab5-scheduling', 'delete', 'pod', 'cpu-blocker', '--wait=true', name='cpu-release.log')
    wait_for(lambda: pod_phase('cpu-waiter') == 'Running')
    snapshot('lab5-scheduling', 'cpu-after-release')
    kubectl('-n', 'lab5-scheduling', 'delete', 'pod', 'cpu-waiter', '--wait=true')
    STATE['completed'].append('cpu-pending-and-release')
    persist()
    apply(sleep_pod('low-priority', f'{block_cpu}m', 'lab5-low'), 'low-priority.yaml')
    wait_for(lambda: pod_phase('low-priority') == 'Running')
    low_before = obj('-n', 'lab5-scheduling', 'get', 'pod', 'low-priority')
    STATE['preemption'] = {'low_pod_uid': low_before['metadata']['uid'], 'low_was_running': True}
    apply(sleep_pod('high-priority', f'{block_cpu}m', 'lab5-high'), 'high-priority.yaml')
    wait_for(lambda: pod_phase('high-priority') == 'Running')
    time.sleep(3)
    snapshot('lab5-scheduling', 'preemption')
    events = obj('-n', 'lab5-scheduling', 'get', 'events')['items']
    evidence = [e for e in events if 'preempt' in (e.get('reason', '') + ' ' + e.get('message', '')).lower()
                and ('low-priority' in e.get('message', '') or
                     e.get('involvedObject', {}).get('uid') == STATE['preemption']['low_pod_uid'])]
    if not evidence:
        raise RuntimeError('High pod is running but preemption event for the low pod was not captured')
    STATE['preemption']['events'] = evidence
    kubectl('-n', 'lab5-scheduling', 'delete', 'pod', 'high-priority', '--wait=true')
    STATE['completed'].append('priority-preemption')
    persist()
    kubectl('apply', '-f', K8S / 'quota.yaml', name='quota-apply.log')
    apply(sleep_pod('quota-first', '600m', namespace='lab5-quota', memory='64Mi'), 'quota-first.yaml')
    wait_for(lambda: pod_phase('quota-first', 'lab5-quota') == 'Running')
    second = sleep_pod('quota-rejected', '600m', namespace='lab5-quota', memory='64Mi')
    quota_path = K8S / 'quota-rejected.yaml'
    quota_path.write_text(json.dumps(second, indent=2), encoding='utf-8')
    rejected = kubectl('apply', '-f', quota_path, check=False, name='quota-rejected.log')
    if rejected.returncode == 0 or 'exceeded quota' not in rejected.stderr.lower():
        raise RuntimeError('Expected admission rejection: exceeded quota')
    STATE['quota'] = {'first_request_mcpu': 600, 'second_request_mcpu': 600, 'hard_mcpu': 1000,
                      'exit_code': rejected.returncode, 'error': rejected.stderr.strip()}
    kubectl('-n', 'lab5-quota', 'describe', 'resourcequota', name='quota-describe.log')
    snapshot('lab5-quota', 'quota')
    STATE['completed'].append('namespace-quota')
    kubectl('-n', 'lab5-quota', 'delete', 'pod', 'quota-first', '--wait=true')
    kubectl('get', 'pods', '-A', '-o', 'wide', name='final-pods.log')
    kubectl('-n', 'lab5', 'logs', 'deployment/rustfs', name='rustfs-final.log')
    STATE['status'] = 'complete'
    STATE['finished_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
    persist()
    print('\nLAB5 COMPLETE. Results and real logs saved. Return to Codex for the PDF.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--csv', type=Path, required=True)
    parser.add_argument('--lab2-input', type=Path, required=True)
    parser.add_argument('--kind', type=Path, required=True)
    args = parser.parse_args()
    for directory in (WORK, LOGS, RESULTS):
        directory.mkdir(parents=True, exist_ok=True)
    try:
        main(args)
    except Exception as exc:
        STATE['status'] = 'failed'
        STATE['error'] = str(exc)
        persist()
        raise
