# Visual Archive Search

把社交媒体轮播整理成能按**画面、视角和前后情节**检索的素材库。

例如，故事里的人穿便装出门散步。搜索「夜晚、路灯、街道」时，得分最高的照片里有人穿着迷彩。把服装冲突设为排除条件后，第一张变成了白帽人走在夜街的照片。下一次检索还能沿用这组照片，避开已经出现的画面。

[项目复盘](docs/THV-Case-Study.md) · [选图示例](examples/scenarios.md) · [性能测试](benchmarks/README.md) · [公开发布记录](https://github.com/1910176/visual-archive-search/releases)

## 先跑一次检索

从仓库根目录运行。示例只用 Python 标准库，建议 Python 3.12。无需账号和网络。

```bash
python3 retrieval/search.py build examples/sample.json
python3 retrieval/search.py search --scene 街头 --tag 夜景 --q "路灯 散步 街道" --exclude-text "军装 迷彩"
```

12 条合成记录中有 9 条常规候选。上面的查询匹配 3 条，按同组数量限制返回 2 条，首条为 `IG-Sample01-03`。示例链接使用占位域名。接入自己的图库后，可按返回的卡片地址核对原图。

## 项目结果

以 Instagram 公开账号 `@thv` 在 2026 年 12 月的已知队列为样本。

| 环节 | 验证结果 |
|---|---|
| 归档 | 10 批、199 帖、1,792 个媒体位置。保留 183 个视频页位，照片编号不因缺视频而改变 |
| 标注 | 1,609 张照片中有 1,608 张进入常规检索。72 个标签值形成 17,609 条素材与标签关联 |
| 检索 | “私聊转发＋麦克风”单条查询中，FTS5 预筛将待逐条复核的记录从 1,002 条降至 20 条。搜索中位耗时从 92.76 ms 降至 30.06 ms，前五条结果及排序一致 |

## 工作流

```mermaid
flowchart TD
    A["公开帖子队列"] --> B["Python 采集与校验"]
    B --> C["SQLite 进度库"]
    C -->|断点续采| B
    B --> D["原版 ZIP 与验收报告"]
    D --> E["GitHub 公开 Releases"]
    D --> F["Notion 图卡与逐图标注"]
    F -->|导出快照| G["SQLite 检索索引"]
    G --> H["按条件排序并返回候选"]
    H -->|打开原图复核| F
```

| 可复用的 Skill | 用途 |
|---|---|
| [Instagram 采集](skills/instagram-archive/SKILL.md) | 按原帖去重，保留轮播顺序，断点续采，核对 ZIP 和文件摘要 |
| [Notion 导入](skills/notion-archive-import/SKILL.md) | 预检归档，按稳定编号查重，小批写入并回读，支持中断恢复 |
| [视觉分析与标注](skills/visual-material-annotation/SKILL.md) | 分开记录可见细节、氛围和虚构用途，建立同场景组与连续性提示 |

检索由 [Python 程序](retrieval/search.py)和 [SQLite 表结构](retrieval/schema.sql)实现，可独立使用。程序读取导出的标注快照，不会在线搜索图片。可用时启用 FTS5 trigram，短关键词仍可按字段匹配。

## 验证与发布

```bash
python3 tests/test_search.py
# 完整离线测试另需采集依赖和 Node.js 20+
python3 -m pip install -r requirements.txt
python3 -m unittest discover -s tests
node --test tests/test_import.js
```

[恢复清单](accounts/thv/progress.json)记录已归档的帖子。[操作规程](skills/instagram-archive/references/operations.md)说明怎样从空目录恢复索引，以及新批次验收后如何自动发布到本仓库的 **public Releases**。公开附件包含原版 ZIP 和验收报告。原始媒体不进入 Git 工作树，Notion 工作区配置、上传票据与完整检索快照留在本地。

需要原先的独立演示包时，可下载[首版离线示例 ZIP](https://github.com/1910176/visual-archive-search/raw/87aeeaceba7c4f0ac80ba2073f662d8021b641b6/examples/THV-Search-Demo.zip)。该版本沿用包内的目录与命令。
