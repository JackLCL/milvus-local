# Milvus Local

[English](README.md) · [本地构建演示](docs/milvus-local-quickstart.mp4) · [从源码构建](BUILD.md)

**在本机运行原生 Milvus。** 一个进程就能为应用和 Agent 提供持久化检索服务。运行时无需 Docker，也不用单独配置 etcd 和对象存储。

<p align="center">
  <img src="docs/milvus-local-demo.zh-CN.gif" width="800" alt="用 curl 下载并启动 Milvus Local，查看状态，用 PyMilvus 写入和检索三条记忆，再用 milvus stop 关闭。">
</p>

## 安装和启动

[Linux 开发预览版 v3.0.8-local.2](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.2) 提供两种架构的单文件安装包。按 `uname -m` 的结果选择一条命令。需要 Bash、curl、4 KiB 内存页和允许执行程序的用户目录。运行时无需编译器或 Docker。

**x86-64**（`x86_64`，89.79 MB）

```bash
curl -fsSL https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.2/install.sh | bash
```

**ARM64**（`aarch64`，88.91 MB）

```bash
curl -fsSL https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.2/install-arm64.sh | bash
```

安装脚本会检查安装包和解压后的文件，将程序安装到 `~/.local/bin/milvus`，然后启动服务。看到 `"ready":true` 即可连接 `http://127.0.0.1:19530`。已有其他版本时，先备份数据，使用新用户目录试用。查看[签名校验](release/signing/README.md)和[平台限制及可选资源](release/README.md)。

也可准备好[编译环境](BUILD.md#prerequisites)，在 Linux x86-64 上运行 `make install` 或使用[源码安装脚本](install.sh)。

## 试一次检索

沿用现有 Milvus SDK，就能做向量检索、BM25 全文检索、混合检索和元数据过滤。[这个示例](examples/search.py)自带三条向量，无需模型或 API Key。在 Python 虚拟环境中运行

```bash
python -m pip install pymilvus==3.0.7
curl -fsSL https://raw.githubusercontent.com/JackLCL/milvus-local/main/examples/search.py | python
```

```text
Inserted: 3
Top match: Write reports in English
```

示例用 `user == "sam"` 过滤后找到了 Sam 的报告语言偏好，结束时只清理本次创建的临时集合。

## 日常使用

```bash
milvus status   # Check readiness
milvus stop     # Stop and keep your data
milvus          # Start again
```

Agent 可用 `milvus status --json` 读取 `ready` 和 `uri`。数据保存在 `~/.milvus/data`。如果终端找不到 `milvus`，请用 `~/.local/bin/milvus`，例如 `~/.local/bin/milvus stop`。

## 运行环境

默认源码构建生成 **162.55 MB** 的自解压包，已在 1 核、512 MiB 内存、2 GiB 工作盘上验证启动。 [查看启动时间、内存和读写性能](docs/measurements.zh-CN.md)。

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

欢迎通过 [GitHub Issues](https://github.com/JackLCL/milvus-local/issues) 反馈问题。提交改动前可查看[贡献指南](CONTRIBUTING.md)。
