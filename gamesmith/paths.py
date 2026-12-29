"""Resolve GameSmith data and cache paths using XDG conventions."""
import os
import re
import tempfile

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
OVERLAY_DIR = os.path.join(PKG_DIR, 'overlay')
ASSETS_DIR = os.path.join(PKG_DIR, 'assets')
HOME = os.path.expanduser('~')


def _xdg(var, fallback):
    val = os.environ.get(var, '').strip()
    return val if val and os.path.isabs(val) else os.path.join(HOME, fallback)


def _base(kind):
    portable = os.environ.get('GAMESMITH_HOME', '').strip()
    if portable:
        return os.path.join(os.path.abspath(os.path.expanduser(portable)), kind)
    var, fallback = {
        'config': ('XDG_CONFIG_HOME', '.config'),
        'data': ('XDG_DATA_HOME', os.path.join('.local', 'share')),
        'cache': ('XDG_CACHE_HOME', '.cache'),
        'state': ('XDG_STATE_HOME', os.path.join('.local', 'state')),
    }[kind]
    return os.path.join(_xdg(var, fallback), 'gamesmith')


def config_dir():
    return _base('config')


def data_dir():
    return _base('data')


def cache_dir():
    return _base('cache')


def state_dir():
    return _base('state')


def runtimes_dir():
    """Locate downloads for NW.js, Godot engines and mod loaders."""
    return os.environ.get('GAMESMITH_RUNTIMES') or os.path.join(data_dir(), 'runtimes')


def runtime_search_dirs():
    """Search the configured and adjacent runtime directories for existing builds."""
    out = [runtimes_dir()]
    legacy = os.path.join(os.path.dirname(PKG_DIR), 'runtimes')
    if os.path.isdir(legacy) and os.path.realpath(legacy) != os.path.realpath(out[0]):
        out.append(legacy)
    return out


def mods_cache_dir():
    return os.path.join(runtimes_dir(), 'mods')


def prefixes_dir():
    return os.path.join(data_dir(), 'prefixes')


def logs_dir():
    return os.path.join(state_dir(), 'logs')


def xdg_data_home():
    """Return the shared user data directory used by games."""
    return _xdg('XDG_DATA_HOME', os.path.join('.local', 'share'))


def ensure(path):
    os.makedirs(path, exist_ok=True)
    return path


def safe_name(name, limit=80):
    """Make a safe file or directory name without separators or control characters."""
    s = re.sub(r'[\x00-\x1f/\\:*?"<>|]+', '_', str(name or '')).strip().lstrip('.')
    return (s[:limit].rstrip() or 'game')


def atomic_write(path, data, encoding='utf-8'):
    """Replace files atomically so interrupted writes preserve the previous version."""
    ensure(os.path.dirname(path) or '.')
    with tempfile.TemporaryDirectory(dir=os.path.dirname(path) or '.', prefix='.save-') as folder:
        tmp = os.path.join(folder, 'data')
        with open(tmp, 'wb') as f:
            f.write(data if isinstance(data, bytes) else data.encode(encoding))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
