[English](modules.md) · [Русский](modules.ru.md) · [日本語](modules.ja.md) · [中文](modules.zh.md)

[Project Elysium](../README.zh.md) · [使用手册](guide.zh.md)

# 模块与依赖

标准安装包含 35 个模块，首次启动时启用 28 个，另 7 个需要手动启用。俄语版增加了用于检查语法性别的 `voice` 模块，共 36 个，启用 29 个。语音合成需要单独选择 `tts`。

| 类别 | ID |
| --- | --- |
| 任务与规划 | `abilities` · `briefing` · `daily` · `goals` · `pulse` · `scheduler` · `sims` · `skills` · `toolbox` |
| 记忆 | `memory` · `habits` |
| 性格 | `affect` · `tom` · `traits` · `will` |
| 诊断 | `engine` · `governor` · `logwatch` · `trace` · `watchdog` |
| 集成 | `rss` · `web_search` · `research` · `desktop_control` |
| 开发 | `codemap` · `fs` · `git` · `mcp` · `sandbox` · `selfdev` · `shell` |
| 运行环境 | `models` · `router` · `verify` · `local_web` · `voice` |

**默认关闭** · `desktop_control` · `fs` · `git` · `mcp` · `sandbox` · `selfdev` · `shell`

**服务** · `daily` · `scheduler` · `goals` · `watchdog` · `habits`

--add 扩展标准配置，--without 排除所选项，--modules 明确指定清单。查看计划中的依赖关系。授权前请审查插件源码。摘要用于对照已知校验值。

## [distribution/modules.toml](../distribution/modules.toml)

| ID | 依赖 | 检查 | 可选 |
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

## 本地目录

在已安装核心的独立虚拟环境中从源码构建目录。Bash 示例使用临时配置。预览后去掉最后一条的 --dry-run 即可安装两个模块，再用 ely-preview plugins 查看。

```sh
export ELY_HOME="$(mktemp -d)"
release="$(mktemp -d)"
python tools/package_modules.py trace habits tom affect traits rss music design video --with-vcsl --output "$release"
catalog="$release/catalog.json"
digest="$(python -c 'import hashlib,sys,pathlib; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' "$catalog")"
ely-modules "$catalog" --sha256 "$digest"
ely-modules "$catalog" traits rss --dry-run --sha256 "$digest"
```

要补齐已有的模块组合，请先关闭客户端，再加上 `--ensure`。安装程序会按配置文件的语言核对所选模块及其依赖项的文件校验和，只下载缺少的压缩包。若本地文件存在差异，或旧目录缺少所需的校验和，安装程序会停止并保留本地修改。

```sh
ely-modules "$catalog" traits rss --ensure --sha256 "$digest"
```

[src/ely](../src/ely/) · [distribution](../distribution/) · [modules](../modules/) · [plugins](../plugins/) · [desktop/app](../desktop/app/) · [native/studio](../native/studio/) · [gamesmith](../gamesmith/) · [tests](../tests/)

[Project Elysium](../README.zh.md) · [使用手册](guide.zh.md)
