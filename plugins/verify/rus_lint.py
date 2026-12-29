"""Russian spell and number agreement diagnostics for prose."""

from ely.core.language import number_agreement_errors, prose, unmix_scripts


def lint(text):
    return number_agreement_errors(prose(text))


def repair(text):
    if any(mark in text for mark in ("https://", "http://", "`", "/", "@")):
        return text
    return unmix_scripts(text)[0]
