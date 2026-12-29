import os
import sys
from pathlib import Path

import pytest

if sys.platform != "linux":
    collect_ignore_glob = ["test_*.py"]

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Give each test its own configuration and cache."""
    for var, sub in (('XDG_CONFIG_HOME', 'config'), ('XDG_DATA_HOME', 'data'),
                     ('XDG_CACHE_HOME', 'cache'), ('XDG_STATE_HOME', 'state')):
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.delenv('GAMESMITH_HOME', raising=False)
    monkeypatch.delenv('GAMESMITH_STEAM_ROOT', raising=False)
    monkeypatch.delenv('GAMESMITH_ELYSIUM_PORT', raising=False)
    monkeypatch.delenv('GAMESMITH_RUNTIMES', raising=False)
    monkeypatch.setenv('GAMESMITH_ELYSIUM_HOME', str(tmp_path / 'no-elysium'))
    import tempfile
    with tempfile.TemporaryDirectory(prefix='gsr') as runtime:
        monkeypatch.setenv('XDG_RUNTIME_DIR', runtime)
        from gamesmith import steam
        monkeypatch.setattr(steam, 'STEAM_ROOTS', (str(tmp_path / 'no-steam'),))
        monkeypatch.setattr(steam, 'SYSTEM_COMPAT_DIRS', ())
        monkeypatch.setattr(steam, 'HOME', str(tmp_path / 'home'))
        yield tmp_path


@pytest.fixture
def sysinfo():
    """Simulate a Wayland session with NVIDIA graphics and required dependencies."""
    return {
        'gpu': {'vendor': 'nvidia', 'name': 'RTX', 'driver': '565', 'proprietary': True,
                'hybrid': False, 'offload': None, 'count': 1},
        'vulkan': [{'name': 'NVIDIA GeForce RTX 4070', 'type': 'discrete', 'vendor_id': '0x10de',
                    'driver': 'NVIDIA', 'driver_info': '565'}],
        'displays': [{'name': 'DP-1', 'w': 2560, 'h': 1440}],
        'distro': {'name': 'Arch Linux', 'id': 'arch', 'pm': 'pacman', 'immutable': False},
        'gamescope_features': ['--force-grab-cursor', '--scaler', '--filter', '--mangoapp'],
        'nvidia_modeset': True,
        'session': {'wayland': True, 'type': 'wayland', 'compositor': 'KWin (Wayland)'},
        'tools': {'umu-run': True, 'wine': True, 'gamescope': True, 'gamemoderun': True,
                  'mangohud': True, 'vulkaninfo': True, 'protontricks': False, 'steam': False},
        'mixed_dpi': False, 'primary': {'w': 2560, 'h': 1440},
        'userns_restricted': False, 'ptrace_scope': 1,
    }


@pytest.fixture(scope='session', autouse=True)
def qt_app():
    """Reuse a single QApplication throughout the test session."""
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        yield None
        return
    yield QApplication.instance() or QApplication([])
