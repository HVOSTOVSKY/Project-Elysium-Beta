"""Play the bundled score-writing example through the local note editor."""

import ast
import re
from pathlib import Path

from modules.studio.music.plugin import MusicPlugin, Shelf


def test_bundled_answer_has_two_bars_and_keeps_the_rest(tmp_path):
    plugin = MusicPlugin()
    plugin.shelf = Shelf(tmp_path)
    plugin.music_new(title="Ferry")
    score_id = plugin.shelf.list()[0].id
    root = Path(__file__).resolve().parents[2]
    guide = (root / "bundled_skills/music-composer/SKILL.md").read_text(encoding="utf-8")
    sample = re.search(r"`(music_write\([^\n`]*\))`", guide)[1]
    call = ast.parse(sample, mode="eval").body
    args = {kw.arg: kw.value for kw in call.keywords}
    assert isinstance(args["piece"], ast.Name) and args["piece"].id == "copy_id"
    plugin.music_write(
        piece=score_id,
        abc=ast.literal_eval(args["abc"]),
        mode=ast.literal_eval(args["mode"]),
    )
    score = Shelf(tmp_path).find(score_id)
    notes = [note for track in score.tracks for note in track.notes]
    assert score.bars() == 2
    assert [note.pitch for note in notes] == [60, 64, 67, 69, 67, 64]
    assert [note.start for note in notes] == [0, 1, 2, 4, 5, 6]
    assert notes[2].end == 3 and notes[-1].end == 8


def test_replacing_one_measure_in_the_guide_preserves_the_answer(tmp_path):
    plugin = MusicPlugin()
    plugin.shelf = Shelf(tmp_path)
    plugin.music_new(title="Beacon")
    score_id = plugin.shelf.list()[0].id
    root = Path(__file__).resolve().parents[2]
    guide = (root / "bundled_skills/music-composer/SKILL.md").read_text(encoding="utf-8")
    calls = re.findall(r"`(music_write\([^\n`]*\))`", guide)
    for sample in calls:
        call = ast.parse(sample, mode="eval").body
        args = {k.arg: ast.literal_eval(k.value) for k in call.keywords if k.arg != "piece"}
        plugin.music_write(piece=score_id, **args)
    score = Shelf(tmp_path).find(score_id)
    assert score.bars() == 2
    assert sorted((n.start, n.pitch) for t in score.tracks for n in t.notes) == [
        (0, 62), (1, 65), (2, 69), (4, 69), (5, 67), (6, 64)
    ]
