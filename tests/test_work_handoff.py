"""Check the owner's routing decisions through the installed conversation entry point."""

import json
from contextlib import closing

import pytest
from test_owner_work import PLAN, finish, respond
from test_workstation_port import prepare
from test_workstation_port import role_servers as role_servers

from ely.app import App
from ely.conversation import Conversations
from ely.core.llm import Reply


@pytest.mark.parametrize(
    "locale,prompt,local",
    [
        (
            "en",
            "Build an HTML presentation, use the coder.",
            "Continue without the coder",
        ),
        ("ru", "Сделай сайт, используй кодера", "Продолжай сама"),
        (
            "ja",
            "コーダーを使ってウェブサイトを作ってください。",
            "コーダーを使わないでください",
        ),
        ("zh", "请创建一个网页，使用编程助手。", "不用编程助手"),
    ],
)
def test_explicit_coder_does_not_fall_back(
    tmp_path, monkeypatch, locale, prompt, local
):
    cfg = prepare(tmp_path, monkeypatch, "verify goals")
    cfg.locale = locale
    for text, decision in ((prompt, PLAN), ("…", {"kind": "resume"})):
        with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
            goals = app.registry.plugins["goals"].instance
            calls = finish()
            respond(app, monkeypatch, decision, calls)
            answer = chat.reply("default", text, local=True)
            assert len(calls) == 3, answer
            row = goals.work.current("default", "default", statuses=("blocked",))
            assert row and not row["work_token"] and row["note"] == answer
            assert "roles.code" in answer
            quality = json.loads(row["work_quality"])
            assert quality["workflow"] == "presentation"
            assert quality["code_route"] == "explicit"
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        goals = app.registry.plugins["goals"].instance
        respond(app, monkeypatch, {"kind": "resume"}, [Reply(content="Checking")] * 4)
        chat.reply("default", local, local=True)
        assert (
            json.loads(goals.work.get(row["id"])["work_quality"])["code_route"]
            == "local"
        )


def test_reviewer_rejection_survives_recheck_and_restart(
    tmp_path, monkeypatch, role_servers, capsys
):
    from types import SimpleNamespace

    from ely.cli import cmd_chat
    from ely.core.llm import ToolCall
    from ely.kernel import Config

    prepare(tmp_path, monkeypatch, "verify goals router sandbox models")
    root = tmp_path / "sandbox" / "addition"
    root.mkdir(parents=True, exist_ok=True)
    (root / "brief.md").write_text("Add integers including zero.")
    (root / "architecture.md").write_text("Write add(a, b) in addition.py.")
    (root / "test_add.py").write_text(
        "from addition import add\nassert add(3, 4) == 7\n"
    )
    old = "def add(a, b):\n    return a + b if b else 0\n"
    fixed = "def add(a, b):\n    return a + b\n"
    serve, sent = role_servers
    plan = dict(
        PLAN,
        workflow="engineering",
        code_route="explicit",
        steps=["Implement", "Review"],
        requirements=["Handle zero"],
    )
    reviews = []

    def coder(messages, schema):
        packet = json.loads(messages[-1]["content"])
        assert set(packet["files"]) == {"addition.py", "test_add.py", "architecture.md"}
        previous = packet["files"]["addition.py"] or ""
        return {
            "summary": "Add",
            "edits": [
                {
                    "path": "addition.py",
                    "old": previous,
                    "new": fixed if previous else old,
                }
            ],
        }

    def reviewer(messages, schema):
        if "kind" in schema["properties"]:
            return plan if not reviews else {"kind": "resume"}
        text = messages[-1]["content"]
        reviews.append(text)
        if len(reviews) == 1:
            return {
                "complete": True,
                "findings": [
                    {"severity": "important", "detail": "add(5, 0) must return 5."}
                ],
            }
        return {"complete": True, "findings": []}

    path = tmp_path / "ely.toml"
    path.write_text(path.read_text() + serve("code", coder) + serve("chat", reviewer))
    cfg = Config.load(path)
    cfg.model.ctx = 65536

    def run(request, actions):
        with closing(App(cfg)) as app:
            goals = app.registry.plugins["goals"].instance
            llm = app.llm
            original = llm.chat
            monkeypatch.setattr(llm, "count", lambda text: len(str(text)) // 3)
            prompts = iter([request, "/q"])
            approvals = []

            def respond_to_prompt(prompt):
                if "[y/N]" in prompt:
                    approvals.append(prompt)
                    return "y"
                return next(prompts)

            monkeypatch.setattr("builtins.input", respond_to_prompt)
            replies = [
                Reply(tool_calls=[ToolCall(str(n), name, args)])
                for n, (name, args) in enumerate(actions, 1)
            ]

            def interact(messages, *args, **kw):
                if "response_format" in kw:
                    return original(messages, *args, **kw)
                if replies:
                    return replies.pop(0)
                return Reply(
                    content="Recorded."
                    if len(reviews) == 2
                    else "Checking the finding."
                )

            monkeypatch.setattr(llm, "chat", interact)
            capsys.readouterr()
            assert (
                cmd_chat(
                    app, SimpleNamespace(session="default", preset=None, verbose=False)
                )
                == 0
            )
            output = capsys.readouterr().out
            assert approvals, output
            answer = output.strip().splitlines()[-1]
            row = goals.work.current(
                "default", "default", statuses=("blocked", "done", "active")
            )
            assert row and not replies, (answer, len(replies))
            assert row["work_origin"] == "local"
            assert (
                app.store.db.execute(
                    "SELECT COUNT(*) FROM messages WHERE session_id='default' AND role='assistant' AND content='Checking the finding.'"
                ).fetchone()[0]
                == 1
            )
            if row["status"] == "blocked":
                assert output.count(row["note"]) == 1
                assert "Recorded." not in output
            if row["status"] == "done":
                assert output.splitlines().count("Recorded.") == 1
                assert (
                    app.store.db.execute(
                        "SELECT COUNT(*) FROM messages WHERE session_id='default' AND role='assistant' AND content='Recorded.'"
                    ).fetchone()[0]
                    == 1
                )
            return row, answer

    def stage(name):
        return "goal_project_stage", {
            "root": str(root),
            "stage": name,
            "artifact": "addition.py" if name == "implementation" else name + ".md",
            "summary": name,
        }

    delegate = (
        "delegate_to_coder",
        {
            "goal": "Add two integers including zero",
            "target_files": ["addition.py"],
            "context_files": ["test_add.py", "architecture.md"],
        },
    )
    checks = (
        "goal_project_check",
        {
            "commands": json.dumps(
                [
                    {
                        "kind": "lint",
                        "argv": ["python", "-m", "py_compile", "addition.py"],
                    },
                    {"kind": "test", "argv": ["python", "test_add.py"]},
                ]
            )
        },
    )
    review = "goal_project_review", {}
    step = "goal_step_done", {"n": 1, "note": "Implemented"}
    first, _ = run(
        "Implement addition, use the coder.",
        [
            stage("brief"),
            stage("architecture"),
            delegate,
            stage("implementation"),
            checks,
            step,
            review,
        ],
    )
    assert first["status"] == "blocked", first["note"]
    assert len(reviews) == 1 and old in reviews[0], (
        first["work_quality"],
        [s[0] for s in sent],
    )
    assert not json.loads(first["work_quality"])["review"]["ok"]
    second, _ = run("Resume", [checks, review])
    assert second["id"] == first["id"]
    assert len(reviews) == 1, "a retry cannot vote away the same unresolved finding"
    assert not json.loads(second["work_quality"])["review"]["ok"]
    third, answer = run(
        "Resume",
        [
            delegate,
            stage("implementation"),
            checks,
            review,
            ("goal_step_done", {"n": 2, "note": "Verified zero"}),
        ],
    )
    assert third["id"] == first["id"] and third["status"] == "done", third["note"]
    assert len(reviews) == 2 and fixed in reviews[-1] and old not in reviews[-1]
    assert answer == "Recorded." and not third["work_token"]
    assert [body["model"] for role, _, body in sent if role == "code"] == [
        "code-local"
    ] * 2
    assert all(body["model"] == role + "-local" for role, _, body in sent)


@pytest.fixture
def project(tmp_path, monkeypatch, request):
    from modules.agent.goals.quality import Quality

    cfg = prepare(tmp_path, monkeypatch, "goals verify")
    cfg.locale = getattr(request, "param", "ru")
    root = tmp_path / "sandbox" / "project"
    root.mkdir(parents=True, exist_ok=True)
    with closing(App(cfg)) as app:
        work = app.registry.plugins["goals"].instance.work
        plan = dict(PLAN, workflow="engineering")
        key = work.create("default", "default", "Add integers", plan)["id"]
        quality = Quality(work, key)
        for stage, name in (
            ("brief", "brief.md"),
            ("architecture", "design.md"),
            ("implementation", "add.py"),
        ):
            path = root / name
            path.write_text(
                "def add(a,b): return a+b" if stage == "implementation" else stage
            )
            quality.stage(root, stage, path, stage)
        commands = [
            {"kind": "lint", "argv": ["python", "-m", "py_compile", "add.py"]},
            {
                "kind": "test",
                "argv": ["python", "-c", "from add import add; assert add(2,3)==5"],
            },
        ]
        assert quality.checks(commands)["ok"]
        yield quality, commands


def test_late_review_cannot_overwrite_new_requirements(project):
    quality, _ = project

    def late_response(text):
        quality.work.amend(
            quality.key,
            "Include subtraction",
            dict(PLAN, workflow="engineering", requirements=["Subtract"]),
        )
        return {"complete": True, "findings": []}

    with pytest.raises(ValueError, match="changed"):
        quality.review(late_response)
    assert not quality.load()["stages"]
    assert "brief" in quality.missing()


def test_late_checks_cannot_replace_a_new_plan(project, monkeypatch):
    from modules.agent.goals import quality as module

    quality, commands = project

    def amend(*args, **kwargs):
        quality.work.amend(
            quality.key,
            "Make slides",
            dict(PLAN, workflow="presentation", requirements=["Slides"]),
        )
        return {"ok": True, "exit_code": 0}

    monkeypatch.setattr(module, "run", amend)
    with pytest.raises(ValueError, match="changed"):
        quality.checks(commands)
    assert quality.load()["workflow"] == "presentation"
    assert not quality.load()["stages"]


def test_incomplete_review_cannot_loop_on_unchanged_checks(project):
    quality, commands = project
    calls = []

    def offline(text):
        calls.append(text)
        return {"complete": False, "reason": "offline", "findings": []}

    for _ in range(3):
        assert quality.checks(commands)["ok"]
        assert not quality.review(offline)["ok"]
    assert len(calls) == 2
    assert quality.missing()


@pytest.mark.parametrize(
    "project,phrase", [("en", "review"), ("ru", "ревью"), ("zh", "审查"), ("ja", "レビュー")],
    indirect=["project"],
)
def test_review_explanation_in_profile_language(project, phrase):
    quality, _ = project
    assert phrase in quality.missing()
    report = {"complete": True, "findings": [{"severity": "important", "detail": "bug"}]}
    refusal = quality.review(lambda _: report)
    assert phrase in refusal["reason"]
    assert quality.missing() == refusal["reason"]


@pytest.mark.parametrize("legacy", [False, True])
def test_review_requires_a_real_edit(project, legacy):
    from pathlib import Path

    quality, commands = project
    report = {"complete": True, "findings": [{"severity": "critical", "detail": "bug"}]}
    quality.review(lambda _: report)
    value = quality.load()
    if legacy:
        value["review"] = {key: value["review"][key] for key in ("ok", "revision", "reports")}
        quality.save(value)
    else:
        code = Path(value["root"]) / "add.py"
        code.write_bytes(code.read_bytes())
    assert quality.checks(commands)["ok"]
    result = quality.review(lambda _: pytest.fail("no changes since rejection"))
    assert result["blocked"] and result["reports"] == [report]
    assert result["reason"] == quality.missing()
