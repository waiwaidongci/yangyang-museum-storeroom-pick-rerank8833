# 库房藏品空运输盒取送任务的操作演示

在工程根目录对新库运行 `python3 -m service --db state/demo.sqlite3 demo`。输出逐步列出结构化响应。使用 `python3 -m service actions` 获取其余操作，`rerank-storeroom-picks` 是一个可单独调用的业务入口。按下表准备前置状态后，再执行该动作。

| 步骤 | 动作 | 核对字段或状态 |
| --- | --- | --- |
| 1 | `stage-storeroom-transfers` | `accepted` |
| 2 | `publish-storeroom-pick-catalog` | `version` |
| 3 | `measure-storeroom-path-locks` | `revision`、`incident_count` |
| 4 | `rerank-storeroom-picks` | `status`、`revision` |
| 5 | `measure-storeroom-path-locks` | `revision`、`opened` |
| 6 | `diagnose-incidents` | `incident_count` |
| 7 | `release-storeroom-picklist` | HTTP 409 |
| 8 | `rerank-storeroom-picks` | `status`、`options` |
| 9 | `measure-storeroom-path-locks` | `revision`、`closed` |
| 10 | `compare-invariant-residuals` | `changed_rule_count` |
| 11 | `rerank-storeroom-picks` | `status`、`revision` |
| 12 | `release-storeroom-picklist` | `status`、`revision` |
| 13 | `inspect-release` | `current_validity` |
