# HTTP 字段

启动前设置 CATALOG_VIEWER_TOKEN、CATALOG_EDITOR_TOKEN 和 CATALOG_PUBLISHER_TOKEN，三个值须各不相同且至少 24 字符。
通过 Authorization: Bearer … 传递凭据。服务监听回环地址时，可直接从同机调用。各角色可用 CATALOG_<ROLE>_ACTOR 绑定稳定业务账号。

| 方法 | 路径 | 输入或作用 |
|---|---|---|
| GET | /healthz | 运行时版本、SQLite 日志模式和当前发布 |
| GET | /v1/profile | 项目场景、查询样例和操作名称 |
| POST | /v1/search | query 对象和可选 observe 布尔值，记录曝光后返回 impression_id |
| POST | /v1/feedback | impression_id、item_id、event |
| GET | /v1/deltas | after、ceiling、limit，游标页只含变更元数据 |
| GET | /v1/releases | 版本、策略摘要和草稿状态 |
| POST | /v1/preview | revision、可选 examples 数组 |
| POST | /v1/ingest | 一个或多个具备 id 和单调 sequence 的 events |
| POST | /v1/stage | policy 对象 |
| POST | /v1/publish | revision、expected_generation、可选校验字段 |
| POST | /v1/rollback | expected_generation、target_generation |
| POST | /v1/operate | command、payload、expected_generation |
| GET | /v1/audit | after |
| GET | /v1/measurements | generation；响应含 shift_handover 交班支援块 |

变更请求需指定 Idempotency-Key。同账号使用相同键重放内容会读回原结果。换内容须换键。
输入错误、未授权、版本冲突分别返回 400、401/403、409。错误响应带 error 和 message。

## 变更发布

导入采用按记录单调递增的序列号。同序列重放只允许内容完全相同。撤回使用 withdrawn=true。
把一页的 ceiling 和返回的 after 带到下一页，可以稳定遍历一次相同的草稿输入区间。

线上返回 generation、revision 和 snapshot，可复核实际使用的发布、策略和文档快照。
预览在同一事务上读取草稿输入和策略。发布可以比较 expected_high_water、expected_checksum 或 expected_preview_checksum。
同时指定 examples 和 require_match=true 时，发布要求每条业务样例命中预期首条结果。
发生写竞争时，先读当前发布，再由操作人决定是否重新提交。

回滚使用目标历史版本的成员范围，在里面使用现行记录和现行策略。已撤回的数据继续保持撤回。

可观察查询把命中结果挂到当时的 generation。回执只接受实际曝光的条目及同一身份，重复事件计一次。

成效查询在同一事务快照上比较本版与上版。shift_handover 块给出交班机动席的建议支援（recommendation：上版或本版，取办结率较低的一版）、办结率差（completion_rate_delta_ppm，百万分点，与实际接待和办结凭条相差不超过 0.05），以及各版接待、办结、放弃、已结清和待回传计数。已选好材料而凭条未到的接待在 case_receptions 里标为待回传，凭条收妥后标为已结清；scenarios 预演这笔接待办结或放弃后的建议。只有查到材料的来电计入接待。晚到的凭条归属最初接待它的版次，回传中断后重试不重复计办结。成效查询按观测水位缓存，凭条写入即失效，交班时多台服务台并发查同一对版次也能在 20 毫秒内返回。

如果导入草稿或回滚后的在线成员范围与输入不一致，业务操作返回版本冲突。发布员明确发布后，业务操作才会继续。
