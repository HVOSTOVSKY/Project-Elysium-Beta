"""Hand off a running Linux panel to a separately launched desktop."""

import json
import os
import socket
import struct
import subprocess
import sys
import threading
from contextlib import contextmanager


def address(home):
    info = home.stat()
    return f"\0ely-panel-{os.geteuid()}-{info.st_dev}-{info.st_ino}"


def _peer(sock):
    return struct.unpack(
        "iII", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    )


def _same_user(sock):
    return _peer(sock)[1] == os.geteuid()


@contextmanager
def publish(app):
    registry = getattr(app, "registry", None)
    web = registry.channels.get("local_web") if registry else None
    if not sys.platform.startswith("linux") or not web or web.server is None:
        yield
        return

    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(address(app.cfg.paths.home))
        listener.listen(4)
        listener.settimeout(0.25)
        stop = threading.Event()

        def serve():
            while not stop.is_set():
                try:
                    peer, _ = listener.accept()
                except TimeoutError:
                    continue
                with peer:
                    peer.settimeout(0.5)
                    if _same_user(peer) and web.server is not None:
                        try:
                            peer.sendall(
                                json.dumps([web.port, web.access_key]).encode()
                            )
                        except (ConnectionError, TimeoutError):
                            continue

        worker = threading.Thread(target=serve, name="ely-panel", daemon=True)
        worker.start()
        try:
            yield
        finally:
            stop.set()
            worker.join()


def connect(home):
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
        peer.settimeout(3)
        peer.connect(address(home))
        if not _same_user(peer) or _peer(peer)[0] != int(
            (home / "serve.lock").read_text()
        ):
            raise PermissionError("Unexpected panel process")
        port, key = json.loads(peer.recv(1024))
        if (
            type(port) is not int
            or not 0 < port < 65536
            or not isinstance(key, str)
            or not key
        ):
            raise ValueError("Incomplete panel response")
        return port, key


def open_window(cfg):
    home = cfg.paths.home
    binary = home / "app/bin/elysium-desktop"
    if not binary.is_file() or binary.resolve() != binary:
        raise ValueError("Missing or redirected desktop binary")
    port, key = connect(home)
    env = dict(
        os.environ,
        ELY_WORKSTATION_PORT=str(port),
        ELY_WORKSTATION_KEY=key,
        ELY_WORKSTATION_PYTHON=sys.executable,
        ELY_HOME=str(home),
        ELY_LOCALE=cfg.locale,
    )
    return subprocess.run([str(binary)], env=env).returncode
