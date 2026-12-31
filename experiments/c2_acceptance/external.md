# C2 外部实验的离线证据验收

`external.evaluate(root, engine, release)` 只读取 `root/external/` 里的本地文件。每项使用同名的 JSON 摘要和非空的原始日志，例如 `operator_k8s.json` 与 `operator_k8s.log`。未提交 JSON 为 `BLOCKED`。提交后如缺少日志、校验失败或实测值不符，返回 `FAIL`。完整且通过全部规则才返回 `PASS`。

这一步核对材料一致性。实验执行人与审核人仍需确认原始日志来源、目标环境和签名验证过程。脚本不访问集群、云端或下载站，也不会操作主机电源。单元测试使用临时模拟数据，不计入实测结果。只导出不含凭证、用户数据和访问令牌的记录，日志如需脱敏，先脱敏再计算摘要。

## 共同字段

JSON 顶层为对象。`schema` 为整数 1，`engine_sha256` 固定为受测 C2 的完整摘要，`log_sha256` 对应同名日志字节，`runs` 为下表要求的对象数组。构建指纹见 `identity.json` 的 `engine` 与 `release`。各摘要均为 64 位小写十六进制。行数、PID 和次数用正整数，验收标志用 JSON 布尔值。完整字段示例见 `test_external.py` 的 `records` 函数。

| 文件名 | runs 中的实验 | 必要检查 |
| --- | --- | --- |
| `upgrade_rollback` | 按 stage 排序为 before、upgraded、rollback | 3.0.8 升至更高版本，再回到原始构建。三次的数据、SDK、检索和重开均须核对。填入手改文件数与分钟数，可为零。维护成本由评审人结合实测值判断。 |
| `operator_k8s` | format 各一条 snapshot 和 binlog | Operator 管理的 Kubernetes 集群、Milvus 资源 UID、版本和就绪证据。目标版本 3.0.8。 |
| `saas` | format 各一条 snapshot 和 binlog | 真实 Zilliz Cloud 托管集群 ID、服务版本和两次恢复校验。 |
| `power_loss` | stage 各一条 after_ack、during_index、during_compaction | 通过外部记录独立核对已确认数据的数量和内容。三次断电须对应不同的重启标识。进程强杀不能替代断电。 |
| `public_install` | stage 先 fresh 再 repeat | 同一公开 HTTPS 地址、同一安装包及签名核验、零交互、各一条命令、单服务进程。重复安装后核对 PID 与数据，再停止、重启验证。 |

两种迁移要求使用官方 Milvus Backup 0.6.4，源服务与对象存储关闭后从独立归档恢复。快照沿用索引，Binlog 重建索引。每次 `checks` 都含 source 和 destination 两条记录，分别核对 `rows` 与 `dataset_sha256`。计算数据摘要时按相同规则排序与编码，覆盖逻辑结构、分区、主键、向量和标量、索引定义，排除环境专属实例 ID。

在本目录执行 `python3 -B test_external.py -v` 可离线检查判定器对缺证、删字段、重复阶段、错误数据、非目标环境及正常样本的处理。
