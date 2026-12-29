"""Exercise owner task controls in an installed panel with a temporary profile."""

from contextlib import closing

import pytest
from test_owner_work import PLAN, finish, respond
from test_workstation_port import prepare

from ely.app import App


@pytest.fixture()
def app(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web telegram goals verify")
    cfg.telegram.admin_chats = ["72"]
    with closing(App(cfg)) as instance:
        yield instance


def test_personal_controls_only_accept_current_owner_and_status(app):
    panel = app.registry.plugins["local_web"].instance
    work = app.registry.plugins["goals"].instance.work
    key = work.create("web-local", "web:local", "Check", PLAN, origin="web")["id"]
    work.create("tg:73", "tg:73", "Private", PLAN)
    token = work.claim(key, "web-local", "web:local")
    assert [row["id"] for row in panel.work_list()["work"]] == [key]
    data = {"id": key, "status": "active", "action": "pause"}
    auth = {"role": "admin", "owner": True, "user": {"id": 72}}

    def call(user):
        return panel.telegram_call("POST", "work", user, data)[0]

    assert call(dict(auth, owner=False)) == 403
    assert call(dict(auth, user={"id": 73})) == 403
    assert call(auth) == 200
    assert call(auth) == 400
    assert not work.release(key, token, "done")
    assert work.get(key)["status"] == "paused"
    with pytest.raises(ValueError):
        panel.work_action(dict(data, status="paused", action="finish"))
    assert not panel.goals()["goals"]


def test_final_response_accepts_complete_plan_without_extra_tool(app, monkeypatch):
    panel = app.registry.plugins["local_web"].instance
    work = app.registry.plugins["goals"].instance.work
    replies = finish()
    respond(app, monkeypatch, PLAN, [replies[0], replies[-1]])
    assert panel.chat("Review the brief")["text"] == "Done."
    assert work.current("web-local", panel.owner_scope(), statuses=("done",))


def test_completed_steps_never_override_negative_review(app):
    panel = app.registry.plugins["local_web"].instance
    work = app.registry.plugins["goals"].instance.work
    key = work.create("web-local", "web:local", "Review", PLAN, origin="web")["id"]
    work.db.execute("UPDATE goal_steps SET status='done' WHERE goal_id=?", (key,))
    work.db.execute(
        "UPDATE goals SET work_quality=? WHERE id=?",
        ('{"workflow":"presentation","review":{"ok":false},"checks":{"ok":true}}', key),
    )
    work.db.commit()
    with pytest.raises(ValueError):
        panel.work_action({"id": key, "status": "active", "action": "finish"})
    assert work.get(key)["status"] == "active"


def test_disabled_channel_never_redirects_local_owner_session(app):
    panel = app.registry.plugins["local_web"].instance
    channel = app.registry.channels["telegram"]
    channel.tg.enabled = False
    assert panel.owner_scope() == "web:local"


def test_work_cards_are_localized_and_ask_before_delete():
    import json
    import shutil
    import subprocess
    from pathlib import Path

    from ely.i18n import pack

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is needed for the Mini App checks")
    script = Path("modules/communications/miniapp/static/app.js").read_text(
        encoding="utf8"
    )
    controls = script[
        script.index("function workCards") : script.index("async function viewHome")
    ]
    labels = [pack(lang)["mini"] for lang in ("ru", "en", "zh", "ja")]
    code = """
const assert = require('node:assert/strict');
const esc = s => String(s).replaceAll('<','&lt;');
const w = {id:7, done:2, total:2, status:'done', title:'<title>'};
const S = {me:{owner:true,work:[w]}};
let questions = 0;
const confirmAsk = async () => { questions++; return false; };
const api = () => assert.fail('unexpected request');
const toast = () => assert.fail('unexpected error');
const button = {isConnected:false,closest:()=>({querySelectorAll:()=>[button]})};
"""
    code += controls + "\nconst packs = " + json.dumps(labels) + ";\n"
    code += """
(async () => {
  for (const p of packs) {
    globalThis.mini=p;
    const html=workCards(S.me,p);
    assert.ok(html.includes(p.work_delete) && !html.includes('<title>'));
    assert.equal(workCards({...S.me,owner:false},p),'');
    assert.ok(workCards({owner:true,work:[{...w,status:'paused'}]},p).includes(p.work_resume));
    await workAction(7,'delete',button);
    assert.equal(button.disabled,false);
  }
  assert.equal(questions,4);
})().catch(err=>{console.error(err);process.exitCode=1;});
"""
    subprocess.run([node, "-"], input=code, text=True, check=True)
