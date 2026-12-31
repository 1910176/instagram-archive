# Annotation field guide

Use a project's own labels when available. The following is a suggested mapping, not a mandatory database migration.

| Concept | Example field | Example values |
|---|---|---|
| Stable identity | 编号 / source ID | Source post ID plus original frame number |
| Human label | 画面 / title | 03-02.05 · 蓝衫系浅领带，对镜举手机 |
| Media kind | 类型 | 照片 / 仅封面 / 缺视频 |
| Scene | 场景, 场景标签 | 日常 / 旅途 / 工作 / 舞台 / 后台 / 活动 / 拍摄 / 空镜; 室内、车内、暖光、近拍 |
| Viewpoint | 视角 | 自拍 / 镜中 / 他拍 / 合照 / 眼前 / 拼图 / 待补 |
| Appearance | 画面细节 | 具体动作、眼神、构图、服饰、道具、可见环境 |
| Mood | 氛围, 视觉氛围 | 安静、松弛、俏皮、正式、生活感、电影感 |
| Channel | 配图, 可用方式 | 私聊随拍、私聊转发、动态、叙事插图、留档 |
| Fictional retrieval | 互动情境, 剧情用法, 剧情联想 | 分享日常、报备、邀约、安慰、逗弄、纪念 |
| Continuity | 同场景组, 连续性提示 | 同一套蓝衫浅领带；旁人拍摄；不确定实际拍摄时刻 |
| Fine detail | 细看 | A deliberate highlight, not a default checkbox |
| Review state | 分析状态 | 待分析 / 分析中 / 已分析 / 需复核 |

## Example: use vs observation

- Observation: A person in a light blue shirt and pale tie takes a mirror photo; hair falls across one eyebrow, the phone obscures half the face; ring and patterned case are visible. Warm interior.
- Visual impression: restrained, close, formal yet casual.
- Use: a fictional character could send a quick mirror photo before a formal event, asking which outfit works; also usable as a social update. Do not assume who sent or received the real photo.
- Continuity: match the shirt and tie, phone case and interior; do not use as a pajama selfie or as a photo from another location.
- Other-shot companion frame: a person faces a framed painting; the camera is behind them. Use as a forwarded companion photo or narrative illustration, not a solo selfie.
- Unknown: if a face is hidden, do not assert expression; if the original cannot be viewed, mark for review.

## Portable index layout

Include batch scope and checked counts, source and database links, retrieval rules, groups of stable IDs by mood/interaction/channel/continuity, and a per-post table (linked frame number, viewpoint and allowed use, visible detail, continuity note, stable ID). Keep video placeholders listed separately. If adapting to a non-story archive, replace fictional use with the project's concrete retrieval/use cases.
