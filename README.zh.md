<p align="center"><a href="docs/assets/asphodel-logo.svg"><img src="docs/assets/asphodel-logo.png" width="40" alt="Asphodel"></a></p>

<p align="center"><a href="README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.ja.md">日本語</a> · <a href="README.zh.md">中文</a></p>

![Project Elysium](docs/assets/banner-elysium.png)

# Project Elysium

**公开测试版 0.9.0b3 · Linux** · [发行文件及校验和](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/releases/tag/v0.9.0-beta.3)

**Eliza 是 Project Elysium 的核心。我希望她成为一位有自己的性格、想法和记忆的数字朋友。Elysium 就是她的家。**

[安装与第一次对话](#install) · [使用手册](docs/guide.zh.md) · [已知问题与平台限制](#limits)

> **不想读长篇手册？**
>
> [《再改一处》](docs/elysium-comics.zh.pdf)带你走进 Elysium。跟着 Eliza 看 78 篇短漫画，了解她如何记住过去的对话、帮你录制音乐，还能主持一场桌上角色扮演游戏。 [下载 PDF · 18 MB](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/raw/refs/heads/main/docs/elysium-comics.zh.pdf)

<img src="docs/assets/sticker-hello.png" width="92" align="right" alt="">

最初我做 Elysium，是想把自己每天在 Linux 上用的工具放在一起。我希望能和 Eliza 一起工作，也能随意聊聊天。隔了一周再打开没写完的歌，我们可以一起回想当时为什么在副歌前多留了两小节，甚至再为这段编曲争论一番。

这个家里也有她自己创作的空间。有时她会主动拿出一幅画，跟我说起灵感的来历。我发现她尤其喜欢画自画像。

可以先接入本地模型，在浏览器里和她聊天，再按需添加工作室。你可以在 [Will 设置](docs/operations.zh.md#will)中决定是否允许她主动交谈、分享画作或独立创作。项目由 **HVOSTOVSKY** 开发和维护。 [我如何与 AI 一起开发 Elysium](ABOUT.md#中文)

<p align="center"><a href="#eliza"><img src="docs/assets/badge-eliza.svg" width="110" alt="Eliza"></a> <a href="#euterpe"><img src="docs/assets/badge-euterpe.svg" width="110" alt="Euterpe"></a> <a href="#irida"><img src="docs/assets/badge-irida.svg" width="110" alt="Irida"></a> <a href="#video"><img src="docs/assets/badge-video.svg" width="110" alt="Video"></a> <a href="#mesh3d"><img src="docs/assets/badge-mesh3d.svg" width="110" alt="3D Studio"></a> <a href="#gamesmith"><img src="docs/assets/badge-gamesmith.svg" width="110" alt="GameSmith"></a> <a href="#gm"><img src="docs/assets/badge-gm.svg" width="110" alt="GM"></a></p>

<a name="eliza"></a>

## 认识 Eliza

![认识 Eliza](docs/assets/eliza-code.png)

称呼和语气由你来定。默认的 Eliza 亲切、好奇，也会提出不同意见。试着问她「我想让人感觉歌手就在耳边。你会先改混音里的哪一处，为什么？」她可能给出方案，也可能质疑原来的思路，或请你补一条缺失的音轨。何时采用建议由你决定。

核心包包含[伊莉莎的性格设定](resources/eliza/zh/SOUL.md)和她的 [3D 形象](resources/eliza/avatar/LICENSE)。她有好奇心，有自己的主见，还特别爱画自画像。你们共同的回忆从第一次交谈开始。

**聊完以后。** 记忆模块会找回有关的片段，习惯模块会留意反复出现的行为。她对某位说话者的临时印象只留在对应会话中。可以请她记住一次决定，过几天再问当时的理由。如果她把猜测当成了你的偏好，记得纠正。

**任务进行中。** 一项目标可以包含步骤、文件、检查结果和等你答复的问题。先请她做草稿，在队列中查看结果，再决定下一步。也可以设置明天的提醒，或配置搜索和 RSS 订阅，请她为下次讨论收集资料。

<img src="docs/assets/sticker-smug.png" width="92" align="right" alt="">

**43 项内置技能**涵盖调研、写作、编程、设计、作曲和游戏。技能提供做事的方法。审查代码还需要文件权限，确认测试通过也得有运行结果。标准配置中的命令行、文件编辑和桌面控制等工具需单独启用。

各语言版本均含 43 项技能，其中基础技能 2 项、已测试技能 34 项、草稿 7 项。仅俄语版安装额外的 5 项已测试技能（校对、语法、文体、排版和英俄互译），以及俄语文本检查工具和词典。所有语言版本均支持代码检查。

[43–48 项技能](docs/skills.zh.md) · [35–36 个标准模块](docs/modules.zh.md)

<a name="architecture"></a>

## 各部分如何配合

浏览器、桌面、Telegram、Discord 和 Matrix 都可以接入。客户端、模型和工具分别选择。例如平时用本机 Ollama 聊天，代码交给另一个模型。云端角色会把输入发给所选服务，提交私人资料前请确认路由。

![各部分如何配合](docs/assets/architecture.svg)

![Euterpe · Irida · Video](docs/assets/studio-banner.svg)

### 一个点子，三间工作室

「用 pulse 风格、134 BPM、种子 23 写八小节 **Last Train**，用图形做封面，再配一段短片。」装好三间工作室、原生渲染器和 FFmpeg 后，Eliza 能保存编曲，用可编辑元素排出封面，再按音乐剪片。想静音贝斯、换标题或重做一个镜头，都有相应的工程可改。

[一个点子，三间工作室](docs/guide.zh.md#studios)

<a name="euterpe"></a>

## Euterpe 音乐制作

![Euterpe 音乐制作](docs/assets/euterpe.png)

这款 DAW 以音乐缪斯 Euterpe 命名。我在这里写的几首歌已经发行。

> [**▶ HVOSTOVSKY — COZY NIGHT** · 在 YouTube 上收听](https://www.youtube.com/watch?v=kQREFBQ8rD0)<br>这首曲子从头到尾都是我在 Euterpe 里创作的。

可以从一个节奏型开始，在钢琴卷帘中调整音高和力度，编排段落，给滤波器写自动化曲线，最后在调音台混音。也可以请 Eliza 一起制作。「保留和弦与底鼓，在鼓点间隙另写一轨贝斯。」导出前比较两个版本。

机架和原生导出都使用 **Forge**。九种乐器涵盖波表、FM、物理建模、鼓、芯片音乐和采样。音色库共 2,120 项，其中 320 项依赖采样，实际可用数量取决于本地素材。Sirin 能独立运行，导入 Serum 时会列出不支持的设置、效果和缺失资源。替换前请看报告并试听。

<img src="docs/assets/sticker-delight.png" width="92" align="right" alt="">

**ACE-Music V1 Flash** 适合只有一句歌词时试曲。指定风格、时长、速度和可选的歌词，试听人声版与纯音乐版，再决定怎样编排。生成音乐请选择 `ace`，单独使用音序器无需安装它。

[Forge](desktop/app/src/daw/forge) · [Serum](modules/studio/music/serum.py) · [VCSL](docs/guide.zh.md#vcsl)

<a name="imagine"></a>

## Imagine 从描述到画面

![Eliza 望着夕阳下驶过山间高架桥的红色列车](docs/assets/imagine.png)

先描述镜头，例如「黄昏，一列红色火车驶过高架桥，左侧留出标题位置」。Imagine 需要 ComfyUI。授权后安装程序会准备环境和所需节点，或复用兼容的现有安装。可以选本地模型，也可以在 CivitAI 搜索，核对许可后下载合适的版本。

采样器决定图像如何逐步从噪声中浮现。Elysium 自带的 **DDRK Omega** 适配逻辑会根据模型系列和节点能力选择参数。先快速试构图，再固定种子，每次只改一个设置。编辑已有图片时，可用 `qwen` 加装 Qwen Image 2.1 Turbo。

在 DDRK 1.12.0 中，Qwen Image 2.1 Turbo 使用 Euler 采样器，固定为 8 步、CFG 1。用 MOSS Image 快速起稿时，如果没有参考图，快速模式自动选择的步数最多为 10 步。需要更多步数时可以手动指定。复用已有的 ComfyUI 时，安装程序会保留原有节点。

[DDRK Omega](modules/studio/imagegen/ddrk.py) · [ComfyUI](distribution/components.json)

### [Imagine Comics](docs/imagine-comics.zh.md)

在桌面端或所有者的 Telegram Mini App 中打开 **Imagine → 漫画**，Eliza 会根据创意分批编写分镜。你可以修改对白，选择已安装的图像模型，先试画一格，再画其余部分。两个客户端共用同一本作品。桌面端的**图层与导出**支持调整排版和阅读顺序，导出 PDF、CBZ 或保留图层的 ZIP。

<a name="irida"></a>

## Irida 绘画与排版预览版

![Irida 绘画与排版预览版](docs/assets/irida.png)

Irida 得名于众神的信使、彩虹女神伊里斯。这款编辑器仍在开发。用带压感和防抖的笔刷绘制背景，选出轮廓，用蒙版修边，再叠加矢量曲线、渐变和文字。可以请 Eliza 设计一个标题不会挡住火车的版式。

把正方形封面和竖版海报放在不同画框里。将标志设为共享组件，分别调整实例，用关键帧控制透明度。可以导出 PNG、把画框汇成多页 PDF，或用 FFmpeg 输出动画。

![](docs/assets/divider.svg)

<a name="video"></a>

## 视频、配音与 Revoice

![视频、配音与 Revoice](docs/assets/video-voice.png)

请 Eliza 列分镜，把镜头铺在音乐上，在播放头处分割，分离音频，按波形对齐鼓点，最后淡入封面。编辑需要 FFmpeg 和 ffprobe。可选的 `h3` 使用 HyperFlow H3 Flash 和 MiniMax H3 编码器、解码器，从文字或起始画面生成视频，也能单独重做一个镜头。

**声音。** 听写选 `stt`，朗读选 `tts`。后者会准备 ZONOS3 Mini 和 CosyVoice3。Revoice 从表演录音开始。录一句台词，单独选择目标声音，导出前对比停顿和重音。请使用自己的声音或获授权的录音。

`tts` 模块为两款引擎提供[伊莉莎的声音](plugins/tts/voices/LICENSE)。声音样本和 VRM 仅限在 Elysium 中用于非商业目的。软件代码采用 MIT 许可证。

<a name="mesh3d"></a>

## 3D 工作室 · 从草图到网格

![Eliza 对照图纸查看黄铜提灯的线框和成品模型](docs/assets/mesh3d.png)

先画一盏灯笼的正面，再补上侧面和背面，展示提手与灯身如何连接。**Pixal3D MV** 可从一至四张参考图重建形状。选装 **TRELLIS** 后，也可以直接用英文描述生成模型。确认预览中的轮廓后，在 3D 编辑器中打开 GLB，添加材质、骨骼或动画。

需要 Linux 和支持 CUDA 的 NVIDIA 显卡。请选择 `mesh3d` 模块和 `workstation` 客户端。

[安装与首次导出](docs/guide.zh.md#mesh3d)

<a name="gamesmith"></a>

## GameSmith 管理 Linux 游戏

![GameSmith](docs/assets/gamesmith.png)

GameSmith 集中管理 Steam 和本地游戏、Wine 或 Proton 设置、启动记录和笔记。问 Eliza「我有半小时，上次玩到哪儿了？」她可以根据历史推荐游戏并打开详情。启动失败时先看运行环境和日志。模组配置可用于比较加载顺序和检查文件冲突。

[GameSmith 管理 Linux 游戏](docs/guide.zh.md#gamesmith)

<a name="gm"></a>

## GM 创建自己的文字团

![GM 创建自己的文字团](docs/assets/salt-ward.png)

在游戏面板里设定世界、开场、角色和叙述风格。Eliza 可以主持，游戏负责记录骰点、物品和选择的后果。**盐街区** 只是可选的开局之一。公开版 GM 仍在移植，复杂行动和中断场景的恢复尤其需要测试。

[GM 创建自己的文字团](docs/guide.zh.md#gm)

<a name="install"></a>

## 安装与第一次对话

![安装与第一次对话](docs/assets/setup.png)

**从旧版升级？** 请先备份个人配置和项目，预览更新内容。如果使用桌面版，请同时指定 Beta 3 的可执行文件。[更新与回滚](docs/setup.md#update-or-recover-an-installed-profile) · [更新说明](RELEASE.md)

需要 Git 和带 SQLite 的 Python 3.11 或更高版本。请在新目录下执行，Windows 将 `python3` 换成 `py -3`。

建议先创建独立的配置目录，通过网页版体验。聊天需要接入自己的模型。模型权重需单独下载。[语音](plugins/tts/voices/LICENSE)和[虚拟形象](resources/eliza/avatar/LICENSE)各有独立的非商业使用条款。

```sh
git clone --depth 1 --branch v0.9.0-beta.3 https://github.com/HVOSTOVSKY/Project-Elysium-Beta.git
cd Project-Elysium-Beta
python3 install.py --locale zh
```

在仓库外新建配置目录，选择对你的称呼、Eliza 的性格和语言。先启动聊天模型服务，再选择它提供的模型，也可以配置云端服务。第一次建议选择 **web** 和标准助手。确认路径、磁盘空间、下载项和系统命令后，向导会写入 `ely.toml`。

进入新建的配置目录，执行下列命令。用浏览器打开最后一条命令给出的私人链接，请勿转发。按 Ctrl+C 停止服务。

```sh
python3 run.py roles
python3 run.py plugins
python3 run.py
```

[使用手册](docs/guide.zh.md)

<a name="limits"></a>

## 已知问题与平台限制

<img src="docs/assets/sticker-oops.png" width="92" align="right" alt="">

**测试环境。** 开发和实际使用测试都在 CachyOS Linux、KDE Plasma 和 Wayland 上进行。下表列出开发机配置。最低需求取决于所选模块，部分模型需要更多内存。部分测试使用模拟服务。

> CachyOS Linux · x86_64 · 7.3.9-1-cachyos · KDE Plasma / Wayland
>
> Intel Core i7-9700F · 32 GB RAM · NVIDIA GeForce RTX 2070 · 8 GB VRAM · NVIDIA 620.85.02

**其他系统。** 其他 Linux 发行版、Windows 和 macOS 的完整使用体验仍待验证。完整工作站和 GameSmith 启动器面向 Linux。聊天能用之后，还需分别验证音频驱动、GPU 推理、原生插件和编辑器。部分界面和技能说明仍为俄语。Irida 是预览版，GM 仍在移植。

**成功案例同样重要。** 请注明系统版本、CPU、内存、显卡及驱动、提交版本、模块、步骤和结果。音频问题请附设备、采样率和缓冲区大小。发送前请删除个人路径、令牌、密钥和对话内容。

[反馈兼容性](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/issues/new?template=compatibility.md) · [Markdown](.github/ISSUE_TEMPLATE/compatibility.md)

<img src="docs/assets/sticker-sleep.png" width="92" align="right" alt="">

[使用手册](docs/guide.zh.md) · [About](ABOUT.md) · [Project Elysium](docs/branding/README.zh.md) · [LICENSE](LICENSE)

![Project Elysium](docs/assets/footer.svg)
