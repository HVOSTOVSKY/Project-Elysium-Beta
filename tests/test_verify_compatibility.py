"""Check verification without live dictionary access or profile setup."""


def test_no_spelling_change_on_missing_confirmation(monkeypatch):
    from plugins.verify import spell

    replies = iter([{"ватность": ["важность"]}, {}])
    monkeypatch.setattr(spell, "dictionary_ready", lambda: True)
    monkeypatch.setattr(spell, "unknown", lambda text: ["ватность"])
    monkeypatch.setattr(spell, "_known_form", lambda word: False)
    monkeypatch.setattr(spell, "_suggest_many", lambda words: next(replies))
    text = "ватность в ногах"
    corrected, uncertain = spell.fix_spelling(text)
    assert corrected == text
    assert uncertain and "ватность" in uncertain[0]


def test_direct_verifier_defaults_before_locale_setup():
    from plugins.verify.plugin import VerifyPlugin

    verifier = VerifyPlugin()
    assert verifier.ru and verifier.locale == "ru"


def test_default_review_and_spelling_resources():
    from ely.i18n import pack
    from plugins.verify import review, spell

    assert "ватность" in spell.own_words()
    assert pack("ru")["verify"]["reviewer"] == review.REVIEWER
