"""Find the next work window and quote existing routes before travelling."""

import re

from . import bank, career, employment

LEAD = 180
_DEPARTURE = re.compile(
    r"(?:(?:я |мы )?(?:сесть в машину и )?(?:еду|едем|поеду|поехать|ехать|иду|пойти|пошла|пош[её]л|"
    r"отправляюсь|выезжаю|направляюсь|собираюсь) (?:на (?:работу|службу|смену)|в (?:офис|участок|управление|отдел))"
    r"|(?:(?:i['’]m |i am )?(?:going|heading)|go|head) to (?:work|my shift|the office)"
    r"|出勤(?:する|します)|(?:職場|会社|仕事)に行(?:く|きます)|我?(?:去上班|去公司|去工作))"
    r"[.!。！]?",
    re.I,
)


def window(party, job):
    now = party.total()
    for start, end in employment.windows(party, job, now, now + employment.DAY + LEAD):
        if start > now + LEAD:
            break
        if not employment.counted(party.state, job, end):
            return start, end
    return None


def here(party, job):
    return not job["site"] or employment.same_site(party.state["location"], job["site"])


def spoken(party, message):
    if not _DEPARTURE.fullmatch(message.strip()) or not career.enabled(party.state):
        return None
    now = party.total()
    choices = []
    for index, job in enumerate(employment.contracts(party.state), 1):
        if span := window(party, job):
            choices.append((max(now, span[0]), index))
    if choices:
        return f"shift commute {min(choices)[1]}"
    return None


def trips(party, job, end, lines):
    return routes(party, job["site"], end - 1, lines)


def routes(party, destination, deadline, lines):
    from . import roads

    s = party.state
    try:
        site = roads.location(destination)
    except ValueError:
        return []
    routes = roads.plan(s, [site], lines)["trips"].get(site, {})
    balance = bank.funds(party, party.actor)
    return [
        (
            ticket["label"] + " → " + when(party.total() + ticket["minutes"]),
            f"travel {site}|{mode}",
        )
        for mode, ticket in routes.items()
        if ticket["cost"] <= balance and party.total() + ticket["minutes"] <= deadline
    ]


def when(at):
    h, m = divmod(at % employment.DAY, 60)
    return f"{h:02}:{m:02}"
