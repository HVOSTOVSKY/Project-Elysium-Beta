"""Check local package installations."""
import hashlib
from zipfile import ZipFile

import pytest

from ely.install import install


def bundle(tmp_path, extra=None):
    path = tmp_path / 'demo.zip'
    with ZipFile(path, 'w') as archive:
        archive.writestr('demo/plugin.toml', 'name="demo"')
        archive.writestr('demo/plugin.py', 'raise RuntimeError("do not import")')
        if extra:
            archive.writestr(extra, 'pass')
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def test_install_only_once(tmp_path):
    path, digest = bundle(tmp_path)
    home = tmp_path / 'Пробный профиль'
    with pytest.raises(ValueError):
        install(path, '0' * 64, home)
    assert not home.exists()
    target = install(path, digest, home)
    assert target == home / 'plugins/demo'
    (target / 'plugin.py').write_text('preserve')
    with pytest.raises(FileExistsError):
        install(path, digest, home)
    assert (target / 'plugin.py').read_text() == 'preserve'


@pytest.mark.parametrize('extra', ['../extra.py', 'elsewhere/plugin.py', 'demo/bad.txt',
                                   'demo/PLUGIN.py', 'demo/aux.py', 'demo/sub/file.py'])
def test_invalid_layout(tmp_path, extra):
    path, digest = bundle(tmp_path, extra)
    with pytest.raises(ValueError):
        install(path, digest, tmp_path)
    assert not (tmp_path / 'plugins/demo').exists()
    assert not (tmp_path / 'extra.py').exists()


def test_complete_gm_package_can_be_installed(tmp_path):
    from tools.package_modules import package

    path = package("gm", tmp_path)
    target = install(path, hashlib.sha256(path.read_bytes()).hexdigest(), tmp_path)
    assert (target / "pet_care.py").is_file() and (target / "pets.py").is_file()


@pytest.mark.parametrize(("name", "count"), [("demo", 129), ("gm", 257)])
def test_file_count_remains_bounded(tmp_path, name, count):
    path = tmp_path / f"{name}.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr(f"{name}/plugin.toml", f'name="{name}"')
        archive.writestr(f"{name}/plugin.py", "pass")
        for i in range(count - 2):
            archive.writestr(f"{name}/part_{i}.py", "pass")
    with pytest.raises(ValueError, match="file count"):
        install(path, hashlib.sha256(path.read_bytes()).hexdigest(), tmp_path)
    assert not (tmp_path / "plugins").exists()
