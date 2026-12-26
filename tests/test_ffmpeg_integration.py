"""只替换模型推理，编码、探测、抽帧、拼接和故事板都使用本地真实工具。"""

import json
import os
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest
from PIL import Image

from scripts import render_pipeline as render
from scripts.validate_and_export import PICTURE_REF_LINE


def ffmpeg(*args, data=None):
    return subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-xerror", *args],
        input=data,
        stdout=subprocess.PIPE,
        timeout=30,
        check=True,
    ).stdout


def make_clip(path, size, fps, frames, color, *, audio_duration=None):
    sound = []
    if audio_duration is not None:
        sound = ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={audio_duration}"]
    ffmpeg(
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s={size}:r={fps}",
        *sound,
        "-frames:v",
        str(frames),
        "-c:v",
        "ffv1" if path.suffix == ".avi" else "libx264",
        path,
    )
    return path


def test_extract_exact_last_frame_despite_long_audio(tmp_path):
    source = tmp_path / "long audio.mp4"
    first, last = tmp_path / "first.png", tmp_path / "last.png"
    colors = [(201, 12, 7), (45, 12, 111), (15, 200, 30), (0, 1, 255)]
    frames = [bytes(color) * (64 * 64) for color in colors]
    # RGB 无损编码允许逐像素比对，避免色度采样或有损压缩引入误差。
    ffmpeg(
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "64x64",
        "-r",
        "8",
        "-i",
        "pipe:0",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=2",
        "-c:v",
        "libx264rgb",
        "-crf",
        "0",
        "-c:a",
        "aac",
        source,
        data=b"".join(frames),
    )
    info = render.probe_media(source)
    assert info["frames"] == len(frames)
    assert float(info["audio"]["duration"]) > float(info["video"]["duration"]) + 1
    render.extract_first_last_frames(source, first, last)
    for path, expected in [(first, frames[0]), (last, frames[-1])]:
        with Image.open(path) as image:
            assert image.size == (64, 64)
            assert image.convert("RGB").tobytes() == expected


def test_extract_stages_each_frame_in_its_destination_directory(tmp_path, monkeypatch):
    source = make_clip(tmp_path / "clip.mp4", "64x64", 8, 4, "red")
    first, last = tmp_path / "start/frame.png", tmp_path / "end/frame.png"
    first.parent.mkdir()
    last.parent.mkdir()
    replace = os.replace

    def local_replace(src, dest):
        assert src.parent.parent == dest.parent
        replace(src, dest)

    monkeypatch.setattr(os, "replace", local_replace)
    render.extract_first_last_frames(source, first, last)
    for frame in (first, last):
        assert list(frame.parent.iterdir()) == [frame]
        with Image.open(frame) as image:
            assert image.size == (64, 64)
            image.verify()


def test_concat_normalizes_streams_removes_linked_frame_and_fills_silence(tmp_path):
    wide = make_clip(tmp_path / "wide.mp4", "128x72", 10, 5, "red", audio_duration=1)
    tall = make_clip(tmp_path / "tall.mp4", "72x128", 12, 7, "blue")
    assert render.probe_media(wide)["audio"]["sample_rate"] == "44100"
    assert render.probe_media(tall)["audio"] is None
    output = tmp_path / "joined.mp4"
    records = [{"mp4": wide}, {"mp4": tall, "use_prev_last_frame": True}]
    render.concat_shots(records, output, width=160, height=96, fps=24)
    info = render.probe_media(output)
    video, audio = info["video"], info["audio"]
    assert (video["width"], video["height"], video["codec_name"]) == (160, 96, "h264")
    assert Fraction(video["avg_frame_rate"]) == 24
    assert info["frames"] == 24  # (5/10 + (7-1)/12) * 24
    assert (audio["codec_name"], audio["sample_rate"], audio["channels"]) == ("aac", "32000", 2)
    assert float(video["duration"]) == pytest.approx(1)
    assert float(audio["duration"]) == pytest.approx(1, abs=0.04)
    pcm = ffmpeg("-i", output, "-vn", "-ac", "1", "-ar", "32000", "-f", "s16le", "pipe:1")
    assert any(pcm[6400:19200])  # 第一段 0.1 ~ 0.3 秒
    assert pcm[44800:57600] == bytes(12800)  # 第二段 0.7 ~ 0.9 秒


def test_concat_linked_audio_shorter_than_one_trimmed_frame(tmp_path):
    first = make_clip(tmp_path / "first.mp4", "64x64", 8, 4, "red", audio_duration=1)
    linked = make_clip(tmp_path / "linked.mp4", "64x64", 8, 5, "blue", audio_duration=0.01)
    assert 0 < float(render.probe_media(linked)["audio"]["duration"]) < 1 / 8
    output = tmp_path / "joined.mp4"
    render.concat_shots([{"mp4": first}, {"mp4": linked, "use_prev_last_frame": True}], output, fps=8)
    info = render.probe_media(output)
    assert info["frames"] == 8
    assert float(info["audio"]["duration"]) == pytest.approx(1, abs=0.04)
    pcm = ffmpeg("-i", output, "-vn", "-ac", "1", "-ar", "32000", "-f", "s16le", "pipe:1")
    assert any(pcm[6400:19200])
    assert pcm[44800:57600] == bytes(12800)


@pytest.mark.parametrize(("size", "thumb"), [((480, 864), (240, 432)), ((864, 480), (432, 240))])
def test_storyboard_preserves_aspect_ratio_and_frame_order(tmp_path, size, thumb):
    first, last = tmp_path / "first.png", tmp_path / "last.png"
    for path, color in [(first, "red"), (last, "blue")]:
        with Image.new("RGB", size, color) as frame:
            frame.save(path)
    output = tmp_path / "board.png"
    render.create_storyboard([{"first": first, "last": last}, {"first": last, "last": first}], output)
    w, h = thumb
    with Image.open(output) as board:
        assert board.size == (2 * w, 2 * h)
        red, blue = (255, 0, 0), (0, 0, 255)
        assert board.getpixel((0, 0)) == board.getpixel((2 * w - 1, 2 * h - 1)) == red
        assert board.getpixel((w, h - 1)) == board.getpixel((w - 1, h)) == blue


def test_interrupted_storyboard_save_preserves_existing_output(tmp_path, monkeypatch):
    frame, output = tmp_path / "frame.png", tmp_path / "board.png"
    with Image.new("RGB", (64, 64), "red") as image:
        image.save(frame)
    output.write_bytes(b"original")

    def interrupted_save(self, path):
        path.write_bytes(b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(Image.Image, "save", interrupted_save)
    with pytest.raises(OSError, match="disk full"):
        render.create_storyboard([{"first": frame, "last": frame}], output)
    assert output.read_bytes() == b"original"
    assert set(tmp_path.iterdir()) == {frame, output}


def test_empty_storyboard(tmp_path):
    with pytest.raises(ValueError, match="故事板镜头不能为空"):
        render.create_storyboard([], tmp_path / "board.png")


# 将真实短 AVI 当作推理结果。记录独立进程实际收到的参数，避免靠文件时间判断是否重绘。
MOCK_SD = """#!/usr/bin/env python3
import json
import os
import shutil
import sys
import time
from pathlib import Path

root = Path(__file__).parent
args = sys.argv[1:]
out = Path(args[args.index("-o") + 1])
image = args[args.index("-i") + 1] if "-i" in args else None
if image:
    assert Path(image).is_file()
with (root / "calls.jsonl").open("a", encoding="utf-8") as log:
    print(json.dumps([out.stem, image]), file=log)
if os.getenv("FAIL_ID") == out.stem:
    print("mock stderr: " + out.stem, file=sys.stderr, flush=True)
    mode = os.environ["FAIL_MODE"]
    if mode == "timeout":
        time.sleep(30)
    if mode == "empty":
        out.touch()
        sys.exit(0)
    if mode == "exit":
        sys.exit(7)
shutil.copyfile(root / "source.avi", out)
"""


@pytest.fixture
def setup_render(tmp_path, save_project):
    def setup(data):
        data["video_config"].update(width=64, height=64, fps=8, video_frames=4)
        config = render.RenderConfig(
            json_path=save_project(data),
            models=tmp_path / "models",
            sd_cli=tmp_path / "sd-cli",
            output_root=tmp_path / "output dir",
            timeout_sec=10,
            media_timeout_sec=30,
        )
        for name in render.MODEL_FILES.values():
            path = config.models / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        config.sd_cli.write_text(MOCK_SD, encoding="utf-8")
        config.sd_cli.chmod(0o755)
        make_clip(tmp_path / "source.avi", "64x64", 8, 4, "red")
        return config, config.output_root / data["project_slug"]

    return setup


def read_calls(tmp_path):
    return [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text(encoding="utf-8").splitlines()]


def read_progress(directory):
    return json.loads((directory / "progress.json").read_text(encoding="utf-8"))


def test_pipeline_atomic_publish_keep_avi_and_recover_corrupt_cache(
    project, setup_render, tmp_path, monkeypatch, capsys
):
    shot = project["shots"][0]
    shot.update(init_image="start.png", prompt=PICTURE_REF_LINE + "\n" + shot["prompt"])
    config, directory = setup_render(project)
    initial = config.json_path.parent / "start.png"
    with Image.new("RGB", (64, 64), "blue") as image:
        image.save(initial)
    published = []
    replace = os.replace

    def observe_publish(src, dest):
        if Path(dest).suffix == ".mp4":
            assert Path(src).parent.parent == directory
            assert Path(src).stat().st_size > 0
            published.append(Path(dest).name)
        replace(src, dest)

    monkeypatch.setattr(os, "replace", observe_publish)
    result = render.run_pipeline(config)
    assert published == ["ep01_s01.mp4", "rain_full.mp4"]
    assert read_progress(directory) == result["records"]
    assert read_calls(tmp_path) == [["ep01_s01", str(initial)]]
    assert not list(directory.glob("*.avi"))
    assert result["storyboard"].is_file()
    assert render.probe_media(result["full_mp4"])["frames"] == 4
    cached = directory / "ep01_s01.mp4"
    cached.write_bytes(b"truncated")
    config.keep_avi = True
    render.run_pipeline(config)
    assert "缓存不可用" in capsys.readouterr().out
    assert len(read_calls(tmp_path)) == 2
    assert render.probe_media(cached)["frames"] == 4
    assert (directory / "ep01_s01.avi").read_bytes() == (tmp_path / "source.avi").read_bytes()
    assert not any(p.is_dir() for p in directory.iterdir())


def test_interrupted_pipeline_resumes_then_cascades_across_episodes(chain, setup_render, tmp_path, monkeypatch):
    config, directory = setup_render(chain)
    ids = [s["id"] for s in chain["shots"]]
    with monkeypatch.context() as env:
        env.setenv("FAIL_ID", ids[1])
        env.setenv("FAIL_MODE", "exit")
        with pytest.raises(RuntimeError, match="mock stderr: ep01_s02"):
            render.run_pipeline(config)
    assert [r["id"] for r in read_progress(directory)] == ids[:1]
    assert not (directory / "ep01_s02.mp4").exists()
    # 模拟中断时丢失尾帧，恢复时须从已校验的缓存重新提取。
    first_tail = directory / "ep01_s01_last.png"
    first_tail.unlink()
    result = render.run_pipeline(config)
    assert read_calls(tmp_path) == [
        [ids[0], None],
        [ids[1], str(first_tail)],
        [ids[1], str(first_tail)],
        [ids[2], str(directory / "ep01_s02_last.png")],
        [ids[3], None],
    ]
    assert read_progress(directory) == result["records"]
    assert result["records"][0]["gen_sec"] == 0
    assert render.probe_media(result["full_mp4"])["frames"] == 14
    assert render.probe_media(directory / "rain_ep01.mp4")["frames"] == 7
    assert render.probe_media(directory / "rain_ep02.mp4")["frames"] == 8
    config.only_ids = (ids[1],)
    config.cascade_downstream = True
    render.run_pipeline(config)
    assert [sid for sid, _ in read_calls(tmp_path)[5:]] == ids[1:3]
    assert not list(directory.rglob("*.avi"))


@pytest.mark.parametrize(
    ("mode", "message"), [("timeout", "timed out"), ("exit", "exit status 7"), ("empty", "未生成 AVI")]
)
def test_sd_failures_leave_logs_and_no_partial_video(project, setup_render, monkeypatch, mode, message):
    config, directory = setup_render(project)
    config.timeout_sec = 1
    monkeypatch.setenv("FAIL_ID", "ep01_s01")
    monkeypatch.setenv("FAIL_MODE", mode)
    with pytest.raises(RuntimeError, match=message) as exc:
        render.run_pipeline(config)
    log = directory / "ep01_s01.log"
    assert "mock stderr: ep01_s01" in log.read_text(encoding="utf-8")
    assert str(log) in str(exc.value)
    if mode != "empty":
        assert "mock stderr: ep01_s01" in str(exc.value)
    assert list(directory.iterdir()) == [log]


def test_transcode_frame_mismatch_preserves_old_video_and_new_avi(project, setup_render, save_project):
    config, directory = setup_render(project)
    project["shots"][0].update(video_frames=5, width=80)
    save_project(project)
    directory.mkdir(parents=True)
    old = directory / "ep01_s01.mp4"
    make_clip(old, "80x64", 8, 5, "blue")
    original = old.read_bytes()
    config.skip_existing = False
    with pytest.warns(UserWarning, match="归一化"), pytest.raises(RuntimeError, match="需要 5 帧，实际 4 帧"):
        render.run_pipeline(config)
    assert old.read_bytes() == original
    assert (directory / "ep01_s01.avi").stat().st_size > 0
    assert not (directory / "progress.json").exists()
    assert not any(p.is_dir() for p in directory.iterdir())
