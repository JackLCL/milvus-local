# C2 修复包启用认证后的独立对照

在准备好镜像及依赖后，从仓库根目录执行 `bash experiments/c2_acceptance/auth/run.sh`。可将结果目录作为首个参数，默认使用 `.cache/accept/auth`。依赖同级 admin 套件的镜像和二进制校验、Compose 夹具及 gRPC 拦截器。全程使用独立的网络、临时 HOME 和空的 Compose 项目，不读取现有实例凭据。每个端点使用独立随机的初始管理员密码及普通用户密码。运行期间仅保留临时配置，清理时删除测试数据。

1. C2 使用原始 `milvus status --json` 初始化临时目录，在生成的 `~/.milvus/current/configs/user.yaml` 中设置 `common.security.authorizationEnabled` 并指定临时 `defaultRootPassword`。这是原生配置读取路径，当前 Local CLI 没有专用认证选项。用原始 `milvus --json` 启动，独立发起带凭据的请求确认真实可用性。
2. Compose 使用等价的环境变量启动 3.0.8，确认默认 RocksMQ。两个环境均用 PyMilvus 创建库内的两个集合、两名普通用户和一个受限角色。通过 SDK 生成的 gRPC 接口检查匿名认证、授权前后可见行、跨用户与跨集合拒绝、禁止删除、撤销权限、重新授权及撤销角色。另验证匿名和已认证的 REST 集合列表。只验证这些场景，未验证全部权限、管理员端口、TLS 或底层存储隔离。
3. 单独记录 C2 命令行的退出码、耗时、状态、停止结果和集合列表 HTTP 状态抽样。耗时为收到子进程退出结果的观测值。C2 再用另一个空 HOME 单独测试 `COMMON_SECURITY_AUTHORIZATIONENABLED=true` 是否透传，避免把配置入口差异误归为服务端缺少认证。
4. 结果目录的 `summary.json` 中，`auth_ok` 表示 27 个双端用例符合预期，`cli_ok` 表示启动和状态均就绪且可正常停止，`env_override_effective` 只描述环境变量接入方式。每个 `run-*` 子目录保留该轮可核实记录。退出码 2 表示已完成比较且发现失败项，1 表示夹具或运行异常，0 表示权限与 CLI 均通过。

源码核对位置包括 `cmd/milvus/process.go` 中的 `post`、`probe` 和 `wait`，以及 `cmd/milvus/config.go` 中构建子进程环境的 `prepare`。
