'Elysium'
from __future__ import annotations

import hashlib
import json
import logging
import re
import textwrap
from collections.abc import Callable
from typing import TYPE_CHECKING

from ely.core.personal import owner_scopes

from .library import Skill, parse
from .suggest import asks, explicit_route, format_hint, task_text

TASK = re.compile(
    r"^(?:please[,\s]+|(?:can|could) you\s+|how (?:do|can) I\s+|help me\s+"
    r"|(?:start|create|build|write|review|check|fix|explain|restore|recover)\b"
    r"|请|帮我|创建|开始|检查|修复|どうすれば)"
    r"|(?:ください|作って|始めて|お願い(?:します)?|してほしい)[。！？!?\s]*$"
    r'|помоги|сдела|созда|напиши|напиш|исправ|почини|найди|поищи|проверь|настрой|нарис|объясни|реализ|добав|разберись|как\s+(?:мне\s+)?(?:сделать|настроить|проверить|создать|найти)', re.I,
)

def identity(name: str) -> int:
    return int(hashlib.sha256(name.encode()).hexdigest()[:15], 16)

class ProcedureRAG:
    if TYPE_CHECKING:
        from ely.app import App
        app: App | None
        all: Callable[[], list[Skill]]
        find: Callable[[str], Skill | None]

    def semantic_rows(self, scope: str) -> list[tuple[str, int, int, str, str]]:
        if scope != 'default':
            return []
        rows = []
        for cached in self.all():
            try:
                raw = cached.path.read_bytes()
                current = parse(cached.path)
                if not current or current.stage not in ('tested', 'core') or cached.path.read_bytes() != raw:
                    continue
            except OSError as error:
                logging.getLogger(__name__).debug('процедура недоступна: %s', error)
                continue
            version = hashlib.sha256(raw).hexdigest()[:24]

            pieces = textwrap.wrap(current.body, 700, break_long_words=False, break_on_hyphens=False)
            for number, body in enumerate(pieces):
                text = json.dumps({'name': current.name, 'stage': current.stage, 'version': version,
                                   'origin': cached.origin, 'description': current.description, 'procedure': body}, ensure_ascii=False)
                rows.append(('procedure', identity(current.name), number, scope, text))
        return rows

    def valid_procedure(self, ref: int, text: str, scope: str) -> bool:
        if scope != 'default':
            return False
        try:
            data = json.loads(text)
            skill = self.find(str(data.get('name') or ''))
            if not skill or identity(skill.name) != ref:
                return False
            current = parse(skill.path)
            return bool(current and current.stage in ('tested', 'core') and current.stage == data.get('stage')
                        and hashlib.sha256(skill.path.read_bytes()).hexdigest()[:24] == data.get('version'))
        except (ValueError, AttributeError, OSError):
            return False

    def semantic_hint(self, text: str, scope: str, already: set[str]) -> tuple[str, list[str]]:
        app = getattr(self, 'app', None)
        text = task_text(text)
        if scope not in owner_scopes(app) or not asks(text) or not TASK.search(text) or explicit_route(text):
            return '', []
        registry = getattr(app, 'registry', None)
        memory = getattr(registry.plugins.get('memory'), 'instance', None) if registry else None
        if not memory:
            return '', []
        if prepare := getattr(memory, 'prepare_procedures', None):
            prepare()
        if ready := getattr(memory, 'procedures_ready', None):
            if not ready():
                return '', []
        lookup = getattr(memory, 'procedure_matches', None)
        matches = lookup(text, 8) if lookup else memory._semantic(text, 'default', 8)
        for _score, kind, ref, result in matches:
            if kind != 'procedure' or not self.valid_procedure(ref, result, 'default'):
                continue
            data = json.loads(result)
            name = data['name']
            if name in already or f"{scope}:{name}" in already:
                continue
            cfg = getattr(app, "cfg", None) or getattr(getattr(self, "ctx", None), "cfg", None)
            return format_hint([name], getattr(cfg, "locale", "ru")), [name]
        return '', []
