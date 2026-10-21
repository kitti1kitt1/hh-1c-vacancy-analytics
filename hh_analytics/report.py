"""PDF-отчёт ТОЛЬКО из фактически полученных результатов расчётов.

Генератор не содержит заранее придуманных зарплат и производительности.
"""
from __future__ import annotations
import csv
import heapq
import json
import statistics
from collections import defaultdict
from pathlib import Path
from xml.sax.saxutils import escape
from .common import ROOT, schema


def _read_json(path):
    if not path.exists():
        raise FileNotFoundError(f'Не хватает результатов для PDF: {path}')
    return json.loads(path.read_text(encoding='utf-8'))


def _read_csv(path):
    if not path.exists():
        raise FileNotFoundError(f'Не хватает результатов для PDF: {path}')
    with path.open(encoding='utf-8',newline='') as f:
        return list(csv.DictReader(f))


def _top_counts(path, size=8):
    if not path.exists():
        raise FileNotFoundError(f'Не хватает результатов для PDF: {path}')
    with path.open(encoding='utf-8', newline='') as f:
        r = csv.DictReader(f)
        return heapq.nlargest(size,r,key=lambda row:int(row['frequency']))


def generate_pdf(path: Path):
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Image, KeepTogether
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.units import cm
    # Не включаем файлы шрифтов в репозиторий: используем установленные на системе.
    candidates=[
        Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
        Path('/System/Library/Fonts/Supplemental/Arial Unicode.ttf'),
        Path('C:/Windows/Fonts/arial.ttf'),
    ]
    fonts=[f for f in candidates if f.exists()]
    if not fonts:
        raise RuntimeError('Для PDF нужен системный шрифт с кириллицей (DejaVu Sans / Arial).')
    pdfmetrics.registerFont(TTFont('HHRussian',str(fonts[0])))
    normal=ParagraphStyle('normal_ru',fontName='HHRussian',fontSize=9,leading=13,spaceAfter=7)
    title=ParagraphStyle('title_ru',parent=normal,fontSize=16,leading=22,spaceAfter=14)
    h1=ParagraphStyle('h1_ru',parent=normal,fontSize=12,leading=17,spaceBefore=16,spaceAfter=8)
    caption=ParagraphStyle('caption_ru',parent=normal,fontSize=8,leading=11,textColor=colors.grey)
    small=ParagraphStyle('small_ru',parent=normal,fontSize=7,leading=10)
    path.parent.mkdir(parents=True,exist_ok=True)
    doc=SimpleDocTemplate(str(path),pagesize=(595,842),leftMargin=42,rightMargin=42,topMargin=45,bottomMargin=45)
    story=[]
    def para(s,style=normal):
        story.append(Paragraph(escape(str(s)),style))
    def section(s):
        para(s,h1)
    def make_table(head,items,widths=None):
        rows=[[Paragraph(escape(str(x)),small) for x in head]]
        for rr in items:
            rows.append([Paragraph(escape(str(x)),small) for x in rr])
        t=Table(rows,colWidths=widths,repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([
            ('BACKGROUND',(0,0),(-1,0),colors.HexColor('#ebf1f7')),
            ('GRID',(0,0),(-1,-1),0.2,colors.lightgrey),
            ('VALIGN',(0,0),(-1,-1),'TOP'),
            ('LEFTPADDING',(0,0),(-1,-1),5),('RIGHTPADDING',(0,0),(-1,-1),5),
            ('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5),
        ]))
        story.append(t)
        story.append(Spacer(1,9))
    sums={}
    for size in (5,10,20):
        a=_read_json(ROOT/f'results/mapreduce/stack_{size}/summary.json')
        b=_read_json(ROOT/f'results/duckdb/stack_{size}/summary.json')
        v=_read_json(ROOT/f'results/verification_stack_{size}.json')
        if not v.get('matched'):
            raise RuntimeError(f'Не совпадают результаты при stack={size}; PDF нельзя создавать')
        sums[size]=(a,b)
    analysis=_read_json(ROOT/'results/analysis/analysis_summary.json')
    bench=_read_csv(ROOT/'results/benchmark.csv')
    if any(str(b['returncode'])!='0' for b in bench):
        raise RuntimeError('В benchmark.csv есть неуспешные запуски')
    groups=defaultdict(list)
    for row in bench:
        groups[(row['method'],row['stack_size'])].append(row)
    for size in (5,10,20):
        for method in ('mapreduce','duckdb'):
            if len(groups[(method,str(size))])<3:
                raise RuntimeError(f'Нужно не менее 3 прогонов {method} для stack={size}')

    para('Домашнее задание: объектное хранилище и распределённые вычисления',title)
    para('Вариант №8. Программист, разработчик на 1С')
    para('RustFS → MapReduce → DuckDB → проверка результатов → зарплаты → регионы')
    para('Отчёт сформирован автоматически из файлов результатов локальных вычислений. Для подтверждения выполнения добавьте скриншоты из docs/screenshots.',caption)
    section('1. Данные и инфраструктура')
    cfg=schema()
    s=sums[20][0]
    make_table(['Параметр','Фактическое значение'],[
        ('Сегмент',cfg['role_value']),
        ('Бакет / объект','hh-lake / raw/it_vacancies_2024.csv'),
        ('Длина объекта (байт)',s.get('s3_content_length','н/д')),
        ('S3 ETag',s.get('s3_etag','н/д')),
        ('Вакансий целевого сегмента',s['selected_vacancies']),
        ('Регионов для анализа',', '.join(analysis['three_regions'])),
    ],[205,306])
    para('MapReduce читает CSV из S3 потоковыми чанками и применяет явный фильтр варианта. DuckDB выполняет независимый SQL-фильтр к тому же объекту RustFS.')
    section('2. Частоты навыков, пар, троек и зависимость от размера стека')
    rows=[]
    for size in (5,10,20):
        a,b=sums[size]
        rows.append([size,a['selected_vacancies'],a['single_occurrences'],a['pair_occurrences'],a['triple_occurrences'],
                     a['distinct_1'],a['distinct_2'],a['distinct_3'],'ДА'])
    make_table(['Стек','Вакансий','Один','Пары','Тройки','Уник. 1','Уник. 2','Уник. 3','Совпало'],rows,
               [37,61,60,60,60,59,59,59,56])
    para('В каждой вакансии при m уникальных навыках возникает m одиночных сочетаний, C(m,2)=m(m−1)/2 пар и C(m,3)=m(m−1)(m−2)/6 троек. Поэтому число пар и особенно троек растёт нелинейно с длиной стека.')
    para('Для эксперимента ограничения стека применяются после сортировки уникальных нормализованных навыков. Для содержательных зарплатных и региональных выводов используются все навыки, без ограничения размера стека.')
    for size in (1,2,3):
        rows=_top_counts(ROOT/f'results/mapreduce/stack_20/skills_{size}.csv',8)
        section(f'Наиболее частые сочетания: {size} навык(а/ов), стек 20')
        make_table(['Навыки','Частота'],[
            (' + '.join(r[f'skill_{j}'] for j in range(1,size+1)),r['frequency']) for r in rows
        ],[415,96])
    section('3. Верификация независимых реализаций')
    para('Автоматическое сравнение выполнялось для всех отсортированных ключей и их частот (одиночные, пары, тройки) отдельно на каждом размере стека. Все три результата совпали полностью.')
    section('4. Анализ зарплат')
    make_table(['Показатель','Значение'],[
        ('Вакансий сегмента',analysis['variant_vacancies']),
        ('Вакансий с положительной зарплатой в RUB',analysis['vacancies_with_rub_salary']),
        ('Общая медиана, RUB',analysis['median_rub']),
        ('Минимум наблюдений для сочетания',analysis['paid_combination_min_support'])
    ],[325,186])
    para('Для вакансии с двумя границами используется середина вилки, с одной — известная граница. Неуказанные зарплаты и иные валюты исключены. Разница медиан считается относительно самого частого одиночного навыка внутри пары или тройки, на вакансиях с известной рублёвой зарплатой.')
    for typ in ('pairs','triples'):
        for direction,rutitle in (('increase','Повышающие'),('decrease','Понижающие')):
            p=ROOT/f'results/analysis/salary_{typ}_{direction}.csv'
            vals=_read_csv(p)[:8]
            section(f'{rutitle} медианную зарплату: {typ}')
            rows=[]
            for r in vals:
                k=2 if typ=='pairs' else 3
                rows.append(['+'.join(r[f'skill_{j}'] for j in range(1,k+1)),r['n'],r['base_skill'],r['base_median'],r['combo_median'],r['delta_rub']])
            make_table(['Сочетание','n','База','Мед. базы','Мед. сочет.','Δ RUB'],rows,
                       [184,28,94,68,69,68])
    para('Связь навыков с зарплатой является описательной, а не причинной. На оценки влияют регион, seniority, специализация и селективность публикации зарплат.')
    section('5. Региональный анализ')
    rs=_read_csv(ROOT/'results/analysis/regions_summary.csv')
    make_table(['Регион','Вакансии','С зарплатой','Медиана RUB','Сред. навыков'],[
        [r['region'],r['vacancies'],r['salary_known'],r['median_salary_rub'],r['avg_skills']] for r in rs
    ],[167,80,92,94,78])
    skill_rows=_read_csv(ROOT/'results/analysis/regions_top_skills.csv')
    make_table(['Регион','Навык','Вакансий','Доля %'],[
        [r['region'],r['skill'],r['vacancies'],r['share_pct']] for r in skill_rows if
        sum(1 for x in skill_rows[:skill_rows.index(r)] if x['region']==r['region'])<5
    ],[140,195,86,90])
    for category in ('pairs','triples'):
        details=_read_csv(ROOT/f'results/analysis/regions_top_{category}.csv')
        grouped=defaultdict(list)
        for r in details:
            if len(grouped[r['region']])<3:
                kk=2 if category=='pairs' else 3
                combo=' + '.join(r[x] for x in ('a','b','c')[:kk])
                grouped[r['region']].append([r['region'],combo,r['vacancies']])
        section('Региональные сочетания: '+('пары' if category=='pairs' else 'тройки'))
        make_table(['Регион','Сочетание навыков','Вакансий'],
                   [item for reg in grouped for item in grouped[reg]],[157,263,91])
    para('Полные региональные таблицы одиночных навыков, пар и троек включены в results/analysis и сохранены в бакете.')
    valid=[r for r in rs if r.get('median_salary_rub','') not in ('','NULL')]
    if len(valid)>=2:
        highest=max(valid,key=lambda r:float(r['median_salary_rub']))
        lowest=min(valid,key=lambda r:float(r['median_salary_rub']))
        para(f"Наблюдение по данным: наиболее высокая медиана среди сравниваемых регионов — {highest['region']} ({highest['median_salary_rub']} RUB), наиболее низкая — {lowest['region']} ({lowest['median_salary_rub']} RUB). Это описательное сравнение без поправки на стаж и грейд.")
    section('6. Профилирование времени и RAM: не менее трёх повторов')
    br=[]
    for size in (5,10,20):
        for method in ('mapreduce','duckdb'):
            rr=groups[(method,str(size))]
            vals=[float(x['seconds']) for x in rr]
            mem=[float(x['peak_rss_mb']) for x in rr]
            br.append([method,size,len(rr),f'{statistics.median(vals):.2f}',f'{min(vals):.2f}—{max(vals):.2f}',
                       f'{statistics.median(mem):.2f}',f'{max(mem):.2f}'])
    make_table(['Метод','Стек','Повт.','Медиана с','Диапазон с','Мед. MB','Макс. MB'],br,
               [90,44,46,80,94,78,79])
    para('Время — настенные секунды; память — выборочный пик суммарного RSS родительского процесса и дочерних процессов (интервал 100 мс). Это приблизительное измерение нагрузки процесса, а не общесистемной памяти.')
    # Show all actual optimization experiments, including unsuccessful ones.
    experiments = [
        ('optimization.csv', 'Воркеры: 1 против 2'),
        ('optimization_batch_size.csv', 'Размер батча: 250 против 1000'),
        ('optimization_reducer.csv', 'Редьюсер: SQLite на каждом чанке против объединения в памяти'),
    ]
    section('7. Бонус: экспериментальная оптимизация MapReduce')
    found_any = False
    for filename, experiment_name in experiments:
        opt_path = ROOT / 'results' / filename
        if not opt_path.exists():
            continue
        opts = _read_csv(opt_path)
        variants = defaultdict(list)
        for record in opts:
            if str(record.get('returncode')) == '0':
                variants[record['configuration']].append(record)
        if len(variants.get('baseline', [])) < 3 or len(variants.get('optimized', [])) < 3:
            continue
        found_any = True
        def med(k, col):
            return statistics.median(float(x[col]) for x in variants[k])
        before = med('baseline', 'seconds')
        after = med('optimized', 'seconds')
        mbefore = med('baseline', 'peak_rss_mb')
        mafter = med('optimized', 'peak_rss_mb')
        para(experiment_name + ' (' + filename + ')')
        detail = []
        for label in ('baseline','optimized'):
            rec = variants[label][0]
            conf = f"{label}; {rec.get('workers', '?')} ворк."
            if 'batch_rows' in rec:
                conf += f"; батч {rec['batch_rows']}"
            if 'reduce_mode' in rec:
                conf += f"; редьюсер {rec['reduce_mode']}"
            detail.append([conf, len(variants[label]), f"{med(label,'seconds'):.2f}",
                           f"{med(label,'peak_rss_mb'):.2f}"])
        make_table(['Конфигурация','Повт.','Мед. время, с','Мед. RSS, МиБ'],
                   detail,[211,50,125,125])
        change = (after / before - 1) * 100
        para(f'Изменение времени: {change:+.2f}%; коэффициент ускорения: {before/after:.2f}; '
             f'изменение измеренного RSS: {mafter-mbefore:+.2f} МиБ. '
             + ('Ускорение подтверждено на этих повторах.' if after < before
                else 'Эта конфигурация НЕ ускорила расчёт.'))
    if not found_any:
        para('Не найдено экспериментов с как минимум тремя успешными запусками каждой конфигурации.')
    section('Команды проверки и отказоустойчивость')
    para('python -m hh_analytics.cli prove')
    para('python -m hh_analytics.cli mapreduce --stack 10 --workers 2 --simulate-failure 1')
    para('python -m hh_analytics.cli duckdb --stack 10')
    para('python -m hh_analytics.cli verify --stack 10')
    para('python -m hh_analytics.cli benchmark --stacks 5,10,20 --trials 3')
    section('Скриншоты фактического выполнения')
    imgs=sorted((ROOT/'docs/screenshots').glob('*.png')) if (ROOT/'docs/screenshots').exists() else []
    if not imgs:
        para('СКРИНШОТЫ НЕ ДОБАВЛЕНЫ. Перед сдачей добавьте изображения панели RustFS, результатов S3, терминала проверки совпадений и профилирования в docs/screenshots и перегенерируйте PDF.')
    for p in imgs:
        from PIL import Image as PilImage
        im=PilImage.open(p)
        w,h=im.size
        maxw,maxh=500,400
        scale=min(maxw/w,maxh/h,1)
        story.append(Paragraph(escape(p.name),caption))
        story.append(Image(str(p),width=w*scale,height=h*scale))
        story.append(Spacer(1,12))
    def footer(canvas,doc):
        canvas.setFont('HHRussian',7)
        canvas.drawString(42,26,'Аналитика вакансий 1С — вариант 8')
        canvas.drawRightString(553,26,f'Страница {doc.page}')
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    return path
