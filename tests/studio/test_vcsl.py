"""Test library downloads with a small sample collection."""
import hashlib
import io
import tarfile

import pytest

from tools.install_vcsl import install


def fixture():
    files = {"LICENSE": b"license", "Family/Keys/A/A_C4.wav": b"sound"}
    index = {name: [len(data), hashlib.sha256(data).hexdigest()] for name, data in files.items()}
    return files, index


def pack(files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        for name, data in files.items():
            item = tarfile.TarInfo("VCSL-test/" + name)
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
    stream.seek(0)
    return stream


def test_stream(tmp_path):
    files, index = fixture()
    files["../outside"] = b"ignore"
    files["script.py"] = b"ignore"
    folder = install(tmp_path, index, pack(files))
    assert sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()) == sorted(index)
    assert not (folder.parent / "outside").exists()
    with pytest.raises(FileExistsError):
        install(tmp_path, index, pack(files))


@pytest.mark.parametrize("failure", ["missing", "digest", "size"])
def test_abort(tmp_path, failure):
    files, index = fixture()
    if failure == "missing":
        files.pop("LICENSE")
    else:
        files["LICENSE"] = b"changed" if failure == "digest" else b"x"
    with pytest.raises(ValueError):
        install(tmp_path, index, pack(files))
    assert not (tmp_path / "music/samples/VCSL").exists()


def test_all_instrument_references():
    import re
    from pathlib import PurePosixPath

    from tools.install_vcsl import instruments, manifest

    index = manifest()
    maps = instruments()
    assert len(index) == 4232 and len(maps) == 165
    for name, text in maps.items():
        folder = PurePosixPath(name).parent
        samples = re.findall(r"sample=(.+?\.wav) ", text, re.I)
        assert samples and len(samples) == text.count("<region>")
        for sample in samples:
            assert str(folder / sample) in index


def test_local_source(tmp_path):
    files, index = fixture()
    source = tmp_path / "input"
    for name, data in files.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    maps = {"Family/Keys/A/A.sfz": "<region> sample=A_C4.wav"}
    target = install(tmp_path, index, source, maps)
    assert (target / "Family/Keys/A/A.sfz").read_text() == maps["Family/Keys/A/A.sfz"]


def test_sample_download_path(tmp_path, monkeypatch):
    from ely.studio import samples
    from tools.install_vcsl import manifest

    files, index = fixture()
    requests = []

    class Opener:
        def open(self, url, timeout):
            requests.append((url, timeout))
            return pack(files)

    monkeypatch.setattr(samples, 'build_opener', lambda handler: Opener())
    result = samples.install(tmp_path, index, None)
    assert (result / "LICENSE").read_bytes() == files["LICENSE"]
    assert requests == [(samples.URL, 60)]
    assert sum(row[0] for row in manifest().values()) == samples.AUDIO_BYTES
