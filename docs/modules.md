[English](modules.md) · [Русский](modules.ru.md) · [日本語](modules.ja.md) · [中文](modules.zh.md)

[Project Elysium](../README.md) · [User guide](guide.md)

# Modules and dependencies

35 modules are installed by default. 28 start immediately and seven require explicit permission. Russian profiles add the `voice` grammar module (36 installed, 29 active). Speech synthesis uses the separate `tts` module.

| Area | ID |
| --- | --- |
| Tasks and planning | `abilities` · `briefing` · `daily` · `goals` · `pulse` · `scheduler` · `sims` · `skills` · `toolbox` |
| Memory | `memory` · `habits` |
| Personality | `affect` · `tom` · `traits` · `will` |
| Diagnostics | `engine` · `governor` · `logwatch` · `trace` · `watchdog` |
| Integrations | `rss` · `web_search` · `research` · `desktop_control` |
| Development | `codemap` · `fs` · `git` · `mcp` · `sandbox` · `selfdev` · `shell` |
| Runtime | `models` · `router` · `verify` · `local_web` · `voice` |

**Disabled** · `desktop_control` · `fs` · `git` · `mcp` · `sandbox` · `selfdev` · `shell`

**Services** · `daily` · `scheduler` · `goals` · `watchdog` · `habits`

Use --add to extend the standard profile, --without to remove a selection and --modules for an explicit list. Check dependencies in the plan. Read the source of a plugin before granting access. A digest confirms the package matches your copy of the checksum.

## [distribution/modules.toml](../distribution/modules.toml)

| ID | Requires | Checks | Optional |
| --- | --- | --- | --- |
| `abilities` | `core` | — | — |
| `affect` | `core` | — | — |
| `avatar` | `core` | `blender` | — |
| `briefing` | `core` | — | — |
| `codemap` | `core` | — | — |
| `comfyui` | `core` | — | — |
| `core` | — | `python` | — |
| `daily` | `core` | — | — |
| `design` | `core` | — | `native_design` · `imagine` |
| `desktop` | `core` | `desktop` | — |
| `desktop_control` | `core` | — | `psutil` |
| `discord` | `core` | `discord_credentials` | — |
| `engine` | `core` | — | — |
| `fs` | `core` | — | — |
| `gamesmith` | `core` | `steam` · `wine_or_proton` | `psutil` · `tkinter` · `PySide6` · `numpy` |
| `git` | `core` | — | — |
| `gm` | `core` | — | — |
| `goals` | `verify` | — | — |
| `governor` | `core` | — | — |
| `habits` | `core` | — | — |
| `imagegen` | `comfyui` | `PIL` · `PySide6` | — |
| `imagine` | `core` | `comfyui` | — |
| `local_web` | `core` | — | — |
| `logwatch` | `core` | — | — |
| `matrix` | `core` | `matrix_credentials` | — |
| `mcp` | `core` | — | — |
| `memory` | `core` | — | — |
| `mesh3d` | `core` | Linux · NVIDIA CUDA · Git · uv · Pillow | Pixal3D MV + TRELLIS (`--features trellis`) |
| `miniapp` | `web` · `telegram` | `https_origin` | — |
| `miniapp_studio` | `local_web` · `telegram_tools` · `miniapp` | — | — |
| `models` | `core` | — | — |
| `music` | `core` | `numpy` · `scipy` | `native_audio` · `audio_device` · `faust` · `vcsl` |
| `pulse` | `core` | — | — |
| `research` | `core` · `web_search` | — | — |
| `router` | `models` | — | — |
| `rss` | `core` | — | — |
| `sandbox` | `core` | — | — |
| `scheduler` | `core` | — | — |
| `selfdev` | `git` · `verify` | — | — |
| `shell` | `core` | — | — |
| `sims` | `core` | — | — |
| `skills` | `core` | — | — |
| `stt` | `core` | `whisper` | — |
| `studios` | `design` · `music` · `video` | — | — |
| `telegram` | `core` | `telegram_credentials` | — |
| `telegram_tools` | `core` | — | — |
| `tom` | `core` | — | — |
| `toolbox` | `core` | — | — |
| `trace` | `core` | — | — |
| `traits` | `core` | — | — |
| `tts` | `core` | `speech_engine` | — |
| `vcsl` | `music` | `sample_library` | — |
| `verify` | `core` | — | — |
| `video` | `core` | `ffmpeg` · `ffprobe` | — |
| `voice` | `core` | — | — |
| `watchdog` | `core` | — | — |
| `web` | `core` | — | — |
| `web_search` | `core` | — | — |
| `will` | `core` | — | `habits` · `affect` · `music` · `design` · `video` |
| `workstation` | `local_web` | `workstation` | — |

## Local catalog

In a clean virtual environment with the preview core installed, build a local catalog from source. The following Bash commands use a temporary profile. Inspect the dry run. To install those two modules repeat the last command without --dry-run, then check ely-preview plugins.

```sh
export ELY_HOME="$(mktemp -d)"
release="$(mktemp -d)"
python tools/package_modules.py trace habits tom affect traits rss music design video --with-vcsl --output "$release"
catalog="$release/catalog.json"
digest="$(python -c 'import hashlib,sys,pathlib; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' "$catalog")"
ely-modules "$catalog" --sha256 "$digest"
ely-modules "$catalog" traits rss --dry-run --sha256 "$digest"
```

To complete an existing selection, add `--ensure`. Elysium checks the installed files of each requested module and its dependencies against the checksums for the profile language. It fetches only missing ZIPs. If local files differ or an older catalog lacks the installed checksums, it stops and preserves the profile. Close running clients first.

```sh
ely-modules "$catalog" traits rss --ensure --sha256 "$digest"
```

[src/ely](../src/ely/) · [distribution](../distribution/) · [modules](../modules/) · [plugins](../plugins/) · [desktop/app](../desktop/app/) · [native/studio](../native/studio/) · [gamesmith](../gamesmith/) · [tests](../tests/)

[Project Elysium](../README.md) · [User guide](guide.md)
