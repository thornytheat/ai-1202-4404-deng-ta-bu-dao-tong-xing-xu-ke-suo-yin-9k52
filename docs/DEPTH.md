# 灯塔步道通行许可索引的数据处理

- 领域 AI/ML / 搜索与推荐

## 功能模块

| 模块 | 操作 | 对外入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| M1 词典与上下文 | 输入“栈道通行”，查找当前有效叫法“步道入场”并保留位置。 | lexicon | `src/beaconpermit/trail_names/contracts.py` `src/beaconpermit/trail_names/phrases.py` `src/beaconpermit/trail_names/service.py` | `tests/test_trail_names.py` |
| M2 目录增量与签发 | 步道签发员隔离坏行，签发或恢复灯塔步道通行时段许可相关名册。 | stage、publish、restore | `src/beaconpermit/permit_publication/contracts.py` `src/beaconpermit/permit_publication/changes.py` `src/beaconpermit/permit_publication/service.py` | `tests/test_permit_publication.py` |
| M3 准入和限制 | 入口风级承载和小组人数同时满足。窗口与限制版本按请求时刻读取。 | restrictions | `src/beaconpermit/coastal_closures/contracts.py` `src/beaconpermit/coastal_closures/eligibility.py` `src/beaconpermit/coastal_closures/service.py` | `tests/test_coastal_closures.py` |
| M4 候选发现 | 在可见条目上构建倒排表，结合当前业务的第二个候选来源。 | permit | `src/beaconpermit/entrance_lookup/contracts.py` `src/beaconpermit/entrance_lookup/matching.py` `src/beaconpermit/entrance_lookup/service.py` | `tests/test_entrance_lookup.py` |
| M5 特征兼容 | 按采样和到达双时点读取阵风公里时速，并提供明确的目录兜底。 | observations | `src/beaconpermit/gust_observations/contracts.py` `src/beaconpermit/gust_observations/history.py` `src/beaconpermit/gust_observations/service.py` | `tests/test_gust_observations.py` |
| M6 业务裁决 | 按照目录、匹配证据和实测信号编排撤单回滚后仍安全开放的步道入口。 | permit | `src/beaconpermit/access_windows/contracts.py` `src/beaconpermit/access_windows/selection.py` `src/beaconpermit/access_windows/service.py` | `tests/test_access_windows.py` |
| M7 签发和回读 | 生成撤单回滚后仍安全开放的步道入口的可追溯摘要，根据实时生效版本校验反馈与回读。 | receipt、feedback | `src/beaconpermit/entry_notice/contracts.py` `src/beaconpermit/entry_notice/audit.py` `src/beaconpermit/entry_notice/service.py` | `tests/test_entry_notice.py` |
| M8 改线验收 | 按入口自身、沿途路标与共用岔口走向的巡护验收结果决定改线入口能否先发布，未验齐时保留原走法。 | signoffs | `src/beaconpermit/inspection_signoff/contracts.py` `src/beaconpermit/inspection_signoff/history.py` `src/beaconpermit/inspection_signoff/service.py` | `tests/test_inspection_signoff.py` |

## 边界与回归验证

| 编号 | 场景 | 常见错误 | 处理方式 | 实现 | 用例 |
|---|---|---|---|---|---|
| TRAP-19 | 同一短语有多个词条 | 解析顺序左右最终词 | 显式优先级和稳定平局规则 | `src/beaconpermit/trail_names/service.py` | `tests/test_trail_names.py::TestGlossary::test_competing_rules_have_deterministic_priority` |
| TRAP-23 | 相邻窗口共用边界 | 边界时刻重复放行 | 按半开区间读取有效窗口 | `src/beaconpermit/coastal_closures/eligibility.py` | `tests/test_coastal_closures.py::TestEligibility::test_adjacent_windows_are_half_open` |
| TRAP-26 | 两位审核员准备同一版增量 | 迟到签发覆盖新目录 | 发布时比较目录世代 | `src/beaconpermit/permit_publication/service.py` | `tests/test_permit_publication.py::TestEdition::test_concurrent_review_cannot_overwrite_newer_generation` |
| TRAP-35 | 准入条件过滤全部候选 | 空候选仍计算相关性或回退旧结果 | 掩码后无结果直接返回原因 | `src/beaconpermit/entrance_lookup/service.py` | `tests/test_service_entry.py::TestBusinessEntry::test_rollback_must_not_resurrect_suspended_result` |
| TRAP-42 | 特征已采集但请求时尚未交付 | 事后看到的读数改变历史顺序 | 同时检查采样与接收时刻 | `src/beaconpermit/gust_observations/history.py` | `tests/test_gust_observations.py::TestSignal::test_future_and_late_arrival_never_enter_early_decision` |
| TRAP-43 | 可见目录为空或没有相关条目 | 空集上错误打分 | 为全过滤与无召回分别编码 | `src/beaconpermit/entrance_lookup/service.py` | `tests/test_entrance_lookup.py::TestRecall::test_empty_corpus_and_zero_relevant_terms_are_distinct` |
| TRAP-45 | 混用全角标识、组合重音与符号 | 替换时偏移落在相邻词 | 每个词保留原文位置范围 | `src/beaconpermit/trail_names/phrases.py` | `tests/test_trail_names.py::TestGlossary::test_original_offsets_with_fullwidth_and_combining_mark` |
| TRAP-50 | 两个通道原始分数尺度不同 | 原始分值较大的路线盖过其他候选 | 按名次融合并用固定输入对账 | `src/beaconpermit/entrance_lookup/matching.py` | `tests/test_entrance_lookup.py::TestRecall::test_reciprocal_rank_resists_raw_score_scale` |
| TRAP-53 | 无关的长查询和当前请求混跑 | 跨请求状态影响当前分数 | 每个查询用自己的词集合与上下文 | `src/beaconpermit/entrance_lookup/service.py` | `tests/test_entrance_lookup.py::TestRecall::test_prior_query_does_not_change_scores_for_current_request` |
| TRAP-54 | 更新词典、目录或权限后继续使用旧回执 | 新版本仍返回旧候选或旧证据 | 为索引键和回执绑定上游版本 | `src/beaconpermit/entry_notice/audit.py` | `tests/test_entry_notice.py::TestReceipt::test_stale_receipt_rejected_even_on_repeat` |
| TRAP-61 | 两位签发员同时提交互不影响的改线 | 后签发的草稿整体覆盖先前的目录 | 签发时按当前目录头逐条重放草稿行 | `src/beaconpermit/permit_publication/changes.py` | `tests/test_inspection_signoff.py::TestIndependentDrafts::test_two_drafts_that_do_not_touch_the_same_entry_both_land` |
| TRAP-62 | 改线入口验收未齐就上线 | 检索给出无法通行的新入口 | 未验齐时保留原走法并给出依据 | `src/beaconpermit/inspection_signoff/history.py` | `tests/test_inspection_signoff.py::TestFailClosedWhileInspecting::test_uninspected_reroute_still_returns_the_original_walk` |
| TRAP-63 | 撤回后迟到的验收或签发重试 | 已撤回入口重新出现在结果 | 以当前目录头重放拒绝落后行，撤回不可复活 | `src/beaconpermit/permit_publication/service.py` `src/beaconpermit/inspection_signoff/history.py` | `tests/test_inspection_signoff.py::TestIndependentDrafts::test_retried_publish_cannot_revive_a_withdrawn_entry` |
| TRAP-64 | 两条步道共用岔口，只有一条验过 | 另一条被重复要求走同一岔口 | 按岔口标识与走向共享验收，缺自身路标者回退原走法 | `src/beaconpermit/inspection_signoff/history.py` | `tests/test_inspection_signoff.py::TestSharedJunction::test_shared_junction_fork_verified_once_unlocks_the_trail_with_no_markers` |

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。
