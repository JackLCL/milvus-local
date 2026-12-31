# 3.0.8 未获正向证据的 RPC 复核

从仓库根目录执行。两个命令分别创建全新的 C2 和 Docker Compose 实例，不连接已有实例。

```bash
checks=experiments/c2_acceptance/rpcmore
out=$(mktemp -d)
bash "$checks/run.sh" "$out/rpcmore"
bash "$checks/stream.sh" "$out/stream"
```

脚本使用 `env.sh` 锁定 C2 构建和本地 Compose 镜像。C2 运行于独立命名空间，使用临时 HOME。Compose 使用随机项目名、环回端口和默认 RocksMQ，结束后删除项目和卷。第一个命令另需本地已缓存的 `python:3.8.20-slim-bookworm` 测试镜像，仅用来提供确定性 TEI 接口，模拟服务复用该次 Compose 测试容器的网络空间且只监听回环地址。

## 单节点套件

`rpcmore/summary.json` 按 19 个 RPC 保存两端响应摘要、断言结果以及固定内核提交的文件路径、行号和文件摘要。源码核对会逐文件比较本地引擎源码与 `core.lock` 对应的上游文件摘要。每端 `met` 检验该场景预期，`positive` 仅表示已有正向功能证据。缺失、两端不同或未满足预期会导致非零退出。

| 分类 | 请求与核对内容 |
| --- | --- |
| 正向功能 | 修改 TextEmbedding 的批大小 8 → 4，读回配置并校验修改前后两条向量。迁移唯一查询节点到新资源组，确认两组可用节点数互换。将已加载副本迁入该组，再检查节点归属和原行。 |
| 上游固定拒绝 | 2 个旧式增删函数接口、8 个行级策略或主体标签接口、2 个旧索引段接口、CalcDistance 和旧式 ReplicateMessage。每个请求检查返回码及预期原因。固定拒绝仅适用于此次锁定的上游构建。 |
| 单机条件不足 | LoadBalance 对空任务返回成功。对真实封存段，源码会从同一副本的候选节点中移除源节点，唯一节点环境无可选目标，因此校验拒绝原因及原数据保留。 |
| 单主保护 | CreateReplicateStream 测试单主拒绝回灌，核对确认数、行数和原生日志中的重复记录数。正向流式验证在下述双实例套件中单独计数。 |

## 双实例复制流

分别测试 C2 → C2、Compose → Compose，每对包含独立的源和目标。用 `UpdateReplicateConfiguration` 并行配置 16 个物理通道和一条源到目标的复制关系。测试客户端使用源端实际写入时间戳截取 `DumpMessages` 的结果，按原始顺序把建表、建索引、加载配置和插入相关的 5 条消息交给目标 `CreateReplicateStream`。这些消息来自单分片测试集合，负载与属性原样转发，双方已设置的拓扑事件不重复发送。

逐条核对目标返回的确认时间戳，检查 `GetReplicateInfo` 返回的检查点已推进至本批次末尾，最后对比两端的主键和完整向量。两个 `*-ticks.json` 保存本次实际确认序列。脚本仅验证有限日志片段的接收与回读。持续自动同步需要单独运行 CDC 角色，参见上游 `cmd/milvus/util.go` 的 `GetMilvusRoles`。未覆盖跨引擎复制、连续故障恢复或主从切换。
