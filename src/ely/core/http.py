"""Minimal HTTP client using the standard library."""

from __future__ import annotations

import contextlib
import http.client
import json
import logging
import socket
import ssl
import threading
import time
import urllib.parse
from collections.abc import Generator, Iterator
from typing import Any

from ely.core import quiet

log = logging.getLogger("ely.http")


class HTTPError(RuntimeError):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body


class _Response:


    def __init__(self, response: http.client.HTTPResponse,
                 connection: http.client.HTTPConnection,
                 sock: socket.socket | None = None):
        self._response = response
        self._connection = connection


        self._sock = sock if sock is not None else connection.sock
        self.status = response.status

    def read(self, amount: int | None = None) -> bytes:
        return self._response.read(amount)

    def readline(self) -> bytes:
        return self._response.readline()

    def __iter__(self):
        return iter(self._response)

    def close(self) -> None:
        try:
            self._response.close()
        except AttributeError:


            pass
        finally:
            self._connection.close()

    def abort(self) -> None:

        sock = self._sock or getattr(self._connection, "sock", None)
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


def _connection(parts: urllib.parse.SplitResult,
                timeout: float) -> http.client.HTTPConnection:
    host = parts.hostname
    if not host:
        raise ConnectionError(f"в URL нет адреса сервера: {parts.geturl()}")
    if parts.scheme == "https":
        return http.client.HTTPSConnection(
            host, parts.port, timeout=timeout,
            context=ssl.create_default_context())
    if parts.scheme == "http":
        return http.client.HTTPConnection(host, parts.port, timeout=timeout)
    raise ConnectionError(f"неподдерживаемая схема URL: {parts.scheme}")


def _abort_guard(conn, abort):

    if abort is None:
        return None
    stop = threading.Event()

    def _watch() -> None:
        while not abort.wait(0.1):
            if stop.is_set():
                return
        sock = getattr(conn, "sock", None)
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    thread = threading.Thread(target=_watch, daemon=True)
    thread.start()
    return stop


def _stop_guard(guard) -> None:

    if guard is not None:
        guard.set()


def _request(method: str, url: str, *, data: dict | None = None,
             headers: dict | None = None, timeout: float = 60.0,
             connect_timeout: float | None = None,
             read_timeout: float | None = None,
             redirects: int = 5, abort=None):

    body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
    request_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        **(headers or {}),
    }
    parts = urllib.parse.urlsplit(url)
    connect = connect_timeout if connect_timeout is not None else timeout
    read = read_timeout if read_timeout is not None else timeout
    conn = _connection(parts, connect)
    try:
        conn.connect()
        if conn.sock is None:
            raise ConnectionError(f"{url}: соединение открыто без сокета")
        try:
            conn.sock.settimeout(read)
        except (AttributeError, OSError) as error:
            log.warning("не удалось установить таймаут чтения %.1f с для %s: %s",
                        read, url, error)
            raise ConnectionError(
                f"{url}: не удалось установить таймаут чтения: {error}") from error
        target = urllib.parse.urlunsplit(("", "", parts.path or "/",
                                          parts.query, ""))
        conn.request(method, target, body=body, headers=request_headers)


        raw_sock = conn.sock


        guard = _abort_guard(conn, abort)
        try:
            response = conn.getresponse()
        except Exception as error:


            if abort is not None and abort.is_set():
                conn.close()
                raise ConnectionError(f"{url}: прервано по команде") from error
            raise
        finally:
            _stop_guard(guard)
        if abort is not None and abort.is_set():
            conn.close()
            raise ConnectionError(f"{url}: прервано по команде")
        if response.status in {301, 302, 303, 307, 308} and redirects > 0:
            location = response.getheader("Location")
            response.read()
            conn.close()
            if location:
                destination = urllib.parse.urljoin(url, location)
                redirected_method = method
                redirected_data = data
                if response.status == 303 or (response.status in {301, 302}
                                               and method == "POST"):
                    redirected_method, redirected_data = "GET", None
                destination_parts = urllib.parse.urlsplit(destination)

                def origin(value) -> tuple[str, str, int | None]:
                    default_port = {"http": 80, "https": 443}.get(value.scheme.lower())
                    return (value.scheme.lower(), (value.hostname or "").lower(),
                            value.port or default_port)

                redirected_headers = dict(headers or {})
                if origin(parts) != origin(destination_parts):
                    if redirected_data is not None:
                        raise HTTPError(response.status, "отправка данных на другой адрес запрещена")


                    sensitive = {"authorization", "proxy-authorization", "cookie", "x-api-key"}
                    redirected_headers = {
                        key: value for key, value in redirected_headers.items()
                        if key.lower() not in sensitive
                    }
                return _request(
                    redirected_method, destination, data=redirected_data,
                    headers=redirected_headers, timeout=timeout,
                    connect_timeout=connect_timeout, read_timeout=read_timeout,
                    redirects=redirects - 1, abort=abort)
        if response.status >= 400:
            error_body = response.read().decode("utf-8", "replace")
            raise HTTPError(response.status, error_body)
        return _Response(response, conn, raw_sock)
    except HTTPError:
        conn.close()
        raise
    except (TimeoutError, OSError, http.client.HTTPException) as error:
        conn.close()
        raise ConnectionError(f"{url}: {error}") from error


@contextlib.contextmanager
def _watch_read(response: _Response, abort: threading.Event | None) -> Iterator[None]:
    if abort is None:
        yield
        return
    done = threading.Event()

    def watch() -> None:
        while not done.wait(0.05):
            if abort.is_set():
                try:
                    response.abort()
                except Exception as error:  # noqa: BLE001
                    log.warning("обрыв запроса не удался: %s", error)
                return

    watcher = threading.Thread(target=watch, daemon=True, name="ely-http-abort")
    watcher.start()
    try:
        yield
    finally:
        done.set()
        watcher.join(timeout=0.25)


def post_json(url: str, data: dict, *, headers: dict | None = None,
              timeout: float = 60.0, connect_timeout: float | None = None,
              read_timeout: float | None = None,
              total_timeout: float | None = None,
              abort: threading.Event | None = None) -> Any:

    started = time.monotonic()
    connect = min(connect_timeout or timeout, total_timeout or timeout)
    read = min(read_timeout or timeout, total_timeout or timeout)
    with _request("POST", url, data=data, headers=headers, timeout=timeout,
                  connect_timeout=connect, read_timeout=read,
                  abort=abort) as response, _watch_read(response, abort):
        chunks: list[bytes] = []
        while True:
            if abort is not None and abort.is_set():
                raise ConnectionError(f"{url}: прервано по команде")
            if total_timeout is not None and time.monotonic() - started >= total_timeout:
                raise ConnectionError(f"{url}: исчерпан общий таймаут {total_timeout:.1f} с")
            try:
                chunk = response.read(64 * 1024)
            except (TimeoutError, OSError) as error:
                if abort is not None and abort.is_set():
                    raise ConnectionError(f"{url}: прервано по команде") from error
                raise ConnectionError(f"{url}: таймаут чтения: {error}") from error
            except (AttributeError, ValueError) as error:


                if abort is not None and abort.is_set():
                    raise ConnectionError(f"{url}: прервано по команде") from error
                raise
            if not chunk:
                break
            chunks.append(chunk)


        if abort is not None and abort.is_set():
            raise ConnectionError(f"{url}: прервано по команде")
        return json.loads(b"".join(chunks).decode("utf-8", "replace") or "{}")


def post_stream(url: str, data: dict, *, headers: dict | None = None,
                timeout: float = 900.0, connect_timeout: float = 10.0,
                read_timeout: float | None = None,
                total_timeout: float | None = None,
                abort: threading.Event | None = None
                ) -> Generator[str, None, None]:

    started = time.monotonic()
    read = min(read_timeout or timeout, total_timeout or timeout)
    with _request("POST", url, data=data, headers=headers, timeout=timeout,
                  connect_timeout=min(connect_timeout, timeout),
                  read_timeout=read, abort=abort) as response, _watch_read(response, abort):
        while True:
            if abort is not None and abort.is_set():
                raise ConnectionError(f"{url}: прервано по команде")
            if total_timeout is not None and \
                    time.monotonic() - started >= total_timeout:
                raise ConnectionError(
                    f"{url}: исчерпан общий таймаут {total_timeout:.1f} с")
            try:
                raw = response.readline()
            except (TimeoutError, OSError, AttributeError, ValueError) as error:
                if abort is not None and abort.is_set():
                    raise ConnectionError(f"{url}: прервано по команде") from error
                raise ConnectionError(f"{url}: поток оборвался: {error}") from error
            if not raw:
                break
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line:
                yield line
        if abort is not None and abort.is_set():
            raise ConnectionError(f"{url}: прервано по команде")


def get_json(url: str, *, headers: dict | None = None, timeout: float = 30.0,
             connect_timeout: float | None = None,
             read_timeout: float | None = None) -> Any:
    with _request("GET", url, headers=headers, timeout=timeout,
                  connect_timeout=connect_timeout,
                  read_timeout=read_timeout) as response:
        return json.loads(response.read().decode("utf-8", "replace") or "{}")


def get_ok(url: str, *, timeout: float = 5.0) -> bool:
    try:
        with _request("GET", url, timeout=timeout) as response:
            return 200 <= response.status < 300
    except Exception as fault:
        quiet.warn(log, "http.get_ok: %s", fault)
        return False


def stream_lines(url: str, data: dict, *, headers: dict | None = None,
                 timeout: float = 900.0, connect_timeout: float = 10.0,
                 read_timeout: float | None = None) -> Iterator[str]:

    with _request("POST", url, data=data, headers=headers, timeout=timeout,
                  connect_timeout=min(connect_timeout, timeout),
                  read_timeout=read_timeout or timeout) as response:
        for raw in response:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line:
                yield line
