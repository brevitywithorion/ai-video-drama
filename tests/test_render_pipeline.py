import json
import os
import runpy
import subprocess
import sys
from importlib.machinery import PathFinder, SourceFileLoader
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest

from scripts import render_pipeline as render
from scripts.render_pipeline import RenderConfig, build_concat_filter_complex, build_sd_cli_command, plan_shot_execution
from scripts.validate_and_export import (
    atomic_write_text,
    resolve_safe_path,
    validate_init_image,
    validate_safe_identifier,
)


@pytest.mark.parametrize("kind", ["id", "project_slug"])
@pytest.mark.parametrize("value", [None, 1, "", "-arg", "..", "../x", "x/y", "x\\y", "_x", "a\n", "x" * 65])
def test_unsafe_identifiers(kind, value):
    with pytest.raises(ValueError, match=kind):
        validate_safe_identifier(value, kind)


def test_identifier_boundaries():
    assert validate_safe_identifier("x" * 64, "project_slug") == "x" * 64
    assert validate_safe_identifier("A1-b_2") == "A1-b_2"
    with pytest.raises(ValueError, match="project_slug"):
        validate_safe_identifier("Rain", "project_slug")


def test_path_containment_checks_resolved_components(tmp_path):
    root = tmp_path / "out"
    root.mkdir()
    (root / "link").symlink_to(tmp_path, target_is_directory=True)
    assert resolve_safe_path(root, "shots", "a.mp4") == root / "shots/a.mp4"
    assert resolve_safe_path(root, root / "a") == root / "a"
    for path in ("../outside/a", tmp_path / "out2/a", "link/a"):
        with pytest.raises(ValueError, match="路径超出目录"):
            resolve_safe_path(root, path)


@pytest.mark.parametrize(
    "path",
    [
        None,
        3,
        "",
        " ",
        "http://a.png",
        "-i.png",
        " -i.png",
        " /images/a.png",
        " frame.png",
        "frame.png ",
        "/images/a.png",
        "a/../b.jpg",
        "../a.jpeg",
        "a.png.exe",
        "a",
        "C:\\a.png",
        "x\\a.webp",
        "a\nb.jpg",
        "x\0y.jpeg",
        "a\x7f.png",
    ],
)
def test_invalid_init_image(path):
    with pytest.raises(ValueError, match="init_image"):
        validate_init_image(path)


def test_init_image_symlinks_and_suffixes(tmp_path):
    root = tmp_path / "images"
    root.mkdir()
    for name in ("图.PNG", "a.jpg", "a.JPEG", "sub/a.webp"):
        assert validate_init_image(name) == Path(name)
        assert validate_init_image(name, root) == root / name
    (root / "escape.png").symlink_to(tmp_path / "outside.png")
    (root / "alias.jpg").symlink_to(root / "text.txt")
    with pytest.raises(ValueError, match="路径超出"):
        validate_init_image("escape.png", root)
    with pytest.raises(ValueError, match="解析后后缀"):
        validate_init_image("alias.jpg", root)


@pytest.fixture
def config(tmp_path):
    return RenderConfig(
        json_path=tmp_path / "project/episodes.json",
        sd_cli=tmp_path / "bin/sd-cli",
        output_root=tmp_path / "output dir",
        models=tmp_path / "models",
    )


def test_sd_command_honors_overrides_without_splitting_prompt(config, project):
    shot = project["shots"][0]
    shot.update(prompt='雨 "two words"\n--steps 99', width=64, video_frames=9, sampling_method="heun")
    cmd = build_sd_cli_command(config, project["video_config"], shot, "a.avi")
    assert cmd[:3] == [str(config.sd_cli), "-M", "vid_gen"]
    expected = {
        "-p": shot["prompt"],
        "-W": "64",
        "-H": "480",
        "--fps": "24",
        "--video-frames": "9",
        "--steps": "10",
        "--sampling-method": "heun",
        "--cfg-scale": "1.5",
        "--seed": "0",
        "--rng": "cpu",
        "--flash-attn": "off,diffusion=on",
        "-o": str(config.output_root / "a.avi"),
    }
    for flag in ("--diffusion-model", "--llm", "--vae", "--audio-vae"):
        expected[flag] = str(config.models / render.MODEL_FILES[flag])
    for flag, value in expected.items():
        assert cmd.count(flag) == 1 and cmd[cmd.index(flag) + 1] == value
    assert "--offload-to-cpu" in cmd and "-i" not in cmd


def test_sd_references_and_output_must_stay_in_their_own_roots(config, chain):
    video = chain["video_config"]
    first, linked = chain["shots"][:2]
    first["init_image"] = "img/a.jpg"
    cmd = build_sd_cli_command(config, video, first, "a.avi")
    assert cmd[-2:] == ["-i", str(config.json_path.parent / "img/a.jpg")]
    cmd = build_sd_cli_command(config, video, linked, "b.avi", "a_last.png")
    assert cmd[-2:] == ["-i", str(config.output_root / "a_last.png")]
    for output, previous in [("../b.avi", "a.png"), ("b.avi", "../a.png")]:
        with pytest.raises(ValueError, match="超出"):
            build_sd_cli_command(config, video, linked, output, previous)
    with pytest.raises(ValueError, match="尾帧缺失"):
        build_sd_cli_command(config, video, linked, "b.avi")
    linked["init_image"] = "x.png"
    with pytest.raises(ValueError, match="冲突"):
        build_sd_cli_command(config, video, linked, "b.avi", "a.png")
    first["init_image"] = "../x.png"
    with pytest.raises(ValueError, match="init_image"):
        build_sd_cli_command(config, video, first, "a.avi")


def test_cache_planning_and_forced_order(chain, config):
    shots = chain["shots"]
    ids = [s["id"] for s in shots]
    assert plan_shot_execution(shots, config) == ids
    assert plan_shot_execution(shots, config, ids) == []
    assert plan_shot_execution(shots, config, ids[:2]) == ids[2:]
    config.skip_existing = False
    assert plan_shot_execution(shots, config, ids) == ids
    config.only_ids = (ids[3], ids[2], ids[3])
    assert plan_shot_execution(shots, config, ids[:2]) == ids[2:]
    with pytest.raises(ValueError, match="缺少可复用镜头.*ep01_s01"):
        plan_shot_execution(shots, config, ids[1:])
    config.only_ids = ("unknown",)
    with pytest.raises(ValueError, match="未知镜头.*unknown"):
        plan_shot_execution(shots, config, ids)


@pytest.mark.parametrize("forced", [False, True])
def test_chain_warning_and_cascade_stop_at_scene_cut(chain, config, forced):
    shots = chain["shots"]
    ids = [s["id"] for s in shots]
    if forced:
        config.only_ids = (ids[0],)
    cached = ids if forced else ids[1:]
    with pytest.warns(UserWarning, match="ep01_s01.*ep01_s02.*断链"):
        assert plan_shot_execution(shots, config, cached) == ids[:1]
    config.cascade_downstream = True
    assert plan_shot_execution(shots, config, cached) == ids[:3]


def media_info(frames=5, rate="10/1", audio=True):
    return {"video": {"avg_frame_rate": rate, "width": 64, "height": 64}, "frames": frames, "audio": audio}


def test_concat_graph_trims_source_before_resampling_and_keeps_single_frame():
    records = [{"use_prev_last_frame": True}] * 3
    media = [media_info(), media_info(7, "12/1"), media_info(1, "60/1", False)]
    graph = build_concat_filter_complex(records, media, 864, 480, 24)
    assert "[0:v:0]trim=start_frame=0" in graph
    assert "[1:v:0]trim=start_frame=1,setpts=PTS-STARTPTS,scale=864:480" in graph
    assert "atrim=start=0.000000000:duration=0.500000000,asetpts=PTS-STARTPTS[a0]" in graph
    assert (
        "[1:a:0]asetpts=PTS-STARTPTS,aresample=32000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
        "apad,atrim=start=0.083333333:duration=0.500000000,asetpts=PTS-STARTPTS[a1]"
    ) in graph
    assert graph.count("pad=864:480:") == graph.count("setsar=1,fps=24") == 3
    assert "[2:v:0]trim=start_frame=0" in graph
    assert "anullsrc=r=32000:cl=stereo,atrim=duration=0.041666667" in graph
    assert graph.endswith("[v0][a0][v1][a1][v2][a2]concat=n=3:v=1:a=1[v][a]")


@pytest.mark.parametrize(
    ("records", "media", "fps"),
    [
        ([], [], 24),
        ([{}], [], 24),
        ([{}], [media_info()], 0),
        ([{}], [media_info(rate="-1")], 24),
    ],
)
def test_invalid_graph_inputs(records, media, fps):
    with pytest.raises(ValueError, match="帧率"):
        build_concat_filter_complex(records, media, 64, 64, fps)


def test_invalid_concat_options(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "probe_media", lambda *_: media_info())
    for shots, options in [([], {}), ([{"mp4": "x"}], {"fps": True}), ([{"mp4": "x"}], {"height": 63})]:
        with pytest.raises(ValueError, match="正整数|正偶数"):
            render.concat_shots(shots, tmp_path / "out.mp4", **options)


@pytest.mark.parametrize(
    ("width", "height", "expected"),
    [
        (480, 864, (240, 432)),
        (864, 480, (432, 240)),
        (64, 64, (432, 432)),
        (1, 5000, (1, 432)),
    ],
)
def test_thumbnail_dimensions(width, height, expected):
    assert render.compute_storyboard_size(width, height) == expected


@pytest.mark.parametrize("dimensions", [(0, 10, 1), (4, -1, 2), (4, 9, 0)])
def test_invalid_thumbnail_dimensions(dimensions):
    with pytest.raises(ValueError, match="尺寸须为正数"):
        render.compute_storyboard_size(*dimensions)


def test_html_escapes_both_interpolations():
    html = render.render_colab_summary_html("""<script>"'&</script>""", "<img>")
    assert "&lt;script&gt;&quot;&#x27;&amp;&lt;/script&gt;" in html
    assert "&lt;img&gt;" in html and html.count("<") == 2


def test_atomic_text_replacement_preserves_existing_file_on_error(tmp_path, monkeypatch):
    target = tmp_path / "progress.json"
    atomic_write_text(target, "旧\n")
    replace = Mock(side_effect=OSError("disk full"))
    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(OSError, match="disk full"):
        atomic_write_text(target, "新")
    source, destination = replace.call_args.args
    assert source.parent.parent == tmp_path and destination == target
    assert target.read_bytes() == "旧\n".encode()
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize(
    "failure",
    [
        OSError("absent"),
        subprocess.TimeoutExpired(["ffmpeg"], 1, stderr=b"slow"),
        subprocess.CompletedProcess([], 0, "", "decode error"),
        subprocess.CompletedProcess([], 1, "", "failed"),
    ],
)
def test_media_failures_report_stderr(monkeypatch, failure):
    run = Mock(side_effect=failure) if isinstance(failure, Exception) else Mock(return_value=failure)
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError, match="ffmpeg.*stderr=") as exc:
        render._media_command(["ffmpeg"], 2)
    assert any(word in str(exc.value) for word in ("absent", "slow", "decode error", "failed"))


@pytest.mark.parametrize(
    "change",
    [
        {"nb_read_frames": "0"},
        {"nb_frames": "3"},
        {"width": 0},
        {"avg_frame_rate": "0/0"},
        {"avg_frame_rate": "-1"},
        {"codec_type": "audio"},
        {"nb_read_frames": "N/A"},
        {"codec_type": "video", "empty_audio": True},
    ],
)
def test_probe_rejects_invalid_decoded_media(monkeypatch, change):
    video = {"codec_type": "video", "nb_read_frames": "2", **media_info()["video"], **change}
    streams = [video]
    if video.pop("empty_audio", False):
        streams.append({"codec_type": "audio", "nb_read_frames": "0"})
    monkeypatch.setattr(render, "_media_command", lambda *_: json.dumps({"streams": streams}))
    with pytest.raises(RuntimeError, match="无有效媒体"):
        render.probe_media("clip.mp4")


def test_missing_outputs_are_not_published(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "_ffmpeg", lambda *_: None)
    monkeypatch.setattr(render, "probe_media", lambda *_: media_info(audio=False))
    with pytest.raises(RuntimeError, match="抽帧失败"):
        render.extract_first_last_frames("clip.mp4", tmp_path / "first.png", tmp_path / "last.png")
    with pytest.raises(RuntimeError, match="缺少音轨"):
        render.concat_shots([{"mp4": "x"}], tmp_path / "out.mp4")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("missing", ["first", "last"])
def test_extract_checks_both_parents_before_publishing(tmp_path, monkeypatch, missing):
    existing = tmp_path / "frame.png"
    existing.write_bytes(b"original")
    absent = tmp_path / "absent/frame.png"
    outputs = (absent, existing) if missing == "first" else (existing, absent)
    monkeypatch.setattr(render, "probe_media", lambda *_: media_info())
    ffmpeg = Mock()
    monkeypatch.setattr(render, "_ffmpeg", ffmpeg)
    with pytest.raises(FileNotFoundError):
        render.extract_first_last_frames("clip.mp4", *outputs)
    ffmpeg.assert_not_called()
    assert existing.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [existing]


def test_preflight_checks_dependencies_before_creating_outputs(project, config, monkeypatch):
    config.timeout_sec = float("inf")
    with pytest.raises(ValueError, match="超时"):
        render._preflight(config, project)
    config.timeout_sec = 2
    monkeypatch.setattr(render.shutil, "which", lambda name: None)
    with pytest.raises(FileNotFoundError, match="ffmpeg"):
        render._preflight(config, project)
    monkeypatch.setattr(render.shutil, "which", lambda name: name)
    with pytest.raises(FileNotFoundError, match="gguf"):
        render._preflight(config, project)
    monkeypatch.setattr(render, "MODEL_FILES", {})
    project["shots"][0]["init_image"] = "missing.jpg"
    with pytest.raises(FileNotFoundError, match="missing.jpg"):
        render._preflight(config, project)
    assert not config.output_root.exists()


def test_missing_log_directory_preserves_io_error(tmp_path):
    log = tmp_path / "missing/shot.log"
    with pytest.raises(RuntimeError, match="sd-cli 失败") as exc:
        render._run_sd(["sd-cli"], log, timeout_sec=1)
    assert isinstance(exc.value.__cause__, FileNotFoundError)
    assert str(log) in str(exc.value)


def test_invalid_project_stops_pipeline_before_preflight(save_project):
    with pytest.raises(ValueError, match="顶层"):
        render.run_pipeline(RenderConfig(json_path=save_project([])))


def test_cache_requires_matching_dimensions_rate_and_count(config, project, monkeypatch):
    config.output_root.mkdir()
    (config.output_root / "ep01_s01.mp4").touch()
    info = media_info(124, "24/1")
    info["video"].update(width=864, height=480)
    probe = Mock(return_value=info)
    monkeypatch.setattr(render, "probe_media", probe)
    config.skip_existing = False
    assert render._cached_ids(config, project, config.output_root) == set()
    probe.assert_not_called()
    config.skip_existing = True
    assert render._cached_ids(config, project, config.output_root) == {"ep01_s01"}
    for key, value in (("fps", 12), ("video_frames", 100), ("width", 64), ("height", 64)):
        project["shots"][0][key] = value
        assert render._cached_ids(config, project, config.output_root) == set()
        del project["shots"][0][key]


CELL = Path(__file__).resolve().parents[1] / "colab/run_from_json_cell.py"


def test_local_scripts_package_wins_over_installed_package(tmp_path):
    root = CELL.parents[1]
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/__init__.py").touch()
    spec = PathFinder.find_spec("scripts", [str(root), str(tmp_path)])
    assert Path(spec.origin) == root / "scripts/__init__.py"


def test_colab_pasted_cell_without_file_uses_default_paths():
    cell = ModuleType("pasted_cell")
    SourceFileLoader(cell.__name__, str(CELL)).exec_module(cell)
    assert not hasattr(cell, "__file__")
    assert cell.REPO_ROOT == Path("/content/ai-video-drama")
    assert cell.JSON_PATH == RenderConfig().json_path


def test_colab_import_without_ipython(monkeypatch):
    monkeypatch.setitem(sys.modules, "IPython", None)
    monkeypatch.setitem(sys.modules, "IPython.display", None)
    pipeline = Mock()
    monkeypatch.setattr(render, "run_pipeline", pipeline)
    original_path = sys.path.copy()
    scope = runpy.run_path(str(CELL))
    assert callable(scope["main"])
    assert sys.path == original_path
    pipeline.assert_not_called()


def test_colab_entrypoint_passes_config_and_displays_results(monkeypatch):
    display = Mock()
    monkeypatch.setitem(sys.modules, "IPython.display", display)
    root = CELL.parents[1]
    monkeypatch.setattr(sys, "path", [p for p in sys.path if p != str(root)])
    pipeline = Mock(
        return_value={
            "project_name": "<剧>",
            "records": [{}, {}],
            "full_mp4": Path("all.mp4"),
            "storyboard": Path("board.png"),
        }
    )
    monkeypatch.setattr(render, "run_pipeline", pipeline)
    scope = runpy.run_path(str(CELL), run_name="__main__")
    assert scope["REPO_ROOT"] == root
    pipeline.assert_called_once_with(RenderConfig(json_path=root / "projects/demo_fruit_drama/episodes.json"))
    assert sys.path[0] == str(root)
    assert display.display.call_count == 4
    display.HTML.assert_any_call(render.render_colab_summary_html("<剧>", 2))
    display.Video.assert_called_once_with("all.mp4", embed=True, width=760)
    display.Image.assert_called_once_with(filename="board.png")
    scope["ONLY_IDS"].append("ep01_s02")
    scope["main"]()
    assert pipeline.call_args.args[0].only_ids == ("ep01_s02",)
    assert sys.path.count(str(scope["REPO_ROOT"])) == 1
