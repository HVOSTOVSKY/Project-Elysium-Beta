"""Exercise the packaged styles and chat template without a service or Telegram."""
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "modules/communications"


@pytest.mark.skipif(os.getenv("ELY_TEST_MINIAPP_BROWSER") != "1", reason="needs Playwright")
@pytest.mark.parametrize("surface", ["chat", "mini"])
def test_compact_view(surface):
    from modules.communications.local_web.page import localized_page

    subprocess.run(
        ["node", str(Path(__file__).with_name("compact_view.cjs"))],
        input=json.dumps({"html": localized_page("ru"), "root": str(WEB), "surface": surface}),
        text=True, check=True, timeout=50,
    )
