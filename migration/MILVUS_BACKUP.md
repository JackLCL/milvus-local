# 在 Milvus Local 使用官方 Milvus Backup

Milvus Local v3.0.8-local.2 的三条命令直接调用 [Milvus Backup v0.6.4](https://github.com/zilliztech/milvus-backup/releases/tag/v0.6.4)。安装和启动 Local 不下载备份程序，不需要 Docker 或 Python。首次执行有效的备份操作时，CLI 才从 GitHub 下载对应 Linux amd64 或 arm64 的发行包，校验压缩包和可执行文件的 SHA-256。后续每次使用都会复核缓存文件。默认缓存为 `~/.milvus/tools/milvus-backup/0.6.4/milvus-backup`。

内网可以设置 `MILVUS_BACKUP_URL`，指定相同版本和架构的完整官方压缩包，例如 `file:///mnt/mirror/milvus-backup_0.6.4_Linux_x86_64.tar.gz`。也支持 HTTPS 和本机回环 HTTP 镜像。校验失败时会停止。日常运行只有 Local 服务进程，备份操作会短暂启动官方工具。操作期间，其他生命周期命令需要等待操作锁。

## 先备份，再验证恢复

暂停源集合写入。以下例子假设 Local 正在运行，且已有数据。备份目录的父目录需要存在，请在安装目录之外指定一个新目录。省略目录时默认使用当前路径的 `backup`，已有目录不会被覆盖。

```bash
milvus backup ./saved
milvus restore ./saved --suffix _copy
milvus backup ./logs-export --format binlog --filter default.notes --json
```

原名恢复适合空实例。同一实例请使用后缀，命令不会请求删除或覆盖同名集合。要搬到另一台机器，把整个目录连同 `receipt.json` 复制过去，在目标 Local 启动后执行 `milvus restore ./saved`。可先关闭原实例。文件 SHA-256 能发现损坏，无法证明来源，请只恢复可信归档。

- 默认 `snapshot` 会先在源端自带的对象存储中生成 `backup/<name>/`，再导出完整的官方备份。恢复策略默认 `restore_snap`，可指定 `--strategy import_snap` 按行导入并重建索引。
- `binlog` 直接备份到磁盘。Milvus 3.0.8 默认不允许直接导入某些含 L0 删除记录的归档。CLI 会调用官方 `l0compact`，同时保留原始备份与 `_folded` 副本，建议为此预留两份空间。默认恢复策略为 `merged_seg`，也支持 `--strategy per_seg`。
- `--json` 返回一行。先检查退出码，再看 `status`、`backup`、`format`、`name` 和 `collections`。备份成功为 `backed_up`，本机恢复为 `restored`，自管目标为 `migrated`。其中 `name` 指向可交给官方工具的子目录。不要用服务启动时的 `ready` 判断迁移结果。
- 非正常中断可能留下不完整目录。没有有效清单的目录不会被恢复。原始快照、对象存储中的暂存副本及磁盘归档都可能包含业务数据，应限制访问并安排清理。

## 迁移到 Docker Compose Standalone 或 Kubernetes Operator 集群

两种部署使用同一条命令。准备目标 Milvus 服务及其实际使用的 S3 兼容存储。输入目标服务 URL、对象存储 URL、桶名和目标 Milvus 的存储根路径。CLI 需要能连接两个端点，快照模式还会请求 Milvus REST 的集合列表。目标必须能读取自己的桶。不要把 Local 的 S3 凭据带到目标端。

示例使用仅绑定本机的端口。对于 Kubernetes，可在两个终端分别执行以下命令。按实际 Service 名称修改，保持转发直到恢复并验收完成。对于 Compose，直接使用容器映射到宿主机的端口。

```bash
kubectl -n "$NAMESPACE" port-forward svc/"$INSTANCE"-milvus 29530:19530 --address=127.0.0.1
kubectl -n "$NAMESPACE" port-forward svc/"$INSTANCE"-minio 29000:9000 --address=127.0.0.1
```

通过环境或密钥管理器设置 `TARGET_S3_ACCESS_KEY` 和 `TARGET_S3_SECRET_KEY`。启用 Milvus 鉴权时同时设置 `TARGET_MILVUS_USER`、`TARGET_MILVUS_PASSWORD`。按需设置 `TARGET_S3_REGION`，默认 `us-east-1`。再运行以下命令。

```bash
milvus migrate ./saved \
  --uri http://127.0.0.1:29530 \
  --storage http://127.0.0.1:29000 \
  --bucket local-target --root files --json
```

- 省略 `./saved` 时会在当前目录创建并保留一份新的 `backup-<随机值>`，然后恢复。自动备份也支持 `--format`、`--filter`。若目标阶段失败，可检查目标状态后用现有归档重试。
- 目标支持 HTTPS 或本机回环 HTTP。本轮验证的是 MinIO 协议和静态密钥。快照上传采用单次 PUT，单个对象上限为 5 GiB。CLI 会在目标桶的独立随机前缀暂存快照并读回校验。JSON 字段 `target_prefix` 标识这次的前缀。确认恢复作业结束、目标数据独立可用并另有备份后，再按保留策略处理这些副本。不要清理 Milvus 正在使用的存储根路径。
- 首次提交原生快照到空库时，3.0.8 可能已能列集合，但 StreamingNode 仍未分配通道。CLI 从第一次列空库起预留 15 秒，上传时间计入其中，随后复查 API。此保护无法保证任意慢机器都已就绪。若超时，请检查目标集合、索引和作业状态，勿直接重发。CLI 不会自动重试恢复写入。
- 目标为空时不必加后缀。要避免同名冲突，使用 `--suffix _copy`。恢复后加载集合，比对字段、主键和行数，核对更新和删除、向量、索引以及典型查询，再切换 SDK 的地址和凭据。这是一次性迁移，未实现增量追平。

## 提交到 Zilliz Cloud

设置环境变量 `ZILLIZ_CLOUD_API_KEY` 后执行 `milvus migrate ./saved --cloud "$CLUSTER_ID" --json`。该命令会上传数据并调用官方迁移接口。返回 `status=submitted` 和 `job_id` 表示任务已提交。须在云端核对作业和目标集合。真实云端上传和恢复尚未验收。

## 已验证的迁移路径

本版已验证从 Local 迁移到同版本 Docker Compose Standalone。源端关闭后，快照和 binlog 归档都可以恢复到全新的目标实例。参照[测试说明](../experiments/c2_acceptance/README.md)复现。使用 Operator 集群或云服务时，请在目标环境单独验证恢复结果。

## 选一条路径

| 需求 | 做法 | 已验证的限制 |
|---|---|---|
| 3.0.8 同版迁移 | 默认用 `snapshot`，完整保留官方归档 | 生成快照时，备份端要有受支持的对象存储。纯磁盘目录会被 v0.6.4 拒绝 |
| 只想从 Local 流式备份到磁盘 | 选 `binlog` | 此版服务默认禁用 L0 导入。归档若含 L0 删除段，先用 `l0compact` 生成另一份备份 |
| 备份和数据位于同一 S3 服务 | `transfer.mode: direct` 让服务端执行复制 | 仍在同一台机器上，硬盘损坏会一起丢失。重要备份必须另外保存 |
| 从 Local 直接备份到目标 MinIO | `transfer.mode: streaming`，或让 `auto` 自动选择 | 备份进程必须能同时访问两端。目标端恢复前可停止 Local |
| 升级到 Zilliz Cloud | 使用官方归档和 Cloud 迁移任务 | 此轮只验证官方工具能读取归档，未上传或执行云端作业 |

`binlog` 和 `snapshot` 选择[备份格式](https://milvus.io/docs/milvus_backup_overview.md)，`direct` 和 `streaming` 选择[对象传输方式](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/docs/user_guide/transfer.md)。两种格式都会复制数据。单独复制正在写入的 `~/.milvus/data` 目录不能产生官方归档。之前的 [snapshot.py](README.md) 使用原生集合快照接口，其自定义清单与官方备份元数据也不同。

## 创建一份可带走的备份

以下命令在 Milvus Local 仓库根目录执行。先启动已安装的 `milvus`，用当前用户运行。自定义安装目录时设置 `MILVUS_LOCAL_HOME`。建议备份期间暂停业务写入、改表及实例启停，尤其是跨集合有一致性要求时。

首次准备官方工具和 Python 3.11 环境。脚本只会将已校验的工具放到 `.cache/`。已按本项目说明准备好测试环境时可以跳过。

```bash
bash tests/backup/prepare.sh
bash tests/sdk/prepare.sh python
```

默认使用快照备份。传入尚不存在的私有目录，父目录须已存在。可通过 `--filter default.notes` 限定集合，默认按官方工具的规则备份所有集合，未开启 RBAC 备份。

```bash
.cache/testsdk/venv/bin/python migration/official_backup.py "$HOME/local-snapshot"
```

如需 binlog 格式，运行以下命令。

```bash
.cache/testsdk/venv/bin/python migration/official_backup.py "$HOME/local-binlog" --format binlog
```

[辅助脚本](official_backup.py) 读取运行实例的实际端口和凭据，生成临时 v2 配置，调用官方命令。它将 Local 数据端按 MinIO 协议配置，桶为 `milvus-local`，根路径为 `files`。该端口由 Local 分配。不要在配置里硬编码 9000，也不要把 Local 数据端配置为 `provider: local`。

- **快照**先在内嵌 S3 的 `backup/<name>/` 建立归档，再完整下载到磁盘。脚本二次读取对象核对 SHA-256，使用 `milvus-backup get` 检查磁盘归档。内嵌 S3 上的暂存副本会保留，占用额外空间。确认外部副本有效后才考虑按备份名清理。
- **Binlog**通过备份进程直接写入磁盘。脚本保留原始归档并额外生成 `_folded` 副本，需预留近两份归档的空间。原始备份含 L0 删除时，直接恢复实测报错 2100。请用处理后的副本恢复，避免跳过删除数据。
- **输出**为一行 JSON。退出码为 0 时，`name` 指向推荐恢复的官方归档子目录，`original` 是原始备份名。输出根目录的 `receipt.json` 保存对象校验值。请把备份复制到独立介质并限制访问。校验值可以检出意外损坏，不能证明来源可信。失败时可能留有部分文件，重试请使用新目录。

## 迁往 Standalone 或分布式 Milvus

1. 准备空白目标和 [v2 配置](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/configs/backup.yaml)。恢复时 `milvus.grpc` 和 `milvus.storage` 指向**目标**服务和它的实际存储。设置 `restore.concurrency.collections: 1` 可按集合串行恢复。目标启动后，先确认能创建集合并写入。曾有一次只检查列表就启动并行快照恢复，创建集合超时，返回 10001。更换空白目标并先跑 binlog、串行恢复后通过，尚未单独定位超时根因。
2. 对于快照，把磁盘上 `<name>/` 下的**完整**内容，包括 `meta/` 和 `bundle/`，按原相对路径复制到目标自己的桶 `backup/<name>/`。核对校验值。目标侧 `backup.storage` 与 `milvus.storage` 使用同一服务、同一桶，根路径设为 `backup`。本次已实际从源桶 `milvus-local` 经磁盘搬到目标桶 `a-bucket`。
3. 对于 binlog，`backup.storage.provider` 可用 `local`，`backup.storage.rootPath` 设为存放 `<name>/` 的绝对父目录。若用官方 CLI 直接生成了原始归档，且含 L0 删除段，先用同一份备份配置执行 `milvus-backup l0compact -n 原名 -o 新名`。脚本已完成该步骤。
4. 从下列命令中按格式和目标选择一条。先确认目标集合名没有冲突。下面的 `NAME` 使用输出的 `name`，`CFG` 为准备好的目标配置文件。

```bash
TOOL=.cache/backup-tool/milvus-backup

# 快照，目标从自己的桶直接恢复
"$TOOL" --config "$CFG" restore -n "$NAME" --strategy restore_snap

# 快照，目标从自己的桶按行导入并重建索引，适用于本次的 3.0.8
"$TOOL" --config "$CFG" restore -n "$NAME" --strategy import_snap --snapshot_source own_bucket --rebuild_index

# Binlog，NAME 使用已处理 L0 的备份名
"$TOOL" --config "$CFG" restore -n "$NAME" --strategy merged_seg --rebuild_index
```

恢复后加载目标集合，核对字段、主键、向量、索引、删除效果、过滤条件和常用检索，再切换应用地址。若上次提交超时，请先检查目标任务和集合状态，避免重复提交。有关快照恢复与重建索引的差异，见[官方恢复策略](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/docs/user_guide/mul_seg_restore.md)。

## Zilliz Cloud 验收边界

[Cloud 迁移指南](https://docs.zilliz.com/docs/via-stage)提供 `milvus-backup migrate` 流程。官方归档可先用 `get` 离线检查。使用 v0.6.4 的 v2 配置时，`backup.storage.provider` 设为 `local`，`rootPath` 指向磁盘上的归档父目录。Cloud 接口由 `zillizCloud.endpoint` 指定，密钥可由 `ZILLIZ_CLOUD_API_KEY` 传入。请勿把密钥写进仓库。该版[上传实现](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/internal/migrate/volume.go#L161-L170)处理 AWS 和 GCP 两类暂存卷返回值。

本次没有向真实 SaaS 上传数据。官方兼容表列出了 3.0 到 3.0 的恢复，Cloud 文档没有逐项确认这个版本的两种归档在每种云目标上的支持。上线前需确定目标集群、版本和区域，使用合成数据分别跑迁移作业，检查最终状态、索引、行数和检索结果。拿到任务 ID 只能证明已提交。
