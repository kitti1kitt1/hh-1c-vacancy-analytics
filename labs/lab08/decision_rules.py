import re

def decide(name, description):
    # Приоритет названия: упоминания коллег в описании не меняют грейд вакансии.
    patterns = [
        ("lead", r"\b(?:team\s*lead|tech\s*lead|lead|лид(?:ер)?(?:а|ом|у)?|руководител[ьяею])\b"),
        ("senior", r"\b(?:senior|sr\.?|сеньор\w*|сениор\w*|старш(?:ий|ая|его|его\s+специалиста))\b"),
        ("middle", r"\b(?:middle|mid|мидл\w*|средн(?:ий|его)\s+разработчик\w*)\b"),
        ("junior", r"\b(?:junior|jr\.?|джуниор\w*|младш(?:ий|ая|его)|стаж[её]р\w*)\b"),
    ]
    def norm(s): return s.lower().replace("ё","е")
    grade = "unknown"
    for text in (norm(name), norm(description)):
        grade = next((v for v,p in patterns if re.search(p,text,re.I)), "unknown")
        if grade != "unknown": break
    text = norm(name + " " + description)
    if re.search(r"\b(?:гибрид\w*|hybrid)\b",text): fmt = "гибрид"
    elif re.search(r"\b(?:удален\w*|дистанционн\w*|remote|в\s+онлайн)\b",text): fmt = "удалённо"
    elif re.search(r"\b(?:в\s+офисе|из\s+офиса|офисный\s+формат|офисная\s+работа|on[- ]?site)\b",text): fmt = "офис"
    else: fmt = "не указано"
    return grade, fmt
