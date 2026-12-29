[English](modules.md) · [Русский](modules.ru.md) · [日本語](modules.ja.md) · [中文](modules.zh.md)

[Project Elysium](../README.ja.md) · [使い方](guide.ja.md)

# モジュールと依存関係

標準の35モジュールのうち28件は初回から有効で、7件は個別に有効にします。ロシア語版は文法を確認する `voice` が加わり、計36件のうち29件が有効です。音声合成には別途 `tts` を選択します。

| 分野 | ID |
| --- | --- |
| 依頼と計画 | `abilities` · `briefing` · `daily` · `goals` · `pulse` · `scheduler` · `sims` · `skills` · `toolbox` |
| 記憶 | `memory` · `habits` |
| 性格 | `affect` · `tom` · `traits` · `will` |
| 診断 | `engine` · `governor` · `logwatch` · `trace` · `watchdog` |
| 外部連携 | `rss` · `web_search` · `research` · `desktop_control` |
| 開発 | `codemap` · `fs` · `git` · `mcp` · `sandbox` · `selfdev` · `shell` |
| 実行環境 | `models` · `router` · `verify` · `local_web` · `voice` |

**無効** · `desktop_control` · `fs` · `git` · `mcp` · `sandbox` · `selfdev` · `shell`

**サービス** · `daily` · `scheduler` · `goals` · `watchdog` · `habits`

--add で標準に追加し、--without で除外し、--modules で一覧を明示します。計画で依存関係を確認します。権限を渡す前にコードを読みます。ハッシュは手元の照合値と一致することを確かめます。

## [distribution/modules.toml](../distribution/modules.toml)

| ID | 依存先 | 確認 | 任意 |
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

## ローカルカタログ

コアを導入した新規仮想環境でソースからカタログを作ります。Bash の例は一時プロファイルを使います。計画を確認後、最後の行から --dry-run を外して実行すると2件を導入できます。ely-preview plugins で確認します。

```sh
export ELY_HOME="$(mktemp -d)"
release="$(mktemp -d)"
python tools/package_modules.py trace habits tom affect traits rss music design video --with-vcsl --output "$release"
catalog="$release/catalog.json"
digest="$(python -c 'import hashlib,sys,pathlib; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' "$catalog")"
ely-modules "$catalog" --sha256 "$digest"
ely-modules "$catalog" traits rss --dry-run --sha256 "$digest"
```

既存の構成に不足分を追加するには、クライアントを終了してから `--ensure` を指定します。選択したモジュールと依存先のファイルをプロファイルの言語に対応するチェックサムと照合し、不足分の ZIP だけを取得します。ファイルが異なる場合や古いカタログに照合用の値がない場合は、ローカルの変更を残して処理を停止します。

```sh
ely-modules "$catalog" traits rss --ensure --sha256 "$digest"
```

[src/ely](../src/ely/) · [distribution](../distribution/) · [modules](../modules/) · [plugins](../plugins/) · [desktop/app](../desktop/app/) · [native/studio](../native/studio/) · [gamesmith](../gamesmith/) · [tests](../tests/)

[Project Elysium](../README.ja.md) · [使い方](guide.ja.md)
