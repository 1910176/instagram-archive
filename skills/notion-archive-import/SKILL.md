---
name: notion-archive-import
description: 将已校验的 Instagram 归档 ZIP 分批导入 Notion 图库。按稳定编号查重、试传、回读、续传和审计，保留原帖顺序与视频占位。
---

# Notion 图库导入

输入为已验收的原版 ZIP、批号和首帖在全局队列中的位置。每个轮播位置建一张卡。已有图卡按编号核对，保留人工标注。GitHub 公开发布设置不改变 Notion 的访问范围。

## 1. 离线预检

从当前 Skill 目录运行，需要 Python 3.12 和 Pillow。用新的工作目录保存本批状态。以下示例中，首帖是队列第 21 帖，第一格的排序值为 2101。

```bash
python3 scripts/archive.py prepare "$HOME/archive-work/SAMPLE-02" \
  --archive "$HOME/sample-02.zip" --batch SAMPLE-02 --start 21
```

- 核实原包来源及 SHA-256。检查 `posts.jsonl`、阅读卡、文件路径、图片摘要和尺寸、原始页序、翻译及 UTC 排序。完整视频额外需要 ffprobe。不得依据文件名补造缺失页。
- 本地 `manifest.json` 记录固定编号、文件和待复核项。原包、批号、起点或处理策略变化时另建目录。任何顺序或译文冲突先核实。
- 预设单文件上限为 5 MiB。超限照片将原件保留在原始 ZIP，仅向 Notion 上传单独核验的同尺寸 JPEG 阅读副本。缺视频只写占位。不得把 ZIP 当作图卡附件。

## 2. 配置连接器

[scripts/import.js](scripts/import.js) 导出异步 CommonJS 函数。由具备 Notion 权限的宿主注入 `tools`，上传使用 curl 和连接器签发的一次性票据。不要在源码里填真实页面地址、票据或凭据。下例的 `local` 和 `tools` 由宿主提供。

```js
const importArchive = require('./scripts/import.js')
const cfg = {
  mode: 'plan', batch: 'SAMPLE-02', author: '@sample',
  scripts: local.scripts, work: local.work,
  dataSource: local.dataSource, allView: local.allView,
  batchView: local.batchView, albumRoot: local.albumRoot,
  home: local.home, homeTitle: local.homeTitle,
  index: local.index, progress: local.progress,
  size: 10, groups: 1
}
const preview = await importArchive(cfg, tools)
```

| 配置 | 要求 |
|---|---|
| scripts、work | Python 脚本目录与预检目录的绝对路径。宿主应提供 POSIX shell、exec_command 和 write_stdin |
| dataSource、allView | collection:// 数据源和没有过滤条件的 view:// 全库视图。按游标读完全部记录 |
| batchView | 同一数据源，仅按本批过滤，按「顺序」升序排列 |
| albumRoot、home、homeTitle | 私人相册父页 ID、批次首页 ID 和准确标题。核实父子关系 |
| index、progress | 首页下两个不同的页面 ID。原帖索引标题包含「原帖」及批号数字，进度标题包含「进度」及完整批号 |
| tools | 适配 [脚本](scripts/import.js) 中的 Notion fetch、query_data_sources、create_file_upload、create_pages、update_page 和 get_file_content 调用。多工作区可传 workspace |

核对字段类型。画面为标题，编号、帖子、文件、配文为文本，顺序为数字，原帖为 URL，发布日期为日期，图片为文件，批次、分析状态、类型为单选。预先配置本批、待分析和本批媒体类型选项。

## 3. 分批执行与验收

1. `plan` 只比对全库编号和排序值。发现跨批重复、占号、附件不符或写入结果不明时先核实，禁止盲目重试。
2. 核实私人目标、写入范围和预检警告后，设 `notionPrivateVerified: true`，有已处理警告时加 `warningsReviewed: true`。调用 `import` 先试传一张，回读属性、正文和文件字节。
3. `resume` 依据数据库现状继续，默认每次 1 组、每组 10 格，单组最多 12 格、最多 4 路并发。每组回读并保存进度，整帖完整后补原帖索引。若返回 left，仍有待处理记录。
4. `audit` 不写远端。核对全库数量、逐格属性、原帖索引和文件抽样。需要回读全部附件时传 `deep: true`。以回读结果为准，分别报告占位、阅读副本和原件。
5. 使用 `python3 scripts/archive.py export "$HOME/archive-work/SAMPLE-02"` 导出本地 CSV。工作目录、票据和回执不提交。通过验收后，按[视觉标注流程](../visual-material-annotation/SKILL.md)处理待分析卡片。
