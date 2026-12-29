"""Suggest games from the player's own library and play history."""
import re
from collections import Counter
import statistics
import time

from gamesmith.language import journal as tr

DAY = 86400.0
RECENT_DAYS = 21
TYPICAL = {'renpy': 30, 'kirikiri': 30, 'rpgmaker-mv': 45, 'rpgmaker-mz': 45, 'rpgmaker-rgss': 45,
           'wolfrpg': 45, 'godot': 45, 'unity': 60, 'unreal': 75}
CALM = re.compile(r'спокой|расслаб|л[её]гк|уют|отдох|почита|истори|сюжет|новелл|тих|\b(?:calm|relax\w*|cozy|story|quiet)\b|のんびり|物語|ゆったり|轻松|剧情|安静', re.I)
DRIVE = re.compile(r'экшен|динам|драйв|пострел|адренал|бодр|быстр\w* темп|бой|сраж|\b(?:action|fast.paced|combat|shooter)\b|アクション|戦闘|动作|战斗|刺激', re.I)
STORY_ENGINES = {'renpy', 'kirikiri', 'rpgmaker-mv', 'rpgmaker-mz', 'rpgmaker-rgss', 'wolfrpg'}
ACTION_ENGINES = {'unreal', 'unity', 'godot'}


def _ago(seconds):
    days = seconds / DAY
    if days < 1:
        return tr("today")
    if days < 2:
        return tr("yesterday")
    if days < 30:
        return tr("days", n=int(days))
    return tr("months", n=int(days // 30))


def _mins(m):
    return tr("mins", n=round(m)) if m < 90 else tr("hours", n=m / 60)


def suggest(games, sessions, notes, *, minutes=None, mood='', now=None, limit=8):
    """Explain whether to continue, start, revisit or retry each suggestion."""
    now = time.time() if now is None else now
    if minutes is None and re.search(r'коротк|на полчаса|минут на 20|ненадолго|\b(?:short|half an hour|quick)\b|短時間|短め|半小时|短时间', mood, re.I):
        minutes = 30
    calm, drive = bool(CALM.search(mood)), bool(DRIVE.search(mood))
    by_root = {}
    for s in sessions:
        if s.get('state') == 'ended' and (s.get('duration_seconds') or 0) >= 60:
            by_root.setdefault(s['root'], []).append(s)
    titles = Counter(g["name"] for g in games)
    last_note = {}
    for n in sorted(notes, key=lambda n: n.get('created') or 0):
        if n.get('root') or titles[n['name']] == 1:
            last_note[n.get('root') or n['name']] = n
    rows = []
    for g in games:
        runs = by_root.get(g['root'], [])
        total = sum(s['duration_seconds'] for s in runs) / 60
        last = max((s.get('finished') or s['started'] for s in runs), default=None)
        usual = statistics.median([s['duration_seconds'] / 60 for s in runs]) if runs else None
        noted = last_note.get(g['root']) or last_note.get(g['name'])
        recent = last is not None and now - last <= RECENT_DAYS * DAY
        if recent and (noted or total >= 45):
            kind, score = 'continue', 3.0 + max(0.0, 1 - (now - last) / (RECENT_DAYS * DAY))
        elif not runs:
            kind, score = 'new', 2.0
        elif total >= 30:
            kind, score = 'return', 1.5
        else:
            kind, score = 'tried', 0.6
        why = []
        if kind == 'continue':
            why.append(tr("continue", ago=_ago(now - last)))
            if noted:
                why.append(tr("latest", text=noted["text"][:120]))
        elif kind == 'return':
            why.append(tr("return", total=_mins(total), ago=_ago(now - last)))
        else:
            why.append(tr(kind))
        expected = usual or TYPICAL.get(g.get('engine'), 45)
        fits = None
        if minutes:
            fits = expected <= minutes * 1.25
            score += 1.5 if fits else -1.5
            if fits:
                key = "fits" if usual else "typical"
            else:
                key = "long" if usual else "estimate"
            why.append(tr(key, duration=_mins(expected), minutes=minutes))
        engine = g.get('engine') or ''
        if calm and engine in STORY_ENGINES:
            score += 1.2
            why.append(tr("calm"))
        if drive and engine in ACTION_ENGINES:
            score += 1.2
            why.append(tr("action"))
        if (calm and engine in ACTION_ENGINES) or (drive and engine in STORY_ENGINES):
            score -= 0.6
        rows.append({'name': g['name'], 'engine': engine, 'label': g.get('label', ''), 'kind': kind,
                     'why': tr("separator").join(why), 'fits': fits, 'usual_minutes': round(usual) if usual else None,
                     'last_note': noted['text'][:200] if noted else '', '_score': score})
    rows.sort(key=lambda r: (-r['_score'], r['name'].casefold()))
    return [{k: v for k, v in r.items() if k != '_score'} for r in rows[:max(1, min(50, limit))]]


def from_library(minutes=None, mood='', limit=8):
    """Generate recommendations from the active library and session history."""
    from gamesmith import library
    from gamesmith.sessions import recommendation_history
    games = library.available(library.load())
    return suggest(games, *recommendation_history(), minutes=minutes, mood=mood, limit=limit)
