# GameSmith

[English](guide.md#gamesmith) · [Русский](guide.ru.md#gamesmith) · [日本語](guide.ja.md#gamesmith) · [中文](guide.zh.md#gamesmith)

Select `gamesmith` during installation. This module uses the local Steam library. The installer currently checks for Proton or Wine on Linux and macOS. Windows uses the Steam client. Choose an explicit Steam installation with `--steam` when auto-detection picks another one.

## Linux launcher

Use `--add gamesmith --fetch` to install GameSmith with the standard assistant and fetch missing PySide6 Essentials, NumPy and psutil dependencies. Use `--modules gamesmith` for the standalone module with core services. For integration with the full editor's game panel, explicitly include `desktop_control` as well. Only enable desktop access on a trusted computer. The module archive includes the [launcher sources](../gamesmith) and [license](../gamesmith/LICENSE).

From the installed profile, launch `python run.py gamesmith ui`. The Qt window combines local games, Steam, graphics and runtime settings, journal entries, mod profiles, load order, conflict checks and game-specific launch choices. The installed library and settings are in the profile's `gamesmith` folder. The source command `python -m gamesmith` uses a separate standalone library. Use one profile consistently.

```sh
python run.py gamesmith lib add-root --path "/path/to/Games"
python run.py gamesmith lib rescan
python run.py gamesmith library --cards
python run.py gamesmith settings show --query "Game title"
python run.py gamesmith progress --query "Game title" --add "At the lighthouse"
python run.py gamesmith mods list --query "Game title"
python run.py gamesmith history --active
```

Choose a full game folder if a name matches multiple installations. Install only mods you trust. The full manager can install executable mods. The launcher blocks its mod operations for titles marked as online or protected by anti-cheat. Runtime memory editing and the original in-game overlays are outside this build. The Qt window currently uses Russian text. Live account operations, runtime downloads and compatibility with individual games still require testing.

## Compact library

Windows and macOS use the compact window, as does Linux without Qt or NumPy. Launch it explicitly with `python run.py gamesmith compact ui`. This separate Steam-only view requires Tk. Its journal and limited data packs are separate from the Qt library. Use the following commands from the profile. Replace 42 with a Steam ID returned by the first command.

```sh
python run.py gamesmith compact library --cards
python run.py gamesmith compact library --detail=steam:42
python run.py gamesmith compact progress --query=steam:42 --add="At the lighthouse"
python run.py gamesmith compact library --suggest --minutes=30
python run.py gamesmith compact history --active
```

The desktop Play button asks Steam to launch the selected title. Keep the app open to track sessions. With the optional `psutil` dependency, GameSmith looks for an executable inside the installation folder. Launchers, compatibility layers or restricted process information can prevent detection. An unconfirmed start expires after two minutes. A short-lived CLI invocation cannot monitor a complete session on its own. Notes and observations stay in the selected profile.

## Data packs

Only enable packs for a game you know accepts assets under `Mods/Elysium`. The game must support that layout. Select the game explicitly in your local `ely.toml` and restart the app. Add the key to the existing section if it is already present.

```toml
[gamesmith]
assets = ["42"]
```

Use a trusted ZIP containing relative data paths. The built-in importer limits each ZIP to 512 entries and 32 MiB compressed and expanded. It accepts text, JSON, CSV, images, audio and TTF fonts. Executables, links, path traversal and overwriting an unmanaged directory are rejected. Close the game before changing a pack.

```sh
python run.py gamesmith compact mods inspect --query=steam:42 --file="/absolute/path/to/pack.zip"
python run.py gamesmith compact mods import --query=steam:42 --file="/absolute/path/to/pack.zip"
python run.py gamesmith compact mods list --query=steam:42
python run.py gamesmith compact mods enable --query=steam:42 --id=PACK_ID
python run.py gamesmith compact mods conflicts --query=steam:42
python run.py gamesmith compact mods profile-save --query=steam:42 --profile=Ocean
python run.py gamesmith compact mods profile-apply --query=steam:42 --profile=Ocean
```

Later enabled packs take priority. Applying a profile restores its order and selection, disabling packs added after it was saved. The manager checks file hashes before replacing its own files. If files were edited externally, preserve the edits and compare them before proceeding.

The optional `ELY_GAMESMITH_ROOT` override routes the desktop bridge to a trusted external installation. Leave it unset to use the bundled integration.
