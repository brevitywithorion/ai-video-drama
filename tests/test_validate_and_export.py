import runpy
import sys

import pytest

from scripts import validate_and_export as validator
from scripts.validate_and_export import PICTURE_REF_LINE, main, validate_project


def assert_invalid(project, message, base_dir=None):
    errors, _, _ = validate_project(project, base_dir)
    assert any(message in error for error in errors), errors


@pytest.mark.parametrize("data", [None, [], True, 1, "text"])
def test_top_level_requires_object(data):
    assert validate_project(data) == (["JSON 顶层须为对象"], [], [])


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("project_name", " "),
        ("style_prefix", "a\0b"),
        ("video_config", []),
        ("characters", {}),
        ("characters", []),
        ("shots", None),
        ("shots", []),
        ("project_slug", "../rain"),
        ("project_slug", "-rain"),
        ("project_slug", "Rain"),
    ],
)
def test_invalid_project_field(project, key, value):
    project[key] = value
    assert_invalid(project, key)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("width", 48),
        ("height", -16),
        ("height", 65),
        ("width", 865),
        ("width", 864.0),
        ("height", True),
        ("fps", True),
        ("fps", 0),
        ("fps", -1),
        ("steps", False),
        ("steps", 0),
        ("video_frames", True),
        ("video_frames", 0),
        ("cfg_scale", True),
        ("cfg_scale", 0),
        ("cfg_scale", float("inf")),
        ("cfg_scale", float("nan")),
        ("sampling_method", []),
        ("sampling_method", "unknown"),
    ],
)
@pytest.mark.parametrize("override", [False, True], ids=["default", "shot"])
def test_video_rules_apply_to_defaults_and_overrides(project, key, value, override):
    target = project["shots"][0] if override else project["video_config"]
    target[key] = value
    label = "镜头" if override else "video_config"
    assert_invalid(project, f"{label}.{key} ")


@pytest.mark.parametrize("key", ["fps", "video_frames"])
def test_unrepresentable_duration(project, key):
    project["video_config"][key] = 10**400
    assert_invalid(project, "超出可计算范围")


@pytest.mark.parametrize(("field", "value"), [("width", 64), ("height", 64), ("fps", 12)])
def test_valid_override_warns_and_changes_timing(project, field, value):
    project["shots"][0].update({field: value}, video_frames=48, cfg_scale=1)
    errors, warnings, rows = validate_project(project)
    assert not errors
    assert len(warnings) == 1 and "拼接时将归一化" in warnings[0]
    assert rows[0]["dur"] == (4 if field == "fps" else 2)
    assert f"约 `{rows[0]['dur']:.1f}s`" in validator.render_storyboard_md(project)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("episode", True),
        ("shot_index", True),
        ("seed", False),
        ("seed", -1),
        ("episode", 0),
        ("id", "-bad"),
        ("id", "../escape"),
        ("scene_id", ""),
        ("prompt", None),
        ("title", " "),
        ("use_prev_last_frame", 1),
        ("summary_zh", []),
        ("dialogue_zh", None),
        ("end_frame_anchor_zh", 42),
    ],
)
def test_shot_fields(project, field, value):
    project["shots"][0][field] = value
    assert_invalid(project, f"shots[0] {field} ")


def test_non_object_entries_are_reported_together(project):
    project["characters"].append(None)
    project["shots"].append(1)
    errors, _, rows = validate_project(project)
    assert errors == ["characters[2] 须为对象", "shots[1] 镜头须为对象"]
    assert len(rows) == 1


@pytest.mark.parametrize("field", ["code", "name", "appearance_en", "voice_en"])
def test_required_character_fields(project, field):
    del project["characters"][0][field]
    assert_invalid(project, f"characters[0] ['{field}']")


@pytest.mark.parametrize("code", ["S0", "S01", "s1", "S2"])
def test_invalid_or_repeated_character_code(project, code):
    project["characters"][0]["code"] = code
    assert_invalid(project, "格式错误或重复")


def test_bare_and_unknown_speakers(project):
    project["shots"][0]["prompt"] += " S2 S1 S2 (S3) S4 XS5 S6_tag"
    errors, warnings, _ = validate_project(project)
    assert errors == ["[ep01_s01] 未定义角色 S3", "[ep01_s01] 未定义角色 S4"]
    assert warnings == ["[ep01_s01] 角色代号未加括号 ['S1', 'S2', 'S4']"]


@pytest.mark.parametrize(
    ("pos", "changes", "message"),
    [
        (0, {"episode": 2, "id": "ep02_s01"}, "连续编号"),
        (1, {"shot_index": 3, "id": "ep01_s03"}, "连续编号"),
        (2, {"episode": 3, "id": "ep03_s01"}, "连续编号"),
        (2, {"shot_index": 2, "id": "ep02_s02"}, "连续编号"),
        (1, {"id": "ep01_s01"}, "id 重复"),
        (1, {"id": "other"}, "id 与 episode/shot_index 不一致"),
        (0, {"use_prev_last_frame": True}, "首镜不能设置"),
        (1, {"scene_id": "LOC2"}, "跨场景不能设置"),
        (1, {"init_image": "image.jpg"}, "互斥"),
        (0, {"init_image": "../image.png"}, "相对图片路径"),
        (0, {"init_image": "image.txt"}, "相对图片路径"),
        (0, {"init_image": "image.png"}, "须以标准"),
        (1, {"prompt": "Rain. " + PICTURE_REF_LINE}, "须以标准"),
    ],
)
def test_sequence_and_references(chain, pos, changes, message):
    chain["shots"][pos].update(changes)
    assert_invalid(chain, message)


def test_references_across_episodes(chain, tmp_path):
    first, second, *_ = chain["shots"]
    first.update(init_image="images/雨.PNG", prompt=PICTURE_REF_LINE + "\n" + first["prompt"])
    second["prompt"] += " Next morning."
    second["seed"] = 0
    errors, warnings, rows = validate_project(chain, tmp_path)
    assert not errors
    assert len(warnings) == 2
    assert "seed 0 重复" in warnings[0] and "时间跳跃" in warnings[1]
    assert [r["mode"] for r in rows] == ["I2VA(首图)", "I2VA(尾帧)", "I2VA(尾帧)", "T2VA(新场)"]
    assert [r["cross_episode"] for r in rows] == [False, False, True, False]


def test_init_image_cannot_escape_project_via_symlink(project, tmp_path):
    root = tmp_path / "rain"
    root.mkdir()
    (root / "first.png").symlink_to(tmp_path / "outside.png")
    shot = project["shots"][0]
    shot.update(init_image="first.png", prompt=PICTURE_REF_LINE + "\n" + shot["prompt"])
    assert_invalid(project, "路径超出目录", root)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("Rain.", "<Picture 1>", "未启用"),
        ("overall_soundscape:", "", "三段须按顺序"),
        ("Rain.", "overall_soundscape: rain", "三段须按顺序"),
        (
            "overall_soundscape: rain\nnon_diegetic_music:",
            "non_diegetic_music: none\noverall_soundscape:",
            "三段须按顺序",
        ),
        ("Rain.", "  ", "integrated_multimodal_description: 正文为空"),
        (" rain\n", "\n", "overall_soundscape: 正文为空"),
        ("none", "", "non_diegetic_music: 正文为空"),
    ],
)
def test_prompt_structure(project, old, new, message):
    shot = project["shots"][0]
    shot["prompt"] = shot["prompt"].replace(old, new)
    assert_invalid(project, message)


@pytest.mark.parametrize("position", [0, 1])
def test_prompt_prefix_allows_only_whitespace_around_reference(chain, position):
    shot = chain["shots"][position]
    start = "integrated_multimodal_description:"
    shot["prompt"] = "\t " + shot["prompt"].replace(start, " \n " + start)
    assert validate_project(chain)[:2] == ([], [])
    shot["prompt"] = shot["prompt"].replace(start, "EXTRA\n" + start)
    assert_invalid(chain, "前缀")


def test_picture_reference_requires_whitespace_before_description(chain):
    shot = chain["shots"][1]
    shot["prompt"] = shot["prompt"].replace(PICTURE_REF_LINE + "\n", PICTURE_REF_LINE)
    assert_invalid(chain, "前缀")


@pytest.mark.parametrize("target", ["overall_soundscape:", "non_diegetic_music:"])
def test_dialogue_must_be_in_description(project, target):
    shot = project["shots"][0]
    shot["prompt"] = shot["prompt"].replace(target, target + " low voice (S1): <d>[Chinese] 你好 </d>")
    shot["dialogue_zh"] = "S1：你好"
    assert_invalid(project, "台词须位于 integrated_multimodal_description:")


def test_dialogue_cannot_span_sections(project):
    shot = project["shots"][0]
    shot["prompt"] = shot["prompt"].replace("Rain.", "low voice (S1): <d>[Chinese] 你好").replace("rain", "雨 </d>")
    shot["dialogue_zh"] = "你好\noverall_soundscape: 雨"
    assert_invalid(project, "台词须位于 integrated_multimodal_description:")


@pytest.mark.parametrize(
    "bad",
    [
        "<d>你好</d>",
        "<d>[Chinese]你好",
        "[Chinese]你好</d>",
        "<d>[Chinese]嵌套<d>[Chinese]句</d></d>",
        "<D>[Chinese]你好</D>",
        "<d>[Chinese]你好</d></d>",
        "[Chinese]",
        "<d>[Chinese]你好</d",
    ],
)
def test_malformed_dialogue_tags(project, bad):
    project["shots"][0]["prompt"] += bad
    assert_invalid(project, "标签不完整或格式错误")


def speak(project, first, reply=None):
    shot = project["shots"][0]
    speech = f"low voice (S1)：<d>[Chinese] {first} </d>"
    preview = f"S1：{first}"
    if reply is not None:
        speech += f" soft voice (S2): <d>[Chinese] {reply} </d>"
        preview += f" / S2：{reply}"
    shot["prompt"] = shot["prompt"].replace("Rain.", speech)
    shot["dialogue_zh"] = preview


@pytest.mark.parametrize(
    ("first", "reply", "frames", "limit"),
    [
        (22, 0, 124, 22),
        (23, 0, 124, 22),
        (10, 8, 124, 18),
        (10, 9, 124, 18),
        (11, 0, 62, 11),
        (12, 0, 62, 11),
        (23, 0, 248, 22),
    ],
)
def test_duration_and_speaker_limits(project, first, reply, frames, limit):
    speak(project, "雨" * first + "！", "停" * reply if reply else None)
    project["shots"][0]["video_frames"] = frames
    errors, warnings, rows = validate_project(project)
    assert rows[0]["cjk"] == first + reply
    if first + reply > limit:
        assert len(errors) == 1 and f"硬上限 {limit} 字" in errors[0]
    else:
        assert not errors
        assert bool(warnings) == (first in (11, 22))
        if warnings:
            assert "推荐长度" in warnings[0]


@pytest.mark.parametrize("preview", ["你好 / 雨停了", "S1：你好 / S2：雨停了"])
def test_dialogue_with_or_without_speaker_prefixes(project, preview):
    speak(project, "你好", "雨停了")
    project["shots"][0]["dialogue_zh"] = preview
    errors, warnings, rows = validate_project(project)
    assert not errors and not warnings
    assert rows[0]["speakers"] == "S1,S2"


def test_unbound_reply_still_requires_complete_preview(project):
    speak(project, "你好", "雨停了")
    shot = project["shots"][0]
    shot["prompt"] = shot["prompt"].replace("soft voice (S2): ", "")
    shot["dialogue_zh"] = "S1：你好"
    assert_invalid(project, "内容不符")
    shot["dialogue_zh"] = "你好 / 雨停了"
    errors, warnings, _ = validate_project(project)
    assert not errors
    assert len(warnings) == 1 and "缺少说话人" in warnings[0]


@pytest.mark.parametrize(("first", "reply"), [("“好！”“太好了！”", None), ("「好！」", "（太好了！）")])
def test_closing_quotes_do_not_count_as_sentences(project, first, reply):
    speak(project, first, reply)
    assert validate_project(project)[:2] == ([], [])


@pytest.mark.parametrize(
    ("line", "preview", "message"),
    [
        (None, "你好", "存在性不一致"),
        ("你好", "", "存在性不一致"),
        ("你好", "您好", "内容不符"),
        ("你好", "S2：你好", "说话人"),
        ("", "S1：", "台词不能为空"),
        ("一。二？三！", "一。二？三！", "最多两句"),
        ("“一。”“二？”“三！”", "“一。”“二？”“三！”", "最多两句"),
    ],
)
def test_dialogue_errors(project, line, preview, message):
    if line is not None:
        speak(project, line)
    project["shots"][0]["dialogue_zh"] = preview
    assert_invalid(project, message)


@pytest.mark.parametrize(("binding", "expected"), [("", "缺少说话人"), ("(S1)", "voice_en")])
def test_prompt_warnings(project, binding, expected):
    shot = project["shots"][0]
    shot["prompt"] = shot["prompt"].replace("[Shot 1] Rain.", f"{binding}<d>[Chinese]走2步A</d>")
    shot["dialogue_zh"] = "走2步A"
    errors, warnings, rows = validate_project(project)
    assert not errors and rows[0]["cjk"] == 2
    assert len(warnings) == 3
    assert "缺少 [Shot 1]" in warnings[0] and expected in warnings[1] and "数字或英文字母" in warnings[2]


def test_markdown_escapes_table_cells_only(project):
    shot = project["shots"][0]
    shot.update(title="甲|乙\r\n丙", scene_id="a|b", dialogue_zh="一\r二\n三|四")
    md = validator.render_storyboard_md(project)
    row = next(line for line in md.splitlines() if line.startswith("| `ep01_s01`"))
    assert row.count("|") == 8
    assert "甲&#124;乙<br>丙" in row and "a&#124;b" in row and "一<br>二<br>三&#124;四" in row
    assert shot["prompt"] in md


@pytest.mark.parametrize("args", [[], ["--all", "file"], ["file", "--check-sync", "--sync-md"]])
def test_cli_conflicting_modes(args):
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2


def test_cli_script_returns_validation_exit_code(save_project, monkeypatch, capsys):
    path = save_project({"shots": []})
    monkeypatch.setattr(sys, "argv", [validator.__file__, str(path)])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(validator.__file__, run_name="__main__")
    assert exc.value.code == 1
    assert "ERROR shots 须为非空数组" in capsys.readouterr().out


def test_cli_read_errors_and_empty_scan(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["--all"]) == 1
    assert "未找到" in capsys.readouterr().out
    (tmp_path / "broken.json").write_text("{\n?", encoding="utf-8")
    assert main(["broken.json", "missing.json", "--check-package"]) == 1
    output = capsys.readouterr().out
    assert "JSON 第 2 行第 1 列" in output
    assert "missing.json" in output and "INDEX.md" in output and "3 error" in output


def test_cli_strict_changes_exit_status(chain, save_project, capsys):
    chain["shots"][1]["seed"] = 0
    path = str(save_project(chain))
    assert main([path]) == 0
    assert main([path, "--strict"]) == 1
    output = capsys.readouterr().out
    assert "WARN [ep01_s02] seed 0 重复" in output
    assert "INFO [ep02_s01] 跨集" in output
    assert "0 error, 1 warning" in output


def test_cli_sync_is_explicit_and_skips_invalid_data(project, save_project, monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    path = save_project(project)
    board = path.parent / validator.STORYBOARD
    board.write_bytes(b"old")
    assert main(["--all", "--check-sync"]) == 1
    assert "漂移" in capsys.readouterr().out and board.read_bytes() == b"old"
    assert main(["--all", "--sync-md"]) == 0
    expected = validator.render_storyboard_md(project).encode()
    assert board.read_bytes() == expected
    assert main(["--all", "--check-sync", "--strict"]) == 0
    save_project([])
    assert main([str(path), "--sync-md"]) == 1
    assert board.read_bytes() == expected
