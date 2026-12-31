# 从一句剧情到一张候选图

从仓库根目录执行 `python3 retrieval/search.py build examples/sample.json`。以下结果均来自 [12 条合成记录](sample.json)。完整图库的对照案例见[项目复盘](../docs/THV-Case-Study.md#从剧情到选图)。

## 1. 夜里散步，上一幕交代了便装

先把街头和夜景作为必要条件，用路灯、散步和街道做文字匹配。再加入上一幕给出的服装约束。

```bash
python3 retrieval/search.py search --scene 街头 --tag 夜景 --q "路灯 散步 街道"
python3 retrieval/search.py search --scene 街头 --tag 夜景 --q "路灯 散步 街道" --exclude-text "军装 迷彩"
```

| 步骤 | 匹配 | 返回 | 第一条 |
|---|---:|---:|---|
| 仅按夜街描述 | 4 | 3 | `IG-Sample01-01`，人物穿迷彩 |
| 排除军装、迷彩 | 3 | 2 | `IG-Sample01-03`，白帽人走在夜间街道 |

同组照片默认限制返回数量。下一幕需要接着走，已经用过回头的第 4 格。以第 3 格为参照并排除第 4 格，得到 `IG-Sample01-05`，白帽人走过街道拐角。

```bash
python3 retrieval/search.py search --group-of IG-Sample01-03 --exclude-id IG-Sample01-04
```

## 2. “醒了。你不信？”

要让照片能解释为刚刚发来的自拍，先限制发送方式和视角，再用刚醒的外观细节匹配。结果只有 `IG-Sample03-01`，一张头发蓬乱的自拍。

```bash
python3 retrieval/search.py search --channel 私聊随拍 --view 自拍 --interaction 道早安 --q "头发 睡醒"
python3 retrieval/search.py search --channel 私聊随拍 --view 他拍
```

第二条把视角换成他拍，得到 0 条。此时可以继续文字对话。若情节明确是在转发别人拍的旧照，才调整发送方式。

## 3. “新买的墨镜呢，戴上给我看看。”

```bash
python3 retrieval/search.py search --channel 私聊随拍 --q "墨镜" --interaction 逗弄
```

4 条记录通过发送方式筛选，只有 `IG-Sample05-01` 命中墨镜。照片里戴墨镜的是玩具兔。这张图可以启发一句玩笑。如果情节要求本人试戴，就应放弃这张图。

## 换成自己的数据

按样例的中文字段导出 JSON，包含 `rows`、`row_count`、`pagination_complete` 和预期批次列表 `expected_batches`。多选字段使用数组，`has_image` 使用布尔值。卡片地址接受 Notion 域名。每格的编号、卡片地址、批次内顺序必须唯一。将快照和数据库留在仓库外。

```bash
python3 retrieval/search.py --db "$HOME/gallery.sqlite" build "$HOME/gallery.json"
python3 retrieval/search.py --db "$HOME/gallery.sqlite" stats
python3 retrieval/search.py --db "$HOME/gallery.sqlite" search --channel 私聊转发 --q "麦克风"
```

检索返回编号、描述、来源与卡片地址。展示前打开原图，复核镜头视角、衣着和前后情节。合成样例没有真实附件。
