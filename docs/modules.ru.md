[English](modules.md) · [Русский](modules.ru.md) · [日本語](modules.ja.md) · [中文](modules.zh.md)

[Project Elysium](../README.ru.md) · [Руководство](guide.ru.md)

# Модули и зависимости

По умолчанию устанавливаются 35 модулей, из них 28 активны сразу. В русской версии добавляется модуль `voice` для согласования рода в речи Элизы. Всего в ней 36 модулей, из них 29 активны сразу. Для озвучки отдельно выберите `tts`.

| Раздел | ID |
| --- | --- |
| Поручения и планирование | `abilities` · `briefing` · `daily` · `goals` · `pulse` · `scheduler` · `sims` · `skills` · `toolbox` |
| Память | `memory` · `habits` |
| Характер | `affect` · `tom` · `traits` · `will` |
| Диагностика | `engine` · `governor` · `logwatch` · `trace` · `watchdog` |
| Интеграции | `rss` · `web_search` · `research` · `desktop_control` |
| Разработка | `codemap` · `fs` · `git` · `mcp` · `sandbox` · `selfdev` · `shell` |
| Среда выполнения | `models` · `router` · `verify` · `local_web` · `voice` |

**Выключены** · `desktop_control` · `fs` · `git` · `mcp` · `sandbox` · `selfdev` · `shell`

**Службы** · `daily` · `scheduler` · `goals` · `watchdog` · `habits`

Параметр --add расширяет стандартный профиль, --without исключает выбранные модули, --modules задаёт собственный список. Сверьте зависимости в плане. Перед предоставлением прав изучите исходники. Контрольная сумма подтверждает совпадение с выбранным архивом.

## [distribution/modules.toml](../distribution/modules.toml)

| ID | Зависит от | Проверки | Дополнительно |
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

## Локальный каталог

В чистом виртуальном окружении с установленным ядром соберите каталог из исходников. Пример Bash использует временный профиль. Посмотрите план. Для установки двух модулей повторите последнюю команду без --dry-run и проверьте ely-preview plugins.

```sh
export ELY_HOME="$(mktemp -d)"
release="$(mktemp -d)"
python tools/package_modules.py trace habits tom affect traits rss music design video --with-vcsl --output "$release"
catalog="$release/catalog.json"
digest="$(python -c 'import hashlib,sys,pathlib; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' "$catalog")"
ely-modules "$catalog" --sha256 "$digest"
ely-modules "$catalog" traits rss --dry-run --sha256 "$digest"
```

Чтобы дополнить существующий набор, добавьте `--ensure`. Элизиум сверит файлы выбранных модулей и их зависимостей с контрольными суммами для языка профиля. Загрузятся только недостающие архивы. При расхождении файлов или отсутствии нужных сумм в старом каталоге установка остановится, сохранив локальные правки. Предварительно закройте клиенты.

```sh
ely-modules "$catalog" traits rss --ensure --sha256 "$digest"
```

[src/ely](../src/ely/) · [distribution](../distribution/) · [modules](../modules/) · [plugins](../plugins/) · [desktop/app](../desktop/app/) · [native/studio](../native/studio/) · [gamesmith](../gamesmith/) · [tests](../tests/)

[Project Elysium](../README.ru.md) · [Руководство](guide.ru.md)
