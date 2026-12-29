"""Verify presentations against observable results."""

import re

CATEGORIES = ['defect', 'requirement', 'preference', 'process', 'hypothesis']

def numbered(source):
    return "\n".join(f"L{i}|{line}" for i, line in enumerate(source.split("\n"), 1))

def calibrate(report, source):
    if not isinstance(report, dict) or not isinstance(report.get('findings'), list):
        return {'complete': False, 'findings': [], 'reason': 'Ревьюер не вернул список замечаний'}
    items = []
    lines = source.split("\n")
    errors = []
    for index, item in enumerate(report['findings'], 1):
        if not isinstance(item, dict):
            errors.append(f"{index} (формат)")
            continue
        kind, level, quote = item.get('category'), item.get('severity'), item.get('evidence')
        if (kind not in CATEGORIES or level not in ('critical', 'important', 'minor')
                or not isinstance(item.get('detail'), str) or not item['detail'].strip()
                or not isinstance(quote, str)):
            errors.append(f"{index} (формат)")
            continue
        if level == 'important' and kind in ('preference', 'process', 'hypothesis'):
            item = dict(item, severity='minor', original_severity=level)
        match = re.fullmatch(r'L([1-9][0-9]{0,5})', quote.strip())
        if match and int(match[1]) <= len(lines):
            quote = lines[int(match[1]) - 1].strip()
            item = dict(item, evidence=quote[:280], line=int(match[1]))
        if item['severity'] != 'minor' and (not quote.strip() or quote not in source or
                                           (match and int(match[1]) > len(lines))):
            errors.append(f"{index} (нет подтверждения в тексте)")
            item = dict(item, verified=False)
        if item not in items:
            items.append(item)
    items.sort(key=lambda item: ('critical', 'important', 'minor').index(item['severity']))
    if errors:
        return {"complete": False, "findings": items, "reason": "Проверь замечания №" + ", ".join(errors)}
    return dict(report, findings=items)
