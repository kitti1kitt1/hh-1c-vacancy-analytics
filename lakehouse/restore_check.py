"""Read the archived SQLite catalog and both Gold versions at the original mount path."""
import argparse
import json
from pathlib import Path
from pyiceberg.catalog.sql import SqlCatalog

p = argparse.ArgumentParser()
p.add_argument('--root', type=Path, default=Path('/lakehouse'))
a = p.parse_args()
catalog = SqlCatalog('lake', uri=f'sqlite:///{a.root}/catalog/catalog.db',
                     warehouse=f'file://{a.root}/warehouse')
silver = catalog.load_table('silver.vacancies')
gold = catalog.load_table('gold.skill_salary')
tag = gold.snapshot_by_name('hw3')
old = gold.scan(snapshot_id=tag.snapshot_id).to_arrow()
current = gold.scan().to_arrow()
assert old.num_rows == current.num_rows
assert tag.snapshot_id != gold.current_snapshot().snapshot_id
assert set(old['min_paid'].to_pylist()) == {30}
assert set(current['min_paid'].to_pylist()) == {10}
result = {'silver_rows': silver.scan().count(), 'gold_rows': current.num_rows,
          'hw3_snapshot_id': tag.snapshot_id, 'current_snapshot_id': gold.current_snapshot().snapshot_id,
          'hw3_visible_medians': old.num_rows - old['median_salary'].null_count,
          'current_visible_medians': current.num_rows - current['median_salary'].null_count,
          'status': 'passed'}
print(json.dumps(result, indent=2))
