"""MiniMax-H3 批量渲染、视频拼接与验收图。无需 IPython 或 GPU 即可导入。"""

import html
import json
import math
import os
import shutil
import subprocess
import time
import warnings
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from .validate_and_export import (
    atomic_write_text,
    resolve_safe_path,
    validate_init_image,
    validate_project,
    validate_safe_identifier,
)

MODEL_FILES = {
    "--diffusion-model": "minimax_h3_fl2va_pruned-Q4_K.gguf",
    "--llm": "qwen3vl_32b_minimax_h3-Q4_K_M.gguf",
    "--vae": "vae/minimax_h3_video_vae_fp16.safetensors",
    "--audio-vae": "vae/minimax_h3_audio_vae_fp32.safetensors",
}
ENCODING = [
    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
    "-c:a", "aac", "-ar", "32000", "-ac", "2", "-b:a", "192k",
]


@dataclass
class RenderConfig:
    json_path: Path = Path("/content/ai-video-drama/projects/demo_fruit_drama/episodes.json")
    sd_cli: Path = Path("/content/stable-diffusion.cpp/build/bin/sd-cli")
    models: Path = Path("/content/models/minimax_h3")
    output_root: Path = Path("/content/outputs")
    skip_existing: bool = True
    only_ids: tuple[str, ...] = ()
    cascade_downstream: bool = False
    keep_avi: bool = False
    timeout_sec: float = 1200
    media_timeout_sec: float = 300


def render_colab_summary_html(project_name: str, shot_count: int) -> str:
    return (f"<h3>🎬 《{html.escape(project_name)}》完整连贯短剧"
            f"（共 {html.escape(str(shot_count))} 镜）</h3>")


def plan_shot_execution(shots, config: RenderConfig, existing_ids=()) -> list[str]:
    """按剧本顺序返回需要生成的 ID。existing_ids 只含通过媒体校验的缓存。"""
    ids = [validate_safe_identifier(s["id"]) for s in shots]
    forced = set(config.only_ids)
    unknown = forced.difference(ids)
    if unknown:
        raise ValueError(f"ONLY_IDS 未知镜头 {sorted(unknown)}")
    existing = set(existing_ids)
    selected = []
    previous = None
    for shot, sid in zip(shots, ids, strict=True):
        draw = sid in forced or (not forced and (not config.skip_existing or sid not in existing))
        if previous and shot["use_prev_last_frame"] and not draw:
            if config.cascade_downstream:
                draw = True
            else:
                warnings.warn(f"{previous} 将重绘，但下游 {sid} 仍依赖旧尾帧，可能断链。"
                              "请启用 cascade_downstream=True 级联重绘", stacklevel=2)
        if draw:
            selected.append(sid)
        previous = sid if draw else None
    if forced:
        missing = set(ids) - set(selected) - existing
        if missing:
            raise ValueError(f"ONLY_IDS 模式缺少可复用镜头 {sorted(missing)}，请先补齐或全量运行")
    return selected


def _media_command(cmd, timeout_sec):
    try:
        result = subprocess.run(  # noqa: S603
            cmd, capture_output=True, text=True, errors="replace", timeout=timeout_sec
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"{cmd[0]} 执行失败 {exc} stderr={getattr(exc, 'stderr', '')}") from exc
    # -v error 下解码器可能报告损坏，但仍以 0 退出。
    if result.returncode or result.stderr.strip():
        raise RuntimeError(f"{cmd[0]} exit={result.returncode} stderr={result.stderr[-4000:]}")
    return result.stdout


def _input(path):
    return ["-protocol_whitelist", "file", "-i", str(Path(path).resolve())]


def _ffmpeg(args, timeout_sec):
    _media_command(["ffmpeg", "-nostdin", "-y", "-v", "error", "-xerror",
                    "-filter_complex_threads", "1", *args], timeout_sec)


def probe_media(path: Path, timeout_sec=300) -> dict:
    """逐帧解码核对容器声明。截断、无视频、零帧都不能用作断点。"""
    raw = _media_command([
        "ffprobe", "-v", "error", "-count_frames", "-show_entries",
        "stream=codec_type,codec_name,width,height,avg_frame_rate,nb_frames,nb_read_frames,"
        "duration,sample_rate,channels:format=duration,size", "-of", "json", *_input(path),
    ], timeout_sec)
    try:
        info = json.loads(raw)
        video = next(s for s in info["streams"] if s["codec_type"] == "video")
        frames = int(video["nb_read_frames"])
        if frames < 1 or frames != int(video.get("nb_frames", frames)):
            raise ValueError("实际视频帧数与容器不符")
        if min(video["width"], video["height"]) <= 0:
            raise ValueError("无效视频尺寸")
        if Fraction(video["avg_frame_rate"]) <= 0:
            raise ValueError("无效视频帧率")
        audio = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
        if audio and int(audio["nb_read_frames"]) <= 0:
            raise ValueError("空音轨")
    except (KeyError, TypeError, ValueError, ZeroDivisionError, StopIteration) as exc:
        raise RuntimeError(f"ffprobe 无有效媒体 {path} ({exc})，stderr 为空") from exc
    return {"video": video, "audio": audio, "frames": frames, "format": info.get("format", {})}


def extract_first_last_frames(mp4_path: Path, first_png: Path, last_png: Path, timeout_sec=300):
    """以解码顺序选择第 0 和第 N-1 帧，不使用容器或音轨时长定位。"""
    last_index = probe_media(mp4_path, timeout_sec)["frames"] - 1
    first_png, last_png = Path(first_png).resolve(), Path(last_png).resolve()
    # 先确认两个父目录均可写，临时文件与各自的目标位于同一文件系统。
    with (
        TemporaryDirectory(dir=first_png.parent) as first_dir,
        TemporaryDirectory(dir=last_png.parent) as last_dir,
    ):
        first, last = Path(first_dir) / "first.png", Path(last_dir) / "last.png"
        graph = (r"[0:v:0]split=2[f][l];[f]select=eq(n\,0)[first];"
                 rf"[l]select=eq(n\,{last_index})[last]")
        _ffmpeg([*_input(mp4_path), "-filter_complex", graph,
                 "-map", "[first]", "-frames:v", "1", str(first),
                 "-map", "[last]", "-frames:v", "1", str(last)], timeout_sec)
        for frame in (first, last):
            if not frame.is_file() or not frame.stat().st_size:
                raise RuntimeError(f"ffmpeg 抽帧失败 {mp4_path} → {frame.name}，stderr 为空")
        os.replace(first, first_png)
        os.replace(last, last_png)


def _encode_mp4(args, output, timeout_sec, *, require_audio=False, expected_frames=None):
    output = Path(output).resolve()
    with TemporaryDirectory(dir=output.parent) as folder:
        temp = Path(folder) / "render.mp4"
        _ffmpeg([*args, *ENCODING, str(temp)], timeout_sec)
        info = probe_media(temp, timeout_sec)
        if require_audio and not info["audio"]:
            raise RuntimeError(f"{output} 缺少音轨")
        if expected_frames is not None and info["frames"] != expected_frames:
            raise RuntimeError(f"{output} 需要 {expected_frames} 帧，实际 {info['frames']} 帧")
        os.replace(temp, output)


def transcode_avi_to_mp4(avi_path, mp4_path, timeout_sec=300, *, expected_frames=None):
    _encode_mp4([*_input(avi_path), "-map", "0:v:0", "-map", "0:a:0?"],
                mp4_path, timeout_sec, expected_frames=expected_frames)


def build_concat_filter_complex(records, media, width, height, fps):
    """先在源时间基裁掉重复帧，再统一画幅、帧率和每段的音轨长度。"""
    if not records or len(media) != len(records) or fps <= 0:
        raise ValueError("拼接需要非空镜头、对应媒体参数和正帧率")
    filters, pads = [], []
    for i, (record, info) in enumerate(zip(records, media, strict=True)):
        trim = int(i > 0 and record.get("use_prev_last_frame", False) and info["frames"] > 1)
        rate = Fraction(info["video"]["avg_frame_rate"])
        if rate <= 0:
            raise ValueError(f"第 {i + 1} 段视频帧率无效")
        duration = (info["frames"] - trim) / rate
        frames = max(1, math.floor(duration * fps + Fraction(1, 2)))
        filters.append(
            f"[{i}:v:0]trim=start_frame={trim},setpts=PTS-STARTPTS,"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},"
            f"format=yuv420p[v{i}]"
        )
        if info["audio"]:
            # 先补静音，避免衔接镜的首帧裁切耗尽短音轨，导致 apad 缺失起始时间戳。
            source = (
                f"[{i}:a:0]asetpts=PTS-STARTPTS,aresample=32000,"
                "aformat=sample_fmts=fltp:channel_layouts=stereo,apad,"
                f"atrim=start={float(trim / rate):.9f}:duration={frames / fps:.9f}"
            )
        else:
            source = f"anullsrc=r=32000:cl=stereo,atrim=duration={frames / fps:.9f}"
        filters.append(f"{source},asetpts=PTS-STARTPTS[a{i}]")
        pads.append(f"[v{i}][a{i}]")
    filters.append(f"{''.join(pads)}concat=n={len(records)}:v=1:a=1[v][a]")
    return ";".join(filters)


def concat_shots(shot_records, output_mp4, fps=24, width=None, height=None, timeout_sec=300):
    if not shot_records or type(fps) is not int or fps <= 0:
        raise ValueError("镜头不能为空且 fps 须为正整数")
    inputs, media = [], []
    for record in shot_records:
        media.append(probe_media(record["mp4"], timeout_sec))
        inputs.extend(["-threads", "1", *_input(record["mp4"])])
    first = media[0]["video"]
    width = first["width"] if width is None else width
    height = first["height"] if height is None else height
    if any(type(v) is not int or v <= 0 or v % 2 for v in (width, height)):
        raise ValueError("输出宽高须为正偶数")
    graph = build_concat_filter_complex(shot_records, media, width, height, fps)
    _encode_mp4([*inputs, "-filter_complex", graph, "-map", "[v]", "-map", "[a]"],
                output_mp4, timeout_sec, require_audio=True)


def compute_storyboard_size(width, height, max_thumb_side=432):
    if min(width, height, max_thumb_side) <= 0:
        raise ValueError("缩略图尺寸须为正数")
    scale = max_thumb_side / max(width, height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def create_storyboard(records, output_path, max_thumb_side=432):
    if not records:
        raise ValueError("故事板镜头不能为空")
    from PIL import Image, ImageOps

    with Image.open(records[0]["first"]) as im:
        w, h = compute_storyboard_size(*im.size, max_thumb_side)
    with Image.new("RGB", (w * 2, h * len(records)), (20, 20, 24)) as board:
        for row, record in enumerate(records):
            for col, key in enumerate(("first", "last")):
                with Image.open(record[key]) as im:
                    thumb = ImageOps.contain(im, (w, h), Image.Resampling.LANCZOS)
                    board.paste(thumb, (col * w + (w - thumb.width) // 2, row * h + (h - thumb.height) // 2))
        output = Path(output_path).resolve()
        with TemporaryDirectory(dir=output.parent) as folder:
            temp = Path(folder) / output.name
            board.save(temp)
            os.replace(temp, output)


def _preflight(config, project):
    for timeout in (config.timeout_sec, config.media_timeout_sec):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("超时须为有限正数")
    for binary in ("ffmpeg", "ffprobe", str(Path(config.sd_cli).resolve())):
        if not shutil.which(binary):
            raise FileNotFoundError(f"找不到可执行文件 {binary}")
    for name in MODEL_FILES.values():
        path = Path(config.models) / name
        if not path.is_file():
            raise FileNotFoundError(path)
    for shot in project["shots"]:
        if shot.get("init_image"):
            image = validate_init_image(shot["init_image"], Path(config.json_path).resolve().parent)
            if not image.is_file():
                raise FileNotFoundError(image)


def build_sd_cli_command(config, video_config, shot, avi_path, prev_last_frame=None):
    validate_safe_identifier(shot["id"])
    cfg = video_config | shot
    command = [str(Path(config.sd_cli).resolve()), "-M", "vid_gen"]
    for option, name in MODEL_FILES.items():
        command.extend([option, str((Path(config.models) / name).resolve())])
    command.extend([
        "-p", shot["prompt"], "--cfg-scale", str(cfg["cfg_scale"]),
        "-W", str(cfg["width"]), "-H", str(cfg["height"]), "--fps", str(cfg["fps"]),
        "--video-frames", str(cfg["video_frames"]), "--steps", str(cfg["steps"]),
        "--sampling-method", cfg["sampling_method"], "--rng", "cpu", "--seed", str(shot["seed"]),
        "--flash-attn", "off,diffusion=on", "--offload-to-cpu",
        "-o", str(resolve_safe_path(config.output_root, avi_path)), "-v",
    ])
    if shot["use_prev_last_frame"]:
        if prev_last_frame is None or shot.get("init_image") is not None:
            raise ValueError("尾帧缺失或与 init_image 冲突")
        command.extend(["-i", str(resolve_safe_path(config.output_root, prev_last_frame))])
    elif shot.get("init_image") is not None:
        image = validate_init_image(shot["init_image"], Path(config.json_path).resolve().parent)
        command.extend(["-i", str(image)])
    return command


def _run_sd(command, log_path, timeout_sec):
    # run() 在超时或中断时终止并回收子进程。直接写日志，避免在内存中缓存整次推理。
    try:
        with log_path.open("wb") as log:
            subprocess.run(  # noqa: S603
                command, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=timeout_sec
            )
    except (subprocess.SubprocessError, OSError) as exc:
        tail = ""
        if log_path.is_file():
            with log_path.open("rb") as log:
                log.seek(max(0, log_path.stat().st_size - 4096))
                tail = log.read().decode(errors="replace")
        raise RuntimeError(f"sd-cli 失败，日志 {log_path}\n{exc}\n{tail}") from exc


def _cached_ids(config, project, directory):
    cached = set()
    if config.skip_existing or config.only_ids:
        for shot in project["shots"]:
            sid = shot["id"]
            path = resolve_safe_path(directory, f"{sid}.mp4")
            if not path.is_file() or sid in config.only_ids:
                continue
            try:
                media = probe_media(path, config.media_timeout_sec)
            except RuntimeError as exc:
                print(f"[{sid}] 缓存不可用 {exc}")
                continue
            cfg = project["video_config"] | shot
            video = media["video"]
            if (media["frames"] == cfg["video_frames"] and video["width"] == cfg["width"]
                    and video["height"] == cfg["height"] and Fraction(video["avg_frame_rate"]) == cfg["fps"]):
                cached.add(sid)
    return cached


def _render_shot(config, video_config, shot, directory, mp4, previous):
    sid = shot["id"]
    log = resolve_safe_path(directory, f"{sid}.log")
    with TemporaryDirectory(dir=directory) as folder:
        avi = Path(folder) / f"{sid}.avi"
        command = build_sd_cli_command(config, video_config, shot, avi, previous)
        _run_sd(command, log, config.timeout_sec)
        if not avi.is_file() or not avi.stat().st_size:
            raise RuntimeError(f"[{sid}] sd-cli 未生成 AVI，日志 {log}")
        # 保留已生成的源片直到转码验证成功，避免转码失败后再次消耗推理时间。
        retained = resolve_safe_path(directory, avi.name)
        os.replace(avi, retained)
        transcode_avi_to_mp4(retained, mp4, config.media_timeout_sec,
                             expected_frames=shot.get("video_frames", video_config["video_frames"]))
        if not config.keep_avi:
            retained.unlink()


def run_pipeline(config: RenderConfig) -> dict:
    path = Path(config.json_path).resolve()
    project = json.loads(path.read_text(encoding="utf-8"))
    errors, hints, rows = validate_project(project, path.parent)
    if errors:
        raise ValueError("\n".join(errors))
    for hint in hints:
        warnings.warn(hint, stacklevel=2)
    for row in rows:
        if row["cross_episode"]:
            print(f"[{row['id']}] 跨集续演，使用上一集末镜尾帧")
    _preflight(config, project)
    slug = validate_safe_identifier(project["project_slug"], "project_slug")
    directory = resolve_safe_path(config.output_root, slug)
    directory.mkdir(parents=True, exist_ok=True)
    video = project["video_config"]
    selected = plan_shot_execution(project["shots"], config, _cached_ids(config, project, directory))
    print(f"计划生成 {selected}", flush=True)
    results, episodes = [], defaultdict(list)
    previous = None
    for shot in project["shots"]:
        sid = shot["id"]
        mp4 = resolve_safe_path(directory, f"{sid}.mp4")
        first = resolve_safe_path(directory, f"{sid}_first.png")
        last = resolve_safe_path(directory, f"{sid}_last.png")
        elapsed = 0
        if sid in selected:
            print(f"[{sid}] 生成 {shot['title']}，seed={shot['seed']}", flush=True)
            start = time.monotonic()
            _render_shot(config, video, shot, directory, mp4, previous)
            elapsed = time.monotonic() - start
        else:
            print(f"[{sid}] 复用 {mp4}", flush=True)
        # 即使复用也重新抽帧，防止上次在替换 MP4 和更新尾帧之间中断。
        extract_first_last_frames(mp4, first, last, config.media_timeout_sec)
        previous = last
        record = {
            "id": sid, "episode": shot["episode"], "title": shot["title"],
            "use_prev_last_frame": shot["use_prev_last_frame"], "gen_sec": round(elapsed, 1),
            "mp4": str(mp4), "first": str(first), "last": str(last),
        }
        results.append(record)
        episodes[shot["episode"]].append(record)
        atomic_write_text(resolve_safe_path(directory, "progress.json"),
                          json.dumps(results, ensure_ascii=False, indent=2))

    options = {k: video[k] for k in ("fps", "width", "height")}
    for ep, records in episodes.items():
        if len(episodes) > 1:
            output = resolve_safe_path(directory, f"{slug}_ep{ep:02d}.mp4")
            concat_shots(records, output, timeout_sec=config.media_timeout_sec, **options)
            print(f"单集导出 {output}")
    full = resolve_safe_path(directory, f"{slug}_full.mp4")
    concat_shots(results, full, timeout_sec=config.media_timeout_sec, **options)
    board = resolve_safe_path(directory, f"{slug}_storyboard.png")
    create_storyboard(results, board)
    print(f"全剧导出 {full}")
    return {"project_name": project["project_name"], "records": results, "full_mp4": full, "storyboard": board}
