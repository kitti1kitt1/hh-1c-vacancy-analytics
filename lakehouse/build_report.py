"""Render the verified results as a Russian PDF using the local Windows fonts."""
import csv
import json
import textwrap
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, PageBreak, Preformatted

ROOT=Path(__file__).resolve().parent
R=ROOT/'results'
S=json.loads((R/'run.json').read_text(encoding='utf-8'))
assert S['status']=='complete'
for n,f in [('A','arial.ttf'),('AB','arialbd.ttf'),('M','consola.ttf')]:
    pdfmetrics.registerFont(TTFont(n,'C:/Windows/Fonts/'+f))
pdfmetrics.registerFontFamily('A',normal='A',bold='AB',italic='A',boldItalic='AB')
blue=colors.HexColor('#163C56');light=colors.HexColor('#EEF4F8')
body=ParagraphStyle('b',fontName='A',fontSize=10.1,leading=14.1,spaceAfter=8)
small=ParagraphStyle('s',parent=body,fontSize=8.5,leading=11.2,spaceAfter=6)
cell=ParagraphStyle('c',parent=body,fontSize=8.5,leading=11.3,spaceAfter=0)
head=ParagraphStyle('h',fontName='AB',fontSize=17,leading=21,textColor=blue,spaceAfter=15)
subhead=ParagraphStyle('sh',fontName='AB',fontSize=11.5,leading=15,textColor=blue,spaceBefore=9,spaceAfter=8)
title=ParagraphStyle('t',fontName='AB',fontSize=25,leading=31,textColor=blue,alignment=1,spaceAfter=24)
center=ParagraphStyle('center',parent=body,alignment=1)
mono=ParagraphStyle('m',fontName='M',fontSize=7.8,leading=10.4,spaceAfter=10)
story=[]
def p(t,style=body):return Paragraph(t,style)
def add(t,style=body):story.append(p(t,style))
def page(t):story.extend([PageBreak(),p(t,head)])
def sub(t):add(t,subhead)
def table(data,widths):
    t=Table([[p(escape(str(v)).replace('\n','<br/>'),cell) for v in row] for row in data],colWidths=widths,repeatRows=1)
    t.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),light),
        ('LINEBELOW',(0,0),(-1,-1),.35,colors.HexColor('#D6E1E7')),
        ('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),
        ('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]))
    story.extend([t,Spacer(1,9)])
def code(t):
    lines=[]
    for line in t.splitlines():lines.extend(textwrap.wrap(line,90,replace_whitespace=False,drop_whitespace=False) or [''])
    story.append(Preformatted('\n'.join(lines),mono))
def read(name):return json.loads((R/(name+'.json')).read_text(encoding='utf-8'))
def num(n):return f'{n:,}'.replace(',',' ')
def rub(v):return '-' if v is None else f'{float(v):,.2f}'.replace(',',' ').replace('.',',')
def footer(c,d):
    c.saveState();c.setFont('A',8);c.setFillColor(colors.HexColor('#52616D'))
    c.drawString(48,27,'Воронова Е. А. | Пакетная обработка: Iceberg и PySpark')
    c.drawRightString(A4[0]-48,27,str(d.page));c.restoreState()

story.append(Spacer(1,60));add('Дисциплина «Инженерия данных»',center);story.append(Spacer(1,55))
add('ОТЧЁТ<br/>по домашней работе',title)
add('Пакетная обработка больших данных.<br/>Data Lakehouse на Apache Iceberg и PySpark',center)
story.append(Spacer(1,60));add('Выполнила: <b>Воронова Екатерина Алексеевна</b><br/>Группа: <b>J3312</b><br/>ИСУ: <b>465449</b>',center)
story.append(Spacer(1,55));sub('Цель')
add('Перенести расчёт медианных зарплат отдельных навыков, пар и троек для сегмента разработчиков 1С '
    'в PySpark; построить слои Bronze, Silver и Gold в Iceberg, проверить данные и результаты, '
    'сохранить и прочитать версии витрины по метке.')
add('Выбранное усложнение: прямые запросы и перезапись Iceberg-таблицы из Spark SQL через общий '
    'SQLite-каталог. Все числовые результаты получены на локальном стенде 07.12.2026.',small)
add('2026',center)

page('1. Архитектура и исходный вариант')
add('Использован собственный CSV из ДЗ №3: it_vacancies_2024.csv, 847 619 384 байта. '
    'Контрольная сумма совпала с исходным файлом и объектом из предыдущей работы:')
code(S['source_sha256'])
table([['Узел архитектуры','Реализация'],['Bronze','bronze.vacancies: 229 388 строк, 23 строковые колонки'],
    ['Silver','silver.vacancies: свой сегмент, типы, навыки, зарплата net; month(published_at)'],
    ['Gold','gold.skill_salary: стеки 1/2/3, число вакансий, число известных зарплат, точная медиана'],
    ['Каталог','SQLite catalog/catalog.db; PyIceberg SqlCatalog и Spark JdbcCatalog, имя lake'],
    ['Хранилище','Локальная файловая система /lakehouse/warehouse; файлы Parquet, manifests и metadata.json'],
    ['Вычисления','PySpark '+S['versions']['spark']+', local[2], Java 17'],
    ['Iceberg','PyIceberg '+S['versions']['pyiceberg']+'; Java runtime '+S['versions']['iceberg_java']],
    ['Среда запуска','Linux Pod lakehouse-runner в ранее развёрнутом на компьютере kind-кластере']], [140,359])
add('Сегмент сохранён из schema.json ДЗ №3: точная роль «Программист, разработчик», '
    'упоминание 1С/1C в названии, исключение 1С-Битрикс. Поле variant в исходном schema.json равно 8; '
    'сам номер не участвует в предикате отбора. Все преобразования сегмента, типов, навыков, '
    'зарплат и сочетаний выполняются в PySpark.')
add('Kubernetes используется как Linux-среда на том же компьютере. Spark работает локально '
    'двумя потоками; распределённые Spark executors между узлами в этой работе не развёртывались.',small)

page('2. Bronze и очищенный слой Silver')
sub('Bronze')
add('CSV читается потоково через PyArrow, включая многострочные поля в кавычках. Каждой исходной '
    'колонке принудительно задан string; пустые строки на этом слое сохранены. Порции записаны '
    'через PyIceberg append в таблицу формата Iceberg v2 с Parquet/Zstandard. '
    'Созданы реальные метаданные Iceberg, Avro manifests и записи каталога, а не только папка Parquet.')
table([['Проверка Bronze','Результат'],['Число записей',S['bronze']['rows']],['Колонок, все string',S['bronze']['columns']],
       ['Файлов данных в текущем снимке',S['table_files']['bronze.vacancies']],
       ['Текущий snapshot_id',S['bronze']['snapshot_id']]], [300,199])
sub('Silver')
add('Из Bronze напрямую через Iceberg-коннектор Spark отобрано 21 089 вакансий разработчиков 1С. '
    'vacancy_id и employer_id преобразованы в long, даты публикации и снимка - в date, '
    'границы зарплаты - в double, gross - в boolean. Навыки превращены в array&lt;string&gt;: '
    'удалены внешние пробелы, приведён нижний регистр, удалены повторы, выполнена сортировка.')
add('Сохранён полный список навыков, максимум 30 на вакансию. Для сопоставления с частотными '
    'файлами ДЗ №3 отдельно выполнен совместимый режим с первыми 20 навыками после сортировки. '
    '7 532 вакансии имеют пустой список навыков: они сохраняются в Silver, но не порождают сочетаний.')
code('bronze = spark.table("lake.bronze.vacancies")\n'
     'skills = array_sort(array_distinct(transform(split(key_skills, ";"), ...)))\n'
     'silver partition spec: month(published_at)')

page('3. Проверки качества и зарплата net')
add('Каждая проверка описана комментарием в pipeline.py. Ошибки идентификации и дат направляют '
    'запись в карантин; проблемы зарплаты делают только salary_net пустой. Вакансия остаётся '
    'в подсчёте навыков, чтобы не смешивать частоту навыка с наличием зарплаты.')
q=S['quality']
table([['Проверка','Какая аномалия выявляется','Строк'],
    ['Обязательные поля','Отсутствие ID, названия или роли',q['required_fields']],
    ['Разбор даты','Нельзя определить месяц публикации',q['publication_parse']],
    ['Дата не из будущего','published_at > 07.12.2026',q['publication_future']],
    ['Числовая зарплата','Непустое значение не преобразуется в число',q['salary_parse']],
    ['Порядок границ','salary_from > salary_to',q['salary_inverted']],
    ['Рубли','Зарплата в другой валюте без курса',q['non_rub_salary']],
    ['Признак gross','Рублёвая зарплата есть, gross неизвестен',q['gross_unknown']],
    ['Диапазон net','Итог вне 10 000-2 000 000 рублей',q['salary_net_range']],
    ['Инварианты навыков','Пустые, неочищенные или повторные элементы',q['skills_normalization']],
    ['Уникальность ID','Повтор вакансии умножил бы частоты стеков',q['duplicate_ids']]], [112,326,61])
sub('Как получена зарплата «на руки»')
add('При двух границах берётся середина вилки, при одной - эта граница. Для gross=false сумма '
    'сохраняется. Для gross=true применяется модель постоянной месячной зарплаты S за весь год '
    'и шкала для 2023-2024 годов: 13% до 5 млн рублей годового дохода, 15% с превышения [5].')
code('A = 12 * S\nTax = 0.13 * min(A, 5 000 000) + 0.15 * max(A - 5 000 000, 0)\nNet = (A - Tax) / 12')
add('Предполагаются налоговое резидентство, отсутствие вычетов и иных доходов. Это аналитическая '
    'оценка, поскольку фактическая годовая налоговая база человека в вакансии отсутствует. '
    'При неизвестном gross сумма net не угадывается. Другая валюта не выдаётся за рубли.',small)

page('4. Партиции Silver и итог очистки')
add('Silver записан в Iceberg через PyIceberg. MonthTransform применён к типизированной '
    'дате published_at; это скрытое партиционирование Iceberg, а не просто текстовое имя папки [1].')
table([['Месяц','Вакансий','С net-зарплатой'],*[[r['month'],num(r['vacancies']),num(r['paid'])] for r in read('silver_months')]], [190,150,159])
table([['Показатель','Значение'],['После фильтра варианта',num(S['selected_before_dq'])],
    ['Исключено целиком',q['quarantined_records']],['В Silver',num(S['silver']['rows'])],
    ['Известная net-зарплата',num(S['silver_salary']['paid'])],
    ['Медиана исходных RUB, как в ДЗ №3',rub(S['silver_salary']['median_hw3'])],
    ['Медиана net после проверок',rub(S['silver_salary']['median_net'])]], [330,169])
code(S['silver']['spec'])
add('Количество и содержимое физических партиций сохранены в results/silver_partitions.json; '
    'их чтение выполнено SQL-запросом к lake.silver.vacancies.partitions.',small)

for k,kind in [(1,'Отдельные навыки'),(2,'Пары навыков'),(3,'Тройки навыков')]:
    page(f'{4+k}. Gold. {kind}')
    if k==1:
        add('Сочетания строятся средствами Spark SQL: posexplode даёт позиции отсортированных навыков, '
            'self join с pos1 &lt; pos2 и pos2 &lt; pos3 формирует уникальные пары и тройки. '
            'Python itertools и расчёт стеков на драйвере не применяются.')
        add('Для каждого ключа рассчитаны vacancy_count (все вакансии), paid_count (непустая net-зарплата) '
            'и точная median, а не percentile_approx [3]. При paid_count &lt; 30 медиана первой версии '
            'равна NULL. Наличие вакансий и наличие зарплат учитываются отдельно.')
    else:
        add('Топ-10 упорядочен по vacancy_count по убыванию, затем по названиям навыков. '
            'Показана версия hw3 с минимальной поддержкой медианы 30 известных зарплат. '
            'Одна вакансия даёт не более одного вхождения конкретного сочетания.')
    values=read(f'top10_{k}_hw3')
    table([['№','Сочетание навыков','Вакансий','С зарплатой','Медиана net, ₽'],*[
        [i,' + '.join(r[x] for x in ('skill_1','skill_2','skill_3') if r[x]),num(r['vacancy_count']),num(r['paid_count']),rub(r['median_salary'])]
        for i,r in enumerate(values,1)]], [26,250,70,70,83])
    group=next(r for r in S['groups'] if r['stack_size']==k)
    add(f'Всего уникальных сочетаний размера {k}: <b>{num(group["groups"])}</b>; '
        f'сумма вхождений: <b>{num(group["occurrences"])}</b>.')

page('8. Сверка с домашней работой №3')
add('Сверка разделена на два проверяемых этапа: воспроизведение прежних правил и сравнение '
    'с новой бизнес-логикой. Использованы сохранённые результаты собственной ЛР №3 из S3 '
    'и её локальные таблицы анализа зарплат.')
table([['Размер стека','Групп ДЗ №3, cap=20','Несовпадений'],*[
    [r['stack_size'],num(r['reference_groups']),r['mismatches']] for r in S['hw3_frequency_verification']]], [100,270,129])
add('В совместимом режиме PySpark воспроизвёл все частоты прежних файлов, включая записи за '
    'пределами топ-10. Это проверяет отбор сегмента, очистку навыков и комбинаторику.')
table([['Архивная таблица зарплат','Проверено строк','Несовпадений n / median'],*[
    [r['file'],r['joined_rows'],r['mismatches']] for r in S['hw3_salary_verification']]], [270,85,144])
sub('Почему новые значения могут отличаться')
add('В ДЗ №3 медиана считалась по исходным рублёвым суммам без учёта gross; минимальная поддержка '
    'для аналитических таблиц была 20, а частотные файлы ограничивали список 20 навыками. '
    'В этой работе основная витрина использует полный список навыков, net-зарплату, проверки '
    'правдоподобия и порог 30. Эти изменения объясняют расхождения; метка hw3 обозначает '
    'первую сверенную версию нового расчёта, а не обещание побайтового равенства разных правил.')
example=read('compare_pairs_increase')[:3]
table([['Пара','ДЗ №3, ₽','Новая net-медиана до порога, ₽','Net-зарплат'],*[
    [r['skill_1']+' + '+r['skill_2'],rub(r['reference_median']),rub(r['new_net_median']),r['paid_count']] for r in example]], [223,80,130,66])
add('CSV сверки топ-10 каждого размера: results/top10_reference_compare_1.csv, _2.csv и _3.csv. '
    'В них рядом приведены прежняя частота, новая частота и net-медиана до применения порога.',small)

page('8.1. Детальная сверка топ-10')
add('Для десяти наиболее частых сочетаний каждого размера контрольным скриптом '
    'compare_top10_hw3.py повторены правила зарплатного анализа ДЗ №3: неизменённые '
    'is_variant, get_skills и salary_rub, положительная исходная рублёвая зарплата и '
    'statistics.median. Это отдельное воспроизведение прежних правил для проверки; '
    'основная витрина целиком рассчитана в PySpark.')
table([['Размер','Сверено','Изменились частоты','Изменились медианы'],*[
    [r['stack_size'],r['compared'],r['frequency_changes'],r['median_changes']]
    for r in read('top10_comparison_summary')]], [70,90,160,179])
add('В каждом разрезе изменились две частоты при переходе от первых 20 навыков к полному '
    'списку. Две медианы каждого разреза изменились после учёта gross и проверок зарплат. '
    'Для неизменённых бизнес-правил контрольный Spark-расчёт совпал с архивом ДЗ №3 полностью.')
changed=[r for r in read('top10_hw3_salary_comparison') if r['median_changed']]
table([['Сочетание','ДЗ №3, ₽','Новая net, ₽'],*[
    [' + '.join(r[x] for x in ('skill_1','skill_2','skill_3') if r[x]),
     rub(r['hw3_median_reproduced']),rub(r['net_median'])] for r in changed]], [299,100,100])
add('Полные 30 строк, исходные и новые частоты, числа известных зарплат и обе медианы '
    'сохранены в results/top10_hw3_salary_comparison.csv. Общая медиана по сегменту '
    'осталась 150 000 рублей: изменение отдельных зарплат не обязано менять медиану всей выборки.',small)

page('9. Снапшоты, метка hw3 и порог 10')
add('После первой записи Gold её snapshot_id закреплён именованной ссылкой типа tag: hw3. '
    'Затем изменён только порог поддержки медианы: 30 → 10. Через INSERT OVERWRITE '
    'Spark SQL записана новая версия той же Iceberg-таблицы. Старый снимок сохранён [2].')
table([['Снимок','snapshot_id','Операция'],*[
    [('hw3' if r['snapshot_id']==S['hw3_snapshot_id'] else 'current'),str(r['snapshot_id']),r['operation']] for r in S['snapshots']]], [90,290,119])
code("gold.manage_snapshots().create_tag(snapshot_id, 'hw3').commit()\n"
     "SELECT * FROM lake.gold.skill_salary VERSION AS OF 'hw3';\n"
     'SELECT * FROM lake.gold.skill_salary.snapshots;')
table([['Размер','Групп','Медиан ≥30','Медиан ≥10','Стали видны'],*[
    [r['stack_size'],num(r['groups']),num(r['visible_30']),num(r['visible_10']),num(r['newly_visible'])]
    for r in S['version_comparison']]], [60,100,113,113,113])
add('Число вакансий, число известных зарплат и ранее опубликованные медианы не изменились: '
    'count_changes=0 и old_median_changes=0 для всех трёх размеров. Добавилась видимость '
    'медиан групп, у которых от 10 до 29 зарплат. Чтение hw3 проверено и через PyIceberg '
    '(разрешение имени в snapshot_id), и через Spark SQL VERSION AS OF.')
new=read('newly_visible_examples')[:4]
table([['Пример вновь доступного стека','Зарплат','Медиана net, ₽'],*[
    [' + '.join(r[x] for x in ('skill_1','skill_2','skill_3') if r[x]),r['paid_count'],rub(r['median_salary'])] for r in new]], [329,70,100])

page('10. Усложнение и воспроизведение')
sub('Прямой доступ Spark SQL к Iceberg')
add('Выбрано усложнение с прямой работой через Spark SQL: оно сохраняет небольшой SQLite-каталог '
    'и позволяет проверить совместимость Python и Java клиентов без отдельного metastore-сервера. '
    'Bronze/Silver и первая Gold записаны PyIceberg, а новая Gold - нативной командой Spark SQL. '
    'История, партиции и чтение по метке получены из реальных Iceberg-таблиц [1,2,4].')
code('spark.sql.catalog.lake = org.apache.iceberg.spark.SparkCatalog\n'
     'spark.sql.catalog.lake.catalog-impl = org.apache.iceberg.jdbc.JdbcCatalog\n'
     'spark.sql.catalog.lake.uri = jdbc:sqlite:/lakehouse/catalog/catalog.db\n'
     'INSERT OVERWRITE lake.gold.skill_salary SELECT * FROM gold_next;')
sub('Возникшие трудности')
add('SQLite первоначально блокировал запись PyIceberg при открытых JDBC-чтениях. Включён WAL '
    'и busy_timeout, после внешних коммитов обновляется экземпляр каталога Spark; его кэш отключён. '
    'Для совместимости схем выбран JDBC V0. SQLite применяется как учебный однопользовательский '
    'каталог, без параллельных писателей. В эталонных CSV из Python csv.writer кавычки удваиваются: '
    'в Spark заданы escape=" и multiLine=true. После исправления полный контроль частот прошёл.')
sub('Архив и запуск')
add('Архив lakehouse_tables.tar.gz содержит экспорт SQLite-каталога и полные каталоги данных, '
    'метаданных и manifests Silver/Gold, включая старые файлы версии hw3. Это именно архив '
    'двух требуемых слоёв; большой исходный CSV и Bronze восстанавливаются запуском pipeline.py. '
    'При чтении распакованная папка монтируется в /lakehouse: пути Iceberg абсолютные.')
v=read('archive_restore_verification')
add(f'Архив отдельно распакован на новый PVC и прочитан из другого Pod: '
    f'Silver - {num(v["silver_rows"])} строк, Gold - {num(v["gold_rows"])} групп; '
    f'доступно {num(v["hw3_visible_medians"])} медиан по hw3 и '
    f'{num(v["current_visible_medians"])} по текущему снимку. Проверка: passed.',small)
code('powershell -File run_local.ps1 -Csv D:\\path\\it_vacancies_2024.csv\n'
     '# Проверка распакованного архива в подготовленном Docker-образе:\n'
     'docker run --rm -v <restored-folder>:/lakehouse `\n'
     '  --entrypoint /opt/venv/bin/python hh-lakehouse:local /app/restore_check.py')
add('Исходники, полный вывод запуска, сверки, таблицы топ-10 и архив помещены в каталог lakehouse. '
    'Отчёт не включает ключи доступа к S3.',small)

page('11. Материалы и источники')
table([['Артефакт','Содержание'],['pipeline.py; schema.json','Отбор варианта, все Spark-преобразования, DQ-комментарии, версии'],
    ['Dockerfile; run_local.ps1; requirements.txt','Повторяемая Linux-среда с Java 17 и локальным PySpark'],
    ['results/run.json','Числа каждого этапа, проверки, snapshot_id и сравнение версий'],
    ['results/top10_*; compare_*','Топ-10 и детальные сверки с ДЗ №3'],
    ['results/snapshots.json; snapshot_refs.json','История Gold и именованные ссылки'],
    ['logs/','Фактические журналы, включая диагностику исправленных ошибок'],
    ['lakehouse_tables.tar.gz; restore_check.py','SQLite, Silver и обе версии Gold; проверка чтения после распаковки']], [235,264])
add('Репозиторий проекта: <link href="https://github.com/kitti1kitt1/hh-1c-vacancy-analytics/tree/lakehouse-pyspark/lakehouse" color="#137C8B">'
    'hh-1c-vacancy-analytics / lakehouse-pyspark / lakehouse</link>.')
add('Архив каталога и таблиц: <link href="https://github.com/kitti1kitt1/hh-1c-vacancy-analytics/blob/lakehouse-pyspark/lakehouse/lakehouse_tables.tar.gz" color="#137C8B">'
    'lakehouse_tables.tar.gz в том же публичном репозитории</link>.')
sub('Официальные источники')
for n,t,u in [
    (1,'PyIceberg: API, запись таблиц, partition spec, snapshot management','https://py.iceberg.apache.org/api/'),
    (2,'Apache Iceberg 1.10: Spark queries и time travel','https://iceberg.apache.org/docs/1.10.0/spark-queries/'),
    (3,'PySpark 3.5.7: точная функция median','https://spark.apache.org/docs/3.5.7/api/python/reference/pyspark.sql/api/pyspark.sql.functions.median.html'),
    (4,'Apache Iceberg: JDBC catalog','https://iceberg.apache.org/docs/latest/jdbc/'),
    (5,'ФНС, июль 2024: базовая ставка 13%, 15% при превышении 5 млн в год','https://www.nalog.gov.ru/html/sites/www.rn24.nalog.ru/nvkk/07-2024.pdf')]:
    add(f'[{n}] <link href="{u}" color="#137C8B">{t}</link>.',small)
add('Дата обращения: 07.12.2026. Сверка использует собственные сохранённые результаты ДЗ №3, '
    'а не сторонние демонстрационные данные.',small)

out=ROOT.parent/'lakehouse_report.pdf'
SimpleDocTemplate(str(out),pagesize=A4,leftMargin=48,rightMargin=48,topMargin=46,bottomMargin=57,
    title='Пакетная обработка больших данных. Iceberg и PySpark',author='Воронова Екатерина Алексеевна').build(story,onFirstPage=footer,onLaterPages=footer)
print(out)
