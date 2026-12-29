[English](skills.md) · [Русский](skills.ru.md) · [日本語](skills.ja.md) · [中文](skills.zh.md)

[Project Elysium](../README.zh.md) · [使用手册](guide.zh.md)

# 技能目录

Eliza 会根据请求推荐最多两项技能，并在使用工具时提示相关步骤。草稿可以按名称手动查看。自动推荐和语义检索只使用已批准的版本。最近用过的技能可以在同一会话中评价一次。未评价不会记为差评。启动时，只有确认属于旧版原始指南且附件保持一致的技能才会更新。个人修改会保留，旧版可在历史记录中查看。对话记录显示原始请求。Eliza 只会在处理该任务的会话中收到相关的技能提醒。

如果本地模型响应缓慢，可参考[服务器说明](../bundled_skills/llama-tuning/flags.md)比较提示词处理和生成耗时。[Python 检查清单](../bundled_skills/python-craft/checklist.md)介绍了写入失败和会话隔离测试。[演示文稿资源指南](../bundled_skills/presentation-design/lib/README.md)说明如何关联导航控件与页面标记，并离线检查独立的 HTML 文件。

提示加入请求或工具结果后，在同一聊天的同一会话中，30 分钟内不会重复推荐这项技能。如果处理超时或出错，下次收到相关请求时仍可推荐。

**只读一个章节。** 交付项目前，可以请 Eliza 做最后检查。调用 `skill_load(name="project-workflow", section="Verification")` 即可只读取验收部分。系统优先查找完整匹配的标题，忽略大小写。如果没有完全匹配的标题，就读取第一个包含搜索词的章节及其子章节。

**这是哪一天的检查结果？** 请 Eliza 打开夜间检查草稿 `nightly-tests`中的 “Check the date before reporting a result” 一节。调度程序在安排检查时写入 `tests_day`。请将 `tests.at` 换算为本地时间，确认结果的日期。`installed` 通过表示已安装的文件和模块通过了检查。遇到功能故障时，请查询对应测试的结果。

例如，请伊莉莎去掉照片的背景并保留眼镜。可查阅 `image-prompting` 的 **Edit a photo or reuse a reference** 小节。局部修改需要当前对话中的原图和修改指令。在 [Imagine Comics](imagine-comics.zh.md) 中更换视角时，请保留已确认的参考图并准备新场景。

**标签未匹配时。** 语义索引就绪后，Eliza 可以根据中文、英文、俄文或日文请求推荐一项技能。此功能仅用于所有者的默认会话和本地网页会话。系统单独比较技能指南，排除事实和经验记录。`提示词：` 后的内容会保留在原始消息中，不参与技能检索。

**反馈如何生效。** 如果 Eliza 在同一项任务中使用了两项技能，可以分别评价。评价只针对本次会话中读过的版本。同一轮中重读某一节不会增加评价次数。草稿和中断的任务不参与评价。指南更新后，需要先阅读并使用新版，才能评价新版。

**从分镜制作章节。** 将三格示例 (`image-prompting`)粘贴到 [Imagine Comics](imagine-comics.zh.md)，即可在生成图片前检查对白和道具状态的变化。DDRK 指南 (`draw-settings`)说明了何时会进行第二次采样，以及步数如何影响求解器的选择。

**更新技能库**　启动时，Skills 会核对指南正文和附件。如果它们与已知的旧发行版一致，插件会更新指南，并将旧版保存在历史记录中。如果你修改过指南或添加了自己的文件，原文件夹会保留。合并新步骤前，请先与随附的版本对照。

**用两个小节试一试**　请 Eliza 打开 `music-composer` 中的 `Replace a measure safely`。在乐谱示例的副本上只替换第一小节，然后确认第二小节仍然以 A 开始、以 E 结束。替换时如果省略范围，所选声部的整条音轨都会被改写。

各语言版本均含 43 项技能，其中基础技能 2 项、已测试技能 34 项、草稿 7 项。仅俄语版安装额外的 5 项已测试技能（校对、语法、文体、排版和英俄互译），以及俄语文本检查工具和词典。所有语言版本均支持代码检查。

**43 项内置技能**涵盖调研、写作、编程、设计、作曲和游戏。技能提供做事的方法。审查代码还需要文件权限，确认测试通过也得有运行结果。标准配置中的命令行、文件编辑和桌面控制等工具需单独启用。

**制作演示文稿**　从 [31 个 HTML 模板](../bundled_skills/presentation-design/templates/index.md) 中选择合适的版式。示例文字为俄语。可以让伊丽莎根据受众调整正文、标签和数字格式。所有示例均可使用本地字体离线打开。在展亭示例中，拖动滑块可以查看时间和预估遮阴比例。只有点击加载 3D 的按钮时才会访问 unpkg.com。

**试用草稿。** 手动打开`daily-planning`，请艾莉莎在明天09:30提醒你带文件。核对当地日期、时间和接收提醒的聊天，然后打开提醒列表。提醒工具也接受 `YYYY-MM-DD HH:MM` 格式的未来本地时间。如果需要每个工作日的晨报，请检查定时任务列表和 Telegram 私聊中的实际送达情况。任务登记后仍可能在等待模型上线。

| ID | 用途 | 状态 |
| --- | --- | --- |
| [project-workflow](../bundled_skills/project-workflow/SKILL.md) | 规划阶段和验收条件 | 已测试 |
| [long-task](../bundled_skills/long-task/SKILL.md) | 从检查点恢复长期任务 | 已测试 |
| [daily-planning](../bundled_skills/daily-planning/SKILL.md) | 按限制安排一天 | 草稿 |
| [memory-hygiene](../bundled_skills/memory-hygiene/SKILL.md) | 核对记忆并去重 | 已测试 |
| [web-research](../bundled_skills/web-research/SKILL.md) | 交叉核实来源并引用 | 已测试 |
| [data-analysis](../bundled_skills/data-analysis/SKILL.md) | 检查数据并验证假设 | 已测试 |
| [explaining](../bundled_skills/explaining/SKILL.md) | 用实例解释原理 | 已测试 |
| [music-composer](../bundled_skills/music-composer/SKILL.md) | 发展动机、编排段落 | 已测试 |
| [studio-workflow](../bundled_skills/studio-workflow/SKILL.md) | 规划跨编辑器流程 | 草稿 |
| [voice-workflow](../bundled_skills/voice-workflow/SKILL.md) | 准备录音并比较各版 | 草稿 |
| [image-prompting](../bundled_skills/image-prompting/SKILL.md) | 描述主体、构图和光线 | 已测试 |
| [draw-settings](../bundled_skills/draw-settings/SKILL.md) | 平衡采样、分辨率和速度 | 已测试 |
| [design-direction](../bundled_skills/design-direction/SKILL.md) | 选择配色和视觉层次 | 已测试 |
| [ui-ux-design](../bundled_skills/ui-ux-design/SKILL.md) | 设计交互及界面状态 | 已测试 |
| [presentation-design](../bundled_skills/presentation-design/SKILL.md) | 设计演讲结构和幻灯片 | 已测试 |
| [telegram-ux](../bundled_skills/telegram-ux/SKILL.md) | 优化手机上的对话布局 | 已测试 |
| [longform](../bundled_skills/longform/SKILL.md) | 规划并修改长文 | 基础 |
| [storytelling](../bundled_skills/storytelling/SKILL.md) | 构建场景并延续叙事 | 已测试 |
| [russian-editing](../bundled_skills/russian-editing/SKILL.md) | 编辑俄语稿件 | 已测试 |
| [russian-grammar](../bundled_skills/russian-grammar/SKILL.md) | 检查俄语语法 | 已测试 |
| [russian-style](../bundled_skills/russian-style/SKILL.md) | 调整俄语语气和文体 | 已测试 |
| [russian-typography](../bundled_skills/russian-typography/SKILL.md) | 整理俄语标点和间距 | 已测试 |
| [translation-en-ru](../bundled_skills/translation-en-ru/SKILL.md) | 英俄互译 | 已测试 |
| [gamesmith-guide](../bundled_skills/gamesmith-guide/SKILL.md) | 排查 Linux 游戏启动 | 草稿 |
| [gm-campaign](../bundled_skills/gm-campaign/SKILL.md) | 准备并主持战役 | 基础 |
| [gm-system-dev](../bundled_skills/gm-system-dev/SKILL.md) | 开发并测试游戏规则 | 已测试 |
| [code-ladder](../bundled_skills/code-ladder/SKILL.md) | 将编程任务拆成可验证步骤 | 已测试 |
| [code-reading](../bundled_skills/code-reading/SKILL.md) | 跟踪陌生代码的执行路径 | 已测试 |
| [app-scaffold](../bundled_skills/app-scaffold/SKILL.md) | 搭建首个可运行流程 | 已测试 |
| [web-frontend](../bundled_skills/web-frontend/SKILL.md) | 实现浏览器界面 | 已测试 |
| [python-craft](../bundled_skills/python-craft/SKILL.md) | 编写易维护的 Python | 已测试 |
| [sqlite-craft](../bundled_skills/sqlite-craft/SKILL.md) | 设计查询与结构变更 | 已测试 |
| [http-integration](../bundled_skills/http-integration/SKILL.md) | 接入 API 并处理故障 | 已测试 |
| [shell-linux](../bundled_skills/shell-linux/SKILL.md) | 按发行版调整命令 | 已测试 |
| [git-workflow](../bundled_skills/git-workflow/SKILL.md) | 核对工作区和历史 | 已测试 |
| [debugging](../bundled_skills/debugging/SKILL.md) | 复现并定位故障 | 已测试 |
| [testing](../bundled_skills/testing/SKILL.md) | 编写回归测试 | 已测试 |
| [performance](../bundled_skills/performance/SKILL.md) | 衡量优化前后的性能 | 已测试 |
| [refactoring](../bundled_skills/refactoring/SKILL.md) | 保持行为不变地重构 | 已测试 |
| [code-review](../bundled_skills/code-review/SKILL.md) | 审查变更和回归风险 | 已测试 |
| [security-review](../bundled_skills/security-review/SKILL.md) | 发布前检查防护措施 | 已测试 |
| [self-diagnosis](../bundled_skills/self-diagnosis/SKILL.md) | 比对回答和操作记录 | 已测试 |
| [nightly-tests](../bundled_skills/nightly-tests/SKILL.md) | 汇总夜间测试 | 草稿 |
| [llama-tuning](../bundled_skills/llama-tuning/SKILL.md) | 比较本地模型设置与耗时 | 已测试 |
| [elysium-craft](../bundled_skills/elysium-craft/SKILL.md) | 开发和验证模块 | 草稿 |
| [self-improve](../bundled_skills/self-improve/SKILL.md) | 提交改进方案供所有者审核 | 已测试 |
| [skill-authoring](../bundled_skills/skill-authoring/SKILL.md) | 将可复用方法整理为技能 | 已测试 |
| [skill-assessment](../bundled_skills/skill-assessment/SKILL.md) | 评估技能的适用场景 | 草稿 |

[Project Elysium](../README.zh.md) · [使用手册](guide.zh.md)
