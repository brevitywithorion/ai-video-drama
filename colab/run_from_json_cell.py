"""准备好仓库、sd-cli、模型和 ffmpeg 后，可直接将本文件粘贴到 Colab Cell 运行。"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent if "__file__" in globals() else Path("/content/ai-video-drama")
JSON_PATH = REPO_ROOT / "projects/demo_fruit_drama/episodes.json"
SD_CLI = Path("/content/stable-diffusion.cpp/build/bin/sd-cli")
MODELS = Path("/content/models/minimax_h3")
OUTPUT_ROOT = Path("/content/outputs")
SKIP_EXISTING = True
ONLY_IDS = []  # 例如 ["ep01_s02"]，其余镜头须有可用缓存
CASCADE_DOWNSTREAM = False  # True 连续重绘依赖新尾帧的下游镜头，直到断开衔接
KEEP_AVI = False
TIMEOUT_SEC = 1200
MEDIA_TIMEOUT_SEC = 300


def main():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from IPython.display import HTML, Image, Video, display

    from scripts.render_pipeline import RenderConfig, render_colab_summary_html, run_pipeline

    result = run_pipeline(RenderConfig(
        json_path=JSON_PATH, sd_cli=SD_CLI, models=MODELS, output_root=OUTPUT_ROOT,
        skip_existing=SKIP_EXISTING, only_ids=tuple(ONLY_IDS), cascade_downstream=CASCADE_DOWNSTREAM,
        keep_avi=KEEP_AVI, timeout_sec=TIMEOUT_SEC, media_timeout_sec=MEDIA_TIMEOUT_SEC,
    ))
    display(HTML(render_colab_summary_html(result["project_name"], len(result["records"]))))
    display(Video(str(result["full_mp4"]), embed=True, width=760))
    display(HTML("<h4>逐镜首帧（左）与尾帧（右）</h4>"))
    display(Image(filename=str(result["storyboard"])))


if __name__ == "__main__":
    main()
