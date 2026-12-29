[English](imagine-comics.md) · [Русский](imagine-comics.ru.md) · [日本語](imagine-comics.ja.md) · [中文](imagine-comics.zh.md)

[Project Elysium](../README.zh.md#imagine) · [image-prompting](../bundled_skills/image-prompting/SKILL.md) · [draw-settings](../bundled_skills/draw-settings/SKILL.md)

# Imagine Comics

## 制作第一章

安装时选择桌面工作室和 Imagine。命令行可追加 `--channels workstation --add imagine`，检查安装计划后使用 `--fetch` 获取缺少的依赖。编辑器需要 PySide6 和 Pillow，生成图像还需要兼容的 ComfyUI 和模型权重。从 **Imagine → 漫画制作** 打开编辑器，窗口会连接到当前桌面会话。

1. 点击 **新建**，让所选语言模型根据创意或剧本编排分镜。也可以选择 **手动分镜** 并关闭自动绘制。导入现有图片并排版无需语言模型。
2. 每行一格，依次填写场景、对白、用逗号分隔的角色和物品变化。英文场景描述可省去翻译步骤。对白使用独立图层。
3. 在 **作品** 中选择画风、阅读方向和角色参考图。标题和页码可以分别切换。**排列画格** 会替换当前页的手动布局，可用 Ctrl+Z 撤销。

```text
A courier at the gate | 有信吗？ | Mina | letter=sealed
Close-up of an opened envelope | 念给我听。 | Mina | letter=open
```

## 绘制与检查

先试画一格。**新场景 · MOSS** 需要兼容的 MOSS 模型，从噪声开始绘制，可使用最多六张角色、场景和风格参考图。姿势过于相似时可降低参考强度。修改现有图像可选 **角色与参考图**。停止请求会在当前画格结束后生效，已完成的画格会保留。

彩色布局可以分开生成前景人物和背景。检查复杂背景下的人物轮廓，必要时在 **备选图** 中恢复原图。视觉检查需要支持图像输入的模型。使用云端服务时，文字和参考图可能会发送给该服务。训练角色 LoRA 需要工程内 3–24 张不同的图片、兼容的分体模型和 ComfyUI 训练节点。

## 分镜中的伊丽莎和她的自画像

只在伊丽莎出场的分镜中添加她的角色卡。选择背景时，Imagine 会跳过含有本镜未出场角色的画面。漫画编辑器不会自动使用所有者的私人自画像参考图。

用 MOSS 画自画像时，所有者可以将自己的 PNG 放入配置目录下的 `imagegen/eliza/`。外观参考图可命名为 `design.png` 或 `expressions.png`，光线参考图可命名为 `night.png`、`music.png`、`workshop.png` 或 `cinema.png`。可以试试“画一张你的自画像，场景是弹钢琴”。指定参考图或其他画风后，将跳过自动选择。安装包不包含私人参考图。

默认保留画作。如果希望在磁盘空间不足时将旧文件移入回收站，请先另行备份重要作品，再在 `ely.toml` 的 `[imagegen]` 中设置 `auto_cleanup_on_low_disk = true`。

## 保存与迁移

工程文件位于配置目录的 `comics/<id>/book.json`，同目录还有图片、历史记录和 `exports`。如果另一个窗口已修改工程，请重新打开最新版本。阅读可选 PDF 或 CBZ，逐页导出可选 PNG 或 WebP。继续编辑时，将 ZIP 解压到独立文件夹并打开 `book.json`。分享前请检查草图、对白和私人参考图。
