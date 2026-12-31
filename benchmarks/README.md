# 本地检索测试

`bench.json` 是 6 组命令行测试的汇总。`ab.json` 是“私聊转发＋麦克风”的全文预筛对照结果。两个文件来自项目实际快照，均只保留计数和耗时。这里没有真实图卡和原库。

从仓库根目录运行以下命令。示例仅有 12 条虚构记录，用于检查执行过程、筛选行为和输出格式。

```bash
python3 retrieval/search.py build examples/sample.json
python3 benchmarks/benchmark.py retrieval/search.py retrieval/archive-search.sqlite --runs 3
python3 benchmarks/compare_fts.py retrieval/search.py retrieval/archive-search.sqlite --runs 3
```

请使用带 FTS5 trigram 的 SQLite 运行第三条命令。对照程序把数据库复制到两个临时文件，在其中一个副本上关闭全文预筛标志。它会检查两种模式的匹配总数、返回结果与顺序。它没有测量索引构建时间、磁盘占用、网络延迟或图片理解准确率。小样本的全文查询可能比直接比对子串更慢。

完整测量时给出对应的检索脚本和只读快照路径。命令行基准默认每组 20 次，全文预筛对照默认每种模式 30 次。均另有一次不计时的预热。P95 取升序排列中排在 ceil(0.95 × n) 的数值，从 1 开始计数。

- `hard_filter_count` 为 SQL 结构化筛选后行数。
- `fts_candidate_count` 为关键词预筛后行数。未触发全文索引时可与上一项相同。
- `match_count` 为字段复核后总数，尚未应用同组数量上限。
- `returned` 为最终输出条数。
- `search` 取搜索函数内部时钟。`cli` 包括 Python 子进程启动与结果传输。
