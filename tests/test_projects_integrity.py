import json
from pathlib import Path

import pytest

from scripts import validate_and_export as validator

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = ROOT / "projects"
PACKAGES = sorted(PROJECTS.glob("*/episodes.json"))
# 保证现有项目没有被漏检，新增项目自动参与同一套校验。
BASELINE = {
    "demo_fruit_drama",
    "ep01_fake_luxury_bag",
    "ep02_elevator_interlopers",
    "ep03_harmless_cleaner",
    "ep04_three_strangers_rain",
    "ep05_one_hour_freedom",
    "ep06_red_chief_ransom",
    "ep07_rooftop_zero_three_sec",
}


@pytest.mark.parametrize("path", PACKAGES, ids=lambda path: path.parent.name)
def test_repository_package(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    for name in ("01_剧本.md", "02_角色与场景资产.md", "03_分镜脚本.md", "episodes.json"):
        assert (path.parent / name).stat().st_size > 0
    errors, warnings, rows = validator.validate_project(data, path.parent)
    assert errors == warnings == []
    assert len(rows) == len(data["shots"])
    assert validator.check_package(path, data) == []
    assert (path.parent / validator.STORYBOARD).read_bytes() == validator.render_storyboard_md(data).encode()


def test_repository_index_and_strict_cli(monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    assert BASELINE <= {path.parent.name for path in PACKAGES}
    assert validator.check_index(PROJECTS) == []
    result = validator.main(["--all", "--strict", "--check-sync", "--check-package"])
    output = capsys.readouterr().out
    assert result == 0, output
    total = sum(len(json.loads(path.read_text(encoding="utf-8"))["shots"]) for path in PACKAGES)
    assert f"合计 {len(PACKAGES)} 个项目，{total} 镜，0 error, 0 warning" in output


def test_incomplete_package(project, save_project):
    path = save_project(project)
    project["project_slug"] = "different"
    errors = validator.check_package(path, project)
    assert "project_slug 与目录名不一致" in errors
    for name in (validator.SCRIPT, validator.ASSETS, validator.STORYBOARD):
        assert f"缺少 {name}" in errors


def test_mismatched_assets_and_index_fail_cli(project, save_project, capsys):
    path = save_project(project)
    directory = path.parent
    (directory / validator.SCRIPT).write_text("# 《晴天》", encoding="utf-8")
    (directory / validator.ASSETS).write_text(
        "# 《雨夜》\n| `S1` | 乙 | `hat` | `high` |\n- **`LOC2`**\n- **`LOC2`**\n", encoding="utf-8"
    )
    (directory.parent / "INDEX.md").write_text(
        "共 2 部、3 镜。\n《晴天》 2 镜 [包](rain/episodes.json)\n" * 2, encoding="utf-8"
    )
    assert validator.main([str(path), "--sync-md", "--check-package"]) == 1
    output = capsys.readouterr().out
    for message in (
        "标题不一致",
        "缺少对应 Style Prefix",
        "重复定义 LOC2",
        "编号不一致 LOC1",
        "编号不一致 S2",
        "S1 姓名不一致",
        "S1 appearance_en 不一致",
        "S1 voice_en 不一致",
        "重复项目 rain",
        "rain 镜数不一致",
        "rain 剧名不一致",
        "总部数或总镜数不一致",
    ):
        assert message in output


def test_index_reports_extra_missing_and_invalid_packages(save_project):
    root = save_project([]).parent.parent
    (root / "empty").mkdir()
    (root / "unlisted").mkdir()
    (root / "unlisted/episodes.json").write_bytes(b"{}")
    (root / "INDEX.md").write_text("[包](rain/episodes.json)\n[包](gone/episodes.json)", encoding="utf-8")
    assert set(validator.check_index(root)) == {
        "INDEX.md 项目覆盖不一致 empty",
        "INDEX.md 项目覆盖不一致 unlisted",
        "INDEX.md 项目覆盖不一致 gone",
        "empty 缺少 episodes.json",
        "rain 无法统计镜数",
    }
