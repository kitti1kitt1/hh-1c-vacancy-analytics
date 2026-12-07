"""Export only the two layers requested for hand-in; retain both Gold snapshots."""
import json
import shutil
import sqlite3
import tarfile
from pathlib import Path

root=Path('/lakehouse')
export=root/'export'
(export/'catalog').mkdir(parents=True,exist_ok=True)
with sqlite3.connect(root/'catalog/catalog.db') as source, sqlite3.connect(export/'catalog/catalog.db') as target:
    source.backup(target)
    # This is an independent exported catalog. Bronze is intentionally not exported;
    # its original catalog/table remain intact in the running lakehouse.
    target.execute("DELETE FROM iceberg_tables WHERE table_namespace='bronze'")
    target.execute("DELETE FROM iceberg_namespace_properties WHERE namespace='bronze'")
    target.commit()
    target.execute('PRAGMA wal_checkpoint(TRUNCATE)')
for layer in ('silver','gold'):
    shutil.copytree(root/'warehouse'/layer,export/'warehouse'/layer,dirs_exist_ok=True)
with tarfile.open(root/'lakehouse_tables.tar.gz','w:gz') as archive:
    for item in (export/'catalog',export/'warehouse'):
        archive.add(item,arcname=item.name)
with tarfile.open(root/'lakehouse_tables.tar.gz') as archive:
    names=archive.getnames()
assert any(n.endswith('.metadata.json') for n in names)
assert any(n.endswith('.avro') for n in names)
assert any(n.endswith('.parquet') for n in names)
print(json.dumps({'archive_bytes':(root/'lakehouse_tables.tar.gz').stat().st_size,'members':len(names),
                  'layers':['silver','gold']},indent=2))
