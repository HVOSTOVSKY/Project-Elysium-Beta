"""Send a notification through the local owner panel."""

import argparse
import json
import os
import urllib.request
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path

PANEL = "http://127.0.0.1:8770/api/notify"


def say(text: str, files: list[str] | None = None) -> dict:
    payload = json.dumps(
        {"text": text, "files": files or []}, ensure_ascii=False
    ).encode()
    headers = {"Content-Type": "application/json"}
    if "ELY_PANEL_SESSION" not in os.environ:
        request = urllib.request.Request(PANEL, data=payload, headers=headers)
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    headers["X-Session"] = os.environ["ELY_PANEL_SESSION"]
    port = int(os.environ.get("ELY_PANEL_PORT", "8765"))
    with closing(HTTPConnection("127.0.0.1", port, timeout=30)) as connection:
        connection.request("POST", "/api/notify", payload, headers)
        response = connection.getresponse()
        if response.status != 200:
            return {"ok": False, "status": response.status}
        return json.load(response)["reply"]


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("text", nargs="*")
    cli.add_argument("--file", action="append", default=[])
    args = cli.parse_args()
    text = " ".join(args.text).strip()
    files = [str(Path(f).expanduser().resolve()) for f in args.file]
    if not text and not files:
        cli.error("Provide a message or a file.")
    try:
        answer = say(text, files)
    except (OSError, ValueError, KeyError) as error:
        print(f"Notification failed ({type(error).__name__})")
        return 1
    print(answer)
    return 0 if answer.get("ok") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
