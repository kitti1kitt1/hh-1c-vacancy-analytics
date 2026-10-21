# ДЗ RustFS + MapReduce + DuckDB — вариант №8 (разработчик 1С)

**Статус:** учебный проект и тестовый каркас. Реальный CSV `it_vacancies_2024.csv` не входит в архив. Столбцы в `schema.json` обновлены по реальному выводу `inspect`: `role`, `name`, `key_skills`, `area`, `salary_from`, `salary_to`, `currency`. **Условие отбора** из роли и названия вакансии нужно дополнительно сверить с определением сегмента из задания преподавателя. Нельзя публиковать как фактические результаты, пока не выполнены все команды ниже и проверки не показали `matched: true`.

**Что реализовано:** RustFS (Compose), multipart upload, `head_object` / S3 Range GET, собственный потоковый MapReduce из RustFS с параллельными мапперами и SQLite reduce, восстановление после сбоя, DuckDB SQL непосредственно по S3 CSV, посрочная сверка всех результатов, медианные зарплаты пар/троек, топ 3 регионов, профилирование трёх запусков времени+RSS, генерация PDF после заполнения реальными результатами.

## 0. Предварительные требования

- Docker Desktop, Python 3.11+, 15–20 ГБ свободного диска при полном расчёте; RAM 8+ ГБ, лучше 16 ГБ.
- Доступ к интернету для установки Python-пакетов и DuckDB `httpfs` (при первом запуске).
- Вы работаете в терминале из корня проекта (рядом с `docker-compose.yml`).
- На некоторых ПК для больших комбинаций придётся уменьшить `--workers`, `--threads`, `--stack`.

### macOS / Linux

```bash
cd /путь/к/hh_1c_hw
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

### Windows PowerShell

```powershell
cd C:\путь\к\hh_1c_hw
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Если PowerShell блокирует активацию, используйте `Set-ExecutionPolicy -Scope Process Bypass`, затем повторите её. Или используйте `.venv\Scripts\python.exe -m ...` без активации.

## 1. Настройка RustFS

Откройте `.env`, подставьте придуманные **лично вами** ключи в `RUSTFS_ACCESS_KEY` и `RUSTFS_SECRET_KEY`, сохранив адрес `http://127.0.0.1:9000`. Не публикуйте файл `.env` на GitHub! Он включён в `.gitignore`.

```bash
docker compose up -d
docker compose ps
docker compose logs rustfs --tail 30
```

- S3 API: http://127.0.0.1:9000
- Консоль: http://127.0.0.1:9001
- Логин/пароль консоли: ключи из `.env`.

Сделайте первый скриншот панели RustFS и сохраните в `docs/screenshots/01_rustfs.png`.

Если 9000 или 9001 заняты: можно поменять внешний порт в `docker-compose.yml`, но обязательно соответствующе поправьте `.env` для SDK и DuckDB. Если RustFS уже работает из ДЗ-2, используйте свою существующую инфраструктуру и не запускайте вторую копию.

## 2. ИНСПЕКЦИЯ CSV — обязательный шаг для правильного варианта

Расположите файл **непосредственно в корне проекта** (только локально), например:

```text
hh_1c_hw/
  it_vacancies_2024.csv    # НЕ публиковать в GitHub
  schema.json
  docker-compose.yml
  hh_analytics/
```

Выполните:

```bash
python -m hh_analytics.cli inspect it_vacancies_2024.csv --rows 3
```

Программа покажет список фактических столбцов, первые 3 записи и наиболее вероятный CSV-разделитель. Если обнаруженный разделитель не `,`, повторите с `--delimiter ";"` (или нужным символом). **Не подменяйте имена столбцов значениями из примера.**

Отредактируйте `schema.json`:
- `columns.role`: `role` — профессиональная роль `Программист, разработчик`;
- `columns.title`: `name` — название вакансии; по нему обнаруживаем 1С/1C, исключая 1С-Битрикс;
- `columns.skills`: колонка навыков;
- `columns.region`: регион;
- `columns.salary_from`, `.salary_to`, `.salary_currency`: поля зарплаты;
- `delimiter`: разделитель столбцов всего CSV, обычно `,` или `;`;
- `skills_format`: если навыки строкой `1С;SQL;Git`, используйте `delimited`, и `skills_separator`: `;`;
- `skills_format` может быть `json_array` или `python_list`, но **SQL-парсер пока работает только с `delimited`** — если массивы, нужно адаптировать `duck.py`, а не запускать неподходящий SQL;
- `role_match`: `contains` для строк-списков ролей, `exact` для точного названия одной роли.

> Не запускайте полноценный анализ, пока не убедитесь, что формат и столбцы действительно соответствуют `schema.json`. Для варианта 1С проверяется **И роль разработчика, И упоминание 1С в названии**.

Проверьте выборку на реальном файле (без RustFS):

```bash
python -m hh_analytics.cli preview it_vacancies_2024.csv --limit 100000 --samples 6
```

Опция `--limit 100000` делает предварительный просмотр **первых** 100 000 записей, а не итоговые числа. Для просмотра всех строк `--limit 0` (это занимает больше времени).

## 3. Загрузка в RustFS и её доказательство

```bash
python -m hh_analytics.cli upload it_vacancies_2024.csv
python -m hh_analytics.cli prove
```

Объект окажется в `s3://hh-lake/raw/it_vacancies_2024.csv`. Команда выведет размер файла, совпадение байт до/после загрузки, S3 ETag и результат частичного запроса `Range`.

В консоли RustFS зайдите в `Buckets` → `hh-lake` → `raw/`, проверьте объект и снимите `docs/screenshots/02_bucket.png`. Не путайте ETag multipart-файла с MD5 всего файла.

## 4. Юнит-тесты и отказ маппера

```bash
python -m pytest -q
python -m hh_analytics.cli mapreduce --stack 5 --workers 2 --simulate-failure 1
```

В логах должно появиться `MAPPER FAILED ... retrying` и далее успешные результаты. Скриншот → `docs/screenshots/03_mapper_recovery.png`.

## 5. MapReduce: три размера стека навыков

```bash
python -m hh_analytics.cli mapreduce --stack 5 --workers 2 --batch-rows 250
python -m hh_analytics.cli mapreduce --stack 10 --workers 2 --batch-rows 250
python -m hh_analytics.cli mapreduce --stack 20 --workers 2 --batch-rows 250
```

Здесь стек 5 означает максимум 5 **уникальных** навыков на вакансию, после сортировки; 10 и 20 соответственно. Это отдельный эксперимент по росту числа комбинаций. Одна вакансия с `m` навыками вносит:

- `m` одиночных появлений;
- `m(m-1)/2` появлений пар;
- `m(m-1)(m-2)/6` появлений троек.

**ВАЖНО:** чтобы не терять навыки в реальных аналитических выводах, отдельно запустите полный неограниченный расчёт:

```bash
python -m hh_analytics.cli mapreduce --stack 0 --workers 2 --batch-rows 250
```

Списки результатов: `results/mapreduce/stack_5/skills_1.csv`, `skills_2.csv`, `skills_3.csv` и аналогично для `stack_10`, `stack_20`, `stack_all`. Скрипт также загружает каждую группу в `hh-lake/results/mapreduce/stack_{N}/`.

MapReduce получает **исходные байты CSV из S3**, не читает скачанный локальный CSV. Из него получается ограниченная очередь чанков строк, они распределяются по `ProcessPoolExecutor`, мапперы возвращают словари-счётчики; редьюсер сливает их в SQLite на диске и выгружает отсортированные CSV. Упавший маппер перезапускается до 2 раз.

## 6. DuckDB: независимый SQL к тому же объекту S3

```bash
python -m hh_analytics.cli duckdb --stack 5 --memory 2GB --threads 4
python -m hh_analytics.cli duckdb --stack 10 --memory 2GB --threads 4
python -m hh_analytics.cli duckdb --stack 20 --memory 2GB --threads 4
python -m hh_analytics.cli duckdb --stack 0 --memory 2GB --threads 4
```

SQL написан в `hh_analytics/duck.py`. Отбор варианта выполняется **в SQL**, исходный файл читается из `s3://hh-lake/...` посредством DuckDB `httpfs`. В результате получаются те же `skills_1.csv`, `skills_2.csv`, `skills_3.csv` и `summary.json`.

## 7. Автоматическая верификация

```bash
python -m hh_analytics.cli verify --stack 5
python -m hh_analytics.cli verify --stack 10
python -m hh_analytics.cli verify --stack 20
python -m hh_analytics.cli verify --stack 0
```

Нужно получить `"matched": true` на **всех четырёх** запусках. Фактическая проверка сравнивает весь отсортированный поток строк CSV, включая частоты, а также контрольные суммарные числа. В отчёт вставьте скриншот `docs/screenshots/04_verification.png`. Если есть разница — остановитесь, проверьте `schema.json`, формат пустых навыков, роль и нормализацию. Нельзя сдавать несовпадения как успешную проверку.

## 8. Зарплаты и три региона

```bash
python -m hh_analytics.cli analyze --memory 2GB --threads 4
```

Результаты (также сохраняются в RustFS):

- `results/analysis/salary_pairs_increase.csv` / `_decrease.csv`;
- `results/analysis/salary_triples_increase.csv` / `_decrease.csv`;
- `results/analysis/regions_summary.csv`;
- `results/analysis/regions_top_skills.csv`;
- `results/analysis/regions_top_pairs.csv`;
- `results/analysis/regions_top_triples.csv`.

Методика: зарплата в RUB вычисляется как среднее границ вилки, а при наличии только одной границы используется она. Без суммы/валюты RUB вакансия исключается из медианы. Для пары/тройки базовый одиночный навык — **самый частый** среди навыков сочетания на записях с известными рублёвыми зарплатами. Ведётся сравнение `median(combo) – median(base_skill)`. Порог сочетания — 20 наблюдений (можно увеличить для надёжности).

Три региона выбираются по наибольшему количеству **реальных вакансий варианта**. Включены общая численность, число вакансий с зарплатой, медианная рублёвая зарплата, число навыков, топ навыков, пар, троек. При защите дайте минимум 3 наблюдения по реальным числам, и отдельно оговорите, что связь зарплаты и навыков **не доказывает причинность**.

## 9. Строгое профилирование: по 3 попытки

**Это наиболее ресурсоёмкий этап.** Перед ним убедитесь в корректности маленьких прогонов и сверок.

```bash
python -m hh_analytics.cli benchmark --stacks 5,10,20 --trials 3 --workers 2 --batch-rows 250 --threads 4 --memory 2GB
```

Будет 3 размера × 2 подхода × 3 повтора = **18 отдельных запусков**. В `results/benchmark.csv` появляются время в секундах, наблюдаемый пик суммарного RSS всех дочерних процессов (МиБ), статус завершения и имя текстового лога. В PDF выводятся медианы и диапазоны. Скриншот таблицы → `docs/screenshots/05_benchmark.png`.

Для отдельного бонусного опыта выполните:

```bash
python -m hh_analytics.cli optimize --stack 10 --before-workers 1 --after-workers 2 --trials 3
```

Он сохранит `results/optimization.csv` и исходные логи (по три запуска для каждой конфигурации). Разные размеры стека сравнивать как «до/после» **нельзя**: необходимо использовать одни и те же данные и один стек. **Не заявляйте ускорение, если фактических улучшений не оказалось.** Добавление воркеров может увеличить память и даже замедлить вычисление.

## 10. Отчёт PDF и скриншоты

После окончания команд и сверки скопируйте в `docs/screenshots`:

- `01_rustfs.png` — запущенный сервис;
- `02_bucket.png` — объект в `hh-lake`;
- `03_mapper_recovery.png` — восстановление после отказа;
- `04_verification.png` — `matched: true`;
- `05_benchmark.png` — минимум три запуска, время, память;
- дополнительные скриншоты региональных и зарплатных таблиц по желанию.

Создание PDF **только из существующих чисел:**

```bash
python -m hh_analytics.cli report
```

Получите `results/report.pdf`. Генератор не создаст отчёт, если нет хотя бы трёх попыток профилирования или отсутствует совпадение результатов. Проверьте PDF глазами и дополните собственными выводами, что именно обнаружили в данных (действительно ли выбраны навыки, меняющие медиану; чем отличаются регионы).

## 11. GitHub

```bash
git init
git add .
git status   # ПРОВЕРЬТЕ, ЧТО НЕТ .env И ФАЙЛА 808 МБ!
git commit -m "Variant 8: RustFS MapReduce DuckDB analytics"
git branch -M main
git remote add origin https://github.com/ВАШ_ЛОГИН/ВАШ_РЕПОЗИТОРИЙ.git
git push -u origin main
```

По умолчанию `results/` игнорируется в Git. **Для сдачи** скопируйте PDF в папку `docs/` и добавьте только PDF и небольшие конечные таблицы (не исходный датасет). Например: `cp results/report.pdf docs/report.pdf` на macOS/Linux или `Copy-Item results/report.pdf docs/report.pdf` на Windows, затем `git add docs/report.pdf docs/screenshots/` и коммит.

Дополнительная проверка: `git status`, скриншот структуры ветки GitHub. В отчёте желательно указать commit hash и адрес репозитория.

## Важные ограничения этого шаблона

1. Реальное имя профессиональной роли, названия столбцов и формат навыков неизвестны до чтения настоящего CSV. **Без их проверки никаких настоящих расчётов выполнять нельзя.**
2. SQL-парсер для JSON-списков навыков нужно адаптировать до реальной схемы CSV; это предусмотренное ограничение шаблона, а не повод подгонять цифры.
3. Стек 5/10/20 задан как максимальное число учитываемых навыков в вакансии. Сверьте с трактовкой «размера стека» из методички преподавателя, если она указана отдельно.
4. Подсчёт зарплат по середине вилки — выбранная методика; она должна быть явно описана в отчёте.
5. Это локальная параллельная MapReduce-имитация с несколькими процессами, **а не кластер Apache Hadoop**. Скрывать это в отчёте не нужно.
6. Схема и некоторые особенности SQL DuckDB ещё не проверены на настоящем 808-МБ файле и живом RustFS; предварительно тестированы только Python-модули на маленьких искусственных данных.
