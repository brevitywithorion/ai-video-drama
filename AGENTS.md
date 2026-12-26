# AI 短剧创作工作区（MiniMax-H3 流水线）

本工作区用于将**小说、故事或一句话创意**转化为可直接运行在 Google Colab A100（`stable-diffusion.cpp` + `MiniMax-H3-GGUF`）上的**多集连贯中文有声短剧**。

## 核心工作流

当用户提供小说原文、故事梗概或短剧创意时，优先读取并严格遵循本工作区技能：
- `.agents/skills/minimax-drama-generator/SKILL.md`

### 标准产出目录

每个短剧项目独立存放在 `projects/<project_slug>/` 下，必须包含：
1. `01_剧本.md`：核心梗、人物弧线、分集大纲与微短剧剧本
2. `02_角色与场景资产.md`：固定角色代号（`S1/S2/S3...`）、固定英文外貌/穿搭锚点、固定英文声线锚点、场景与道具锚点
3. `03_分镜脚本.md`：按 ~5 秒（124 帧 @ 24fps）切分的逐镜分镜表（含中文剧情、尾帧锚点、衔接模式、完整 MiniMax-H3 三段式 Prompt）
4. `episodes.json`：经 `scripts/validate_and_export.py` 校验通过的可执行剧本包，可直接喂给 `colab/run_from_json_cell.py` 批量出片

## 质量红线

- 标准镜（124 帧 @ 24 fps，约 5.17 秒）可无对白。有对白时每镜 1~2 句，推荐合计 **8~20 个汉字**，硬上限 **22 字**，双人接话合计不超过 **18 字**。短镜按时长下调上限。
- 同场景连续镜头必须启用 `use_prev_last_frame: true` 并在 Prompt 开头声明 `<Picture 1>` 衔接；**切换新地点或大时间跳跃时必须设为 `false`**，避免上一场背景强行残留。
- 所有角色在每个出场镜头的英文外貌词与声线描述必须与 `02_角色与场景资产.md` 保持一致。
- 生成 `episodes.json` 后，必须运行 `python3 scripts/validate_and_export.py <episodes.json>` 做格式与字数质检。
- 在 `projects/INDEX.md` 登记项目。用 `--sync-md` 生成分镜后执行 `python3 scripts/validate_and_export.py --all --strict --check-sync --check-package`，确认零错误、零警告。
- Colab 默认读取 `/content/ai-video-drama/projects/demo_fruit_drama/episodes.json`，A100 估算每镜 3.5~4.5 分钟。全量出片后用 `ONLY_IDS = ["ep01_s02"]` 强制重绘，其余镜头须有可用缓存。若下游依赖旧尾帧，默认告警，设置 `CASCADE_DOWNSTREAM = True` 可沿链重绘至下一个独立开镜前，含跨集衔接。
