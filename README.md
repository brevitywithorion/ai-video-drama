<div align="center">

# 🎬 AI Video Drama · MiniMax-H3 原生音画一体短剧流水线

**把小说、故事或一句话创意，一键转化为可直接跑在 Colab A100 上的连贯中文有声 AI 短剧**

*文 → 资 → 视 → 剪｜本地零 GPU 编导与质检 · 云端 `MiniMax-H3-GGUF` 首尾帧链式续演 · 自动剪辑成片*

<p>
  <a href="https://github.com/study8677/ai-video-drama/stargazers"><img src="https://img.shields.io/github/stars/study8677/ai-video-drama?style=for-the-badge&logo=github&color=f59e0b" alt="GitHub Stars"></a>
  <img src="https://img.shields.io/badge/Model-MiniMax--H3--GGUF-6366f1?style=for-the-badge" alt="MiniMax-H3">
  <img src="https://img.shields.io/badge/Engine-stable--diffusion.cpp-0ea5e9?style=for-the-badge" alt="stable-diffusion.cpp">
  <img src="https://img.shields.io/badge/Runtime-Colab%20A100-f97316?style=for-the-badge&logo=googlecolab&logoColor=white" alt="Colab A100">
  <img src="https://img.shields.io/badge/Projects-8%20Ready--to--Run-10b981?style=for-the-badge" alt="8 Projects">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-3b82f6?style=for-the-badge" alt="MIT License"></a>
</p>

<p>
  <a href="#-为什么选择这套流水线">核心亮点</a> ·
  <a href="#-整体架构">整体架构</a> ·
  <a href="#-内置-8-部即跑短剧工程">内置剧目</a> ·
  <a href="#-3-步极速出片">3步出片</a> ·
  <a href="#-prompt-与数据契约示例">数据契约</a> ·
  <a href="#-项目目录">项目目录</a>
</p>

</div>

---

## ✨ 为什么选择这套流水线？

传统 AI 短剧制作需要反复横跳：**抽卡生图 → 图生视频 → 单独配 TTS → 对口型 → 找拟音/BGM → 剪映手工对齐**，不仅人物容易“换镜变脸”，而且每次改一句台词就得整条重剪。

本项目借鉴 `Seedance2-Storyboard-Generator` 的 **“文 → 资 → 视 → 剪”** 工程化思想，专为 **`stable-diffusion.cpp` (`sd-cli`) + `MiniMax-H3-GGUF` 原生音画一体模型** 打造了一套 **以 `episodes.json` 为核心契约** 的全自动短剧流水线：

| 痛点 | 本项目解决方案 |
| :--- | :--- |
| **口型、拟音、配乐割裂** | 采用 MiniMax-H3 原生三段式 Prompt（画面动作 + 中文口型 `<d>[Chinese]</d>` + 环境拟音 + 背景配乐），单镜 ~5.17 秒一次生成立体声成片 |
| **跨镜头脸崩、换装、变声** | **三重防漂移锁**：固定角色资产卡（`S1/S2` 英文外貌+声线锚点）+ 尾帧定格描写 + `use_prev_last_frame` 物理尾帧链式传图（I2VA） |
| **切场时上一幕背景残留** | 严格区分同场景续演（`use_prev_last_frame: true` + `<Picture 1>`）与跨场新开（`false`），拼接时仅对衔接镜裁去源视频一帧（24 fps 下约 0.042 秒） |
| **A100 跑完 1 小时才发现写错** | 零依赖本地质检脚本 `validate_and_export.py`，提交 GPU 前自动拦截三段式缺漏、切场冲突、中文台词超字数（防 5 秒念不完） |
| **单镜不满意被迫整部重跑** | Colab 脚本原生支持 **断点续跑**（`SKIP_EXISTING`）与 **单镜改 Seed 定向重绘**（`ONLY_IDS = ["ep02_s03"]`），注意下游尾帧依赖，详见第 3 步 |
| **写分镜与英文 Prompt 门槛高** | 内置开箱即用的 **AI Agent Skill**（`minimax-drama-generator`）+ 抖音爆款编剧 Prompt + 运镜光影音效英文词库，丢进小说自动产出全套工程 |

---

## 🏗️ 整体架构

**创作与算力彻底解耦**：本地无需任何 GPU，完成剧本创作、资产锁定与静态质检；云端 Colab A100 作为无状态渲染节点，拉取 `episodes.json` 自动出片。

```mermaid
flowchart LR
    A["🧠 Agent 编排与规范层<br/>AGENTS.md · SKILL.md<br/>抖音爆款编剧 Prompt · 词库"] --> B["📦 标准单剧工程包<br/>01_剧本 · 02_角色场景资产<br/>03_分镜脚本 · episodes.json"]
    B --> C["🛡️ 本地质检与同步门禁<br/>validate_and_export.py<br/>三段式 / 字数 / 切场 / 角色校验"]
    C -->|质检通过| D["⚡ Colab A100 推理引擎<br/>sd-cli + MiniMax-H3-GGUF<br/>T2VA 开场 / I2VA 尾帧链式续演"]
    D --> E["🎞️ 自动剪辑与验收<br/>ffmpeg 智能去重帧拼接<br/>单集 MP4 · 全剧 MP4 · 首尾帧故事板"]
```

---

## 🍿 内置 8 部即跑短剧工程

仓库已内置 **1 部横屏标准示例** + **7 部 100% 海外公版冷门名著本土化魔改竖屏抖音爆款短剧**（原著作者均已逝世 98~133 年，零版权风险，全部经 `validate_and_export.py` 零报错零警告通过）。完整剧目说明见 [projects/INDEX.md](projects/INDEX.md)：

| 编号 | 剧名 & 高能反转 | 题材 / 画幅 | 规格 | 工程直达 |
| :---: | :--- | :---: | :---: | :---: |
| **Demo** | **《卖水果不伤心》**<br>红裙女嘲讽男主摆摊卖水果，豪车里的管家当场鞠躬揭晓千亿果园继承人身份 | 反转爽剧 · 864×480 横屏 | 4 镜 (~20.7s) | [剧本](projects/demo_fruit_drama/01_剧本.md) · [JSON](projects/demo_fruit_drama/episodes.json) |
| **EP01** | **《亡妻的“99元A货”竟值1180万》**<br>典当亡妻“拼夕夕假包”验出千万真顶奢，改娶清白老实妻后反而在豪宅崩溃怀念亡妻 | 人性伦理 · 480×864 竖屏 | 12 镜 (~62s) | [剧本](projects/ep01_fake_luxury_bag/01_剧本.md) · [JSON](projects/ep01_fake_luxury_bag/episodes.json) |
| **EP02** | **《百亿死对头困死货梯，门外竟是共同杀手》**<br>80 亿商战死对头困梯 58 小时血手印和解，撬门闯入的竟是二人各自买凶雇来的同一伙杀手 | 都市悬疑 · 480×864 竖屏 | 12 镜 (~62s) | [剧本](projects/ep02_elevator_interlopers/01_剧本.md) · [JSON](projects/ep02_elevator_interlopers/episodes.json) |
| **EP03** | **《装傻保洁阿姨，半小时逼疯恶意裁员HR总监》**<br>12 亿新资方女董穿保洁服暗访，一哭二闹逼疯冷血 HR 自掏 5 万跪求离开，反手亮身份开除 | 职场爽剧 · 480×864 竖屏 | 12 镜 (~62s) | [剧本](projects/ep03_harmless_cleaner/01_剧本.md) · [JSON](projects/ep03_harmless_cleaner/episodes.json) |
| **EP04** | **《暴雨民宿三个陌生人，我竟帮通缉犯抓了无辜者》**<br>暴雨夜众人联手抓了吓跑的瘦子，天亮特警破门：临走还夸姜茶好喝的灰衣大哥才是 A 级逃犯 | 暴雪山庄 · 480×864 竖屏 | 12 镜 (~62s) | [剧本](projects/ep04_three_strangers_rain/01_剧本.md) · [JSON](projects/ep04_three_strangers_rain/episodes.json) |
| **EP05** | **《控制狂老公空难身亡，我独享30亿狂欢59分钟后门开了》**<br>砸碎定位镯换红裙狂欢 59 分钟，改签生还的老公推门冷笑，她心梗离世反上热搜“喜极而亡” | 暗黑伦理 · 480×864 竖屏 | 12 镜 (~62s) | [剧本](projects/ep05_one_hour_freedom/01_剧本.md) · [JSON](projects/ep05_one_hour_freedom/episodes.json) |
| **EP06** | **《绑架欠薪黑心老板独子，三天后我倒贴20万求他领走》**<br>讨薪程序员绑走 8 岁熊孩子反被折磨到倒贴 20 万求爹领走，次日娃偷按爹指纹转回百万 | 荒诞喜剧 · 480×864 竖屏 | 12 镜 (~62s) | [剧本](projects/ep06_red_chief_ransom/01_剧本.md) · [JSON](projects/ep06_red_chief_ransom/episodes.json) |
| **EP07** | **《被黑心老板逼跳28楼，我的绝地反杀竟是坠亡前0.3秒的幻觉》**<br>奇迹抓外机逃生、看仇人戴铐、拥抱妻子瞬间白光炸裂——一切皆为 0.3 秒幻觉，死攥 U 盘终成绝杀 | 烧脑悬疑 · 480×864 竖屏 | 12 镜 (~62s) | [剧本](projects/ep07_rooftop_zero_three_sec/01_剧本.md) · [JSON](projects/ep07_rooftop_zero_three_sec/episodes.json) |

---

## 🚀 3 步极速出片

### 第 1 步：用 AI Agent 生成新剧（或直接选用内置 8 部剧）

使用支持 `AGENTS.md` / Agent Skills 的工具（如 **Antigravity / Cursor / Claude Code**）打开本仓库，直接丢给 AI 一段小说、故事梗概或一句话脑洞：

> 示例指令：`帮我把这篇小说改写成 3 集竖屏抖音反转短剧，按 minimax-drama-generator 规范输出到 projects/my_new_drama/`

AI 会严格按照 [SKILL.md](.agents/skills/minimax-drama-generator/SKILL.md) 自动产出标准四件套：
`01_剧本.md` · `02_角色与场景资产.md` · `03_分镜脚本.md` · `episodes.json`。

### 第 2 步：本地一键质检 & 文档同步

使用 Python 3.10+ 标准库，在仓库根目录执行。

```bash
# 单项目校验并生成分镜
python3 scripts/validate_and_export.py projects/demo_fruit_drama/episodes.json --sync-md

# 全库同步，随后只读核对
python3 scripts/validate_and_export.py --all --sync-md
python3 scripts/validate_and_export.py --all --strict --check-sync --check-package
```

- 校验器检查字段类型、尺寸、采样方法、路径和编号，核对三段式 Prompt、首帧引用、角色代号、声线与台词。切场或大幅时间跳跃须断开尾帧。同场跨集续演会显示 INFO。
- 标准镜（124 帧 @ 24 fps，约 5.17 秒）可无对白。有对白时每镜 1~2 句，推荐合计 **8~20 个汉字**，硬上限 **22 字**，双人接话合计不超过 **18 字**。短镜按时长下调上限。数字和英文会触发发音时长提示。具体公式、采样白名单和首图规则见 [工程规范](.agents/skills/minimax-drama-generator/references/minimax-h3-prompt-spec.md)。
- `--strict` 遇到 WARN 也返回 1。`--check-sync` 逐字节比对生成的分镜。`--check-package` 检查四件套、目录名、标题、资产表画风和角色字段、场景编号，以及索引中的项目链接、剧名和镜数。剧情、构图和实际服装仍需人工复核。

### 第 3 步：Colab A100 批量生成与拼接

1. 选择 A100 运行时，准备 Python 3.10+、Pillow、可从 PATH 执行的 `ffmpeg` 和 `ffprobe`。先编译支持 MiniMax-H3 的 `stable-diffusion.cpp`，确保 `/content/stable-diffusion.cpp/build/bin/sd-cli` 可执行。仓库不含模型和安装 Notebook。
2. 在 `/content/models/minimax_h3/` 下准备以下四个权重，保留子目录。
   ```text
   minimax_h3_fl2va_pruned-Q4_K.gguf
   qwen3vl_32b_minimax_h3-Q4_K_M.gguf
   vae/minimax_h3_video_vae_fp16.safetensors
   vae/minimax_h3_audio_vae_fp32.safetensors
   ```
3. 将包含本版 `scripts/`、`colab/` 和 `projects/` 的工作区上传到 `/content/ai-video-drama`。代码发布后也可克隆同一版本。在 Cell 中执行以下命令即可按默认配置运行。可选首图放在 JSON 所在目录或其子目录。
   ```python
   %run /content/ai-video-drama/colab/run_from_json_cell.py
   ```

也可直接粘贴 [Colab 入口](colab/run_from_json_cell.py) 并修改顶部配置。Colab 默认读取 `/content/ai-video-drama/projects/demo_fruit_drama/episodes.json`，A100 估算每镜 3.5~4.5 分钟。全量出片后用 `ONLY_IDS = ["ep01_s02"]` 强制重绘，其余镜头须有可用缓存。若下游依赖旧尾帧，默认告警，设置 `CASCADE_DOWNSTREAM = True` 可沿链重绘至下一个独立开镜前，含跨集衔接。

```python
JSON_PATH = REPO_ROOT / "projects/demo_fruit_drama/episodes.json"
SKIP_EXISTING = True
ONLY_IDS = []
CASCADE_DOWNSTREAM = False
KEEP_AVI = False
TIMEOUT_SEC = 1200
MEDIA_TIMEOUT_SEC = 300
```

`SKIP_EXISTING` 仅复用经 ffprobe 解码检查且尺寸、帧率、帧数匹配的 MP4。缓存不会比对 seed 或 Prompt，修改后请指定 `ONLY_IDS` 或关闭跳过并清空列表。拼接会将不同画幅等比缩放补边，统一帧率和音频，缺音轨时补静音。每个导出视频的第一镜保留完整首帧。

在 `/content/outputs/<project_slug>/` 查看单镜 MP4、首尾帧、推理日志、`progress.json`、多集项目的分集 MP4、`*_full.mp4`（H.264 + 32 kHz 双声道 AAC）和 `*_storyboard.png`（左首帧、右尾帧）。默认清理中间 AVI。

## 🧩 Prompt 与数据契约示例

<details>
<summary><b>点击展开查看 <code>episodes.json</code> 与 MiniMax-H3 三段式 Prompt 结构</b></summary>

```json
{
  "project_name": "卖水果不伤心",
  "project_slug": "demo_fruit_drama",
  "style_prefix": "Live-action, cinematic Chinese urban short-drama style",
  "video_config": {
    "width": 864,
    "height": 480,
    "fps": 24,
    "video_frames": 124,
    "steps": 20,
    "cfg_scale": 1.0,
    "sampling_method": "euler"
  },
  "characters": [
    {
      "code": "S1",
      "name": "隐富水果摊主",
      "appearance_en": "a handsome 26-year-old Chinese man with neat short black hair, wearing a clean white T-shirt and a dark green canvas apron",
      "voice_en": "a warm, calm, slightly amused Chinese baritone voice"
    },
    {
      "code": "S2",
      "name": "红裙拜金女",
      "appearance_en": "a stylish 25-year-old Chinese woman with long wavy dark hair, wearing a fitted red dress and holding a luxury handbag",
      "voice_en": "a sharp, mocking young Chinese female voice"
    }
  ],
  "shots": [
    {
      "id": "ep01_s01",
      "episode": 1,
      "shot_index": 1,
      "title": "第1镜：街头羞辱",
      "scene_id": "LOC1",
      "seed": 101,
      "use_prev_last_frame": false,
      "init_image": null,
      "summary_zh": "夕阳街头水果摊，红裙女抱臂居高临下嘲讽男主落魄卖水果，男主平静抬眼微笑对视。",
      "dialogue_zh": "S2：哟，落魄到卖水果，真让人伤心啊！",
      "end_frame_anchor_zh": "男主双手停在车厘子上，抬眼平静微笑看红裙女，镜头定格在两人隔摊对峙。",
      "prompt": "integrated_multimodal_description: [Shot 1] Live-action, cinematic Chinese urban short-drama style, medium two-shot at a bustling street market corner during warm golden sunset. A tidy wooden fruit cart is stacked with bright red cherries, golden durians, and green grapes under a warm glowing sign reading \"不伤心水果摊\". Behind the cart stands a handsome 26-year-old Chinese man (S1) with neat short black hair, wearing a clean white T-shirt and a dark green canvas apron, calmly wiping cherries with a relaxed half-smile. Standing in front of the cart is a stylish 25-year-old Chinese woman (S2) with long wavy dark hair, wearing a fitted red dress and holding a luxury handbag. She crosses her arms, looks down scornfully at the fruit stall, and says in a sharp, mocking young Chinese female voice (S2): <d>[Chinese] 哟，落魄到卖水果，真让人伤心啊！</d> As she finishes with a smug smirk, the man (S1) pauses his hands, slowly lifts his gaze to meet her eyes, and smiles calmly as the camera holds steady on both of them across the fruit stall.\n\noverall_soundscape: Warm evening street market ambience, distant chatter of passersby, faint city traffic, soft rustle of fruit packaging.\n\nnon_diegetic_music: Light playful staccato strings with a slightly cheeky urban comedy-drama rhythm."
    }
  ]
}
```

</details>

---

## 📂 项目目录

```text
ai-video-drama/
├── AGENTS.md                                      # AI Agent 自动工作流规则与质量红线
├── README.md                                      # 项目总览与快速上手指南
├── LICENSE                                        # MIT 开源协议
├── .agents/skills/minimax-drama-generator/        # 专属编剧 & MiniMax-H3 分镜生成 Skill
│   ├── SKILL.md                                   # 6 步标准化创作工作流
│   └── references/
│       ├── drama-writing-guide.md                 # 小说瘦身、黄金3秒、四拍结构与口型台词铁律
│       ├── minimax-h3-prompt-spec.md              # MiniMax-H3 三段式 Prompt & JSON Schema 规范
│       └── camera-and-sound-lexicon.md            # 画风、运镜、光影、拟音与配乐英文词库
├── prompts/
│   └── douyin_drama_screenwriter.md               # 海外公版名著本土化魔改 · 抖音爆款总编剧提示词
├── scripts/
│   ├── render_pipeline.py                         # 推理调度、媒体校验、拼接和故事板
│   └── validate_and_export.py                     # 零依赖 episodes.json 质检与分镜同步工具
├── colab/
│   └── run_from_json_cell.py                      # Colab A100 批量推理、断点续跑、智能拼接与故事板脚本
└── projects/
    ├── INDEX.md                                   # 剧目总索引与批量校验指引
    ├── demo_fruit_drama/                          # 864×480 横屏标准示例：《卖水果不伤心》
    └── ep01_* ~ ep07_*/                           # 7 部 480×864 竖屏抖音爆款短剧标准四件套工程
```

---

## 🤝 参与贡献 & 交流

欢迎提交 PR 分享你的：
- 🆕 原创或公版改编的 `projects/<新剧>/` 完整短剧工程包（请确保先通过 `validate_and_export.py` 校验）
- 🎨 更多经过 MiniMax-H3 实测高响应的画风前缀、运镜与音效词库
- ⚙️ 面向不同显存/量化权重或新一代原生音画模型的推理脚本适配

如果这套流水线帮你省下了大量抽卡和剪辑时间，欢迎点一颗 ⭐ **Star** 支持！

## 📄 License

本项目基于 [MIT License](LICENSE) 开源。内置 7 部改编剧目均取材自作者逝世超 98 年的世界公版文学母题并已完成 100% 现代本土化再创作。
