# 从 Milvus Local 迁移一个集合

> 如需标准的 Milvus Backup 归档，优先阅读[官方工具使用说明](MILVUS_BACKUP.md)。本页说明单集合原生快照脚本，产物使用自定义磁盘清单。

`snapshot.py` 使用 Milvus 3.0.8 原生快照，将默认数据库中的普通集合导出到磁盘，再恢复到同版本 Standalone 或分布式集群的新集合。它独立于安装包，日常使用 Local 无需安装 Python。此工具仅支持可信本机的 HTTP 服务，不连接云端。

## 导出

在独立仓库根目录运行以下命令。准备 Python 3.11 虚拟环境，安装测试使用的锁定依赖。已配置 SDK 测试环境时可直接使用 `.cache/testsdk/venv/bin/python`。

```bash
python3.11 -m venv .cache/migration-venv
source .cache/migration-venv/bin/activate
python -m pip install -r tests/sdk/requirements.txt
milvus status
python migration/snapshot.py export notes ./notes-backup
```

- 将 `notes` 换成源集合名。导出目录必须尚不存在。脚本从 `MILVUS_LOCAL_HOME` 指定的目录读取本机实例信息，默认使用 `~/.milvus`。
- 建议暂停写入及表结构变更。脚本先 flush 并创建快照，只迁移该时间点的数据。快照创建后产生的写入不自动同步。
- 目录包含原生对象、原始对象键与元数据路径、每个文件的 SHA-256 和清单校验值。脚本不将认证凭据写入清单。数据包包含业务数据，须妥善保护并整体复制。校验用于发现损坏，仅恢复可信来源的数据包。

## 恢复

目标 Milvus 和 MinIO 必须在 `127.0.0.1` 上提供独立端口，目标 Milvus 已配置使用该 MinIO 的 `milvus-local` 桶。以下示例中 `29530` 是目标 Milvus 端口，`29000` 是目标 MinIO S3 API 端口，请按实际映射替换。脚本使用环境变量读取目标桶凭据，可在 Bash 中隐藏输入。

```bash
(
  read -rs -p 'MinIO access key ' TARGET_S3_ACCESS_KEY; echo
  read -rs -p 'MinIO secret key ' TARGET_S3_SECRET_KEY; echo
  export TARGET_S3_ACCESS_KEY TARGET_S3_SECRET_KEY
  python migration/snapshot.py restore notes_copy ./notes-backup --port 29530 --s3-port 29000
)
```

恢复前先校验全部本地文件。若目标集合或该快照的对象前缀已存在，脚本会退出。每个对象均按原键条件写入，再读回校验。全部验证完成后才提交恢复任务。完成后请用 SDK 加载目标集合，对照行数、主键、索引与实际搜索结果，确认无误后再切换应用。

## 限制和清理

- 需要支持条件写入的 MinIO，单个对象最大 5 GiB。目标使用默认数据库、无鉴权的本地 Milvus 和 `us-east-1` 区域的 S3 API。仅覆盖原生快照支持的集合内容，账号、权限、别名、其他数据库与完整实例配置不在迁移范围内。
- 预留源快照、导出对象、本地目录和目标恢复副本所需空间。快照及两端的暂存对象会保留。源快照名和任务 ID 会输出到终端。确认迁移结果后，等服务端释放快照引用，再用 SDK 的 `drop_snapshot` 清理本次创建的快照。清理对象前务必核对本次清单和依赖关系。
- 两个服务端任务分别最多轮询 30 分钟。超时不会取消后台任务。故障时可能已写入部分对象，请先检查任务状态和目标集合。脚本不会主动删除数据，也不支持断点续传。需重新操作时请在确认任务结束后导出到一个新目录，使用未占用的目标集合名。
