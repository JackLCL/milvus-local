# Go 主引擎的符号共享

`fold.py` 只支持 Local 固定的 Linux amd64 布局。它在链接后处理私有构建产物，保留外部插件会用到的动态名称、符号顺序、哈希链、地址和回溯信息。常规发行包与上游编译不使用这一步。

Go 在 PC 表中保存函数名。带插件的 ELF 还需要动态字符串表。新布局把动态字符串表独有的内容放在一个前缀里，再把已有的只读名称页映射到另一个虚拟地址。两个入口看到相同的字符，安装文件只存一份。直接删掉符号或改动公开包编译设置可能导致插件加载失败。

当前构建会在 `.cache/engine-v2/fold.json` 记录处理结果。

## 调试与约束

ELF 的节不能直接重叠。原始 `.gopclntab` 节头的信息保存在 `.mlvspc`，Go 运行时按原地址访问。部分离线工具需要常规节头。从仓库根目录为相同版本的引擎或单文件生成诊断副本，输出文件必须尚不存在。

```bash
mkdir -p .cache/diagnostics
python3 -B native/goelf/fold.py debug .cache/engine-v2/milvus .cache/diagnostics/engine.debug
readelf -SW .cache/diagnostics/engine.debug | grep gopclntab
```

生成的文件只用于地址解析，不作为运行时输入。不要对处理后的文件再次 strip、重链接或更改段布局。更换 Go、链接器、架构或上游版本后，必须重新验证页映射、表项和插件，不能跳过脚本的布局检查。
