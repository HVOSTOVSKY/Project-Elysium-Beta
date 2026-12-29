[English](operations.md) · [Русский](operations.ru.md) · [日本語](operations.ja.md) · [中文](operations.zh.md)

[Project Elysium](../README.zh.md) · [使用手册](guide.zh.md)

# 操作实例与维护

## 验证任务结果

在配置目录查看技能列表，编辑前检查说明。个人副本在 `skills/core`。启动另一个调度进程前请检查日程。在私聊日常菜单里按配置时区选择晨报时间。

```sh
python3 run.py skills list
python3 run.py skills check music-composer
python3 run.py schedule list
python3 run.py models list
```

### 让编程助手负责实现

安装 goals、verify、router 和 sandbox，在 `[roles.code]` 中配置单独的模型，或选择已配置的本地编程助手。若要逐项确认操作，请在配置目录中运行 `python3 run.py chat --session default`。仅为可信项目启用 sandbox。描述任务后，在末尾加上“使用编程助手”。当该角色不可用时，任务会被保存。配置完成后在同一会话中继续，也可以明确要求“不用编程助手”。

重启后，阻止验收的审查意见仍会保留。重复检查同一版本的文件不会清除这些意见。请先修正项目，重新登记实现，再执行检查和审查。如果检查期间计划发生变化，旧结果会被丢弃。

### 任务历史与记忆

将面板与 Telegram 关联后，规划器会读取当前共享聊天中的消息。解除关联后，两个聊天会恢复各自的历史记录。开始新对话会清空所选聊天的上下文，已保存的任务和长期记忆仍会保留。

安装记忆模块后，在配置目录中运行 `python3 run.py digest --session default`，即可分批整理默认控制台会话中的新消息。对于较长的会话，请重复运行该命令。摘要和处理进度会一同保存。如果模型返回空摘要，请在模型恢复后重试。每次生成摘要至少需要三条符合条件的新消息。

## 恢复计划任务

每个配置文件只运行一个调度器。如果其他客户端已保存更改，请重新打开配置文件后再运行或编辑任务。若无法解析 `schedule.json`，调度器会尝试读取 `schedule.json.bak`。恢复后首次保存时，原损坏文件的内容会保留在 `schedule.json.<hash>.rejected` 中。如果两个文件都已损坏，请停止调度器，将两个文件复制到安全位置，恢复有效的 `schedule.json` 后再重启。空列表 `[]` 表示没有任务，属于有效配置。

## 查看资源报告

开始大型渲染前，可以询问 Eliza 还有多少可用内存。报告会显示内存和磁盘空间。Linux 上会考虑容器的内存限制，并在能读取时显示交换空间用量。无法测量的项目会被省略，零表示实际读数为零。

报告会分别显示每张 NVIDIA 显卡的数据，过热警报使用所有有效读数中的最高温度。本地模型、ComfyUI 和语音合成只估算单张卡的可用显存，默认使用 `nvidia-smi` 的第一行。若设置了 `CUDA_VISIBLE_DEVICES`，则使用列表中的第一个编号或 GPU UUID。CUDA 与驱动的编号可能不同，多卡环境建议使用完整的 UUID。目前无法单独测量 MIG 实例的显存。

## RSS

将下列字段合并进现有 `ely.toml`，替换地址和关键词。重启后询问最新条目。已读历史由整个配置共享。

```toml
[rss]
feeds = ["https://example.org/feed.xml"]
keywords = ["astronomy", "robotics"]
timeout_sec = 15
```

## Telegram

所有者私聊任务需核对 `[telegram]` 里的 `owner_work_chat`、`admin_chats` 首项和 `allowed_chats`，都应包含本人私聊 ID。直接发送文本测试。转发媒体不会获得这些权限。连接中断时重发前核对聊天和任务。`/stop` 停止本轮并丢弃该私聊排队的消息。

将示例保存为配置目录下的 `stickers/Spring/pack.json`。填写当前机器人能用的文件 ID，在 Telegram 选择该包并重新打开桌面贴纸菜单。README 插画需另行取得 Telegram 文件 ID。

```json
{
  "name": "Spring",
  "stickers": [
    {
      "file_id": "REPLACE_WITH_THIS_BOTS_FILE_ID",
      "emotion": "welcome",
      "words": "hello hi",
      "when": "Greeting someone at the start of a conversation"
    }
  ]
}
```

<a name="will"></a>

### Eliza 的意愿与自主创作

Will 让 Eliza 自己选择交谈的时机和话题。如果希望她主动分享画作，请连接 Imagine 并开启 `draw`。`study` 允许她自主练习。安装相关工作室后，她可以把音乐草稿和封面留给自己，无需发送消息。

如需主动消息，先检查后台权限，启用 Telegram 通知，在现有 `[services].enabled` 中添加 `"will"` 并保留其他项。绑定所有者私聊后，下例允许主动联系，绘图和学习保持关闭。移除新增服务并重启即可停止。

```toml
[will]
enabled = true
initiative = true
telegram = true
study = false
draw = false
```

### 网页面板中的私人对话和共享对话

发送前请查看输入框旁的 Telegram 开关。切换模式后，面板会显示所选对话的历史记录。在同一标签页中切回原来的模式，即可继续编辑文字草稿。刷新或关闭标签页会清除草稿。切换后需重新选择附件。如果其他标签页更改了模式，面板会拒绝从旧页面发送的请求。请等待历史记录刷新，确认接收方后再发送。

新建对话只会重置当前选中的对话，已保存的事实和存档会保留。升级后首次使用时，Eliza 会根据数据库中属于当前对话的近期记录恢复上下文。原来的合并日志仍保留在磁盘上，其中的内部消息不会带入新对话。

### 桌面端对话

聊天标题旁显示当前模式。发送前请检查 Telegram 标记和历史记录。关闭应用前，草稿和选中的文件会保留在原来的对话中。切换回来时请再次检查文件，因为磁盘上的内容可能已经发生变化。

桌面端空闲时每隔几秒就会检查网页面板中的更改。如果收件人已更改，服务器会拒绝旧窗口的发送请求。请等待历史记录刷新，切回目标对话后再发送。录音或回复期间，请等待当前操作完成后再切换。

## GM 创建自己的文字团

如果行动已记入日志，只缺叙述，请重试该回合的场景描述。重开游戏获取新按钮。共享话题里只有所有者可操作。战斗中移交回合前先核对当前角色和顺序。更改战役设置前请另存备份。

## Forge · Linux

按前述 Linux 依赖从源码构建无界面渲染器。使用新输出路径。检查程序会渲染测试乐谱和文档。机架和导出的声音不同时，先核对工程和引擎版本。

```sh
cargo build --locked --manifest-path native/studio/Cargo.toml
export ELY_STUDIO="$PWD/native/studio/target/debug/ely-studio"
python tools/check_studio.py
```

[Project Elysium](../README.zh.md) · [使用手册](guide.zh.md)

## 在其他磁盘上存储乐谱

如果配置目录中的 `music` 是使用绝对路径直接指向现有目录的符号链接，请在启动 Euterpe 前，将服务的环境变量 `ELY_MUSIC_ROOT` 设为目标目录的规范路径，例如 `/srv/scores`。Python 插件会在保存时再次核对路径。请将曲库中的 `history` 保留为普通目录，乐谱文件和锁文件也应为普通文件。使用默认目录时无需设置这个变量。

桌面端和服务应使用同一路径。请备份项目和 `music/pending` 中的文件。版本冲突时，快照会单独保存为 `*.rejected.json`。如果链接目标未经确认，请查看配置目录下的 `music-recovery`。其中的副本不会自动重发。恢复时请将 JSON 中的 `piece` 对象提取到单独的测试库中，打开并与已保存的版本比较后再决定是否替换。

素材库、WAV 导出和采样导入都使用这个路径。请让 `renders`、`export`、`generations` 和 `samples` 保持为普通目录。视频导出中断时，请查看 `studio_sketch_status`。如果已有 `project` 标识符，打开对应的剪辑项目并重新导出。再次调用 `studio_sketch` 会另建一个项目。

迁移乐谱时，请一并复制 `music/samples`，保留原有的文件名和子目录结构。如果含有音符的采样器无法读取文件，Euterpe 会停止导出 WAV 并显示对应的通道编号。请将文件放回原处，或在采样器中选择其他文件。如需在混音中排除该音轨，请在导出前将其静音。

## 播放时的桌面负载

在 Linux 桌面端，只有显示主页时才会开始渲染已配置的 VRM 模型。直接打开工作室不会启动虚拟形象的渲染进程。离开主页或隐藏窗口时，渲染会暂停。窗口最小化和遮挡通知取决于窗口管理器。

使用软件渲染时，可以加上 `--calm` 启动桌面端，让主页只显示静态画面。音频设置保持不变。如果声音仍然断续，请提供采样率、缓冲区大小、正在使用的乐器，以及同一段音乐在主页显示和隐藏时各自的音频中断次数。

## 桌面端图形显示

如果光环或按钮闪烁，请关闭窗口，设置环境变量 `ELY_RENDERER=skia-software` 后重新打开同一配置。此时界面由 CPU 绘制。取消该变量即可恢复默认的 Skia OpenGL。安静模式会暂停星空动画。显存指示器显示「—」表示暂时无法读取用量。
