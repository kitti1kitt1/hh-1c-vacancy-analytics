"""Re-run the unchanged Lab 3 MapReduce against the original local CSV."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hh_analytics import mapreduce as mr


class LocalBody:
    def __init__(self, path):
        self.stream = path.open('rb')

    def iter_chunks(self, chunk_size):
        while chunk := self.stream.read(chunk_size):
            yield chunk

    def close(self):
        self.stream.close()


class LocalSource:
    def __init__(self, path):
        self.path = path

    def head_object(self, **kwargs):
        return {'ContentLength': self.path.stat().st_size}

    def get_object(self, **kwargs):
        return {'Body': LocalBody(self.path)}


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('csv', type=Path)
    a = p.parse_args()
    source = LocalSource(a.csv)
    mr.client = lambda: source
    mr.settings = lambda: {'bucket': 'local-baseline', 'key': a.csv.name}
    stats = mr.run_mapreduce(ROOT / 'baseline', 20, 250, 2, 1024 * 1024)
    print(json.dumps(stats, ensure_ascii=False, indent=2), flush=True)
