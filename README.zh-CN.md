# Milvus Local

[English](README.md) · [55 秒演示](docs/milvus-local-quickstart.mp4) · [从源码构建](BUILD.md)

**输入 `milvus`，在本机启动原生 Milvus。** 运行服务无需 Docker，无需单独配置 etcd 或对象存储。Python 脚本、Node.js 应用和 Agent 可以同时连接 `http://127.0.0.1:19530`，共用一份持久化数据。

Local 将 Milvus 引擎、etcd 和兼容 S3 的对象存储放进一个服务进程。你可以用现有 SDK 实现向量检索、BM25 全文检索、混合排序和元数据过滤，再用 Milvus Backup 把集合迁到 Standalone。

## 安装和启动

这是 **v3.0.8-local.2** 的 Linux x86-64 源码预览版。先在构建机准备[编译环境](BUILD.md#prerequisites)，在仓库根目录执行以下命令。构建时使用 Docker 从官方镜像提取锁定版本的原生库。

```bash
make build && (cd out && sha256sum -c SHA256SUMS) && bash out/install.sh --json
export PATH="$HOME/.local/bin:$PATH"
```

```bash
milvus                # 启动服务，已经运行时复用当前实例
milvus status --json  # 查看 ready、uri 和 pid
milvus version        # 查看 Local 和内核版本
milvus stop           # 停止服务，保留数据
```

准备运行下面的示例时，再输入 `milvus` 即可打开原来的数据。默认数据目录为 `~/.milvus/data`。Agent 可以直接执行 `milvus --json`，等 `ready` 为 `true` 后连接返回的 `uri`。

## 运行需要多少资源

默认构建使用 Milvus 3.0.8 官方 CPU 镜像中的原生库。构建机的要求见[构建说明](BUILD.md#prerequisites)。

| Linux x86-64 | 实测结果 |
|---|---|
| 自解压包与安装后大小 | **162.55 MB**，展开后一个 958 MB 的可执行文件 |
| 已验证的最小启动环境 | **1 核、512 MiB 内存、2 GiB 工作盘**，无交换空间 |
| 空库再次启动 | 16 逻辑核主机上，从运行 `milvus` 到返回就绪状态为 **1.29 秒** |
| 空库常驻内存 | **127 MiB**，比同机三容器部署低约 **76%** |
| 空闲 CPU | 相当于单核的 2.9% |

最小环境完成了安装、首次 REST 调用、停止和重启。实际部署请为数据和备份留出空间。资源占用和检索另在 16 逻辑核主机测量。使用同一组 1 万条 384 维向量，Local 和 Compose Standalone 都通过了逐条核验，前十召回率均为 100%。单客户端向量检索分别达到 **273.0 和 271.8 QPS**，批量写入则由 Standalone 更快。[查看同机读写对比和测试方法](docs/measurements.md)。

## 试一次 Agent 记忆检索

启动服务后，在仓库根目录运行[完整 Python 示例](examples/search.py)。仅 Python 示例需要 PyMilvus，演示中的 `jq` 只是用来筛选 JSON 输出。示例自带三条向量，无需模型或 API Key。

```bash
python -m pip install pymilvus==3.0.7
python examples/search.py
```

```text
Inserted: 3
Top match: 报告用中文写
```

Lee 的向量与查询完全匹配，但查询限定了 `user == "sam"`。因此结果来自 Sam 的两条记忆。示例结束时只删除本次生成的临时集合。下面是其中的检索调用。

```python
hits = db.search(
    collection_name=name, data=[[1.0, 0.0, 0.0]],
    filter='user == "sam"', limit=1, output_fields=["text"],
    consistency_level="Strong",
)
```

## 怎么选部署方式

| 需求 | 建议 |
|---|---|
| Python 脚本或 Notebook 使用本地文件 | [Milvus Lite](https://milvus.io/docs/milvus_lite.md) |
| 多个应用、Agent 或集成测试共享本机服务，希望直接用 SDK | **Milvus Local** |
| 单机采用容器部署，单独管理依赖与数据卷 | [Milvus Standalone](https://milvus.io/docs/install_standalone-docker-compose.md) |
| 多节点扩展或托管服务 | [Milvus Distributed](https://milvus.io/docs/overview.md) 或 [Zilliz Cloud](https://zilliz.com/cloud) |

## 备份、恢复和迁移

有需要保留的集合时，暂停写入，选择一个新备份目录。恢复时加后缀就能在本机核对副本。

```bash
milvus backup ./saved
milvus restore ./saved --suffix _copy
milvus migrate --help
```

在同版本的精简构建中，我们用 Python、Node.js、Java 和 Go 对照验证了读写和检索。源端离线后，快照和 binlog 备份分别恢复到新的 Compose 实例，并核对了主键、向量、标量、更新和删除结果。迁移时按[迁移指南](migration/MILVUS_BACKUP.md)配置目标服务和对象存储，验证数据后再切换 SDK 连接地址。

[Milvus Backup](https://github.com/zilliztech/milvus-backup) 和 [Lingua 语言资源](native/lingua/README.md)均在首次需要时下载。更多信息见[安装说明](installer/README.md)和[原生引擎](engine/README.md)。

本仓库供本地开发使用。构建生成的程序目前仅供内部评估，分发前需完成依赖审查。详见[构建与许可说明](BUILD.md#distribution)。
