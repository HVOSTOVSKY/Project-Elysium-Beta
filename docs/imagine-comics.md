[English](imagine-comics.md) · [Русский](imagine-comics.ru.md) · [日本語](imagine-comics.ja.md) · [中文](imagine-comics.zh.md)

[Project Elysium](../README.md#imagine) · [image-prompting](../bundled_skills/image-prompting/SKILL.md) · [draw-settings](../bundled_skills/draw-settings/SKILL.md)

# Imagine Comics

## Start a chapter

Choose the desktop workstation and Imagine. Add `--channels workstation --add imagine` to the install options for your profile. Review the plan and use `--fetch` to obtain missing dependencies. The editor needs PySide6 and Pillow. Image generation requires a compatible ComfyUI setup and model weights. Open **Imagine → Comics and manga**. The window connects to the current workstation session.

1. Choose **New**. Ask Eliza to plan an idea or script with your selected language model, or select **Manual storyboard** and turn off automatic drawing. You can lay out imported artwork without a language model.
2. Paste one panel per line. The fields are shot, dialogue, comma-separated cast and a visible change. English shot descriptions avoid an extra translation step. Dialogue is a separate layer.
3. In **Book**, choose a style, reading direction and character references. Toggle titles and page numbers independently. **Arrange panels** replaces the manual layout on this page. Use Ctrl+Z to undo.

```text
A courier at the gate | A letter? | Mina | letter=sealed
Close-up of an opened envelope | Read it. | Mina | letter=open
```

## Draw and review

Start with one panel. **New scene · MOSS** starts from noise and uses up to six character, location and style references with a compatible MOSS base. Lower the weight if the pose repeats. Choose **Character and references** for edits. The queue keeps completed panels. A stop request takes effect between panels.

Color layouts can separate the foreground character from the background. Check the edges on complex scenes and use **Variants** to recover the original. Visual review requires a vision model. A hosted model may receive story text and reference images. Character LoRA training needs 3–24 distinct project images, a supported split model and compatible ComfyUI training nodes.

## Eliza in a panel or a personal drawing

Use Eliza’s cast card in the panels where she appears. Imagine skips earlier panels with extra characters when it looks for a background. The editor does not import the owner’s personal portrait samples.

For a personal MOSS drawing, the owner can place optional PNGs in the profile’s `imagegen/eliza/` directory. Use `design.png` or `expressions.png` for her appearance and `night.png`, `music.png`, `workshop.png` or `cinema.png` for lighting. Ask “Draw yourself at a piano” to try the music sample. An explicit image reference or a different art style takes priority. These files are not part of the distribution.

Imagine keeps drawings by default. To allow the disk space monitor to move older output to the trash, set `auto_cleanup_on_low_disk = true` under `[imagegen]` in `ely.toml`. Keep a separate copy of artwork you want to preserve before enabling cleanup.

## Save and move

The profile stores `comics/<id>/book.json` alongside art, history and `exports`. If another window changed the file, reopen its latest version. Use PDF or CBZ for reading, PNG or WebP for individual pages. To resume editing elsewhere export ZIP, unpack into a separate folder and open `book.json`. Check for draft images, dialogue and private references before sharing the archive.
