from collections import Counter
from hh_analytics.mapreduce import _create_db, _reduce, map_batch
from pathlib import Path
import csv
from hh_analytics.common import schema
CFG = schema()
def fixture_rows():
    with (Path(__file__).parent/'fixture.csv').open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))

def test_memory_counter_merge_matches_sqlite(tmp_path):
    rows = fixture_rows()
    chunks = [map_batch((i, rows[i:i+2], CFG, 10, 0, None))[1]
              for i in range(0, len(rows), 2)]
    db_one = _create_db(tmp_path / "incremental.sqlite")
    db_two = _create_db(tmp_path / "merged.sqlite")
    merged = (Counter(), Counter(), Counter())
    for counters in chunks:
        _reduce(db_one, counters)
        for j in range(3):
            merged[j].update(counters[j])
    _reduce(db_two, merged)
    for k in (1, 2, 3):
        sql = "SELECT skill1, skill2, skill3, n FROM freq WHERE size=? ORDER BY skill1,skill2,skill3"
        assert list(db_one.execute(sql, (k,))) == list(db_two.execute(sql, (k,)))
    db_one.close()
    db_two.close()
