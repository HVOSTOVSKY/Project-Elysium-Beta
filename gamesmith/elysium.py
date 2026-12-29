"""Pass a draft to the local Elysium window on explicit player request."""
import configparser
import os
import shlex
import shutil
import socket
import struct
import subprocess
import sys
from pathlib import Path

from gamesmith.language import journal as tr
from gamesmith.sessions import NOTE_LIMIT, describe

MAX_DRAFT_BYTES = 16_384


def discussion(game, notes, history, *, hints=False):
    name = ' '.join(str(game['name']).split())
    lines = [tr("hint" if hints else "discuss", game=name)]
    if history:
        lines.append(tr("last", session=describe(history[0])))
    if notes:
        lines.append(tr("recent"))
        lines.extend(tr("quote", text=row["text"][:NOTE_LIMIT]) for row in notes[:3])
    return '\n\n'.join(lines)


def _desktop():
    if binary := shutil.which('elysium-desktop'):
        return binary
    data = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
    entry = configparser.ConfigParser(interpolation=None)
    try:
        entry.read(data / 'applications/elysium-desktop.desktop', encoding='utf-8')
        argv = shlex.split(entry['Desktop Entry']['Exec'])
    except (KeyError, ValueError, configparser.Error):
        argv = []
    if argv and Path(argv[0]).is_absolute() and os.access(argv[0], os.X_OK):
        return argv[0]
    raise RuntimeError('Не найден исполняемый файл десктопа Элизиума.')


def _deliver_draft(raw: bytes) -> bool:
    if not (hasattr(socket, 'AF_UNIX') and hasattr(socket, 'SO_PEERCRED') and hasattr(os, 'getuid')):
        return False
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR') or '/tmp')
    address = str(runtime / 'elysium-desktop.sock')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(3)
        try:
            peer.connect(address)
        except (FileNotFoundError, ConnectionRefusedError):
            return False
        _, uid, _ = struct.unpack('3i', peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != os.getuid():
            raise RuntimeError('Локальное окно Элизиума принадлежит другому пользователю.')
        peer.sendall(b'draft\n' + raw)
        peer.shutdown(socket.SHUT_WR)
        if peer.recv(16).strip() != b'ok':
            raise RuntimeError('Открытая версия Элизиума не приняла черновик.')
        return True


def _profile_launcher():
    from ely.workstation import executable_name

    module = Path(__file__).resolve()
    if module.parts[-5:] != ("plugins", "gamesmith", "app", "gamesmith", "elysium.py"):
        return None
    home = module.parents[4]
    for name, expected in (("ELY_HOME", home), ("GAMESMITH_ELYSIUM_HOME", home),
                           ("GAMESMITH_HOME", home / "gamesmith")):
        if not os.environ.get(name) or Path(os.environ[name]).resolve() != expected:
            raise RuntimeError(tr("profile_error"))
    launcher = home / "run.py"
    binary = home / "bin" / executable_name()
    if any(not path.is_file() or path.resolve() != path for path in (launcher, binary)):
        raise RuntimeError(tr("missing"))
    return launcher


def open_draft(text):
    raw = text.encode('utf-8')
    if not text.strip() or len(raw) > MAX_DRAFT_BYTES:
        raise ValueError(tr("invalid"))
    launcher = _profile_launcher()
    if launcher:
        argv = [sys.executable, "-I", "-B", str(launcher), "gamesmith", "draft"]
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("ELY_WORKSTATION_", "GAMESMITH_"))}
    else:
        if _deliver_draft(raw):
            return
        argv, env = [_desktop(), "--chat-draft-stdin"], None
    proc = subprocess.Popen(argv, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, start_new_session=True)
    with proc.stdin as pipe:
        pipe.write(raw)
    try:
        code = proc.wait(timeout=2 if launcher else .25)
    except subprocess.TimeoutExpired:
        from threading import Thread
        Thread(target=proc.wait, daemon=True).start()
    else:
        if code:
            raise RuntimeError(tr("failed", exit_code=code))
