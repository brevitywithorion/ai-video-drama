#!/usr/bin/env python3
"""MiniMax-H3 工程包校验与分镜同步。只依赖 Python 标准库。"""

import argparse
import json
import math
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
SHOT_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
SAMPLERS = {"euler", "euler_a", "heun", "dpm2", "dpm++2s_a", "dpm++2m", "lcm"}
VIDEO_KEYS = ("width", "height", "fps", "video_frames", "steps", "cfg_scale", "sampling_method")
SECTIONS = ("integrated_multimodal_description:", "overall_soundscape:", "non_diegetic_music:")
PICTURE_REF_LINE = (
    "For the target video, at 0.00 seconds into the target video, "
    "<Picture 1> (from [Shot 1]) is fully referenced."
)
DIALOGUE_PATTERN = re.compile(r"<d>\s*\[Chinese\]\s*([^<>\[\]]*?)\s*</d>")
CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")
SPEAKER_PATTERN = re.compile(r"\((S[0-9]+)\)")
BARE_CODE = re.compile(r"(?<![a-zA-Z0-9_])S[0-9]+(?![a-zA-Z0-9_])")
TIME_JUMP = re.compile(r"\b(?:hours? later|dawn breaks|next morning|(?:days?|weeks?|months?|years?) later)\b", re.I)
STORYBOARD = "03_分镜脚本.md"
ASSETS = "02_角色与场景资产.md"
SCRIPT = "01_剧本.md"


def validate_safe_identifier(value: str, kind: str = "id") -> str:
    pattern = {"project_slug": SLUG_RE, "id": SHOT_ID_RE}[kind]
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"{kind} 不符合 {pattern.pattern}")
    return value


def resolve_safe_path(base_dir: Path, *parts: str) -> Path:
    base = Path(base_dir).resolve()
    path = base.joinpath(*parts).resolve()
    if not path.is_relative_to(base):
        raise ValueError(f"路径超出目录 {base}")
    return path


def validate_init_image(value: str, base_dir: Path | None = None) -> Path:
    if (not isinstance(value, str) or not value or value != value.strip() or value.startswith(("/", "-"))
            or re.search(r"[\\:\x00-\x1f\x7f]", value) or ".." in Path(value).parts
            or Path(value).suffix.lower() not in IMAGE_SUFFIXES):
        raise ValueError("init_image 须为工程内的相对图片路径 (.png/.jpg/.jpeg/.webp)")
    path = resolve_safe_path(base_dir, value) if base_dir else Path(value)
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        raise ValueError("init_image 解析后后缀不合法")
    return path


def atomic_write_text(path: Path, text: str) -> None:
    with TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / path.name
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, path)


def count_cjk(text: str) -> int:
    return len(CJK_PATTERN.findall(text))


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and "\0" not in value


def _integer(value, minimum=1):
    return type(value) is int and value >= minimum


def _video_errors(config: dict, label: str) -> list[str]:
    errors = []
    for key in VIDEO_KEYS:
        v = config.get(key)
        if key in ("width", "height"):
            valid = _integer(v, 64) and v % 16 == 0
            rule = "须为不小于 64 的整数且为 16 的倍数"
        elif key == "cfg_scale":
            valid = _integer(v) or (type(v) is float and math.isfinite(v) and v > 0)
            rule = "须为有限正数"
        elif key == "sampling_method":
            valid = isinstance(v, str) and v in SAMPLERS
            rule = f"仅支持 {', '.join(sorted(SAMPLERS))}"
        else:
            valid = _integer(v)
            rule = "须为正整数"
        if not valid:
            errors.append(f"{label}.{key} {rule}")
    return errors


def _prompt_checks(shot, characters, duration, errors, warnings):
    prompt = shot["prompt"]
    expects_picture = shot["use_prev_last_frame"] or shot.get("init_image") is not None
    if expects_picture:
        if not prompt.lstrip().startswith(PICTURE_REF_LINE):
            errors.append("首帧参考须以标准 <Picture 1> 声明开头")
    elif "<Picture 1>" in prompt:
        errors.append("未启用首帧参考，不能引用 <Picture 1>")
    if shot["use_prev_last_frame"] and TIME_JUMP.search(prompt):
        warnings.append("疑似时间跳跃，请检查 use_prev_last_frame")

    matches = list(DIALOGUE_PATTERN.finditer(prompt))
    offsets = [prompt.find(section) for section in SECTIONS]
    if any(prompt.count(s) != 1 for s in SECTIONS) or offsets != sorted(offsets):
        errors.append(f"prompt 三段须按顺序各出现一次 {' → '.join(SECTIONS)}")
    else:
        prefix = prompt[:offsets[0]].lstrip()
        if expects_picture:
            if not prefix.removeprefix(PICTURE_REF_LINE).isspace():
                errors.append("prompt 前缀仅允许标准 <Picture 1> 声明，并须用空白与正文分隔")
        elif prefix:
            errors.append("prompt 前缀仅允许空白")
        if any(m.start() < offsets[0] or m.end() > offsets[1] for m in matches):
            errors.append("<d> 台词须位于 integrated_multimodal_description: 段内")
        for name, start, end in zip(SECTIONS, offsets, offsets[1:] + [len(prompt)], strict=True):
            body = prompt[start + len(name):end].strip()
            if not body.removeprefix("[Shot 1]").strip():
                errors.append(f"{name} 正文为空")
    if "[Shot 1]" not in prompt.replace(PICTURE_REF_LINE, ""):
        warnings.append("画面描述缺少 [Shot 1]")

    # 仅移除完整合法的标记，剩余括号能发现混入的错拼、嵌套、孤立闭标签等。
    rest = DIALOGUE_PATTERN.sub("", prompt).replace("<Picture 1>", "")
    if "<" in rest or ">" in rest or "[Chinese]" in rest:
        errors.append("标签不完整或格式错误，台词须为 <d>[Chinese] ... </d>")
    bare = set(BARE_CODE.findall(SPEAKER_PATTERN.sub(" ", prompt)))
    if bare:
        warnings.append(f"角色代号未加括号 {sorted(bare)}")
    for code in sorted((set(SPEAKER_PATTERN.findall(prompt)) | bare) - characters.keys()):
        errors.append(f"未定义角色 {code}")

    preview = shot.get("dialogue_zh", "").strip()
    if bool(matches) != bool(preview):
        errors.append("dialogue_zh 与 <d> 台词存在性不一致")
    lines = []
    speakers = set()
    sentences = 0
    for match in matches:
        line = match[1].strip()
        if not line:
            errors.append("<d> 台词不能为空")
        fragments = re.split(r"[。！？!?]+", line)
        sentences += max(1, sum(bool(t.strip(" \t\r\n\"'”’」』）】》)")) for t in fragments))
        binding = re.search(r"\((S[0-9]+)\)\s*[:：]?\s*$", prompt[:match.start()])
        if not binding:
            warnings.append("<d> 前缺少说话人 (S编号)")
        else:
            code = binding[1]
            speakers.add(code)
            if code in characters and not prompt[:binding.start()].rstrip().endswith(characters[code]["voice_en"]):
                warnings.append(f"{code} 发言前缺少完整 voice_en 声线锚点")
            lines.append(f"{code}：{line}")
    texts = [m[1].strip() for m in matches]
    previews = {" / ".join(texts)}
    if len(lines) == len(matches):
        previews.add(" / ".join(lines))
    if matches and preview and preview not in previews:
        errors.append("dialogue_zh 与 <d> 的说话人或台词内容不符")
    if sentences > 2:
        errors.append("每镜最多两句台词")
    if any(re.search("[a-zA-Z0-9]", line) for line in texts):
        warnings.append("台词含数字或英文字母，汉字计数可能低估发音时长")
    total = sum(map(count_cjk, texts))
    limit = min(18 if len(speakers) > 1 else 22, round(duration * 22 * 24 / 124))
    if total > limit:
        errors.append(f"台词 {total} 字超过本镜硬上限 {limit} 字")
    elif total > min(20, round(duration * 3.8)):
        warnings.append(f"台词 {total} 字超过本镜推荐长度")
    return total


def _shot_schema(shot, config, base_dir):
    if not isinstance(shot, dict):
        return ["镜头须为对象"]
    errors = []
    for key in ("title", "scene_id", "prompt"):
        if not _text(shot.get(key)):
            errors.append(f"{key} 须为非空字符串")
    for key in ("dialogue_zh", "summary_zh", "end_frame_anchor_zh"):
        if key in shot and not isinstance(shot[key], str):
            errors.append(f"{key} 须为字符串")
    for key in ("episode", "shot_index", "seed"):
        if not _integer(shot.get(key), 0 if key == "seed" else 1):
            errors.append(f"{key} 须为{'非负' if key == 'seed' else '正'}整数")
    if type(shot.get("use_prev_last_frame")) is not bool:
        errors.append("use_prev_last_frame 须为布尔值")
    try:
        validate_safe_identifier(shot.get("id"))
        if shot.get("init_image") is not None:
            validate_init_image(shot["init_image"], base_dir)
            if shot.get("use_prev_last_frame"):
                errors.append("init_image 与 use_prev_last_frame=true 互斥")
    except (ValueError, OSError, RuntimeError) as exc:
        errors.append(str(exc))
    return errors + _video_errors(config | shot, "镜头")


def validate_project(data: dict, base_dir: Path | None = None) -> tuple[list[str], list[str], list[dict]]:
    errors, warnings, rows = [], [], []
    if not isinstance(data, dict):
        return ["JSON 顶层须为对象"], warnings, rows
    for key in ("project_name", "style_prefix"):
        if not _text(data.get(key)):
            errors.append(f"{key} 须为非空字符串")
    try:
        validate_safe_identifier(data.get("project_slug"), "project_slug")
    except ValueError as exc:
        errors.append(str(exc))
    config = data.get("video_config")
    if not isinstance(config, dict):
        errors.append("video_config 须为对象")
    else:
        errors.extend(_video_errors(config, "video_config"))
    for key in ("characters", "shots"):
        if not isinstance(data.get(key), list) or not data[key]:
            errors.append(f"{key} 须为非空数组")
    if errors:
        return errors, warnings, rows

    characters = {}
    for i, char in enumerate(data["characters"]):
        if not isinstance(char, dict):
            errors.append(f"characters[{i}] 须为对象")
            continue
        missing = [k for k in ("code", "name", "appearance_en", "voice_en") if not _text(char.get(k))]
        if missing:
            errors.append(f"characters[{i}] {missing} 须为非空字符串")
            continue
        code = char["code"]
        if not re.fullmatch(r"S[1-9][0-9]*", code) or code in characters:
            errors.append(f"characters[{i}] code 格式错误或重复 {code}")
        characters[code] = char

    seen_ids, seeds = set(), set()
    prev_ep, prev_index, prev_scene = 1, 0, None
    for i, shot in enumerate(data["shots"]):
        invalid = _shot_schema(shot, config, base_dir)
        if invalid:
            errors.extend(f"shots[{i}] {msg}" for msg in invalid)
            continue
        sid, ep, index = shot["id"], shot["episode"], shot["shot_index"]
        scene, seed, linked = shot["scene_id"], shot["seed"], shot["use_prev_last_frame"]
        issues, hints = [], []
        if sid in seen_ids:
            issues.append("id 重复")
        seen_ids.add(sid)
        if seed in seeds:
            hints.append(f"seed {seed} 重复")
        seeds.add(seed)
        if sid != f"ep{ep:02d}_s{index:02d}":
            issues.append("id 与 episode/shot_index 不一致")
        boundary = ep != prev_ep
        if (ep, index) != (prev_ep, prev_index + 1) and not (i and (ep, index) == (prev_ep + 1, 1)):
            issues.append("episode/shot_index 须从 1 开始连续编号")
        if linked and not i:
            issues.append("首镜不能设置 use_prev_last_frame=true")
        elif linked and scene != prev_scene:
            issues.append("跨场景不能设置 use_prev_last_frame=true")
        prev_ep, prev_index, prev_scene = ep, index, scene
        cfg = config | shot
        if any(cfg[k] != config[k] for k in ("width", "height", "fps")):
            hints.append("单镜分辨率或 fps 与项目不同，拼接时将归一化")
        try:
            duration = cfg["video_frames"] / cfg["fps"]
            if not duration or not math.isfinite(duration * 22 * 24):
                raise OverflowError
        except OverflowError:
            errors.append(f"[{sid}] video_frames / fps 超出可计算范围")
            continue
        count = _prompt_checks(shot, characters, duration, issues, hints)
        errors.extend(f"[{sid}] {msg}" for msg in issues)
        warnings.extend(f"[{sid}] {msg}" for msg in hints)
        rows.append({
            "id": sid, "ep": ep, "title": shot["title"], "scene": scene, "seed": seed,
            "mode": "I2VA(尾帧)" if linked else ("I2VA(首图)" if shot.get("init_image") else "T2VA(新场)"),
            "dur": duration, "cjk": count, "cross_episode": linked and boundary,
            "speakers": ",".join(sorted(set(SPEAKER_PATTERN.findall(shot["prompt"])))) or "-",
        })
    return errors, warnings, rows


def _cell(value) -> str:
    return re.sub(r"\r\n?|\n", "<br>", str(value).replace("|", "&#124;"))


def render_storyboard_md(data: dict) -> str:
    vcfg = data["video_config"]
    fps = vcfg.get("fps", 24)
    default_frames = vcfg.get("video_frames", 124)
    total_duration = sum(s.get("video_frames", default_frames) / s.get("fps", fps) for s in data["shots"])

    lines = [
        f"# 《{data['project_name']}》逐镜分镜脚本（MiniMax-H3）",
        "",
        f"- **视觉风格**：`{data['style_prefix']}`",
        f"- **视频参数**：`{vcfg.get('width', 864)}x{vcfg.get('height', 480)}` · `{fps} fps` · "
        f"默认 `{default_frames}` 帧（约 `{default_frames / fps:.2f}s/镜`）",
        f"- **总镜头数**：{len(data['shots'])} 镜（去重前总时长约 `{total_duration:.1f}s`）",
        "",
        "## 分镜总览表",
        "",
        "| 镜头 ID | 标题 | 场景 | 衔接模式 | Seed | 出场角色 | 台词预览 |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :--- |",
    ]

    for s in data["shots"]:
        mode = "I2VA(尾帧衔接)" if s.get("use_prev_last_frame") else (
            "I2VA(指定首图)" if s.get("init_image") else "T2VA(新场开镜)"
        )
        sp = ",".join(sorted(set(SPEAKER_PATTERN.findall(s.get("prompt", ""))))) or "-"
        dlg = s.get("dialogue_zh") or " / ".join(DIALOGUE_PATTERN.findall(s.get("prompt", ""))) or "（无台词）"
        cells = (f"`{s['id']}`", s['title'], f"`{s['scene_id']}`", mode, f"`{s['seed']}`", sp, dlg)
        lines.append("| " + " | ".join(map(_cell, cells)) + " |")

    lines.extend(["", "---", ""])

    for s in data["shots"]:
        mode = "I2VA 链式衔接上一镜尾帧" if s.get("use_prev_last_frame") else (
            "I2VA 指定首帧图" if s.get("init_image") else "T2VA 新场景开镜"
        )
        lines.extend([
            f"## {s['id']}｜{s['title']}",
            "",
            f"- **场景**：`{s.get('scene_id', '-')}` ｜ **衔接模式**：{mode} ｜ **Seed**：`{s['seed']}`",
            f"- **画面概要**：{s.get('summary_zh', '—')}",
            f"- **中文台词**：{s.get('dialogue_zh', '—')}",
            f"- **尾帧锚点**：{s.get('end_frame_anchor_zh', '—')}",
            "",
            "```text",
            s["prompt"].strip(),
            "```",
            "",
        ])

    return "\n".join(lines)


def check_package(path: Path, data: dict) -> list[str]:
    directory = path.absolute().parent
    errors = []
    if directory.name != data["project_slug"]:
        errors.append("project_slug 与目录名不一致")
    for name in (SCRIPT, ASSETS, STORYBOARD, "episodes.json"):
        if not (directory / name).is_file():
            errors.append(f"缺少 {name}")
    if errors:
        return errors

    assets = (directory / ASSETS).read_text(encoding="utf-8")
    script = (directory / SCRIPT).read_text(encoding="utf-8")
    for name, body in ((SCRIPT, script), (ASSETS, assets)):
        if f"《{data['project_name']}》" not in body.partition("\n")[0]:
            errors.append(f"{name} 标题不一致")
    if f"`{data['style_prefix']}`" not in assets:
        errors.append(f"{ASSETS} 缺少对应 Style Prefix")

    # 兼容资产表中的 Markdown 表格和项目符号两种场景定义。
    definitions = {}
    for line in assets.splitlines():
        match = re.match(r"^(?:\|\s*|-\s*\*\*)`(S\d+|LOC\d+)`", line.strip())
        if match:
            code = match[1]
            if code in definitions:
                errors.append(f"{ASSETS} 重复定义 {code}")
            definitions[code] = line
    expected = {s["scene_id"] for s in data["shots"]} | {c["code"] for c in data["characters"]}
    for code in sorted(expected ^ definitions.keys()):
        errors.append(f"{ASSETS} 与 episodes.json 角色/场景编号不一致 {code}")
    for char in data["characters"]:
        code = char["code"]
        line = definitions.get(code, "")
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) < 5 or cells[2] != char["name"]:
            errors.append(f"{ASSETS} {code} 姓名不一致")
        for field, column in (("appearance_en", -3), ("voice_en", -2)):
            if len(cells) < 6 or f"`{char[field]}`" not in cells[column]:
                errors.append(f"{ASSETS} {code} {field} 不一致")
    return errors


def check_index(root: Path) -> list[str]:
    body = (root / "INDEX.md").read_text(encoding="utf-8")
    entries = {}
    errors = []
    for line in body.splitlines():
        link = re.search(r"\]\(([^/()]+)/episodes\.json\)", line)
        if link:
            if link[1] in entries:
                errors.append(f"INDEX.md 重复项目 {link[1]}")
            entries[link[1]] = line
    directories = {d.name: d for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")}
    for slug in sorted(directories.keys() ^ entries.keys()):
        errors.append(f"INDEX.md 项目覆盖不一致 {slug}")
    total_shots = 0
    for slug, directory in directories.items():
        path = directory / "episodes.json"
        if not path.is_file():
            errors.append(f"{slug} 缺少 episodes.json")
            continue
        if slug not in entries:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        count = re.search(r"\b(\d+)\s*镜", entries[slug])
        if not isinstance(data, dict) or not isinstance(data.get("shots"), list):
            errors.append(f"{slug} 无法统计镜数")
            continue
        total_shots += len(data["shots"])
        if not count or int(count[1]) != len(data["shots"]):
            errors.append(f"INDEX.md {slug} 镜数不一致")
        if f"《{data.get('project_name')}》" not in entries[slug]:
            errors.append(f"INDEX.md {slug} 剧名不一致")
    summary = re.search(r"共\s*(\d+)\s*部[^。\n]*?(\d+)\s*镜", body)
    if summary and (int(summary[1]), int(summary[2])) != (len(directories), total_shots):
        errors.append("INDEX.md 总部数或总镜数不一致")
    return errors


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="*", help="一个或多个 episodes.json")
    parser.add_argument("--all", action="store_true", help="扫描 projects/*/episodes.json")
    parser.add_argument("--strict", action="store_true", help="有 WARN 时也返回 1")
    parser.add_argument("--check-package", action="store_true", help="核对四件套、资产与总索引")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--sync-md", action="store_true", help="同步分镜 Markdown")
    modes.add_argument("--check-sync", action="store_true", help="只读检查分镜漂移")
    args = parser.parse_args(argv)
    if args.all == bool(args.paths):
        parser.error("请指定文件路径或 --all，二选一")
    paths = sorted(Path("projects").glob("*/episodes.json")) if args.all else args.paths
    if not paths:
        print("ERROR 未找到 projects/*/episodes.json")
        return 1

    total_errors = total_warnings = total_shots = 0
    for path in paths:
        print(f"\n{path}")
        errors, warnings, rows = [], [], []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            errors, warnings, rows = validate_project(data, path.parent)
            md = path.parent / STORYBOARD
            if not errors and args.sync_md:
                atomic_write_text(md, render_storyboard_md(data))
                print(f"已同步 {md}")
            if not errors and args.check_package:
                errors.extend(check_package(path, data))
            if not errors and args.check_sync and md.read_bytes() != render_storyboard_md(data).encode():
                errors.append(f"{STORYBOARD} 漂移，请运行 --sync-md")
        except json.JSONDecodeError as exc:
            errors.append(f"JSON 第 {exc.lineno} 行第 {exc.colno} 列 {exc.msg}")
        except (ValueError, OSError, OverflowError, RecursionError) as exc:
            errors.append(str(exc))
        for row in rows:
            if row["cross_episode"]:
                print(f"INFO [{row['id']}] 跨集首镜依赖上一集末镜尾帧")
            if not args.all:
                print(f"{row['id']} {row['scene']} {row['mode']} {row['dur']:.2f}s "
                      f"{row['cjk']}字 seed={row['seed']} {row['speakers']} {row['title']}")
        for msg in warnings:
            print("WARN", msg)
        for msg in errors:
            print("ERROR", msg)
        n = len(rows)
        total_shots += n
        total_warnings += len(warnings)
        total_errors += len(errors)
        print(f"{n} 镜 | 去重前 {sum(r['dur'] for r in rows):.1f}s | A100 约 {n*3.5:g}~{n*4.5:g} 分钟"
              f" | {len(errors)} error, {len(warnings)} warning")
    if args.check_package:
        for root in sorted({p.resolve().parent.parent for p in paths}):
            try:
                problems = check_index(root)
            except (ValueError, OSError, RecursionError) as exc:
                problems = [str(exc)]
            for problem in problems:
                print("ERROR", problem)
            total_errors += len(problems)
    print(f"\n合计 {len(paths)} 个项目，{total_shots} 镜，{total_errors} error, {total_warnings} warning")
    return int(bool(total_errors or (args.strict and total_warnings)))


if __name__ == "__main__":
    raise SystemExit(main())
