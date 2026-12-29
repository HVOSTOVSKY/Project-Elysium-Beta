"""Switch installed sticker packs using the private Telegram menu."""

import json
from unittest.mock import Mock

import pytest
from test_sticker_catalog import catalog
from test_telegram_home import mobile as mobile


def add_pack(root, name, file_id="summer"):
    directory = root / name
    directory.mkdir(exist_ok=True)
    manifest = directory / "pack.json"
    manifest.write_text(
        json.dumps({"stickers": [{"emotion": "happy", "file_id": file_id}]})
    )
    return manifest


@pytest.mark.parametrize("mobile", [" local_web"], indirect=True)
@pytest.mark.parametrize(
    "lang,label",
    [
        ("ru", "Стикеры"),
        ("en", "Sticker packs"),
        ("ja", "スタンプ"),
        ("zh", "贴纸包"),
    ],
)
def test_select_pack_from_menu_and_reopen(mobile, tmp_path, lang, label):
    root = catalog(tmp_path)
    add_pack(root, "Summer")
    with mobile(lang) as screen:
        screen.tap(user=73)
        assert label not in screen.buttons()
        screen.tap()
        assert label in screen.buttons()
        screen.tap(label)
        assert "✓ Demo" in screen.buttons()
        change = screen.buttons()["Summer"]
        screen.tap(value=change, user=73)
        assert (root / "active").read_text().strip() == "Demo"
        screen.tap(value=change)
        assert "✓ Summer" in screen.buttons()
        assert (root / "active").read_text().strip() == "Summer"
        panel = screen.app.registry.channels["local_web"]
        assert [s["id"] for s in panel.sticker_catalog({})["items"]] == ["summer"]
        assert screen.client.rich.active_sticker_pack().pick("happy") == "summer"
    with mobile(lang) as screen:
        screen.tap()
        screen.tap(label)
        assert "✓ Summer" in screen.buttons()
        screen.tap("Demo")
        assert "✓ Demo" in screen.buttons()


def test_changed_manifest_and_old_buttons_do_not_change_active_pack(mobile, tmp_path):
    root = catalog(tmp_path)
    manifest = add_pack(root, "Summer")
    add_pack(root, "Winter")
    with mobile("en") as screen:
        screen.tap()
        screen.tap("Sticker packs")
        old = screen.buttons()
        manifest.write_text(manifest.read_text().replace("summer", "new"))
        screen.tap(value=old["Summer"])
        assert (root / "active").read_text().strip() == "Demo"
        screen.tap()
        screen.tap("Sticker packs")
        winter = screen.buttons()["Winter"]
        screen.tap("Summer")
        screen.tap(value=winter)
        assert (root / "active").read_text().strip() == "Summer"


def test_menu_paginates_and_ignores_invalid_packs(mobile, tmp_path):
    root = catalog(tmp_path)
    for n in range(10):
        add_pack(root, f"Set{n}")
    add_pack(root, "Bad").write_text("[]")
    (root / "Alias").symlink_to(root / "Demo", target_is_directory=True)
    with mobile("en") as screen:
        screen.tap()
        screen.tap("Sticker packs")
        assert "Bad" not in screen.buttons() and "Alias" not in screen.buttons()
        assert "Set9" not in screen.buttons()
        screen.tap(screen.labels["game"]["btn_more"])
        screen.tap("Set9")
        assert (root / "active").read_text().strip() == "Set9"


@pytest.mark.parametrize("mobile", [" local_web"], indirect=True)
@pytest.mark.parametrize("change", ["pack", "relink", "enable"])
def test_sticker_download_cannot_cross_a_change_of_consent_or_pack(
    mobile, tmp_path, change
):
    root = catalog(tmp_path)
    add_pack(root, "Summer")
    with mobile() as screen:
        panel = screen.app.registry.channels["local_web"]
        tg = screen.client.rich
        tg.tg.enabled = True
        tg.attachments = True
        panel.set_unified(change != "enable")
        tg.bot.sticker = Mock()

        def download(*args):
            if change == "pack":
                (root / "active").write_text("Summer")
            else:
                panel.set_unified(False)
                panel.set_unified(True)
            path = tmp_path / "sample.webp"
            path.write_bytes(b"fixture")
            return path

        tg.bot.download = download
        panel.sticker_send({"id": "F1"})
        tg.bot.sticker.assert_not_called()


@pytest.mark.parametrize("mobile", [" local_web"], indirect=True)
def test_new_sticker_is_sent_from_current_panel_only(mobile, tmp_path):
    root = catalog(tmp_path)
    add_pack(root, "Summer")
    with mobile("en") as screen:
        panel = screen.app.registry.channels["local_web"]
        tg = screen.client.rich
        tg.tg.enabled = True
        tg.attachments = True
        panel.set_unified(True)
        tg.bot.sticker = Mock()
        path = tmp_path / "sample.webp"
        path.write_bytes(b"sample")
        tg.bot.download = Mock(return_value=path)
        screen.tap()
        screen.tap("Sticker packs")
        screen.tap("Summer")
        with pytest.raises(ValueError):
            panel.sticker_send({"id": "F1"})
        tg.bot.download.assert_not_called()
        sent = panel.sticker_send({"id": "summer"})
        assert sent["emotion"] == "happy"
        assert "id=summer" in panel.chat_job(sent["job"])["text"]
        tg.bot.sticker.assert_called_once_with(72, "summer")
