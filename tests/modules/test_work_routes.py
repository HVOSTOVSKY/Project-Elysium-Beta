"""Explicit implementation requests in the four interface languages."""

import pytest

from modules.agent.goals.routing import direct_route, full_project


@pytest.mark.parametrize(
    "request_text",
    [
        "Do not use the coder",
        "Don’t use the coder",
        "Work without using the coder.",
        "Never use the coder",
        "请不要使用编程助手",
        "不用编程助手",
        "コーダーを使わないでください",
        "コーダーを使わずにお願いします",
        "Не используй кодера",
    ],
)
def test_local_implementation(request_text):
    assert direct_route(request_text) == "local"


@pytest.mark.parametrize(
    "text,workflow",
    [
        ("Build an HTML presentation, use the coder.", "presentation"),
        ("Please create a landing page using the coder", "presentation"),
        ("Implement a game. Use the coder", "engineering"),
        ("Создай сайт, используй кодера", "presentation"),
        ("请创建一个网页，使用编程助手。", "presentation"),
        ("开发一个插件，使用编程助手！", "engineering"),
        ("コーダーを使ってウェブサイトを作ってください。", "presentation"),
        ("コーダーを使ってアプリを作成してください。", "engineering"),
    ],
)
def test_coder_with_explicit_project(text, workflow):
    assert full_project(text) == workflow
    assert direct_route(text) == "explicit"


@pytest.mark.parametrize(
    "text",
    [
        "Do not create a site",
        "Don't build a game",
        "Do you know how to build a website?",
        "不要创建一个网页",
        "ウェブサイトを作らないでください",
        "Translate “Build a site, use the coder”",
        "翻译「创建网页，使用编程助手」",
        "Explain `Create a service using the coder`",
        "«Создай сайт, используй кодера»",
        "Create a PowerPoint presentation",
    ],
)
def test_no_implicit_handoff(text):
    assert full_project(text) is None
    assert direct_route(text) is None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Сделай слайд, используя Atlas Wave", "explicit"),
        ("Не используй Atlas", "local"),
        ("Use atlas_wave.", "explicit"),
        ("Do not use Atlas Wave", "local"),
        ("使用Atlas Wave。", "explicit"),
        ("不要使用Atlas Wave", "local"),
        ("Atlas Waveを使ってください", "explicit"),
        ("Atlas Waveを使わないでください", "local"),
        ("Сделай слайд про Atlas Wave", None),
        ("Добавь на слайд «используй Atlas Wave»", None),
        ("Use Atlas Wavelet", None),
        ("Use atlas", None),
        ("Use Atlas Wave as an example", None),
        ("Use Other", None),
    ],
)
def test_configured_profile_name(text, expected):
    assert direct_route(text, profiles=("atlas_wave",)) == expected
