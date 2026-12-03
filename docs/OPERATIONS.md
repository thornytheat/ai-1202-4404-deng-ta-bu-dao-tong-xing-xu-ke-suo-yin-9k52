# 值班操作

步道签发员可在终端用 `PYTHONPATH=src python3 -m beaconpermit demo --dirty` 复核登记册变更。

1. 查看 `initial` 下的业务结果及其版本。`changes.feed.rejected` 列出应退回的数据行。
2. 使用 `current.binding` 核对新目录、词典、限制和观测世代。`signals.reason` 告知某个建议所用的兜底来源。
3. 使用新的请求编号重试被版本变化拦下的回读。若需要恢复目录内容，先通过 `versions` 取当前世代，再用 `load restore` 提交恢复请求。
4. 改线入口上线前，用 `load signoffs` 提交巡护验收。`reroutes` 里的 `held` 表示还缺验收，`basis` 写明缺入口自身、沿途路标还是岔口走向；`fallback` 表示当前仍按原走法放行。验收齐备后改线入口才会替代原入口。
5. 改线撤回后，迟到的验收记录可以照常入库，但不会让已撤回入口重新上线；签发重试同样按当前目录头判定。两份互不影响的草稿可按各自编号分别签发，签发顺序不影响结果。

`sample_data/working_register.json` 是值班开始时的登记。`sample_data/operational_changes.json` 给出来源重发、冲突条目、过期时段及迟到的观测。`sample_data/reroute_register.json` 演示改线验收：两条步道共用岔口，东线验齐先发布，北线缺自身入口验收仍按原走法放行。运行目录 `state/` 存放 SQLite 持久化数据。启用多进程查询时只共享数据库卷，避免运行中复制 WAL 文件。
