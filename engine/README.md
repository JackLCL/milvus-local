# Milvus Local 的原生引擎

在独立仓库根目录执行 `make engine`。Go 服务端从锁定版本源码构建，原生库和加载器从指定的 GitHub Release 下载并校验。引擎输出为 `.cache/engine-v2/milvus`。执行 `make build` 生成完整安装包，详见[构建说明](../BUILD.md)。

## 与主仓库的边界

- `build.sh` 从 `core.lock` 指定的提交导出独立源码，禁用父级 Go 工作区。所有新增入口和依赖变更都应用在 `.cache/` 下的副本。
- `early.go.in` 在 Milvus 包初始化前检查启动参数。`main.go.in` 在同一进程中启动对象存储并调用原生 `milvus.Main`，正常关闭时先等待 Milvus 返回，再关闭存储。
- `overlay.py` 通过 Go 编译器的 `-overlay` 限制监听地址，并让 PID 和会话信息使用实例私有运行目录。替换次数不匹配会终止构建。
- `woodpecker.py` 核对 Woodpecker v0.1.50 和 Go 模块校验值，在导出的源码树中创建私有依赖副本，应用 [WAL 写入器补丁](woodpecker.patch)并加入[回归测试](idle_test.go.in)。模块缓存不被修改。升级依赖时需重新审查空闲判断、故障通知和写入确认。
- `module.patch` 和 `extra.sum` 描述合并后的依赖图。Go 选择的依赖版本可能因引入对象存储而升高，`replace` 将共享模块固定回上游版本，特别是 etcd 使用的 bbolt 和指标端点使用的 Prometheus 库。

## 验证

修改引擎、补丁或相关测试后，先执行 `make engine` 重新生成副本。在仓库根目录运行以下命令。

```bash
(
  cd .cache/engine-v2/core
  GOWORK=off GOTOOLCHAIN=go1.26.12 go test -mod=readonly \
    -tags dynamic,test -gcflags='all=-N -l' -count=1 \
    github.com/milvus-io/milvus/cmd/local/storage
)
```

升级内核时一起核对提交、镜像摘要、头文件校验值、依赖图和覆盖文件。用 `go version -m .cache/engine-v2/milvus` 查看含替换项的最终版本。打包后再验证生命周期、SDK 和数据迁移，检查指标端点 `/metrics` 返回 HTTP 200，并确认所有监听只绑定到回环地址。
