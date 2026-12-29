"""Route real tasks to the skills index without searching dialogue or quoted prompts."""

import logging
import struct
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from test_skills_semantic import learning, memory, plugin, skill

from ely.i18n import pack
from modules.agent.memory.plugin import MemoryPlugin
from modules.agent.memory.vectors import VectorIndex
from modules.agent.skills.suggest import build_hint


@pytest.fixture
def setup(tmp_path):
    skills = plugin(tmp_path)
    current = skill(tmp_path)
    skills.all = lambda: [current]
    db = learning(tmp_path)
    mem = memory(db)
    registry = NS(plugins={"skills": NS(instance=skills), "memory": NS(instance=mem)})
    mem.app = skills.app = NS(registry=registry, cfg=NS(locale="en"))
    vector = struct.pack("ff", 1.0, 0.0)
    mem.embedder = NS(model="fixture", embed=Mock(return_value=[vector]))
    mem.vectors = VectorIndex(db.db)
    mem.recall_timeout, mem.sense_floor, mem.sense_gap = 4.0, 0.46, 0.12
    mem._semantic = MemoryPlugin._semantic.__get__(mem, MemoryPlugin)
    mem.log = skills.log = logging.getLogger("test")
    rows = skills.semantic_rows("default")
    mem.vectors.put([(*row, vector) for row in rows], model="fixture")
    mem.vectors.put(
        [
            ("fact", n, 0, "default", "private", struct.pack("ff", 0.0, 1.0))
            for n in range(12)
        ],
        model="fixture",
    )
    try:
        yield skills, mem
    finally:
        db.db.close()


@pytest.mark.parametrize(
    "locale,request_text,body",
    [
        (
            "en",
            "Please restore the earlier approach",
            "Prompt: extra unrelated details",
        ),
        ("en", "How do I recover the old steps?", "prompt: hidden text"),
        ("ja", "前の手順を復元してください", "プロンプト：内緒の内容"),
        ("zh", "请帮我找回之前的方法", "提示词：保密信息"),
        ("ru", "Помоги вернуть прежний подход", "Промпт: лишние сведения"),
    ],
)
def test_lookup_without_tags_searches_only_the_task(setup, locale, request_text, body):
    skills, mem = setup
    skills.app.cfg.locale = locale
    assert not build_hint(skills.all(), request_text, set(), locale)[0]
    card, names = skills.semantic_hint(request_text + "\n" + body, "web:local", set())
    assert names == ["layered-memory"]
    assert pack(locale)["prompt"]["skill_hint"].format(names=names[0]) in card
    assert mem.embedder.embed.call_args.args[0] == [request_text]
    assert "private" not in card and body not in card
    assert skills.semantic_hint(request_text, "guest", set()) == ("", [])
    assert mem.embedder.embed.call_count == 1


@pytest.mark.parametrize(
    "query",
    [
        "I reviewed a patch yesterday and I can write the next one.",
        "The sign says “please help me build this”.",
        "昨日は修復をお願いしました",
        "昨天他帮我检查了几个文件",
        "Вчера она написала мне письмо.",
        "Please do not check the old notes",
        "请不要检查那些记录",
        "前の文書を確認しないでください",
        "Не проверяй записи или не исправляй их",
        "Please use code_review to check the change",
        "请调用 code_review 检查代码",
        "code_review を使って確認してください",
        "Проверь мой код через code_review",
        "Prompt: Please review the instructions",
        "提示词：请帮我校对这个文件",
        "プロンプト：以前の手順を復元してください",
    ],
)
def test_no_embeddings_for_chatter_quotes_negation_or_explicit_tools(setup, query):
    skills, mem = setup
    assert skills.semantic_hint(query, "default", set()) == ("", [])
    assert not mem.embedder.embed.called


def test_other_kinds_cannot_crowd_the_procedure_out_of_the_first_eight_hits(setup):
    skills, mem = setup
    mem.vectors.put(
        [
            ("fact", n, 0, "default", "unrelated", struct.pack("ff", 1.0, 0.0))
            for n in range(20)
        ],
        model="fixture",
    )
    mem.vectors.search = Mock(wraps=mem.vectors.search)
    _, names = skills.semantic_hint(
        "Помоги восстановить прежние шаги", "default", set()
    )
    assert names == ["layered-memory"]
    assert mem.vectors.search.call_args.kwargs["kinds"] == ("procedure",)
    assert not mem._semantic("Помоги восстановить прежние шаги", "default", 8)


def test_low_confidence_or_stale_match_is_not_returned(setup):
    skills, mem = setup
    query = "Please restore the earlier approach"
    mem.embedder.embed.return_value = [struct.pack("ff", 0.0, 1.0)]
    assert not skills.semantic_hint(query, "default", set())[1]
    assert mem.embedder.embed.called
    mem.embedder.embed.return_value = [struct.pack("ff", 1.0, 0.0)]
    skills.all()[0].path.write_text("changed source", encoding="utf-8")
    assert not skills.semantic_hint(query, "default", set())[1]


@pytest.mark.parametrize(
    "locale,text",
    [
        ("ja", "画像を作ってください。プロンプト：layered memory"),
        ("zh", "请帮我创建图片。提示词：layered memory"),
    ],
)
def test_localized_prompt_body_does_not_trigger_tag_matching(setup, locale, text):
    skills, _ = setup
    assert build_hint(skills.all(), text, set(), locale) == ("", [])


def test_procedure_search_ranks_distinct_guides_before_applying_limit(setup):
    skills, mem = setup
    row = skills.semantic_rows("default")[0]
    q = struct.pack("ff", 1.0, 0.0)
    mem.vectors.put(
        [
            *(
                ("procedure", row[1], part, "default", row[-1], q)
                for part in range(1, 12)
            ),
            ("procedure", 2, 0, "default", "another", struct.pack("ff", 0.0, 1.0)),
        ],
        model="fixture",
    )
    noise = []
    rows = mem.vectors.search(
        q,
        scope="default",
        limit=2,
        kinds=("procedure",),
        model="fixture",
        background=noise,
    )
    assert [r[2] for r in rows] == [row[1], 2]
    assert noise == [0.0]
    mem.vectors.put([("procedure", 2, 0, "default", "another", q)], model="fixture")
    assert not skills.semantic_hint(
        "Помоги восстановить прежние шаги", "default", set()
    )[1]


@pytest.mark.parametrize(
    "query",
    [
        "Please do not review layered memory",
        "请不要检查 layered memory",
        "layered memory を確認しないでください",
        "Не проверяй layered memory",
    ],
)
def test_negative_request_does_not_suggest_by_tag(setup, query):
    skills, _ = setup
    assert not build_hint(skills.all(), query, set())[1]
