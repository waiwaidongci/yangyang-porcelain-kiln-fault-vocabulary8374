# 受烧成阶段和窑温带约束的瓷釉缺陷工单短词的操作演示

在工程根目录对新库运行 `python3 -m service --db state/demo.sqlite3 demo`。输出逐步列出结构化响应。使用 `python3 -m service actions` 获取其余操作，`check-firing-clause-overlaps` 是一个可单独调用的业务入口。按下表准备前置状态后，再执行该动作。

| 步骤 | 动作 | 核对字段或状态 |
| --- | --- | --- |
| 1 | `stage-kiln-fault-sheet` | `accepted`、`rejected` |
| 2 | `source-rejections` | `rejected` |
| 3 | `publish-kiln-vocabulary` | `generation`、`applied` |
| 4 | `resolve-kiln-fault` | `outcome`、`scope`、`generation` |
| 5 | `check-firing-clause-overlaps` | `status`、`violations`、`generation` |
| 6 | `record-kiln-rewrite` | `outcome` |
| 7 | `open-repair-case` | `created` |
| 8 | `resolve-repair-case` | HTTP 409 |
| 9 | `stage-kiln-fault-sheet` | `accepted`、`rejected` |
| 10 | `preview-source-correction` | `cleared_locations` |
| 11 | `publish-kiln-vocabulary` | `generation`、`applied` |
| 12 | `check-firing-clause-overlaps` | `status`、`violations`、`generation` |
| 13 | `resolve-kiln-fault` | `outcome`、`scope`、`generation` |
| 14 | `replay-reading-trace` | `changed`、`outcome` |
| 15 | `resolve-repair-case` | `status`、`report` |
| 16 | `review-reading-trace` | `review_sequence` |

盲评底稿与公报另有可重放样例 `fixtures/north-kiln-blind.json`
（`python3 -m service demo --scenario fixtures/north-kiln-blind.json`）。两版都命中
`white pepper` 的两张词卡；第二版换过复核动作，因此 `compare-lookup-window`
在显示张数限为一时仍报出 `revised`。随后开底稿（`total_count=2`、
`changed_share=[1,2]`），圈出两张卡，两稿各交一栏并各要求至少一栏，出刊时两栏
都给确数；`read-blind-bulletin` 凭期号回读卡号范围与留白。
