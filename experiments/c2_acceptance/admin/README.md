# C2 与 Compose 管理功能对照验收

在仓库根目录运行，输出路径可选。脚本只新建和销毁自己的临时实例，不接收外部连接地址。

```bash
experiments/c2_acceptance/admin/run.sh
.cache/testsdk/venv/bin/python -B experiments/c2_acceptance/admin/test_compare.py
```

- 可用第一个参数指定结果目录，离线回放用同一目录作为环境变量 `ADMIN_OUTPUT`。默认目录为 `.cache/accept/admin`。测试目的为功能对照，不用于性能排名。
- 依赖已准备的 PyMilvus 3.0.7、MinIO Python 客户端、Linux unshare、Docker Compose、本机缓存镜像与 `out/milvus`。固定 3.0.8 并读取受测包清单，比较前校验。C2 使用单独的网络、PID 和用户命名空间及临时 HOME。Compose 由 `tests/sdk/targets.py` 创建随机项目，确认默认 RocksMQ。备份和批量导入相关对象只在新建的测试桶内操作。
- 每轮独立目录 `run-*` 记录两端的原始状态、逐项 JSONL、私有诊断日志和配对结果。根目录的 `summary.json` 和 `cases.csv` 是最近一次**完成比较**的结果，核对其中的 `run` 与本轮打印路径，勿误用上轮结果。子目录内的 `local.json` 和 `compose.json` 含完整的实际请求方法和状态序列。重试、轮询次数允许不同，比较各场景的 RPC 与返回码集合及已选业务字段。
- 退出 0 代表已比较的场景无端间差异、未触发断言或覆盖缺口。退出 1 代表环境或采集失败，2 代表差异、测试错误、共同的非预期结果或覆盖回退。离线测试通过注入漏测、改行、改码、SDK 本地拦截和共同错误，验证比较器能拒绝异常。

## 读数与边界

`equal_success` 表示成功且选定返回值一致，`equal_rejection` 表示预期的错误码一致。`equal_probe_error` 和 `equal_unimplemented` 单列，只说明两端返回同一类错误。部分探测有意提交不存在的目标或缺少的参数，不能推断有效输入也会失败。不得将调用覆盖率当成功能通过率。

- 数据库、字段演进、分区、别名、索引、数据读写、资源组、身份及角色、快照、压缩、诊断和文件资源在临时环境内比较。默认未启用鉴权，角色授权和元数据回读无法证明跨用户隔离。恢复同端快照无法证明跨版本或跨环境迁移。
- TTL 使用 4 秒有效期，先读到数据再验证过期。S3 批量导入使用 10 条确定性向量，分别断言任务完成、行数和最终可查主键。异步导入成功后最多再等 35 秒观察数据可见性，查看私有日志中的 `bulk.visibility` 了解首查和重试。该场景不承诺任务成功时立即可见。
- 外部快照导出/恢复、外表刷新、非法任务和不可用接口只做响应探测。RLS、Storage V3 与管理服务未启用或未实现时单独说明。多节点调度、数据复制、云端迁移、故障恢复和完整权限边界仍需独立用例。

## 复核步骤

1. 检查两端 `version`、`identifier` 和 `sdk`，确认 `coverage_ok`，确认 `counts` 无 `test_error`、`difference`、`both_unexpected`。
2. 对比各场景的 `local_wire`、`compose_wire` 和业务字段，关注状态码相同但返回数据不一致的请求。无任何实际 RPC 记录的用例按测试错误处理。
3. 以具体调用为单位复核 `equal_probe_error` 原因。若端上返回 gRPC UNIMPLEMENTED，仅探测用例可进入 `equal_unimplemented`，预期可用的功能对两端都失败仍会触发失败退出。
