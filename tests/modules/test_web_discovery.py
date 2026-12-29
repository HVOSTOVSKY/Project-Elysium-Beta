"""Find a page reader without mixing up search, publishing, or conversations."""

from contextlib import closing
from pathlib import Path
from shutil import copytree
from types import SimpleNamespace

import pytest

from ely.app import App
from ely.core.scope import reset_session, set_session
from ely.kernel import Config


@pytest.fixture
def profile(tmp_path):
    for source in ("modules/agent/toolbox", "modules/integrations/web"):
        copytree(source, tmp_path / "plugins" / Path(source).name)
    with closing(App(Config.load(tmp_path / "ely.toml"))) as app:
        app.registry.tools["publish_article"] = SimpleNamespace(
            name="publish_article", description="Опубликовать статью на сайте",
            owner="publisher", core=False, params={},
        )
        yield app


@pytest.mark.parametrize(("query", "target"), [
    ("загрузить страницу сайта", "web_fetch"),
    ("Прочитай содержимое по ссылке", "web_fetch"),
    ("read a web page", "web_fetch"),
    ("网页内容读取", "web_fetch"),
    ("ページの本文を取得", "web_fetch"),
    ("найти информацию в интернете", "web_search"),
    ("search the web", "web_search"),
    ("在网上搜索", "web_search"),
    ("ウェブで検索", "web_search"),
])
def test_discovery_activates_one_session(profile, query, target):
    find = profile.registry.tools["tool_search"].fn
    with (closing(profile.agent(session_id="first")) as a,
          closing(profile.agent(session_id="second")) as b):
        token = set_session("first")
        try:
            answer = find(query, limit=1)
        finally:
            reset_session(token)
        assert answer.startswith(target + " · "), answer
        assert target in a.active
        assert target not in b.active


def test_hidden_reader_never_resurfaces(profile):
    find = profile.registry.tools["tool_search"].fn
    assert find("publish_article", limit=1).startswith("publish_article · ")
    profile.bus.on("tools.hidden", lambda e: e.data["names"].append("web_fetch"))
    assert "web_fetch" not in find("загрузить страницу сайта")
    assert "web_fetch" not in find("web_fetch")
