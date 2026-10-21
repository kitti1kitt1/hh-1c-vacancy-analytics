"""Общие настройки, подключение S3, нормализация вакансий."""
from __future__ import annotations
import ast
import codecs
import csv
import io
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator
import boto3
from botocore.config import Config as BotoConfig
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


def settings() -> dict:
    load_dotenv(ROOT / '.env')
    return {
        'endpoint': os.getenv('RUSTFS_ENDPOINT', 'http://127.0.0.1:9000'),
        'access': os.getenv('RUSTFS_ACCESS_KEY', ''),
        'secret': os.getenv('RUSTFS_SECRET_KEY', ''),
        'bucket': os.getenv('RUSTFS_BUCKET', 'hh-lake'),
        'key': os.getenv('RUSTFS_OBJECT', 'raw/it_vacancies_2024.csv'),
        'region': os.getenv('AWS_DEFAULT_REGION', 'us-east-1'),
    }


def schema() -> dict:
    return json.loads((ROOT / 'schema.json').read_text(encoding='utf-8'))


def client():
    s = settings()
    if not s['access'] or not s['secret']:
        raise ValueError('Заполните RUSTFS_ACCESS_KEY и RUSTFS_SECRET_KEY в .env')
    return boto3.client('s3', endpoint_url=s['endpoint'], region_name=s['region'],
                        aws_access_key_id=s['access'], aws_secret_access_key=s['secret'],
                        config=BotoConfig(s3={'addressing_style': 'path'},
                                          retries={'max_attempts': 4, 'mode': 'standard'}))


def iter_decoded_lines(chunks: Iterator[bytes], encoding='utf-8-sig') -> Iterator[str]:
    """Превращает S3-чанки в строки, не портя UTF-8 и многострочные CSV-поля.

    Разделение на строки происходит ПОСЛЕ инкрементального декодирования.
    csv.DictReader сам объединяет физические строки одного CSV-поля в кавычках.
    """
    decoder = codecs.getincrementaldecoder(encoding)()
    remaining = ''
    for chunk in chunks:
        remaining += decoder.decode(chunk)
        while '\n' in remaining:
            line, remaining = remaining.split('\n', 1)
            yield line + '\n'
    remaining += decoder.decode(b'', final=True)
    if remaining:
        yield remaining


def csv_rows_from_s3(s3, bucket: str, key: str, cfg: dict,
                     byte_chunk: int = 1024 * 1024):
    """Потоковое чтение сырого CSV непосредственно из RustFS.

    Никакого скачивания всего файла на локальный диск и read() без лимита.
    """
    result = s3.get_object(Bucket=bucket, Key=key)
    body = result['Body']
    try:
        lines = iter_decoded_lines(body.iter_chunks(chunk_size=byte_chunk))
        reader = csv.DictReader(lines, delimiter=cfg['delimiter'])
        expected = [cfg['columns'][x] for x in ('role', 'skills')]
        missing = [v for v in expected if v not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f'В CSV нет колонок {missing}. Фактические: {reader.fieldnames}. Измените schema.json.')
        for row in reader:
            yield row
    finally:
        body.close()


def is_variant(row: dict, cfg: dict) -> bool:
    """Вакансии программиста 1С: роль разработчика И 1С в заголовке.

    Название проверяем отдельно, чтобы не взять аналитиков и консультантов
    с 1С в должности. Исключаем 1С-Битрикс (другая технология).
    """
    raw = str(row.get(cfg['columns']['role']) or '').strip().lower()
    target = cfg['role_value'].strip().lower()
    role_ok = (raw == target) if cfg.get('role_match', 'contains') == 'exact' else (target in raw)
    if not role_ok:
        return False
    if not cfg.get('title_1c_pattern'):
        return True
    title = str(row.get(cfg['columns']['title']) or '').lower()
    if not re.search(cfg['title_1c_pattern'], title):
        return False
    exclude = cfg.get('title_exclude_pattern')
    return not (exclude and re.search(exclude, title))


def _skill_text(item):
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return str(item.get('name') or item.get('skill') or item.get('key_skill') or '')
    return ''


def skills_from_raw(raw, cfg: dict, stack_size=0) -> list[str]:
    """Один навык учитывается не больше одного раза на вакансию."""
    if raw is None:
        return []
    value = str(raw).strip()
    if not value or value.lower() in ('nan', 'null', 'none', '[]'):
        return []
    fmt = cfg['skills_format']
    if fmt == 'delimited':
        values = value.split(cfg['skills_separator'])
    elif fmt == 'json_array':
        decoded = json.loads(value)
        if not isinstance(decoded, list):
            raise ValueError('Ожидался JSON-массив навыков')
        values = [_skill_text(x) for x in decoded]
    elif fmt == 'python_list':
        decoded = ast.literal_eval(value)
        if not isinstance(decoded, list):
            raise ValueError('Ожидался Python-список навыков')
        values = [_skill_text(x) for x in decoded]
    else:
        raise ValueError('skills_format: delimited, json_array, python_list')
    unique = sorted({str(v).strip().lower() for v in values if str(v).strip()})
    return unique[:stack_size] if stack_size > 0 else unique


def get_skills(row: dict, cfg: dict, stack_size=0) -> list[str]:
    return skills_from_raw(row.get(cfg['columns']['skills']), cfg, stack_size)


def salary_rub(row: dict, cfg: dict):
    """Только известные зарплаты в RUB; две границы -> середина вилки."""
    c = cfg['columns']
    if c.get('salary_currency'):
        cur = str(row.get(c['salary_currency']) or '').strip().lower()
        if cur not in {x.lower() for x in cfg['currency_values_rub']}:
            return None
    def num(col):
        if not col:
            return None
        x = str(row.get(col) or '').replace(' ', '').replace('\u00a0', '').strip()
        if not x:
            return None
        try:
            return float(x)
        except ValueError:
            return None
    a, b = num(c.get('salary_from')), num(c.get('salary_to'))
    if a is None and b is None:
        return None
    return (a + b) / 2 if a is not None and b is not None else (a if b is None else b)


def write_csv_rows(path: Path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(columns)
        w.writerows(rows)
