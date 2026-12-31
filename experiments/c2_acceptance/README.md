# Milvus Local v3.0.8-local.2 同版本验收

核对版本化安装包、构建清单和 CLI 的 Local 版本。SDK 与 CLI 的 `version` 仍为 `3.0.8`，CLI 的 `local_version` 为 `3.0.8-local.2`。请保留 `out/milvus-local-v3.0.8-local.2-linux-amd64.run`。

用本仓库生成的 Linux x86-64 包，与原生 Milvus 3.0.8 Docker Compose Standalone 做黑盒对照。Standalone 使用默认 RocksMQ。Local 使用 Woodpecker。测试分别创建临时实例，只检查行为、数据恢复和迁移，不能据此交换两个实例的工作目录。

## 运行

在仓库根目录按项目说明构建。需保留 `out/milvus`、`out/milvus.run`、`out/manifest.json`、`out/release.json` 和 `.cache/engine-v2/core`。核心源码可从上游固定版本压缩包解出，不依赖 Git 历史。准备测试依赖和同版镜像后运行以下命令。结果目录必须是新的，运行期间不要替换待测文件。

```bash
bash tests/setup.sh
out=".cache/accept/core-$(date +%s)"
bash experiments/c2_acceptance/run.sh --core "$out"
```

- 测试环境需要 Linux 用户、网络和 PID 命名空间、`ip`、`slirp4netns`、本机 Docker 和 Compose v2、uv、Go、Java、Maven、Node.js 和 npm。测试依赖包括 `.cache/testsdk`、官方 Milvus Backup 0.6.4 和镜像测试使用的 `out/compact-v2/lingua-3.0.8-amd64.bin`。两个冷启动场景需能通过 HTTPS 访问 static.crates.io。缺少 3.0.8 版 Go 协议时脚本会先从模块仓库下载。
- `--core` 为默认模式，涵盖安装与错误处理、单进程及重复启停、客户端与管理、RPC 与 HTTP 入口、功能、鉴权、复制、恢复中断、写入确认后崩溃、备份及双格式迁移。Local 不接收外部数据库地址。Compose 使用独立临时项目、回环端口及测试凭据。
- `--full` 在核心测试之外，顺序执行 1 核 512 MiB 运行、磁盘压力下确认写入和满盘恢复。每项使用新建的 1 GiB 文件作为 ext4 回环文件系统，需要 cgroup v1、两个可用逻辑核、`mkfs.ext4` 和非交互式 sudo 挂载权限。没有这些条件时先运行核心模式，未执行项列在 `not_run`，不会记录为通过。
- 安装器、引擎、包大小及源码输入分别通过清单和摘要交叉核对。本轮选择写入 `identity.json`。13 个源码文件使用上游锁定版本的 SHA-256，HTTP v2 处理器也允许本仓库的指定补丁版本。另提取同版容器中的原生程序核对 149 个 RPC 描述符。局部源码校验仅覆盖列出的文件，不能证明整个构建链的来源。
- 结果中的 `cases.csv` 记录用例，`rpc.csv` 记录入口响应和两端正向证据。两边共同报错、上游未实现和单节点无法执行的操作分开计数。入口响应一致不能证明该功能成功。完整安装、故障和迁移的原始校验保留在各自子目录中。
- 备份检查从真实本地实例取数，源端及其对象存储关闭后再分别恢复到两个全新的 Compose 实例。检查 snapshot 与 binlog 两种路径、字段、分区、索引、浮点向量、删除与更新、自动主键及备份后新增行的隔离。
- 运行器退出 0 表示本次选中的本地检查全部通过。1 表示有 FAIL 或 BLOCKED，包括管理探针及 RPC 正向证据门槛。2 表示汇总时发现缺失或无法比较的证据。预检或夹具启动也可能在生成报告前直接失败，不能凭退出码判定可用。请核对 `acceptance.json` 的 `gates`、`counts` 和 `errors`。
- `external-status.json` 单列跨版本升级回滚、Operator、SaaS、物理断电和公开渠道安装。外部证据缺失时记录 BLOCKED，不影响本地结果。验收脚本不会代为连接这些外部目标。导入证据规范见 [external.md](external.md)。

可以用环境变量 `MILVUS_LOCAL_MAX_DOWNLOAD_BYTES` 指定下载体积的严格上限，按字节比较。不设置时只记录包大小。离线复核时请使用与测试时相同的预算。

## 离线复核

在可信的结果副本上运行。保留 `identity.json`、`stages.txt` 及各分组的 JSON 和 JSONL。不要共享含私有配置或临时凭据的原始日志和失败工作区。复核程序只使用 Python 标准库。它重建本地与外部汇总及两个 CSV 文件，负向测试在独立临时目录修改副本。

```bash
bash experiments/c2_acceptance/run.sh --report "$out"
C2_EVIDENCE="$out" python3 -BS experiments/c2_acceptance/test_report.py
python3 -BS experiments/c2_acceptance/test_external.py
```

核心模式的负向测试跳过两项只对完整模式有意义的 1C 证据检查。外部检查自测使用合成数据，不计入产品验证结果。
