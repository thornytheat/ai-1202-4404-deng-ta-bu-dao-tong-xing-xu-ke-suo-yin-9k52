# 灯塔步道通行许可索引接口约定

## 查询

请求使用 JSON 对象。`request_id` 在同一读者下唯一，完全相同的重试读取已签发回执。`subject` 关联同一次业务，`text` 是原始查询。`district`、`category` 可限制地区与入口分区，`wind_grade` 描述请求规格。`amount` 与 `limit` 为正整数。`from_request` 关联本读者同一业务的前序回执。

`at` 是 UTC Unix 秒，可省略。目录、词典、观测和验收取当时版本。历史请求仍需通过现在的授权和禁令。目录条目、关闭令、验收记录和有效期均按 `[opens, closes)` 与采样/交付双时点判断。

## 目录与限制

一个目录条目由 `identifier`、`title`、`detail`、`source`、`district`、`category`、`tags`、`audience`、`opens`、`closes`、`capacity`、`wind_grade`、`quality`、`fallback`、`flags` 和 `partner` 给出。`sequence` 为来源端单调游标，`upsert` 替换条目，`withdraw` 保留游标并移出当前目录。`fallback` 的单位为 km/h，在没有可用观测时使用。入口风级承载和小组人数同时满足。

`POST /api/admin/stage` 使用 `draft, expected_generation, changes` 准备增量，`publish` 使用 `draft, effective_at` 签发，`restore` 使用 `target_generation, expected_generation, effective_at` 恢复旧内容并保留当前游标。相同编号和版本的相同操作可重试，提交到旧世代会得到 409。签发时草稿自己的行会按当前目录头逐条重放：两份互不影响的草稿分别生效，不会互相覆盖；同一入口上落后的行判 `stale_row_sequence`，不会回滚已发布的新内容。`restrictions` 用 `rules` 全量替换现行限制，包含 `kind, selector, subject, opens, closes, reason`。授权的 `subject` 为 `principal:role`，角色须出现在条目 `audience`。

### 改线与验收

条目可带 `route` 描述改线后的入口：`previous` 指向原通行入口，`markers` 列出沿途路标，`junction` 与 `heading` 给出共用岔口和该步道在此岔口的走向。带 `route` 的条目在验收齐备前不会顶替 `previous`；检索仍返回原来能通行的走法。

`POST /api/admin/signoffs` 用 `rows` 追加巡护验收，包含 `identifier, kind, marker, heading, signed, received, origin`，`kind` 为 `entrance`、`marker` 或 `junction`。与观测一样，`signed` 和 `received` 都不晚于查询时才可用。入口自身、沿途每个路标以及岔口在 `heading` 走向上的验收都齐备后，改线入口才发布，并替代其 `previous`。多条步道共用的同一岔口按岔口标识与走向共享：任一已验齐的步道验过该走向即可，无需每条步道各走一遍；另一条只缺自身路标或入口验收的步道仍按原走法放行，回执的 `reroutes.items[].basis` 写明判定依据。改线撤回后，迟到的验收记录或签发的重试都不会让它重新上线。

## 检索与在线特征

主通道采用稀有词覆盖，只统计可见且通过准入的目录。第二候选来源为 `phrase_chain`。系统以 `weight / (rrf_floor + rank)` 合并两个通道，原始分数不跨通道直接比较。名次和平分按标识稳定打破。

`observations` 用 `rows` 追加 `gust_kmh`，包含 `identifier, field, sampled, received, schema, unit, value, origin`。`lexicon` 用 `entries` 提交 `source, target, priority, scope`。两者均带 `expected_generation` 与 `effective_at`。第 2 版使用 km/h，第 1 版的 m/s 按 `legacy_factor` 转换。采样与交付两时刻都不晚于查询时才可用，并受 `feature_ttl` 约束。按近三次有效观测的衰减权重平滑，版本兼容后再汇总。

## 签发与反馈

`trail_entrances` 是最终列表，`selection` 是给海岸巡护员的业务摘要。`reroutes` 给出改线判定：`items` 逐条列出入口自身、沿途路标与岔口的验收状态和 `basis`，`published`/`fallback`/`held` 分别标识已发布改线、回退原走法和仍在待验收的条目。`rejected` 给出过滤原因汇总，未授权条目不参与候选统计。`binding` 记录目录、词典、限制、观测和验收版本。上游换版后旧回执返回 `edition_changed`，客户端以新请求编号重新查询。反馈字段为 `request_id, action_id, kind, item_id, note`，同一 `action_id` 可安全重试。
