"""Track project milestones, run checks and request an independent review."""
from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from ely.core.scope import current_scope
from ely.kernel import Risk, tool

from .quality import Quality

if TYPE_CHECKING:
    from ely.app import App

class ProjectQualityMixin:
    app: App | None

    def _quality(self):
        goal = self._active(current_scope())
        if not goal or not goal.get('work_session'):
            raise ValueError('нужно активное поручение владельца')
        quality = Quality(self.work, goal['id'])
        root = quality.load().get('root')
        if root and not any(Path(root).resolve() == r.resolve() or r.resolve() in Path(root).resolve().parents for r in self._project_roots()):
            raise ValueError('корень проекта больше не разрешён')
        return quality

    def _project_roots(self):
        entry = self.app.registry.plugins.get('local_web') if self.app else None
        roots = getattr(getattr(entry, 'instance', None), 'ide_roots', None)
        if callable(roots):
            return roots()
        return [Path(self.ctx.cfg.paths.home) / 'sandbox']

    @tool("Register an existing project artifact inside root and summarize decisions. Use brief, "
          "content, design, architecture and implementation in order as applicable.", risk=Risk.WRITE)
    def goal_project_stage(self, root: str, stage: str, artifact: str, summary: str) -> str:
        path = Path(root).expanduser().resolve()
        if not path.is_dir() or not any(path == r.resolve() or r.resolve() in path.parents for r in self._project_roots()):
            return 'Корень проекта вне разрешённых каталогов IDE.'
        try:
            file = Path(artifact).expanduser()
            return self._quality().stage(path, stage, file if file.is_absolute() else path / file, summary)
        except (ValueError, OSError) as error:
            return f'Этап не принят: {error}'

    @tool("Run project checks in root. Pass a JSON array of objects with kind (lint, test, "
          "browser) and argv (program and argument list). Code needs lint and tests. Slides need "
          "lint and browser. No shell.", risk=Risk.DANGER)
    def goal_project_check(self, commands: str) -> dict:
        try:
            return self._quality().checks(json.loads(commands))
        except (ValueError, OSError) as error:
            return {'ok': False, 'reason': str(error)}

    @tool("Review the current project against its brief and checks. Resolve blocking findings "
          "before claiming success.", risk=Risk.SAFE)
    def goal_project_review(self) -> dict:
        entry = self.app.registry.plugins.get('verify') if self.app else None
        reviewer = getattr(getattr(entry, 'instance', None), 'review_changes', None)
        if not callable(reviewer):
            return {'ok': False, 'reason': 'независимый ревьюер недоступен'}
        try:
            return self._quality().review(reviewer)
        except (ValueError, OSError) as error:
            return {'ok': False, 'reason': str(error)}

    def _quality_missing(self, goal):
        if not goal.get('work_session'):
            return ''
        try:
            return Quality(self.work, goal['id']).missing()
        except (OSError, ValueError) as error:
            return f'Не удалось подтвердить качество: {error}'
