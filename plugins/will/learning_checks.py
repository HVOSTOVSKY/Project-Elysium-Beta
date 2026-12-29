'Elysium'
from __future__ import annotations

import hashlib
import json
import time
import uuid

from .learning import Outcome

CATALOG_TRIGGER = 'полный каталог стикеров, перечень наклеек'
CATALOG_CHECK = 'catalog-completeness-v1'
CATALOG_RULE = ("Для полного каталога стикеров используй list_stickers(query='*', offset=...) "
                "и пройди все страницы; первые 12 строк не весь набор. Для выбора учитывай смысл и паузу между отправками.")

def catalog_check(pack, *, scope: str = 'will') -> tuple[Outcome, dict]:
    run_id = uuid.uuid4().hex
    criterion = 'каждый ключ ровно один раз в страницах по 12, редкие доступны по точному ключу'
    expected = [str(r['emotion']) for r in pack.rows] if pack else []
    actual: list[str] = []
    if pack:
        for offset in range(0, len(pack.rows), 12):
            actual.extend(line.split(' → ', 1)[0] for line in pack.describe('*', offset).splitlines() if ' → ' in line and not line.startswith('Показаны '))
    ok = bool(expected) and len(set(expected)) == len(expected) and expected == actual \
        and all(pack.pick(key) for key in expected)
    fingerprint = hashlib.sha256(json.dumps(pack.rows if pack else [], sort_keys=True).encode()).hexdigest()[:24]
    limits = f'Проверено для каталога {pack.name if pack else "нет"}, версия {fingerprint}; не разрешает отправку без подходящего контекста.'
    evidence = [{'type': 'checker', 'checker': CATALOG_CHECK, 'criterion': criterion,
                 'expected': len(expected), 'actual': len(actual), 'digest': fingerprint, 'limits': limits}]
    outcome = Outcome(run_id, scope, f'will-check-{run_id}', run_id, None, 'check',
                      'validated' if ok else 'failed', evidence,
                      f'Каталог: {len(actual)}/{len(expected)} ключей, проверка {"прошла" if ok else "не прошла"}',
                      'сохранить узкий урок' if ok else 'исправить каталог, не объявлять его полным', time.time())
    return outcome, {'trigger': CATALOG_TRIGGER, 'rule': CATALOG_RULE, 'limits': limits}

def checked_rule(lesson: dict, observations: list[dict]) -> bool:
    """Keep arbitrary claims unverified even when a separate check passes."""
    if lesson['rule'] != CATALOG_RULE or lesson['trigger'] != CATALOG_TRIGGER or not observations:
        return False
    for observation in observations:
        if observation['status'] != 'validated' or observation['kind'] != 'check':
            continue
        for evidence in json.loads(observation['evidence']):
            if evidence.get('type') == 'checker' and evidence.get('checker') == CATALOG_CHECK \
                    and evidence.get('expected', 0) > 0 and evidence.get('expected') == evidence.get('actual') \
                    and evidence.get('limits') == lesson['limits']:
                return True
    return False
