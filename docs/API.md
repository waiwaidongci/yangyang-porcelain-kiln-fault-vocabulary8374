# HTTP 接口

| 方法 | 路径 | 响应 |
| --- | --- | --- |
| GET | /health | 数据库就绪状态与 WAL 模式 |
| GET | /v1/actions | 可执行的业务动作名 |
| POST | /v1/actions/{action} | 执行 JSON 对象并返回 result 及 replayed |
| GET | /v1/audit?limit=25 | 最近已提交动作，limit 可取 1–100 |

POST 请求使用 application/json 和固定 Content-Length，最多 256 KiB。错误返回
`{"error":{"code":"…","message":"…"}}`。400 表示请求格式错误，404 表示路由或动作
不存在，409 表示状态冲突，422 表示业务参数非法，503 表示暂时不可用。

只有明确声明可重放的动作才使用 Idempotency-Key。业务读取始终重新读取状态或权限。
审计接口只返回动作、时间和输入摘要。

## 盲评底稿与公报

| 动作 | 输入要点 | 响应 |
| --- | --- | --- |
| `open-proof-sheet` | `sheet`（可选）、`from_generation`、`to_generation`、`query` 或平铺查词条件、可选 `limit` | 冻结的 `card_ids`、`total_count`、`changed_count`、`changed_share` |
| `read-proof-sheet` | `sheet` 或同一组条件与代次、可选 `limit` | 同上；`display_count` 只截断 `cards` |
| `open-blind-round` | `round`、`sheet`、可选 `cards`（默认全部，至多 12） | 冻结的 `circled` |
| `read-blind-round` | `round` | 冻结的 `circled` |
| `publish-blind-bulletin` | `round`、`issue_no`（可选）、`submissions` 或 `issues` 批 | `status`、`printed_columns`、`blank_columns`、逐栏 `value`/`blank`、`counts` |
| `read-blind-bulletin` | `issue_no` | 出刊快照；重试 `replayed=true` |
| `list-blind-bulletins` | `round` | 本轮 `issues` 与 `count` |

`submissions` 的每一项可给 `party`（`kiln`/`proof`，也认 `工序`/`词族` 等别名）、
`minimum`（最少要登栏数）和 `columns`；每栏含 `id`、可选 `name`/`party` 与
`cards`（卡号列表）。也可把两稿分别放在 `kiln_columns`/`proof_columns`，或直接
在请求顶层给 `columns` 并在每栏声明 `party`。`issues` 为并发送刊的多期列表，
每项结构与顶层相同。`read-proof-sheet`、`read-blind-round`、`read-blind-bulletin`
与 `list-blind-bulletins` 为只读动作。
