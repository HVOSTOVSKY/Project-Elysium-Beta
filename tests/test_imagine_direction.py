"""Check visual storytelling, locale boundaries and checkpoint-aware prompting."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from modules.studio.imagegen.comics import batch, book, story
from modules.studio.imagegen.plugin import ImagegenPlugin

SCENE = "Wide view from the platform. Mina catches the paper ticket as the tram doors close in the rain."
BRIEF = {"action": "comic_plan", "count": 1, "idea": "Мина пытается уехать на последнем трамвае."}


def plan(rows, repair, calls, *, locale="ru", **options):
    def chat(messages, schema, **kwargs):
        calls.append((messages, schema, kwargs))
        if len(calls) == 1:
            return {"title": "Билет", "cast": "Mina | dark coat", "place": "Tram stop at night",
                    "panels": deepcopy(rows)}
        assert len(calls) == 2
        if isinstance(repair, Exception):
            raise repair
        return repair

    ctx = NS(cfg=NS(locale=locale), llm=NS(chat_json=chat))
    return story.handle(NS(ctx=ctx), {**BRIEF, "count": len(rows), **options})


def test_fix_only_defective_fields_once():
    calls = []
    rows = [{"shot": "wide", "change": "ticket=paper slips down the step", "actors": "Mina", "line": "Жди!"},
            {"shot": SCENE, "line": "Maybe это он."}, {"shot": SCENE, "line": "Это рейс A7."}]
    answer = {"shot_1": SCENE, "line_2": "Может, это он?", "line_1": "Изменено", "shot_2": "wrong"}
    result = plan(rows, answer, calls)
    assert len(calls) == 2
    assert set(calls[1][1]["required"]) == {"shot_1", "line_2"}
    assert calls[1][2]["deadline"] == calls[0][2]["deadline"]
    assert result["panels"] == [dict(rows[0], shot=SCENE), dict(rows[1], line="Может, это он?"), rows[2]]
    assert "ticket=paper" in str(calls[1][0]) and "Mina" in str(calls[1][0])


@pytest.mark.parametrize("label", ["wide", "Medium shot", "close-up", "EXTREME CLOSE UP.", "общий план"])
def test_old_plans_and_timeouts_recover_visible_action(label):
    calls = []
    rows = [{"shot": label, "actors": "Mina", "change": "ticket=slips down the step", "line": "Подожди!"}]
    result = plan(rows, TimeoutError(), calls)
    assert len(calls) == 2
    assert "slips down" in result["panels"][0]["shot"] and "Tram stop" in result["panels"][0]["shot"]
    result["panels"] = rows
    old = story.board(result)
    original = deepcopy(old)
    text = book.request(old, next(book.panels(old)))["prompt"]
    assert old == original and text.count("slips down") == 1
    assert "Mina" in text and "Подожди!" not in text and "Tram stop" in text


@pytest.mark.parametrize("locale,line", [("ru", "Это surely он"), ("ja", "Maybe そうだ"), ("zh", "Surely 是他")])
def test_failed_dialogue_edit_is_visible_and_does_not_loop(locale, line):
    calls = []
    with pytest.raises(ValueError, match="реплик"):
        plan([{"shot": SCENE, "line": line}], {"line_1": line}, calls, locale=locale)
    assert len(calls) == 2


def test_no_silent_empty_scene_and_keep_authored_lines():
    with pytest.raises(ValueError, match="кадр"):
        plan([{"shot": "wide"}], {"shot_1": "close-up"}, [])
    for line in ["Мина, включи MP3!", "Берём Project Elysium.", "Mina, жди!", "Доедем на USB?"]:
        calls = []
        result = plan([{"shot": SCENE, "line": line}], {}, calls, idea="Про Project Elysium")
        assert len(calls) == 1 and result["panels"][0]["line"] == line
    line = "Maybe всё-таки поедем?"
    assert plan([{"shot": SCENE, "line": line}], {}, [], script=True)["panels"][0]["line"] == line


@pytest.mark.parametrize("base,style,prefix", [
    ("Pony", "unknown", "score_9, score_8_up, score_7_up"),
    ("Illustrious", "danbooru", "masterpiece, best quality"),
    ("Krea 2", "pony", "Wide view"),
    ("MOSS Image", "natural", "Wide view"),
    ("Anima", "unknown", "highres, score_7"),
])
def test_checkpoint_controls_frame_without_touching_stored_book(base, style, prefix):
    model = NS(base=base, prompt_style=style, prompt_sample="highres, score_7, unrelatedSample")
    studio = NS(_entry_of=lambda name: model, _draw_in=lambda *args, **data: data)
    frame = {"model": "my.ckpt", "seed": 41, "loras": "print:0.4", "prompt": SCENE}
    result = batch.draw_frame(studio, "", frame, [])
    assert result["prompt"].startswith(prefix)
    assert "unrelatedSample" not in result["prompt"] and "ticket" in result["prompt"]
    assert result["loras"] == frame["loras"] and result["seed"] == 41
    assert frame["prompt"] == SCENE


def test_assistant_keeps_valid_description_and_corrects_empty_camera_reply():
    calls = []
    def prompt(messages, **kwargs):
        calls.append((messages, kwargs))
        return NS(content='{"subject":"close-up"}' if len(calls) == 1 else
                  '{"subject":"Mina holds a paper ticket","setting":"tram platform","light":"dawn"}')
    image = NS()
    image.ctx = NS(llm=NS(chat=prompt))
    image._studio_closed = False
    image.log = NS(warning=lambda *args: None)
    text, _ = ImagegenPlugin._write_prompt(image, "Mina waits for the last tram, ticket in hand", "natural", "")
    assert "paper ticket" in text and "platform" in text and len(calls) == 2
    assert calls[1][1]["deadline"] == calls[0][1]["deadline"]


@pytest.mark.parametrize("shot", [
    "Close-up of the paper ticket. Gloved fingers crease the corner as the doors close.",
    "Крупный план рук. Рука в красной перчатке сжимает бумажный билет.",
])
def test_hands_detail_does_not_summon_a_face_or_an_entire_set(shot):
    b = story.board({"cast": "Mina | adult, hazel eyes, black hair, red gloves.",
                     "place": "Full view of a tram depot.",
                     "panels": [{"shot": shot, "actors": "Mina"}]}, style="Digital Manga")
    p = next(book.panels(b))
    p["mode"] = "none"
    b["cast"]["Mina"]["lora"] = "glove:0.25"
    before = deepcopy(b)
    result = book.request(b, p)
    text = result["prompt"]
    assert shot in text and "gloves" in text and "digital manga" in text
    assert all(word not in text for word in ("eye", "hair", "depot", ".. "))
    assert result["loras"] == "glove:0.25" and result["seed"] == p["seed"]
    assert b == before


@pytest.mark.parametrize("shot", [
    "Close-up of her face, a hand resting against her cheek.",
    "Крупный план. Девушка касается рукой щеки, её глаза полны слёз.",
    "A wide shot of a passenger with a ticket in her hand.",
])
def test_portrait_and_establishing_views_keep_character_and_place(shot):
    b = story.board({"cast": "Mina | adult, hazel eyes, red gloves", "place": "Tram depot",
                     "panels": [{"shot": shot, "actors": "Mina"}]}, style="Digital Manga")
    text = book.request(b, next(book.panels(b)))["prompt"]
    assert "hazel eyes" in text and "expressive eyes" in text and "Tram depot" in text


def test_empty_background_has_no_automatic_portrait_features():
    b = story.board({"panels": [{"shot": "Evening light across abandoned rails."}]}, style="Manhwa")
    p = next(book.panels(b))
    p.update(backdrop=True, original_shot=p["shot"])
    text = book.request(b, p)["prompt"]
    assert "abandoned rails" in text and "manhwa" in text and "facial" not in text


def test_detail_keeps_the_original_context_for_moderation(monkeypatch):
    from ely.core import refusal

    b = story.board({"place": "Station clock", "cast": "Mina | hazel eyes, red gloves",
                     "panels": [{"shot": "Insert shot of two gloved hands.", "actors": "Mina"}]})
    monkeypatch.setattr(refusal, "minor_in_art", lambda text: "flag" if "Station clock" in text else "")
    text = book.request(b, next(book.panels(b)))["prompt"]
    assert "Station clock" in text and "hazel eyes" in text


def test_tight_crop_retains_the_gloves_and_does_not_require_a_location():
    b = story.board({"cast": "Mina | hazel eyes, leather gloves", "place": None,
                     "panels": [{"shot": "Insert shot of two gloved hands.", "actors": "Mina"}]})
    text = book.request(b, next(book.panels(b)))["prompt"]
    assert "leather gloves" in text and "eyes" not in text


@pytest.mark.parametrize("shot", [
    "medium closeup", "over-the-shoulder shot", "POV", "bird’s-eye view",
    "Dutch angle", "крупным планом", "ミディアムショット", "大特写",
    "Close-up of Mina", "Mina — wide shot", "CU: Mina", "Mina",
])
def test_lens_or_actor_is_not_a_complete_scene(shot):
    calls = []
    row = {"shot": shot, "actors": "Mina", "line": "Стой!"}
    result = plan([row], {"shot_1": SCENE}, calls)
    assert len(calls) == 2
    assert calls[1][1]["required"] == ["shot_1"]
    assert result["panels"] == [dict(row, shot=SCENE)]


@pytest.mark.parametrize("change", ["none", "no changes.", "camera=close-up", "Mina=unchanged", "—", "без изменений"])
def test_no_placeholder_recovery_after_failed_direction(change):
    with pytest.raises(ValueError, match="кадр"):
        plan([{"shot": "wide", "change": change, "actors": "Mina"}], TimeoutError(), [])


def test_recovery_uses_actual_changes_and_keeps_valid_short_inserts():
    calls = []
    insert = {"shot": "Mina catches fireflies", "actors": "Mina"}
    row = {"shot": "POV", "change": "camera=wide shot\nticket=flies out of her hand", "actors": "Mina"}
    result = plan([insert, row], {}, calls)
    assert calls[1][1]["required"] == ["shot_2"]
    assert result["panels"][0] == insert
    shot = result["panels"][1]["shot"]
    assert "flies out of her hand" in shot and "wide shot" not in shot


def test_old_changes_do_not_repeat_actions_or_carry_camera_settings_forward():
    rows = [
        {"shot": "Wide shot", "actors": "Mina", "change": "coat=wet wool\ncamera=wide shot"},
        {"shot": "Close-up", "actors": "Mina",
         "change": "camera=close-up\nticket=slips between two fingers\nthread=snaps in half"},
        {"shot": SCENE, "actors": "Mina", "change": "coat=unchanged\nticket=\nno changes"},
    ]
    saved = story.board({"cast": "Mina | black hair", "panels": rows}, direct=False)
    before = deepcopy(saved)
    first, second, third = [book.request(saved, panel)["prompt"] for panel in book.panels(saved)]
    assert "camera:" not in first + second + third
    assert all("wet wool" in prompt for prompt in (first, second, third))
    assert second.count("slips between two fingers") == second.count("snaps in half") == 1
    assert "slips between" not in third and "snaps in half" in third
    assert "no changes" not in third and "unchanged" not in third
    assert saved == before
