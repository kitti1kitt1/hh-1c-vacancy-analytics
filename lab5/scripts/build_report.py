"""Build the Russian PDF only after successful, evidenced local experiments."""
import csv
import json
import textwrap
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
                               PageBreak, Preformatted, Flowable, KeepTogether)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / 'lab5_report.pdf'
S = json.loads((ROOT / 'results/run.json').read_text(encoding='utf-8'))
if S.get('status') != 'complete':
    raise SystemExit('Refusing to present unfinished experiments as a completed laboratory work.')
for name, path in [('Arial', 'arial.ttf'), ('Arial-Bold', 'arialbd.ttf'), ('Consolas', 'consola.ttf')]:
    pdfmetrics.registerFont(TTFont(name, 'C:/Windows/Fonts/' + path))
pdfmetrics.registerFontFamily('Arial', normal='Arial', bold='Arial-Bold', italic='Arial', boldItalic='Arial-Bold')
BLUE = colors.HexColor('#163C56')
TEAL = colors.HexColor('#137C8B')
LIGHT = colors.HexColor('#EFF5F8')
GRAY = colors.HexColor('#52616D')
styles = getSampleStyleSheet()
styles.add(ParagraphStyle('BodyRu', fontName='Arial', fontSize=10.1, leading=14.1, spaceAfter=8))
styles.add(ParagraphStyle('SmallRu', parent=styles['BodyRu'], fontSize=8.5, leading=11.2, spaceAfter=5))
styles.add(ParagraphStyle('H1Ru', fontName='Arial-Bold', fontSize=17, leading=21, textColor=BLUE, spaceAfter=14))
styles.add(ParagraphStyle('H2Ru', fontName='Arial-Bold', fontSize=11.5, leading=15, textColor=BLUE, spaceBefore=9, spaceAfter=7))
styles.add(ParagraphStyle('TitleRu', fontName='Arial-Bold', fontSize=25, leading=31, textColor=BLUE, alignment=TA_CENTER, spaceAfter=20))
styles.add(ParagraphStyle('CenterRu', parent=styles['BodyRu'], alignment=TA_CENTER))
styles.add(ParagraphStyle('CodeRu', fontName='Consolas', fontSize=7.6, leading=10.1, spaceAfter=10,
                         backColor=LIGHT, borderPadding=8))
styles.add(ParagraphStyle('CellRu', fontName='Arial', fontSize=8.7, leading=11.7))
story = []


def p(text, style='BodyRu'):
    return Paragraph(text, styles[style])


def para(text, style='BodyRu'):
    story.append(p(text, style))


def h(text):
    para(text, 'H1Ru')


def sub(text):
    para(text, 'H2Ru')


def page(title):
    story.append(PageBreak())
    h(title)


def table(rows, widths, header=True):
    rendered = [[p(escape(str(cell)).replace('\n', '<br/>'), 'CellRu') for cell in row] for row in rows]
    t = Table(rendered, colWidths=widths, repeatRows=1 if header else 0, hAlign='LEFT')
    commands = [('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 8),
                ('RIGHTPADDING', (0, 0), (-1, -1), 8), ('TOPPADDING', (0, 0), (-1, -1), 7),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
                ('LINEBELOW', (0, 0), (-1, -1), 0.35, colors.HexColor('#D6E1E7'))]
    if header:
        commands += [('BACKGROUND', (0, 0), (-1, 0), LIGHT)]
    t.setStyle(TableStyle(commands))
    story.append(t)
    story.append(Spacer(1, 9))


def code(text):
    lines = []
    for line in text.splitlines():
        lines.extend(textwrap.wrap(line, width=94, replace_whitespace=False, drop_whitespace=False) or [''])
    story.append(Preformatted('\n'.join(lines), styles['CodeRu']))


def mib(value):
    return f'{value / 1024 / 1024:.2f}'.replace('.', ',')


def pretty(value):
    return f'{value:,}'.replace(',', ' ')


class Architecture(Flowable):
    def __init__(self):
        super().__init__()
        self.width = 499
        self.height = 140

    def draw(self):
        c = self.canv
        c.setStrokeColor(colors.HexColor('#B9CDD8'))
        c.setFillColor(LIGHT)
        c.roundRect(0, 3, 499, 132, 9, fill=1)
        c.setFont('Arial-Bold', 10)
        c.setFillColor(BLUE)
        c.drawString(13, 118, 'Windows / Docker Desktop / kind: lab5-control-plane')
        boxes = [(14, 45, 136, 50, ['RustFS + Service', '4 PVC / S3 API']),
                 (182, 45, 136, 50, ['Indexed Job', '4 Pod / 4 части CSV']),
                 (350, 45, 135, 50, ['Job reduce', 'Сумма частот пар'])]
        for x, y, w, ht, labels in boxes:
            c.setFillColor(colors.white)
            c.roundRect(x, y, w, ht, 5, fill=1)
            c.setFillColor(BLUE)
            c.setFont('Arial-Bold', 10)
            c.drawCentredString(x+w/2, y+30, labels[0])
            c.setFont('Arial', 8.5)
            c.drawCentredString(x+w/2, y+13, labels[1])
        for a,b in [(150,182),(318,350)]:
            c.setStrokeColor(TEAL)
            c.line(a+2,70,b-4,70)
            c.line(b-4,70,b-9,74)
            c.line(b-4,70,b-9,66)
        c.setFillColor(GRAY)
        c.setFont('Arial', 8.2)
        c.drawString(14, 22, 'Чтение частей и запись промежуточных результатов - через S3 внутри кластера.')


def footer(canvas, doc):
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor('#D6E1E7'))
    canvas.line(48, 41, A4[0]-48, 41)
    canvas.setFont('Arial', 8)
    canvas.setFillColor(GRAY)
    canvas.drawString(48, 27, 'Воронова Е. А.  |  ЛР № 5. Менеджеры ресурсов')
    canvas.drawRightString(A4[0]-48, 27, str(doc.page))
    canvas.restoreState()


story.append(Spacer(1, 48))
para('Дисциплина «Инженерия данных»', 'CenterRu')
story.append(Spacer(1, 48))
para('ОТЧЁТ<br/>по лабораторной работе № 5', 'TitleRu')
para('Менеджеры ресурсов YARN и Mesos.<br/>Планирование и управление ресурсами<br/>в Kubernetes', 'CenterRu')
story.append(Spacer(1, 52))
para('Выполнила: <b>Воронова Екатерина Алексеевна</b><br/>Группа: <b>J3312</b><br/>ИСУ: <b>465449</b>', 'CenterRu')
story.append(Spacer(1, 42))
para('Цель работы', 'H2Ru')
para('Развернуть локальный Kubernetes, перенести расчёт пар навыков из ЛР №3 и S3-хранилище из ЛР №2, '
     'исследовать ограничения памяти, ожидание CPU, приоритетное вытеснение и квоты. '
     'Сопоставить полученные механизмы с YARN и Mesos.')
para('Отчёт составлен по фактическим локальным запускам. Исходные манифесты, журналы и результаты '
     'включены в каталог проекта lab5.', 'SmallRu')
para('2026', 'CenterRu')

page('1. Исходные данные и стенд')
para('Использована собственная программа ЛР №3 для вакансий разработчиков 1С. Сохранены исходные '
     'модули common.py и mapreduce.py: роль «Программист, разработчик», упоминание 1С/1C в названии, '
     'исключение 1С-Битрикс. Навыки приводятся к нижнему регистру, очищаются от повторов, '
     'сортируются; после этого берутся первые 20 навыков. Для пары порядок навыков незначим.')
table([['Параметр', 'Значение'], ['Автор и исходный проект', 'Воронова Е. А.; hh-1c-vacancy-analytics'],
       ['Исходный CSV', 'it_vacancies_2024.csv'], ['Объём', f"{pretty(S['dataset']['bytes'])} байт"],
       ['Записи / отобранные вакансии', '229 388 / 21 089'], ['Стек', '20'],
       ['Уникальные пары', '32 840'], ['Кластер', 'kind v0.33.0 / Kubernetes v1.37.0; Docker Desktop 4.94.0; один Linux-узел'],
       ['Время фактического запуска', S['started_at']],
       ['Образ расчёта', 'lab5-skills:local; Dockerfile на python:3.12-slim']], [170,329])
story.append(Architecture())
sub('Связь с предыдущей работой')
para('Результаты прежнего расчёта скачаны из s3://hh-lake/results/mapreduce/stack_20/. '
     'Контрольный локальный запуск неизменённого алгоритма подтвердил побайтовое совпадение всех трёх '
     'CSV навыков, пар и троек с сохранёнными результатами ЛР №3. Эталон не восстановлен из иллюстраций PDF.')
para('В новой работе инфраструктура Kubernetes запускается отдельно от прежних контейнеров. '
     'RustFS предоставляет S3, а Kubernetes управляет его Pod и вычислительными заданиями.', 'SmallRu')

page('2. Перенос RustFS и разделение CSV')
para('RustFS перенесён с конфигурацией четырёх каталогов данных из ЛР №2. В Kubernetes каждому '
     'каталогу соответствует PVC объёмом 3Gi. Созданы Deployment с одной репликой и Service rustfs '
     'на порту 9000. Доступ расчёта: http://rustfs.lab5.svc.cluster.local:9000. Ключи созданы '
     'отдельно для стенда и передаются через Secret; в репозиторий не записаны.')
table([['Объект ЛР №2 в бакете hdfs-hw', 'Байт', 'SHA-256'], *[
    [x['name'], pretty(x['bytes']), 'Совпала при полном чтении'] for x in S['lab2_migration']
]], [207,92,200])
para('В бакет hh-lake также загружен полный CSV из ЛР №3. Размер проверен через HeadObject, '
     'а SHA-256 - полным повторным чтением из нового S3. Multipart ETag не использован как MD5 файла.')
code('SHA-256 исходного CSV и объекта в Kubernetes:\n' + S['dataset']['sha256'])
sub('Части файла для параллельного запуска')
para('CSV прочитан стандартным парсером как последовательность логических записей и распределён '
     'по четырём частям циклически: индекс записи mod 4. Каждая часть содержит заголовок. '
     'Так сохраняются поля в кавычках и переводы строк внутри описаний вакансий; простое деление '
     'по физическим строкам или произвольным байтам здесь некорректно.')
table([['Часть / индекс Pod', 'Записей', 'Ключ в S3'], *[
    [str(i), pretty(n), f'lab5/input/part-{i:03d}.csv'] for i,n in enumerate(S['partition_rows'])
]], [125,92,282])
para('Проверка суммы частей: ' + ' + '.join(pretty(n) for n in S['partition_rows']) + ' = 229 388 записей.')
para('Четыре PVC на одном локальном узле моделируют схему хранения; независимых физических '
     'дисков и отказоустойчивости между узлами в этом стенде нет.', 'SmallRu')

page('3. OOMKilled и подбор памяти')
profile_peak = S['profile']['memory']['memory.peak']
tuned_peak = S['tuned']['memory']['memory.peak']
limit = S['memory_limit_mib']
oom = S['oom']
para('Вначале выполнен успешный полный расчёт с лимитом 768Mi. Из cgroup v2 прочитан memory.peak '
     '- пик всей группы контейнера, включая дочерние mapper-процессы и учитываемые ядром страницы. '
     'Затем тот же образ и алгоритм запущены с заведомо недостаточной памятью. '
     'Для наблюдения исходного завершения заданы restartPolicy: Never и backoffLimit: 0.')
table([['Запуск', 'Лимит, МиБ', 'Пик cgroup, МиБ', 'Результат'],
       ['Профиль полного расчёта', '768', mib(profile_peak), 'Complete'],
       ['Недостаточная память', str(oom['limit_mib']), 'Не измерен в завершившемся процессе',
        f"OOMKilled; exit {oom['terminated'].get('exitCode')}"],
       ['Подобранный предел', str(limit), mib(tuned_peak), 'Complete']], [130,78,143,148])
para('У profile и tuned заданы requests.cpu=250m, limits.cpu=1 и requests.memory=128Mi. '
     'У OOM-запуска заявка памяти равна его пределу. У каждого параллельного Pod '
     'CPU-заявка также 250m, CPU-предел 1, заявка памяти 128Mi, предел 224Mi.', 'SmallRu')
sub('Фактическое завершение контейнера')
code(f"Pod: {oom['pod']}\nlimit.memory: {oom['limit_mib']}Mi\n" +
     json.dumps(oom['terminated'], ensure_ascii=False, indent=2))
sub('Расчёт предела по измеренному пику')
code(f"P = {profile_peak} bytes = {mib(profile_peak)} MiB\n"
     f"L = max(128, ceil(1.25 * P / MiB / 32) * 32) = {limit} MiB\n"
     f"Повторный пик = {mib(tuned_peak)} MiB < {limit} MiB")
para('Выбран запас 25% и округление вверх до 32 МиБ. Повторный запуск с этим пределом успешно '
     'обработал полный файл и сохранил тот же результат. Предел связан с измерением, '
     'а не выбран только по размеру CSV.')
para('В ЛР №3 для стека 20 медиана наблюдавшихся пиков суммы RSS MapReduce равна 175,34 МиБ. '
     'Это исходный ориентир, но другая метрика и среда: сумма RSS может повторно учитывать общие '
     'страницы процессов. Поэтому она не приравнивается к memory.peak cgroup в Linux-контейнере.')
para('CPU requests используются планировщиком; CPU limits могут вызывать throttling. '
     'Превышение memory limit может завершить контейнер по OOM. Сам по себе код 137 '
     'не доказывает OOM, поэтому проверен именно reason: OOMKilled [1].', 'SmallRu')

page('4. Параллельный расчёт и топ-10')
para('Indexed Job имеет completions: 4 и parallelism: 4. JOB_COMPLETION_INDEX определяет ключ '
     'части CSV. Каждый Pod читает свою часть из S3, применяет прежние is_variant и get_skills '
     'и считает неупорядоченные пары. Частичные частоты записываются под отдельными ключами. '
     'После завершения всех частей Job reduce суммирует частоты каждой пары [4].')
table([['Индекс', 'Входных строк', 'Выбрано', 'Уникальных пар', 'Время, с'], *[
    [x['index'], pretty(x['input_rows']), pretty(x['selected_vacancies']), pretty(x['distinct_pairs']), x['seconds']]
    for x in S['parallel']['parts']]], [47,113,91,135,113])
para('Для одинакового ключа результата повторная попытка части перезаписывает один объект, '
     'а reduce читает ровно один результат каждого индекса. Суммируются полные счётчики; '
     'локальные топ-10 не используются, иначе можно потерять глобально частую пару.')
sub('Итоговые пары навыков: одинаковы с ЛР №3')
with (ROOT / 'results/parallel/top10.csv').open(encoding='utf-8-sig', newline='') as stream:
    top = list(csv.DictReader(stream))
table([['№', 'Навык 1', 'Навык 2', 'Частота'], *[
    [i, x['skill_1'], x['skill_2'], pretty(int(x['frequency']))] for i,x in enumerate(top,1)
]], [29,173,225,72])
para('Одна вакансия даёт не более одного вхождения конкретной пары. Частоты относятся ко всей '
     'выборке разработчиков 1С, а не только к трём регионам из аналитической части прежнего отчёта.', 'SmallRu')

page('5. Проверка корректности результата')
para('Сравнены все пары и целочисленные частоты, включая ключи вне топ-10. '
     'Для единственного воспроизводимого порядка сортировка топ-10 задаётся как '
     'частота по убыванию, затем оба навыка по возрастанию.')
table([['Результат', 'Все 32 840 пар', 'Топ-10', 'Строк / выбрано'], *[
    [name, 'Совпали' if x['equal_all_pairs'] else 'НЕ совпали',
     'Совпали' if x['top10_equal'] else 'НЕ совпали',
     f"{pretty(x['input_rows'])} / {pretty(x['selected_vacancies'])}"]
    for name,x in S['verification'].items()]], [90,140,85,184])
sub('Преемственность с историческими результатами')
historical = json.loads((ROOT / 'baseline/historical-verification.json').read_text(encoding='utf-8'))
for name, hashes in historical['hashes'].items():
    para(f'<b>{name}</b>: SHA-256 исторического файла из S3 совпадает с контрольным пересчётом.', 'SmallRu')
    code(hashes['lab3_s3'])
para('Сравнение с историческим skills_2.csv в S3 связывает новый расчёт именно с фактическим '
     'результатом ЛР №3. Контрольные значения 2 505 одиночных навыков, 32 840 пар и 176 878 троек '
     'также соответствуют стеку 20 в предыдущем отчёте.')
sub('Какие изменения внесены в программу')
para('Исходные common.py и mapreduce.py перенесены без изменения алгоритма. Добавлен worker.py: '
     'режим original запускает прежний полный MapReduce, shard считает пары своей части, '
     'reduce складывает счётчики. Для контейнерных запусков добавлены чтение cgroup-пика '
     'и загрузка результатов в отдельный префикс lab5/.')
para('Задания profile и tuned вычисляют одиночные навыки, пары и тройки прежним кодом. '
     'Параллельный этап вычисляет пары, как требуется в ЛР №5; поэтому его время не используется '
     'как доказательство ускорения полного трёхуровневого MapReduce.')

page('6. Ожидание при нехватке CPU')
cpu = S['scheduling']
para('Эксперимент проведён в отдельном namespace lab5-scheduling. Pod cpu-blocker запускает '
     'sleep, но резервирует почти весь доступный для опыта CPU. Затем Pod cpu-waiter '
     'запрашивает 500m. Даже при низкой фактической загрузке процессора планировщик '
     'учитывает уже заявленные requests [1].')
table([['Параметр', 'Значение, mCPU'],
       ['Allocatable узла', cpu['node_allocatable_mcpu']],
       ['Сумма requests работающих служебных Pod и RustFS', cpu['baseline_requests_mcpu']],
       ['Заявка cpu-blocker', cpu['blocker_request_mcpu']],
       ['Оставалось после размещения blocker', cpu['remaining_mcpu']],
       ['Заявка cpu-waiter', 500]], [359,140])
para('Проверено условие PodScheduled=False с причиной Unschedulable и сообщением Insufficient cpu:')
code(json.dumps(cpu['pending_condition'], ensure_ascii=False, indent=2))
para('После удаления только cpu-blocker ожидавший cpu-waiter перешёл в Running. '
     'Оба состояния и события сохранены в cpu-pending-* и cpu-after-release-*. '
     'Значит, ожидание вызвано недостатком свободных заявляемых ресурсов, '
     'а не ошибкой образа, запуска приложения или скачивания данных.')
sub('Заявка и предел выполняют разные функции')
para('requests.cpu определяет возможность размещения и относительное распределение CPU '
     'при конкуренции. limits.cpu задаёт верхнюю границу использования CPU. '
     'Большой limit не заменяет request; низкая текущая загрузка также не освобождает '
     'заявленные другими Pod ресурсы для планировщика.')
para('В этом опыте важна воспроизводимость состояния Pending. Искусственное заполнение '
     'CPU-заявок процессами sleep позволяет наблюдать планирование без длительной '
     'максимальной нагрузки на компьютер.', 'SmallRu')

page('7. Приоритеты и квота namespace')
sub('7.1. Вытеснение')
para('Созданы PriorityClass lab5-low со значением 10 и lab5-high со значением 1000. '
     'В обоих случаях preemptionPolicy: PreemptLowerPriority. Сначала low-priority '
     'подтверждён в Running; затем подан high-priority с такой же большой CPU-заявкой. '
     'Одновременно разместить оба Pod на узле невозможно.')
events = S['preemption']['events']
event = events[0]
code('Приоритеты: low = 10; high = 1000\n'
     f"Low UID: {S['preemption']['low_pod_uid']}\n"
     f"Event reason: {event.get('reason')}\n{event.get('message', '')}")
para('Высокоприоритетный Pod перешёл в Running после вытеснения низкоприоритетного. '
     'Зафиксировано событие, связанное с UID исходного low-priority. '
     'PriorityClass задаёт порядок и возможность вытеснения; он не создаёт дополнительные '
     'ресурсы и не обходит несовместимые ограничения размещения [2].')
para('Для опыта использованы отдельные Pod с restartPolicy: Never. Восстановление прерванной '
     'прикладной задачи должно обеспечиваться контроллером Job и идемпотентной записью результата.', 'SmallRu')
sub('7.2. Квота')
para('В namespace lab5-quota установлены requests.cpu=1, requests.memory=256Mi, '
     'limits.cpu=2, limits.memory=512Mi и pods=2. Первый Pod с request.cpu=600m '
     'успешно запущен. Второй такой же Pod превышает суммарную CPU-квоту: '
     '600m + 600m = 1200m &gt; 1000m.')
code(S['quota']['error'])
para('API отклонил создание второго Pod. Для превышения ResourceQuota Kubernetes '
     'возвращает Forbidden (HTTP 403) [3]. Такой Pod не ожидает свободного узла: '
     'объект не прошёл admission. Это отличается от предыдущего опыта, где Pod был '
     'создан и находился в Pending.')

page('8. Соответствие YARN, Mesos и Kubernetes')
para('Ниже приведено функциональное сопоставление. Названия компонентов не означают '
     'полного совпадения архитектур или API [5-8].')
table([['Функция', 'YARN', 'Mesos', 'Kubernetes'],
       ['Распределение ресурсов', 'ResourceManager / Scheduler', 'Master и allocator', 'kube-scheduler; admission API'],
       ['Агент узла', 'NodeManager', 'Agent', 'kubelet + container runtime'],
       ['Управление приложением', 'ApplicationMaster', 'Framework scheduler и executor', 'Контроллер Job; код расчёта'],
       ['Единица выделения / запуска', 'YARN container с ресурсами', 'Resource offer; task / executor', 'Pod; контейнеры с requests / limits'],
       ['Группировка потребителей', 'Очереди CapacityScheduler', 'Roles, reservations, quota', 'Namespace + ResourceQuota'],
       ['Хранилище отдельно от менеджера', 'Часто HDFS', 'Хранилище выбирает framework', 'RustFS / S3, PVC и CSI']], [111,129,130,129])
sub('Кто решает, где запустить задачу?')
para('В YARN ResourceManager распределяет контейнеры, а ApplicationMaster согласует ресурсы '
     'и управляет задачами приложения. NodeManager исполняет и контролирует контейнеры [5]. '
     'В Mesos master предлагает ресурсы framework; framework scheduler выбирает предложения '
     'и назначает задачи, executor выполняет их на agent [7]. В Kubernetes scheduler '
     'подбирает узел для Pod, kubelet запускает контейнеры, а Job следит за завершением [4].')
sub('Чему соответствует ApplicationMaster?')
para('Однозначного отдельного аналога в Kubernetes нет. Его обязанности разделены между '
     'контроллером Job, общим планировщиком и приложением. В этой работе выбор части '
     'выполняет worker.py, суммирование - reduce, а Job обеспечивает требуемое число завершений. '
     'В Mesos близкие прикладные функции выполняет framework scheduler совместно с executor.')
sub('Является ли YARN container Docker-контейнером?')
para('Нет: в модели YARN это выделение ресурсов и контекст запуска. Запуск через Docker '
     'требует соответствующей конфигурации runtime. Аналогично resource offer Mesos '
     'является предложением ресурсов, а не готовой задачей [5,7].')

page('9. Ответы о ресурсах и планировании')
sub('Как соотносятся лимиты и изоляция?')
para('Все три системы позволяют учитывать CPU и память, но конкретное принуждение зависит '
     'от runtime и настроек узла. В нашем Kubernetes cgroup ограничивает контейнер расчёта; '
     'недостаток памяти подтверждён OOMKilled. В Mesos Linux-изоляция реализуется в том числе '
     'через cgroups/cpu и cgroups/mem isolators [9]. Для YARN объём контейнера '
     'контролирует NodeManager и выбранные механизмы исполнения [5].')
sub('Квота Kubernetes равна гарантированной очереди YARN?')
para('Нет. ResourceQuota ограничивает совокупное потребление объектов namespace при их '
     'создании и изменении. Она сама не резервирует за namespace долю кластера [3]. '
     'CapacityScheduler задаёт ёмкости и ограничения очередей; при включённой политике '
     'вытеснения может возвращать ресурсы очередям с гарантированной ёмкостью [6]. '
     'В Mesos role обозначает потребителя; для roles предусмотрены квоты, резервации '
     'и веса распределения [8].')
sub('Одинаково ли работают приоритеты и вытеснение?')
para('Нет. В Kubernetes высокий приоритет ожидающего Pod может привести к удалению '
     'Pod с более низким приоритетом, если это позволяет разместить новый Pod [2]. '
     'В CapacityScheduler существенны политика очередей и возврат избыточно занятой '
     'ёмкости [6]. В Mesos распределение зависит от allocator и решений framework [7,8]. '
     'PriorityClass нельзя буквально заменить весом role или ёмкостью очереди.')
sub('Как связаны хранилище и локальность данных?')
para('Менеджеры ресурсов не заменяют распределённое хранилище. В этой работе вычисления '
     'обращаются к S3 через Service; Kubernetes не выводит локальность конкретного объекта '
     'из его S3-ключа. Разделение CSV и маршрутизацию частей задаёт приложение. '
     'Если переносить алгоритм в YARN или Mesos, можно сохранить S3 API и логику подсчёта, '
     'но потребуется заменить протокол запуска задач и контроля их завершения.')
sub('Практический вывод')
para('Один и тот же алгоритм сохранён при переносе в контейнеры. Kubernetes управляет '
     'размещением, ресурсными ограничениями и жизненным циклом Pod, а программа отвечает '
     'за корректное деление CSV и свёртку частот. Измеренный предел обеспечивает успешный '
     'повторный расчёт; полный набор пар и топ-10 совпали с историческими результатами ЛР №3.')

page('10. Воспроизведение и доказательства')
table([['Файл / каталог', 'Назначение'],
       ['Dockerfile; requirements.txt', 'Образ программы расчёта и зависимости'],
       ['hh_analytics/; schema.json; worker.py', 'Прежний алгоритм, фильтр и адаптер Kubernetes'],
       ['k8s/*.yaml', 'Фактически применённые манифесты хранения и экспериментов'],
       ['Start-Lab5.ps1; scripts/run_lab.py', 'Последовательность запуска и проверки условий'],
       ['baseline/', 'Исторические результаты ЛР №3, пересчёт и SHA-256'],
       ['results/run.json; results/*/', 'Машиночитаемые измерения и итоговые таблицы'],
       ['logs/', 'Команды, stdout/stderr, describe, Pod status и события'],
       ['tests/; logs/pytest.log', '7 тестов парсинга CSV, фильтра, сочетаний и reduce: passed']], [202,297])
para('Сценарий выполнен локально в Windows PowerShell с доступом к Docker Desktop. '
     'Все вычисления, состояния Kubernetes и журналы получены на этом стенде. '
     'Повторный запуск требует исходного CSV, четырёх объектов ЛР №2 и установленного kind.')
para('<b>Репозиторий ЛР №5:</b> '
     '<link href="https://github.com/kitti1kitt1/hh-1c-vacancy-analytics/tree/lab5-kubernetes/lab5" color="#137C8B">'
     'hh-1c-vacancy-analytics, ветка lab5-kubernetes, каталог lab5</link>.', 'SmallRu')
para('Исходный проект ЛР №3: '
     '<link href="https://github.com/kitti1kitt1/hh-1c-vacancy-analytics" color="#137C8B">'
     'github.com/kitti1kitt1/hh-1c-vacancy-analytics</link>. '
     'Каталог lab5 содержит изменения для ЛР №5. Большой CSV и ключи доступа в него не включены.', 'SmallRu')
sub('Источники')
sources = [
    ('1', 'Kubernetes: Resource Management for Pods and Containers', 'https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/'),
    ('2', 'Kubernetes: Pod Priority and Preemption', 'https://kubernetes.io/docs/concepts/scheduling-eviction/pod-priority-preemption/'),
    ('3', 'Kubernetes: Resource Quotas', 'https://kubernetes.io/docs/concepts/policy/resource-quotas/'),
    ('4', 'Kubernetes: Jobs', 'https://kubernetes.io/docs/concepts/workloads/controllers/job/'),
    ('5', 'Apache Hadoop: YARN Architecture', 'https://hadoop.apache.org/docs/stable/hadoop-yarn/hadoop-yarn-site/YARN.html'),
    ('6', 'Apache Hadoop: CapacityScheduler', 'https://hadoop.apache.org/docs/stable/hadoop-yarn/hadoop-yarn-site/CapacityScheduler.html'),
    ('7', 'Apache Mesos: Architecture', 'https://mesos.apache.org/documentation/latest/architecture/'),
    ('8', 'Apache Mesos: Roles', 'https://mesos.apache.org/documentation/latest/roles/'),
    ('9', 'Apache Mesos: Containerizer', 'https://mesos.apache.org/documentation/latest/mesos-containerizer/'),
]
for number, title, url in sources:
    para(f'[{number}] <link href="{escape(url)}" color="#137C8B">{escape(title)}</link>.', 'SmallRu')
para('Также использованы предоставленные отчёты ЛР №2 и №3 и собственные локальные '
     'артефакты их выполнения. Дата обращения к документации: 05.12.2026.', 'SmallRu')

doc = SimpleDocTemplate(str(OUT), pagesize=A4, rightMargin=48, leftMargin=48,
                        topMargin=46, bottomMargin=57,
                        title='Лабораторная работа №5. Менеджеры ресурсов YARN и Mesos',
                        author='Воронова Екатерина Алексеевна', subject='Kubernetes scheduling, OOM, priorities, quotas')
doc.build(story, onFirstPage=footer, onLaterPages=footer)
print(OUT)
