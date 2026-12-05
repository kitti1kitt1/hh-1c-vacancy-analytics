# Лабораторная работа №5: Kubernetes, YARN и Mesos

Воронова Екатерина Алексеевна, J3312, ИСУ 465449.

Проект продолжает [ЛР №3](https://github.com/kitti1kitt1/hh-1c-vacancy-analytics): тот же CSV, фильтр вакансий разработчиков 1С и стек 20. Модули `hh_analytics/common.py`, `hh_analytics/mapreduce.py` перенесены без изменения алгоритма. `worker.py` добавляет запуск в Kubernetes, обработку частей файла и суммирование частот.

## Запуск

Нужны работающий Docker Desktop с Linux containers, kubectl, kind, Python 3.12 с boto3 и python-dotenv. Сценарий использует отдельный кластер `lab5`; исходные файлы прежних работ читает без изменения. Кластер не удаляется автоматически: он остаётся для проверки. При существующем кластере с таким именем сценарий останавливается.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Start-Lab5.ps1
```

Пути к исходному CSV, каталогу объектов ЛР №2 и Python можно изменить параметрами `-Csv`, `-Lab2Input`, `-Python`. Путь к kind задаётся параметром `-Kind`; также поддерживается установленный в PATH kind. На исходном компьютере бинарный файл находится в `work/kind.exe` относительно корня рабочей папки Codex. Он загружен из официального релиза kind v0.33.0 и проверен по опубликованной SHA-256.

```powershell
# Установка kind на другом компьютере, если его нет в PATH:
Invoke-WebRequest https://github.com/kubernetes-sigs/kind/releases/download/v0.33.0/kind-windows-amd64 -OutFile kind.exe
Invoke-WebRequest https://github.com/kubernetes-sigs/kind/releases/download/v0.33.0/kind-windows-amd64.sha256sum -OutFile kind.sha256
Get-FileHash .\kind.exe -Algorithm SHA256
Get-Content .\kind.sha256
# Для прямого запуска можно явно указать путь к kind:
python scripts/run_lab.py --csv D:\path\it_vacancies_2024.csv --lab2-input D:\path\input --kind .\kind.exe
```

`scripts/local_baseline.py` позволяет повторить исходный MapReduce на локальном CSV с заменой только транспорта чтения. Исторические результаты ЛР №3 также сохранены из прежнего S3; файл `baseline/historical-verification.json` содержит контрольные суммы всех трёх таблиц.

## Эксперименты

1. Создание кластера kind, сборка образа, загрузка образа в кластер.
2. RustFS с четырьмя PVC; перенос четырёх объектов ЛР №2 и полного CSV ЛР №3. Проверка SHA-256 полным чтением из нового S3.
3. Профилирование полного расчёта с лимитом 768Mi. Запуск того же приложения с недостаточной памятью; проверка `terminated.reason == OOMKilled`.
4. Подбор предела: `max(128, ceil(1.25 * memory.peak / MiB / 32) * 32)` МиБ; повторный успешный расчёт.
5. Разделение по логическим CSV-записям, Indexed Job на четыре части и отдельный reduce. Сверка всех пар и топ-10 с ЛР №3.
6. Pending / Insufficient cpu при исчерпании CPU requests и Running после освобождения заявки.
7. Вытеснение уже работающего Pod приоритетом 10 новым Pod приоритета 1000; проверка события для UID жертвы.
8. Отказ создания второго Pod: 600m + 600m превышают requests.cpu=1 в отдельном namespace.

При любой неподтверждённой проверке сценарий останавливается и записывает `status: failed`. Итоговый PDF строится только при `status: complete`. Это исключает представление ожидаемого поведения как результата опыта.

## Артефакты

- `Dockerfile`, `requirements.txt`, `worker.py`, `hh_analytics/`, `schema.json` — программа.
- `k8s/` — статические и фактически применённые манифесты (JSON является допустимым YAML).
- `logs/` — исходные журналы команд, состояния Pod, describe и события.
- `results/run.json` — итоговые измерения и результаты проверок.
- `results/parallel/top10.csv` — итоговые топ-10 пар.
- `baseline/` — контрольный пересчёт и сохранённые результаты прошлой работы.
- `scripts/build_report.py` — генерация PDF (нужен ReportLab и шрифты Arial/Consolas Windows).

В `logs/*json.log` первая строка содержит команду, последняя — код выхода; между ними сохранён JSON Kubernetes. Точный `imageID` RustFS записан в `results/run.json`, образ расчёта — в `logs/image-inspect.json.log`.

Большой исходный CSV и секреты не публикуются. Новые ключи S3 хранятся только в Kubernetes Secret. Четыре PVC находятся на одном компьютере и не обеспечивают независимые физические домены отказа.
