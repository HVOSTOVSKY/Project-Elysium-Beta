"""Check the same portrait identity in personal drawings and comics."""

from types import SimpleNamespace

from modules.studio.imagegen.plugin import ImagegenPlugin
from plugins.will import plugin as will


def required(text, asked=""):
    fields = []

    def write(*args, must, **kwargs):
        fields.extend(must)
        return "a woman walking through snow", ""

    stub = SimpleNamespace(learned=lambda *_: "", _write_prompt=write)
    ImagegenPlugin._compose(stub, text, "natural", [], asked=asked)
    return " ".join(fields)


def test_eliza_identity():
    prompt = required("Элиза сидит на подоконнике", "Нарисуй себя")
    for detail in (
        "asymmetric bob",
        "viewer-right",
        "six-petal", "asphodel", "golden center",
        "wine-red",
        "gold diamond",
    ):
        assert detail in prompt and detail in will.LOOK


def test_self_portrait_outfit_override():
    day = required("Автопортрет Элизы в белом свитере")
    assert "asymmetric bob" in day and "lapels" not in day
    assert "asymmetric bob" not in required("Лиса нарисовала себя")
    assert "asymmetric bob" not in required("Рыжая девушка", "Нарисуй кошку, а не себя")


def test_drawn_design():
    from modules.studio.imagegen.comics.dialogs import ELIZA

    full = required("Элиза на причале в полный рост", "Нарисуй себя")
    for detail in ("longer lock on her right", "gold diamond pupils", "pleated", "lace-up",
                   "plum outlines", "cel shadows", "asphodel", "two gold buttons"):
        assert detail in full
        assert detail in will.LOOK
        assert detail in ELIZA
    assert "pink soles" not in full and "lace hem" not in full
    assert "bookmark" in required("Автопортрет Элизы со спины")
    assert "bookmark" not in required("Автопортрет Элизы крупным планом")


def test_only_eliza():
    for ask in ("Нарисуй Элизу на закате", "Изобрази свой автопортрет",
                "Элиза, нарисуй, пожалуйста, себя", "портрет Элизы", "draw yourself"):
        assert "plum outlines" in required("Девушка на закате", ask)
    for scene, ask in (("кот", "Элиза, нарисуй кота"), ("Мой автопортрет", "Нарисуй меня"),
                       ("Лиса рисует свой автопортрет", ""), ("Лиса рисует себя", ""),
                       ("портрет Элизабет", ""), ("лиса", "Нарисуй её, не Элизу"),
                       ("кот", "Нарисуй не себя, а кота"), ("кошка", "Элиза рисует кошку")):
        prompt = required(scene, ask)
        assert "asphodel" not in prompt and "plum outlines" not in prompt
    assert "asphodel" in required("Элиза читает в библиотеке")
    assert "plum outlines" not in required("Автопортрет Элизы акварелью")
    other = required("Автопортрет Элизы", "Нарисуй себя в стиле нуар в синем платье")
    assert "asphodel" in other and "cel shadows" not in other and "lapels" not in other


def test_preserve_features():
    stub = SimpleNamespace(learned=lambda *_: "", _write_prompt=lambda *a, **kw: ("A woman on a pier", ""))
    prompt, _, _ = ImagegenPlugin._compose(stub, "Автопортрет Элизы у моря", "natural", [], base="MOSS Image")
    assert "pier" in prompt and "asphodel" in prompt and "paper grain" in prompt
    assert "amber" in prompt and "indigo shadows" in prompt and "headphones" not in prompt
    prompt, _, _ = ImagegenPlugin._compose(stub, "Автопортрет Элизы в худи акварелью", "natural", [])
    assert "asphodel" in prompt and "bow" not in prompt and "paper grain" not in prompt
    prompt, _, _ = ImagegenPlugin._compose(stub, "Нарисуй девушку у моря", "natural", [])
    assert prompt == "A woman on a pier"


def test_moss_self_only(tmp_path):
    import time

    from ely.core.scope import reset_role, set_role
    from modules.studio.imagegen import style_ref
    from modules.studio.imagegen.engine import Request

    refs = tmp_path / "eliza"
    refs.mkdir()
    for name in ("design", "expressions", "night", "music", "workshop", "cinema"):
        (refs / f"{name}.png").touch()
    studio = ImagegenPlugin()
    studio.dir = tmp_path
    studio._prompted = {"will": (time.time(), "woman at piano", "Автопортрет Элизы за роялем", "CottonMoss")}
    studio._prompted_negative = {}

    def sample(source, base="MOSS Image", **kw):
        req = Request(prompt=source, base=base, **kw)
        assert hasattr(style_ref, "self_portrait")
        style_ref.self_portrait(req, studio, "will", source)
        return req

    token = set_role("admin")
    try:
        req = sample("woman at piano")
        assert req.style_refs == [str(refs/"design.png"), str(refs/"music.png")]
        assert req.denoise == 1 and not req.reference and not req.edit and 0 < req.style_strength < .1
        assert str(refs/"expressions.png") in sample("Автопортрет Элизы, смеётся ночью").style_refs
        assert str(refs/"cinema.png") in sample("Автопортрет Элизы у микрофона в наушниках").style_refs
        assert not sample("Элиза, нарисуй кота").style_refs
        assert not sample("woman at piano", "Anima").style_refs
        assert not sample("woman at piano", reference="own.png").style_refs
        assert not sample("Автопортрет Элизы акварелью").style_refs
        assert not sample("woman at piano", edit=True).style_refs
        assert sample("woman at piano", style_refs=["my.png"]).style_refs == ["my.png"]
        assert not sample("a landscape").style_refs
    finally:
        reset_role(token)
    token = set_role("guest")
    try:
        assert not sample("woman at piano").style_refs
    finally:
        reset_role(token)


def test_no_portrait_as_scenery(tmp_path):
    from modules.studio.imagegen.comics.book import Store, panels, request
    from modules.studio.imagegen.comics.dialogs import ELIZA
    from modules.studio.imagegen.comics.story import board

    plan = {"cast": f"Элиза | {ELIZA}\nЛада | red curls", "place": "library", "panels": [
        {"shot": "reading", "actors": "Элиза"}, {"shot": "waving", "actors": "Лада"},
        {"shot": "empty library"}, {"shot": "running", "actors": "Элиза"}]}
    b = board(plan, "Digital Manga")
    first, other, empty, last = panels(b)
    db = Store(tmp_path)
    queued = {first["id"]: 0}
    assert not request(b, other, db, queued).get("from_frames")
    first.update(src="eliza.png")
    for scene in (empty, other):
        frame = request(b, scene, db)
        assert not frame["scene_refs"] and "plum outlines" not in frame["prompt"]
        assert "library" in frame["prompt"]
    assert request(b, last, db)["scene_refs"] == [str(tmp_path / "eliza.png")]


def test_idea_is_not_a_portrait():
    invitation = will.DRAW.format(where="дома", quiet=35, look=will.LOOK, notes="")
    assert "asphodel" not in required("Рыжая лиса на снегу", invitation)
    assert "asphodel" in required("Автопортрет Элизы в лесу", invitation)


def test_private_samples_are_not_comic_assets(tmp_path):
    from ely.core.scope import reset_role, set_role
    from modules.studio.imagegen import style_ref
    from modules.studio.imagegen.comics.batch import IN_BATCH, SCENE
    from modules.studio.imagegen.engine import Request

    studio = ImagegenPlugin()
    studio.dir = tmp_path
    refs = tmp_path / "eliza"
    refs.mkdir()
    (refs / "design.png").touch()

    def sample():
        req = Request(prompt="Draw yourself", base="MOSS Image")
        style_ref.self_portrait(req, studio, "here", req.prompt)
        return req.style_refs

    for flag, value in ((IN_BATCH, True), (SCENE, ([], .4))):
        token = flag.set(value)
        try:
            assert not sample()
        finally:
            flag.reset(token)
    token = set_role("moderator")
    try:
        assert not sample()
    finally:
        reset_role(token)
    assert sample() == [str(refs / "design.png")]
    (refs / "design.png").unlink()
    (refs / "design.png").symlink_to(tmp_path / "private.png")
    (tmp_path / "private.png").touch()
    assert not sample()
