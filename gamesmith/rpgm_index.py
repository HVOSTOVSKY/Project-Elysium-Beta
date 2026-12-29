"""Index RPG Maker MV and MZ project metadata for the game menu."""
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict

C_TEXT_CONT, C_COMMENT_CONT = 401, 408
C_COND = 111
C_SWITCH = 121
C_VARIABLE = 122
C_TRANSFER = 201
C_SCRIPT, C_SCRIPT_CONT = 355, 655
C_PLUGIN_MV, C_PLUGIN_MZ = 356, 357

CMP = {0: '==', 1: '>=', 2: '<=', 3: '>', 4: '<', 5: '!='}
OP = {0: '=', 1: '+=', 2: '-=', 3: '*=', 4: '/=', 5: '%='}

RE_SW = re.compile(r'\$gameSwitches\s*\.\s*(?:set)?[Vv]alue\s*\(\s*(\d+)|\\[sS]\[(\d+)\]')
RE_VAR = re.compile(r'\$gameVariables\s*\.\s*(?:set)?[Vv]alue\s*\(\s*(\d+)|\\[vV]\[(\d+)\]')


class ProtectedData(Exception):
    """Indicate that a third-party packer protects the game data."""


def is_protected(obj):
    return isinstance(obj, dict) and 'data' in obj and 'bid' in obj and 'uid' in obj


def load(path):
    with open(path, encoding='utf-8-sig') as f:
        obj = json.load(f)
    if is_protected(obj):
        raise ProtectedData(os.path.basename(path))
    return obj


def find_data_dir(root):
    for cand in (os.path.join(root, 'www', 'data'), os.path.join(root, 'data')):
        if os.path.isdir(cand):
            return cand
    raise FileNotFoundError(f'не найдена папка data в {root}')


def fingerprint(root):
    """Check the game data version before using cached controls."""
    directory = find_data_dir(root)
    digest = hashlib.sha256()
    for name in sorted(n for n in os.listdir(directory) if n.endswith('.json')):
        info = os.stat(os.path.join(directory, name))
        digest.update(f'{name}:{info.st_size}:{info.st_mtime_ns}\n'.encode('utf-8'))
    return digest.hexdigest()[:20]


def clean_text(t):
    """Strip control sequences from dialogue."""
    if not isinstance(t, str):
        return ''
    return re.sub(r'\\[A-Za-z]+\[[^\]]*\]|\\[.|^!><$]', '', t).strip()


def nearby_text(cmds, pos, radius=7):
    """Find dialogue explaining the purpose of a nearby event flag."""
    out = []
    for c in cmds[max(0, pos - radius):min(len(cmds), pos + radius + 1)]:
        if c.get('code') in (C_TEXT_CONT, C_COMMENT_CONT):
            t = clean_text((c.get('parameters') or [''])[0])
            if t:
                out.append(t)
    return ' / '.join(out)[:180]


def scan_page(cmds, where, sw, var, tp):
    """Collect switch references while processing a list of event commands."""
    cmds = cmds or []
    for i, c in enumerate(cmds):
        code, p = c.get('code'), c.get('parameters') or []

        if code == C_SWITCH and len(p) >= 3:
            for sid in range(p[0], min(p[1], p[0] + 200) + 1):
                sw[sid]['w'].append((where, 'ON' if p[2] == 0 else 'OFF', nearby_text(cmds, i)))

        elif code == C_VARIABLE and len(p) >= 4:
            operand = p[4] if len(p) > 4 else None
            for vid in range(p[0], min(p[1], p[0] + 200) + 1):
                sw_op = OP.get(p[2], '=')
                sw_val = operand if p[3] == 0 else None
                var[vid]['w'].append((where, sw_op, sw_val, nearby_text(cmds, i)))

        elif code == C_COND and p:
            if p[0] == 0 and len(p) >= 3:
                sw[p[1]]['r'].append((where, 'ON' if p[2] == 0 else 'OFF', nearby_text(cmds, i)))
            elif p[0] == 1 and len(p) >= 5:
                val = p[3] if p[2] == 0 else None
                var[p[1]]['r'].append((where, CMP.get(p[4], '?'), val, nearby_text(cmds, i)))

        elif code == C_TRANSFER and len(p) >= 4 and p[0] == 0:
            tp.append((p[1], p[2], p[3], where))

        elif code in (C_SCRIPT, C_SCRIPT_CONT, C_PLUGIN_MV, C_PLUGIN_MZ):
            blob = ' '.join(str(x) for x in p)
            for m in RE_SW.finditer(blob):
                sw[int(m.group(1) or m.group(2))]['s'].append(where)
            for m in RE_VAR.finditer(blob):
                var[int(m.group(1) or m.group(2))]['s'].append(where)


def map_info(mapinfos, mid):
    """Handle MapInfos.json arrays and mappings with string keys."""
    if isinstance(mapinfos, dict):
        v = mapinfos.get(str(mid)) or mapinfos.get(mid)
    else:
        v = mapinfos[mid] if 0 <= mid < len(mapinfos) else None
    return v if isinstance(v, dict) else {}


def new_ref():
    return {'w': [], 'r': [], 's': []}


def scan_project(root):
    d = find_data_dir(root)
    system = load(os.path.join(d, 'System.json'))
    mapinfos = load(os.path.join(d, 'MapInfos.json'))
    sw, var, tp = defaultdict(new_ref), defaultdict(new_ref), []

    for ce in load(os.path.join(d, 'CommonEvents.json')) or []:
        if isinstance(ce, dict):
            scan_page(ce.get('list'), f"общее событие «{ce.get('name') or ce.get('id')}»", sw, var, tp)

    try:
        for troop in load(os.path.join(d, 'Troops.json')) or []:
            if isinstance(troop, dict):
                for pg in troop.get('pages') or []:
                    if isinstance(pg, dict):
                        scan_page(pg.get('list'), f"бой «{troop.get('name') or troop.get('id')}»", sw, var, tp)
    except FileNotFoundError:
        pass

    map_names, nmaps = {}, 0
    for fn in sorted(os.listdir(d)):
        m = re.fullmatch(r'Map(\d{3,4})\.json', fn)
        if not m:
            continue
        mid = int(m.group(1))
        info = map_info(mapinfos, mid)
        mname = info.get('name') or f'карта {mid}'
        map_names[mid] = mname
        nmaps += 1
        try:
            mdata = load(os.path.join(d, fn))
        except ProtectedData:
            raise
        except (OSError, ValueError):
            continue
        if not isinstance(mdata, dict):
            continue
        for ev in (mdata.get('events') or []):
            if not isinstance(ev, dict):
                continue
            for pi, page in enumerate(ev.get('pages') or []):
                if isinstance(page, dict):
                    scan_page(page.get('list'),
                              f"«{mname}» → «{ev.get('name') or ev.get('id')}» стр.{pi + 1}", sw, var, tp)
    return d, system, mapinfos, map_names, sw, var, tp, nmaps


def db_list(d, fname, kind):
    """Collect descriptions and icons for items, weapons, armor, skills and actors."""
    try:
        rows = load(os.path.join(d, fname))
    except FileNotFoundError:
        return []
    out = []
    for e in rows or []:
        if not isinstance(e, dict) or not (e.get('name') or '').strip():
            continue
        out.append({
            'id': e['id'], 'k': kind, 'n': e['name'],
            'd': clean_text(e.get('description', ''))[:200],
            'ic': e.get('iconIndex', 0), 'pr': e.get('price', 0),
        })
    return out


def summarize(ref_map, names, kind):
    """Summarize raw references for display in the menu."""
    out = []
    total = len(names)
    for i in range(1, total):
        rec = ref_map.get(i)
        name = (names[i] or '').strip() if i < total else ''
        if not rec and not name:
            continue
        rec = rec or new_ref()
        nw, nr, ns = len(rec['w']), len(rec['r']), len(rec['s'])
        ctx = ''
        for tup in rec['r'] + rec['w']:
            if tup[-1]:
                ctx = tup[-1]
                break
        item = {'id': i, 'k': kind, 'n': name, 'w': nw, 'r': nr, 's': ns,
                'ctx': ctx, 'score': nr * 3 + nw + ns}
        if rec['w']:
            item['at'] = [t[0] for t in rec['w'][:5]]
        if kind == 'v':
            vals = sorted({(t[1], t[2]) for t in rec['r'] if t[2] is not None},
                          key=lambda t: (t[1], t[0]))
            item['cmp'] = [f'{c} {v}' for c, v in vals[:12]]
        else:
            item['sets'] = sorted({t[1] for t in rec['w']})
        out.append(item)
    return out


def build_index(root):
    t0 = time.time()
    d, system, mapinfos, map_names, sw, var, tp, nmaps = scan_project(root)
    engine = 'MZ' if os.path.isdir(os.path.join(root, 'data')) else 'MV'

    dest = defaultdict(int)
    for mid, x, y, _ in tp:
        dest[(mid, x, y)] += 1
    hot = sorted(dest.items(), key=lambda kv: -kv[1])[:60]

    idx = {
        'v': 1,
        'source_fingerprint': fingerprint(root),
        'engine': engine,
        'title': system.get('gameTitle', ''),
        'built': int(t0),
        'switches': summarize(sw, system.get('switches') or [], 's'),
        'variables': summarize(var, system.get('variables') or [], 'v'),
        'items': db_list(d, 'Items.json', 'i')
                 + db_list(d, 'Weapons.json', 'w')
                 + db_list(d, 'Armors.json', 'a'),
        'skills': db_list(d, 'Skills.json', 'k'),
        'actors': [{'id': a['id'], 'n': a['name'], 'nick': a.get('nickname', '')}
                   for a in (load(os.path.join(d, 'Actors.json')) or []) if isinstance(a, dict)],
        'maps': [{'id': mid, 'n': nm, 'p': map_info(mapinfos, mid).get('parentId', 0)}
                 for mid, nm in sorted(map_names.items())],
        'hotspots': [{'map': m, 'x': x, 'y': y, 'n': c, 'name': map_names.get(m, f'карта {m}')}
                     for (m, x, y), c in hot],
        'terms': {'params': (system.get('terms') or {}).get('params', [])},
    }
    from gamesmith.workshop import actions
    idx['actions'] = actions(root)
    idx['stats'] = {'maps': nmaps, 'switches': len(idx['switches']),
                    'variables': len(idx['variables']), 'items': len(idx['items']),
                    'transfers': len(tp), 'sec': round(time.time() - t0, 2)}
    return idx


if __name__ == '__main__':
    root = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else None
    try:
        idx = build_index(root)
    except ProtectedData as e:
        print(f'данные зашифрованы протектором (по файлу {e}).')
        print('статический индекс невозможен — нужен сбор из запущенной игры через отладочный порт.')
        sys.exit(2)
    s = idx['stats']
    print(f"движок {idx['engine']} | «{idx['title']}»")
    print(f"карт {s['maps']}, переключателей {s['switches']}, переменных {s['variables']}, "
          f"предметов {s['items']}, телепортов {s['transfers']} — за {s['sec']} c")
    if out:
        with open(out, 'w', encoding='utf-8') as f:
            json.dump(idx, f, ensure_ascii=False, separators=(',', ':'))
        print(f"индекс: {out} ({os.path.getsize(out) / 1024:.0f} КБ)")
    else:
        top = sorted(idx['variables'], key=lambda x: -x['score'])[:3]
        for v in top:
            print(f"\n  var #{v['id']} «{v['n'] or '(без имени)'}»  вес {v['score']}")
            print(f"    пишут {v['w']}, читают {v['r']}, в скриптах {v['s']}")
            if v.get('cmp'):
                print(f"    сравнивают с: {', '.join(v['cmp'])}")
            if v['ctx']:
                print(f"    рядом: {v['ctx'][:110]}")
