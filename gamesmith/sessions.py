"""Track launches, sessions and VRAM handovers independently of the window."""
import errno
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from gamesmith import paths
from gamesmith.language import journal as tr

NOTE_LIMIT = 700


def describe(session):
    states = {"starting", "running", "ended", "failed", "unconfirmed", "interrupted"}
    state = session["state"]
    status = tr("state_" + state if state in states else "state_unknown")
    duration = session.get('duration_seconds')
    if duration is not None:
        minutes, seconds = divmod(duration, 60)
        status += " · " + tr("elapsed", minutes=minutes, seconds=seconds)
    if session.get('exit_code') not in (0, None):
        status += " · " + tr("code", exit_code=session["exit_code"])
    return status


@contextmanager
def _game_lock(game):
    home = Path(os.environ.get('GAMESMITH_ELYSIUM_HOME') or os.environ.get('ELY_HOME') or paths.state_dir()).expanduser()
    if not home.is_dir():
        yield ''
        return
    from ely.core.heavy import Busy, heavy_job

    keep = bool(game.get('keep_eliza'))
    try:
        with heavy_job(home, 'GameSmith: ' + game['name'], keep_model=keep):
            yield ('Элиза рядом: модель не выгружается.' if keep else _release_model())
    except Busy as error:
        raise RuntimeError(f'Элизиум занят. {error}') from error


def _release_model():
    address = os.environ.get('GAMESMITH_ELYSIUM_PORT')
    if not address:
        return ''
    port = int(address)
    if not 1 <= port <= 65535:
        raise ValueError('Некорректный порт Элизиума')
    request = urllib.request.Request(
        f'http://127.0.0.1:{port}/api/control',
        data=b'{"action":"model_game_release"}',
        headers={'Content-Type': 'application/json'}, method='POST')
    if key := os.environ.get("GAMESMITH_RELEASE_KEY"):
        request.add_header("X-GameSmith-Release", key)

    class LocalOnly(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), LocalOnly())
    try:
        with opener.open(request, timeout=85) as response:
            value = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 400:
            value = json.load(error)
            if value.get('error') == 'неизвестное или недоступное действие':
                return 'Текущий демон Элизиума не поддерживает выгрузку из GameSmith.'
        raise RuntimeError(f'Элизиум не подтвердил выгрузку модели: {error}') from error
    except urllib.error.URLError as error:
        if getattr(error.reason, 'errno', None) == errno.ECONNREFUSED:
            return 'Элизиум выключен; запускаю игру.'
        raise RuntimeError(f'Элизиум не подтвердил выгрузку модели: {error}') from error
    if not value.get('ok'):
        raise RuntimeError(value.get('error') or value.get('result') or
                           'Элизиум не подтвердил выгрузку модели.')
    return value.get('result', '')


def _database():
    path = os.path.join(paths.ensure(paths.state_dir()), 'sessions.sqlite3')
    db = sqlite3.connect(Path(path).absolute().as_uri(), uri=True)
    try:
        db.row_factory = sqlite3.Row
        _init_schema(db)
    except BaseException:
        db.close()
        raise
    return db


_ACTIVE = "state IN ('starting', 'running')"


def _init_schema(db: sqlite3.Connection) -> None:
    objects = {row[0] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'index')"
    )}
    required = {'sessions', 'progress', 'sessions_root', 'sessions_active', 'progress_game'}
    if required <= objects and any(row[1] == 'monitor' for row in db.execute('PRAGMA table_info(sessions)')):
        return
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('''CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY, root TEXT, name TEXT, engine TEXT, runner TEXT,
            started REAL, finished REAL, exit_code INTEGER, log TEXT, state TEXT,
            monitor INTEGER)''')
        db.execute('''CREATE TABLE IF NOT EXISTS progress (
            id INTEGER PRIMARY KEY, root TEXT NOT NULL, name TEXT NOT NULL,
            session_id INTEGER, created REAL NOT NULL, text TEXT NOT NULL)''')
        db.execute('CREATE INDEX IF NOT EXISTS progress_game ON progress(root, id)')
        db.execute('CREATE INDEX IF NOT EXISTS sessions_root ON sessions(root, id)')
        db.execute(f'CREATE INDEX IF NOT EXISTS sessions_active ON sessions(id) WHERE {_ACTIVE}')
        if 'monitor' not in {row[1] for row in db.execute('PRAGMA table_info(sessions)')}:
            db.execute('ALTER TABLE sessions ADD COLUMN monitor INTEGER')


@contextmanager
def _journal():
    from ely.core.game_journal import records

    home = os.environ.get("GAMESMITH_ELYSIUM_HOME")
    peer = None
    games = []
    state = Path(paths.state_dir()).absolute()
    if (home and state == Path(home).absolute() / "gamesmith/state"
            and not state.is_symlink() and not state.parent.is_symlink()):
        from gamesmith import steam
        peer = Path(home) / "gamesmith.sqlite"
        if peer.is_file():
            games = [("steam:" + g["appid"], g["root"], g["name"]) for g in steam.installed()]
    with closing(_database()) as db:
        yield db, records(db, peer, games, launcher=True)


def library_stats():
    from ely.core.game_journal import summaries

    with _journal() as (db, data):
        return summaries(db, data)


def activity(entry, summary):
    """Preserve older launch counters that predate the session journal."""
    count = max((entry.get('runs') or 0) + summary.get('compact', 0), summary.get('launches', 0))
    last = entry.get('last_played')
    if summary.get('last'):
        last = max(last or 0, summary['last'])
    return count, last


def recommendation_history():
    """Only load durations and the latest note needed for each recommendation."""
    from ely.core.game_journal import latest_notes

    with _journal() as (db, data):
        runs = [dict(row) for row in db.execute(f"""
            SELECT root, state, started, finished, round(finished-started) AS duration_seconds
            FROM ({data.sessions}) WHERE state='ended' AND finished-started>=60
        """)]
        notes = [dict(row) for row in db.execute(latest_notes(data))]
    return runs, notes


def history(limit=20, query='', *, active=False, root=None):
    limit = max(1, min(100, limit))
    needle = query.strip().casefold()
    result = []
    conditions = ['root=?'] if root is not None else []
    if active:
        conditions.append(_ACTIVE)
    where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
    with _journal() as (db, data):
        rows = db.execute(f'SELECT * FROM ({data.sessions})' + where + ' ORDER BY started DESC, id DESC',
                          (root,) if root is not None else ())
        for saved in rows:
            if needle and needle not in saved['name'].casefold():
                continue
            row = dict(saved)
            row.pop('monitor')
            end = row['finished']
            if end is None and row['state'] == 'running':
                end = time.time()
            row['duration_seconds'] = (round(max(0, end - row['started']))
                                       if end is not None else None)
            result.append(row)
            if len(result) >= limit:
                break
    return result


def add_note(game, text):
    from ely.core.game_journal import session_state

    text = text.strip()
    if not text or len(text) > NOTE_LIMIT:
        raise ValueError(tr("length", limit=NOTE_LIMIT))
    root = game['root']
    with closing(_database()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        recent = db.execute('SELECT id,state,monitor FROM sessions WHERE root=? ORDER BY id DESC LIMIT 1',
                            (root,)).fetchone()
        session = recent['id'] if recent and session_state(recent['state'], recent['monitor']) in ('running', 'ended') else None
        db.execute(
            'INSERT INTO progress(root,name,session_id,created,text) VALUES(?,?,?,?,?)',
            (root, game['name'], session, time.time(), text))


def notes(limit=20, query='', *, root=None):
    limit = max(1, min(100, limit))
    needle = query.strip().casefold()
    result = []
    with _journal() as (db, data):
        where = ' WHERE root=?' if root is not None else ''
        rows = db.execute(f'SELECT id,name,session_id,created,text FROM ({data.notes})' + where +
                          ' ORDER BY created DESC, abs(id) DESC, id DESC',
                          (root,) if root is not None else ())
        for row in rows:
            if not needle or needle in row['name'].casefold():
                result.append(dict(row))
                if len(result) >= limit:
                    break
    return result


def latest_log(root):
    with closing(_database()) as db:
        rows = db.execute('SELECT log FROM sessions WHERE root=? ORDER BY id DESC', (root,))
        for (log,) in rows:
            if log:
                for path in (log, log + '.monitor'):
                    if os.path.isfile(path):
                        return path
    return None


def _wait(game, proc, token):
    from gamesmith.procwatch import snapshot

    steam = bool(game.get('steam_appid'))
    if not steam:
        code = proc.wait()
        if not snapshot([game], session=token).get(game['root']):
            return code, 'ended'
    deadline = time.monotonic() + 60
    seen = not steam
    absent = 0
    while True:
        running = bool(snapshot([game], session=token if not steam else None).get(game['root']))
        seen |= running
        absent = 0 if running else absent + 1
        if seen and absent >= 3:
            return proc.poll(), 'ended'
        if not seen and (time.monotonic() >= deadline or proc.poll() not in (None, 0)):
            return proc.poll(), 'unconfirmed'
        time.sleep(2 if steam else 0.5)


def run(game, argv, env, log_path, started):
    from gamesmith.procwatch import SESSION_KEY
    from gamesmith.runners import start_command

    with closing(_database()) as db:
        with db:
            row = db.execute(
                'INSERT INTO sessions (root,name,engine,runner,started,log,state,monitor) '
                'VALUES (?,?,?,?,?,?,?,?)',
                (game['root'], game['name'], game.get('engine'), game.get('run'),
                 time.time(), log_path, 'starting', os.getpid())).lastrowid
        token = uuid.uuid4().hex
        proc = None
        try:
            with _game_lock(game) as note:
                proc = start_command(game, argv, dict(env, **{SESSION_KEY: token}), log_path)
                code, state = None, 'interrupted'
                try:
                    try:
                        started(proc.pid, note)
                        with db:
                            db.execute('UPDATE sessions SET state=? WHERE id=?', ('running', row))
                    finally:
                        code, state = _wait(game, proc, token)
                finally:
                    with db:
                        db.execute('UPDATE sessions SET finished=?,exit_code=?,state=? WHERE id=?',
                                   (time.time(), code, state, row))
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            if proc is not None:
                raise
            with db:
                db.execute('UPDATE sessions SET finished=?,state=? WHERE id=?',
                           (time.time(), 'failed', row))
            raise


def launch(game, argv, env, log_path):
    """Wait for startup confirmation while the monitor outlives the window."""
    with open(log_path + '.monitor', 'a', encoding='utf-8') as log:
        proc = subprocess.Popen(
            [sys.executable, '-m', 'gamesmith.sessions'], stdin=subprocess.PIPE,
            cwd=os.path.dirname(paths.PKG_DIR), env=dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if os.path.isabs(p))),
            stdout=subprocess.PIPE, stderr=log, start_new_session=True, text=True)
    with proc.stdin as pipe:
        json.dump([game, argv, env, log_path], pipe)
    with proc.stdout as pipe:
        line = pipe.readline()
    if not line:
        proc.wait()
        raise RuntimeError(f'Монитор запуска завершился. Подробности в {log_path}.monitor')
    result = json.loads(line)
    if result.get('error'):
        proc.wait()
        raise RuntimeError(result['error'])
    from threading import Thread
    Thread(target=proc.wait, daemon=True).start()
    return result['pid'], result['note']


def main():
    def respond(pid, note):
        try:
            print(json.dumps({'pid': pid, 'note': note}), flush=True)
        except BrokenPipeError:
            sys.stdout = open(os.devnull, 'w')

    try:
        run(*json.load(sys.stdin), respond)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        print(json.dumps({'error': str(error)}), flush=True)
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
