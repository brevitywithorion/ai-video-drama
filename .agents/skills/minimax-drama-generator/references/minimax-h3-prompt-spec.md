# MiniMax-H3 提示词与 JSON 工程规范

本规范完全对齐 `stable-diffusion.cpp`（`sd-cli -M vid_gen`）运行 `unsloth/MiniMax-H3-GGUF` 的实测最佳实践。

---

## 一、三段式 Prompt 强制结构

每个镜头的 `prompt` 字段**必须**包含以下三个段落（使用英文描述画面与声音，中文仅出现在 `<d>[Chinese] ... </d>` 对白标签和招牌/文字道具中）：

### 模式 A：新场景首镜（`use_prev_last_frame: false`）

```text
integrated_multimodal_description: [Shot 1] <画风前缀>, <景别与构图> at <场景固定英文锚点> during <时间与光线>. <角色1固定英文外貌+服装 (S1)> <动作状态>. <角色2固定英文外貌+服装 (S2)> <动作状态>. <说话人动作与情绪>, and says in a <说话人固定英文声线 (S1)>: <d>[Chinese] 简短中文台词 </d> <说完后的反应动作、对方表情变化、运镜收尾与尾帧定格状态>.

overall_soundscape: <环境底噪>, <关键动作拟音>, <人声呼吸/倒吸气等细节>.

non_diegetic_music: <配乐乐器、风格、节奏与情绪走向>.
```

### 模式 B：同场景尾帧链式衔接（`use_prev_last_frame: true`）

第一行**必须原样包含** `<Picture 1>` 参考指令，并与正文空一行：

```text
For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.

integrated_multimodal_description: [Shot 1] <画风前缀>, continuing seamlessly from <Picture 1> at <场景固定英文锚点>. <紧接上一镜尾帧的运镜与动作延续>. <角色1 (S1)> ... says in a <固定英文声线 (S1)>: <d>[Chinese] 简短中文台词 </d> <结尾反应与新尾帧定格状态>.

overall_soundscape: <与画面强绑定的动作拟音 + 延续的环境音>.

non_diegetic_music: <承接上一镜并推进情绪的配乐>.
```

---

## 二、核心一致性约束（铁律）

1. **说话人标签锁定**：
   - 在角色外貌后和声线描述后都标注同一代号：`(S1)`、`(S2)`、`(S3)`。
   - 同一角色在全剧所有镜头中的年龄、发型、衣服颜色、声线形容词必须保持一致，不可前镜 `white T-shirt` 后镜写成 `white shirt`。
2. **中文字幕/口型标签规范**：
   - 格式严格为 `<d>[Chinese] 台词内容 </d>`（注意方括号和大小写）。
   - 如果镜头为纯动作/无台词空镜，可省略 `<d>` 标签，但在 `overall_soundscape` 中强化动作音效与环境音。
   - 标准镜（124 帧 @ 24 fps，约 5.17 秒）可无对白。有对白时每镜 1~2 句，推荐合计 **8~20 个汉字**，硬上限 **22 字**，双人接话合计不超过 **18 字**。短镜按时长下调上限。
3. **画面文字规范**：
   - 如场景中有招牌、信纸文字（如 `"不伤心水果摊"`），用英文双引号包住简短中文（≤ 6 字），且避免镜头快速晃动导致文字畸变。
4. **切场规则（何时设为 `false`）**：
   - 同一地点连续发生 → `use_prev_last_frame: true`（无缝延续光影、站位、服装）。
   - 切换地点（如从街头切到办公室）、大幅时间跳跃、闪回或切至换装后的新画面 → `use_prev_last_frame: false`。
   - 切场后拼接时，Colab 脚本会自动识别 `use_prev_last_frame == false`，**不裁切**该镜头的首帧（24 fps 下约 0.042 秒）。

---

## 三、`episodes.json` 标准 Schema

`episodes.json` 是连接剧本生成与 Colab `sd-cli` 批量渲染的唯一数据契约：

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

### 字段说明

上例是 `demo_fruit_drama` 的第一镜。完整示例见 `projects/demo_fruit_drama/episodes.json`。

- `project_slug` 与项目目录同名，匹配 `^[a-z0-9][a-z0-9_-]{0,63}$`。镜头 `id` 按 `ep01_s01` 编号，集号和集内镜号各从 1 连续递增，至少两位，`seed` 为非负整数。
- `characters` 中每人均须有唯一 `code`（如 `S1`）、`name`、`appearance_en`、`voice_en`。资产表角色行依次列代号、姓名、可选定位、外貌、声线，用反引号包裹代号、英文锚点和 Style Prefix。场景编号与分镜 `scene_id` 集合一致。
- 三段按上述顺序各出现一次，正文非空。发言前完整复用 `voice_en`，紧跟 `(S1): <d>[Chinese] ... </d>`。预览 `dialogue_zh` 使用 `S1：台词`，多条用 ` / ` 分隔并保留原标点。无对白请省略此字段或填空字符串。
- 字数只计汉字。数字、英文、裸代号和声线偏差会告警。推荐上限为 `min(20, round(秒数 × 3.8))`，硬上限为 `min(22, round(秒数 × 22 × 24 / 124))`，双人取不超过 18。句数按台词标签内的句末标点分句，每条至少计一句。
- `use_prev_last_frame` 必须为布尔值。首镜及跨场设为 `false`。同场跨集连续动作可设为 `true`，会提示依赖上一集末镜。设为 `false` 时可用 `init_image` 指定相对于 JSON 目录的图片，限 PNG、JPG、JPEG、WebP，禁止绝对路径和 `..` 路径段。指定图片也要加标准首帧声明。无图时省略或填 `null`。
- `video_config` 的七项参数均必填，可在单镜覆盖。宽高是至少 64 的 16 倍数，帧率、帧数、步数为正整数，`cfg_scale` 为有限正数。采样白名单为 `euler`、`euler_a`、`heun`、`dpm2`、`dpm++2s_a`、`dpm++2m`、`lcm`。覆盖宽高或帧率与项目不同时告警，渲染时统一到项目规格。

Colab 默认读取 `/content/ai-video-drama/projects/demo_fruit_drama/episodes.json`，A100 估算每镜 3.5~4.5 分钟。全量出片后用 `ONLY_IDS = ["ep01_s02"]` 强制重绘，其余镜头须有可用缓存。若下游依赖旧尾帧，默认告警，设置 `CASCADE_DOWNSTREAM = True` 可沿链重绘至下一个独立开镜前，含跨集衔接。
