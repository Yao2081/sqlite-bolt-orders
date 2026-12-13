# SQLite 订单点查性能优化

**预编译语句复用与 LLVM BOLT 的独立收益和联合效果**

本目录包含 [设计文档](SQLite-BOLT.pdf)、[代码补丁](optimization.patch)、[Docker 镜像](sqlite-bolt-amd64.tar.gz)、测试源码、运行脚本和实测数据。补丁针对本项目 C 语言订单查询程序，LLVM BOLT 18.1.3 作为链接后优化器使用，SQLite 和 LLVM 上游源码保持原样。

## 1. 一键运行

克隆本仓库或解压 GitHub 源码 ZIP 后，进入含有本说明的目录。正式测试需要可用的 Docker 引擎和 Linux/amd64 容器环境。镜像标签为 `sqlite-bolt:1.0`。全程离线，无需 GPU、perf、特权容器、外接数据库或宿主机 Python。

| 环境 | 在当前目录中运行 | 保存位置 |
|---|---|---|
| Linux，Docker 已启动 | `bash run.sh` | `rerun/` |
| Windows，Docker Desktop 使用 Linux 容器 | `.\run.ps1` | `rerun/` |
| Windows，已有 WSL 2 和 Ubuntu-24.04，未装 Docker | `.\run-wsl.cmd` | `rerun-local/` |

前两个入口校验镜像文件的 SHA-256，执行 docker load，再以禁网模式运行。第三个入口通过 WSL 的 Python 3 从镜像中读取经 SHA-256 核验的三份可执行文件，直接在 Ubuntu 24.04 x86-64 下测量。报告使用 Docker 实测数据。每次运行会覆盖同一复测目录下的同名 CSV 和 JSON。随包的 `results/` 保留原始实验结果。

可以直接使用下面两条命令，仅在终端显示结果。

```bash
docker load -i sqlite-bolt-amd64.tar.gz
docker run --rm --network none sqlite-bolt:1.0
```

看到每轮 `PASS` 和最终 `Validated all 32 runs`，说明主实验的功能校验通过。默认每组每轮查询 300,000 次，应命中 297,000 次。第 1 轮四组都应输出 `bd4fd13ad137bd3a`。不同机器的速度会变化。

## 2. 测试选项

| 目的 | 命令 |
|---|---|
| 检查镜像内的 BOLT | `docker run --rm --network none --entrypoint llvm-bolt sqlite-bolt:1.0 --version` |
| 检验原版与重排版、边界条件和参数校验 | `docker run --rm --network none sqlite-bolt:1.0 --self-test` |
| 快速验证，2 轮各 2 万次查询 | `docker run --rm --network none sqlite-bolt:1.0 --quick` |
| 在容器内重新插桩、采集、优化、正式测量 | `docker run --rm --network none sqlite-bolt:1.0 --reprofile` |
| 自定负载 | `docker run --rm --network none sqlite-bolt:1.0 --rows 1000000 --queries 300000 --warmup 10000 --repeats 8` |

也可把选项追加到一键脚本，例如 `bash run.sh --reprofile`。此时采集日志会写入 `rerun/training/`，优化后的程序放在容器临时目录中。WSL 备用入口支持快速检查、自测及测量参数。重新采集请使用 Docker 入口。

**复现三种规模并分目录保存**。以下命令在 Bash 中执行，使用相同的镜像和查询序列。确保输出目录可写。

```bash
docker load -i sqlite-bolt-amd64.tar.gz
for n in 200000 20000 1000000; do
  mkdir -p "rerun/rows-$n"
  docker run --rm --network none --user "$(id -u):$(id -g)" \
    -v "$PWD/rerun/rows-$n:/results" sqlite-bolt:1.0 --rows "$n"
done
```

程序默认绑定第一个允许的逻辑 CPU。可指定容器内可用的 `--cpu N`。若宿主机禁止进程设置 CPU 亲和性，测量程序会报告错误。复测时尽量保持电源模式、后台负载和 CPU 分配一致。ARM 主机上通过模拟层运行的结果不宜与原生 x86-64 比较。

## 3. 测量方法和结果

同一份未重排程序通过 `--mode` 切换逐次编译和复用。分别为两种路径采集数据，从同一个原始 ELF 生成两份 BOLT 版本。程序在单个 SQLite 内存连接中生成模拟订单，参数化主键点查，逐条校验字段和返回行数。计时覆盖生成查询键到完成校验及释放语句的全过程，包含查询阶段的 SQL 编译开销，排除建表、填充、预热、C 程序构建和 BOLT 采集与重写。每轮变更种子，同一轮四组种子一致。每组 8 轮，报告取中位数。

| 组 | 二进制 | 模式 | 20 万行每批耗时 | 相对 A |
|---|---|---|---:|---:|
| A | orders | fresh | 466.55 ms | 1.000× |
| B | orders | reuse | 118.29 ms | 3.944× |
| C | orders.fresh.bolt | fresh | 400.70 ms | 1.164× |
| D | orders.reuse.bolt | reuse | 103.42 ms | 4.511× |

A 到 C 的耗时降幅为 14.11%，B 到 D 为 12.57%。A 到 D 的 4.51 倍包含两项优化的贡献。结果限于固定 SQL、热内存、单连接和本次测试机器。

- `results/raw.csv`、`summary.csv` 与 `environment.json` 分别保存全部主实验记录、汇总和硬件、软件及二进制文件摘要。
- `results/rows-20000/` 与 `results/rows-1000000/` 保存扩展实验。每种表规模 32 条记录，共 96 条。
- `results/build-test.log` 和 `results/docker-test.log` 包含功能检查和容器运行记录。快速验证与采集时长不纳入正式统计。
- `training/` 包含两份插桩数据、BOLT 处理日志、版本及采集负载的 JSON。使用 `-dyno-stats` 输出的动态统计由执行频率推算，不等同于硬件计数器。
- 使用 Python 3.9 或更高版本执行 `python3 scripts/audit.py` 可离线重算三种规模的统计并验证镜像摘要。也可指定单个新结果目录，例如 `python3 scripts/audit.py rerun`。

## 4. 检查代码补丁

原版位于 `baseline/src/orders.c`，仅支持 fresh。补丁增加了复用模式，保留可切换的原基线。用下列命令在临时副本中验证，避免改写随包基线。

```bash
tmp=$(mktemp -d)
cp -r baseline/src "$tmp/"
patch --batch --fuzz=0 -d "$tmp" -p1 < optimization.patch
cmp "$tmp/src/orders.c" src/orders.c
```

## 5. 从源码重新构建镜像（可选）

随包包含 SQLite 3.50.4 官方 amalgamation 源码 ZIP。已验证的构建环境为 Ubuntu 24.04 x86-64、GCC 13.3.0、GNU binutils 2.42、LLVM BOLT 18.1.3、Python 3.12.3、Docker 29.1.3。若使用另一台 Ubuntu 24.04 机器，从源重建前需安装构建工具和同版本插桩库。下面的依赖安装需要网络和管理员权限，已有依赖时跳过。

```bash
sudo apt-get update
sudo apt-get install -y gcc libc6-dev binutils patch python3 bolt-18 libbolt-18-dev
```

在含有 README.md 的目录执行以下命令。构建脚本生成的上下文位于 `build/context`，它包含从本机 Ubuntu 运行库组装的 runtime.tar。

```bash
bash scripts/build.sh
docker build --network none -t sqlite-bolt:rebuilt build/context
docker run --rm --network none sqlite-bolt:rebuilt --self-test
docker run --rm --network none sqlite-bolt:rebuilt
```

构建脚本先校验 SQLite 源码摘要，再向基线应用补丁，验证与最终源码一致，编译包含 SQLite 的 ELF，并分别采集、重排与验证。BOLT 的默认位置为 `/usr/lib/llvm-18/bin/llvm-bolt`，同级 lib 目录需要 `libbolt_rt_instr.a`。如采用手工提取的 Ubuntu 软件包，设置 `BOLT` 为相同目录结构下的绝对路径。容器构建阶段无需拉取基础镜像。重建时 Ubuntu 软件包版本可能不同，文件摘要或性能不保证逐位相同。

## 6. 技术来源与 AI 使用

- [SQLite 3.50.4 源码](https://www.sqlite.org/2025/sqlite-amalgamation-3500400.zip) · [预编译语句复用](https://www.sqlite.org/cintro.html#binding_parameters_and_reusing_prepared_statements) · [重置语句](https://www.sqlite.org/c3ref/reset.html)
- [LLVM BOLT 18.1.3 文档](https://github.com/llvm/llvm-project/blob/llvmorg-18.1.3/bolt/README.md) · [Docker 加载归档](https://docs.docker.com/reference/cli/docker/image/load/)
- **AI 使用说明**　辅助设计、辅助编程、辅助撰写文档。
