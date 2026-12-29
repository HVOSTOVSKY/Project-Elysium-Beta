"""Boundaries between visible narrative, optional choices and internal records."""

import re

INTERNAL_MARK = (
    r"(?:^[ \t*_>]*)?[\[【［]\s*/?\s*(?:запис[ьи]\b|records?\b|記録|记录|紀錄)"
    r"|<\||</?(?:think(?:ing)?|analysis|tool_call|reasoning)\b"
)
CHOICE_TITLE = (
    r"^[ \t>*_]*(?:🎲[ \t]*)?(?:варианты(?: действий)?|choices|options|選択肢|选项|選項)"
    r"[*_ \t]*[:：]"
)
RECORDS = re.compile(INTERNAL_MARK, re.I | re.M)
EXTRAS = re.compile(INTERNAL_MARK + "|" + CHOICE_TITLE, re.I | re.M)
