"""Reconstruct the segment from the supplied CSV using the inferred Lab 6 filter."""
import csv, re, sys, hashlib
from pathlib import Path
import pandas as pd
csv.field_size_limit(2**30)
src=Path(sys.argv[1])
role="Программист, разработчик"
one_c=re.compile(r"1\s*[сc]",re.I)
bitrix=re.compile(r"1\s*[сc][\W_]*битрикс|битрикс[\W_]*1\s*[сc]",re.I)
rows=[]
with src.open(encoding="utf-8-sig",newline="") as f:
    for r in csv.DictReader(f):
        if r["role"].strip()==role and one_c.search(r["name"]) and not bitrix.search(r["name"]):
            rows.append({k:r[k] for k in ("vacancy_id","published_at","name","description")})
d=pd.DataFrame(rows)
d["vacancy_id"]=d.vacancy_id.astype("int64")
d["published_at"]=pd.to_datetime(d.published_at).dt.date
assert d.vacancy_id.is_unique
d.to_parquet(Path(__file__).parent/"data/silver.parquet",index=False,compression="zstd")
print("Строк Silver",len(d))
