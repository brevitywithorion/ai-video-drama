"""每个用例独占剧本和文件目录，集成测试只缩小视频参数。"""

import json

import pytest

from scripts.validate_and_export import PICTURE_REF_LINE


@pytest.fixture
def project():
    return {
        "project_name": "雨夜",
        "project_slug": "rain",
        "style_prefix": "ink",
        "video_config": {
            "width": 864,
            "height": 480,
            "fps": 24,
            "video_frames": 124,
            "steps": 10,
            "cfg_scale": 1.5,
            "sampling_method": "euler",
        },
        "characters": [
            {"code": "S1", "name": "甲", "appearance_en": "blue coat", "voice_en": "low voice"},
            {"code": "S2", "name": "乙", "appearance_en": "red hat", "voice_en": "soft voice"},
        ],
        "shots": [
            {
                "id": "ep01_s01",
                "episode": 1,
                "shot_index": 1,
                "scene_id": "LOC1",
                "title": "雨",
                "seed": 0,
                "use_prev_last_frame": False,
                "prompt": (
                    "integrated_multimodal_description: [Shot 1] Rain.\n"
                    "overall_soundscape: rain\nnon_diegetic_music: none"
                ),
            }
        ],
    }


@pytest.fixture
def chain(project):
    """第一个场景跨集连续三镜，最后一镜独立开场。"""
    first = project["shots"][0]
    for seed, (episode, index, linked) in enumerate([(1, 2, True), (2, 1, True), (2, 2, False)], start=1):
        project["shots"].append(
            {
                **first,
                "id": f"ep{episode:02d}_s{index:02d}",
                "episode": episode,
                "shot_index": index,
                "seed": seed,
                "scene_id": "LOC1" if linked else "LOC2",
                "use_prev_last_frame": linked,
                "prompt": (PICTURE_REF_LINE + "\n" if linked else "") + first["prompt"],
            }
        )
    return project


@pytest.fixture
def save_project(tmp_path):
    def save(data):
        path = tmp_path / "projects/rain/episodes.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    return save
