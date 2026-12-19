# 异构算力集群资源调度与通信优化工具集

提供集群网络带宽分配、异构计算资源分配和分布式通信图划分三个离线应用。读取公开示例或同格式输入，建立LP、凸QP或SDP松弛模型，在目标GPU上求解并恢复应用结果。当前仓库地址为 [lionelgxl/muxi_gpu_solver](https://github.com/lionelgxl/muxi_gpu_solver)。

| 应用 | 源码 | 安装程序 | Python命令 | 输入 | 应用输出 |
|---|---|---|---|---|---|
| 集群网络带宽分配与流量优化 | engines/bandwidth | cluster-bandwidth | bandwidth | links.csv、case.json | bandwidth.csv：链路流量、利用率、总吞吐量 |
| 异构计算资源分配与负载均衡 | engines/scheduling | cluster-scheduling | scheduling | nodes.csv、tasks.csv、costs.csv、case.json | allocation.csv、node_utilization.csv：任务比例、负载 |
| 分布式任务划分与通信成本优化 | engines/partition | cluster-partition | partition | edges.csv、nodes.csv、case.json | groups.csv：两组节点、松弛目标、离散割权 |

## 干净检出与H100构建

需要Linux、Python≥3.10、GCC/G++、zlib开发包、CMake≥3.24、CUDA和Nsight Systems。H100使用计算架构90。保留的HiGHS源码直接离线构建；关闭MPI、PreFOS、Python绑定和MATIO，不下载可选算法依赖。

```bash
git clone --branch fix/h100-apps-validation-20261219 https://github.com/lionelgxl/muxi_gpu_solver.git
cd muxi_gpu_solver
unset PLC_BIN PDHCG_BIN CARDAL_BIN SOLVER_INSTALL_ROOT
unset BANDWIDTH_BIN SCHEDULING_BIN PARTITION_BIN CLUSTER_INSTALL_ROOT LD_PRELOAD
export CUDA_HOME=/usr/local/cuda
export CMAKE=cmake
python3 scripts/build.py --platform h100 --jobs 4
python3 -m unittest discover -s tests -v
```

构建和安装分别位于 `build/h100/`、`install/h100/`。安装目录包含三条新程序、运行库、同进程设备观察库和 `build_manifest.json`。可执行目标仅修改输出名称，内部库和上游API保留真实名称。没有旧程序路径回退。构建清单记录源码提交、逐文件SHA-256和程序摘要。

## 三个应用命令

先查看GPU状态，选择获授权的GPU0或GPU3；不终止其他进程。每次使用新的运行目录，拒绝覆盖任何非空目录。

```bash
run_id=$(date +%Y%m%d-%H%M%S)
python3 -m cluster_opt bandwidth --platform h100 --gpu 3 --input examples/bandwidth --out runs/h100/$run_id/bandwidth
python3 -m cluster_opt scheduling --platform h100 --gpu 3 --input examples/scheduling --out runs/h100/$run_id/scheduling
python3 -m cluster_opt partition --platform h100 --gpu 3 --input examples/partition --out runs/h100/$run_id/partition
python3 scripts/index_run.py --run runs/h100/$run_id
python3 scripts/verify_run.py --run runs/h100/$run_id
```

默认调用 `install/h100/bin/cluster-{bandwidth,scheduling,partition}`。若使用其他新安装前缀，设置 `CLUSTER_INSTALL_ROOT`；单独路径使用 `BANDWIDTH_BIN`、`SCHEDULING_BIN`、`PARTITION_BIN`，或复制 `cluster_opt.example.json` 为 `cluster_opt.json`。显式配置失效会报错，不尝试旧接口。三条命令的帮助均支持 `--help`。

H100正式运行强制使用Nsight/CUPTI和同一求解进程的UUID/PID核对设备；环境变量或动态链接库不能单独作为GPU执行证据。每个应用输出包含冻结输入副本与哈希、模型、原始解、摘要、日志、二进制路径/摘要、构建提交、运行环境和内核跟踪。原始记录保留本地 `runs/`，公开报告提供结果及哈希索引。

## 输入、模型与校验

带宽：单源单汇、可拆分最大流，容量单位沿用输入。求解器最小化负吞吐量，预处理关闭。容量、非负性、全部节点守恒和公开最大流分开核验；相对可行性与相对间隙对照停止阈值，绝对间隙另记，并注明最终采用当前还是平均解。

调度：连续任务比例、容量和利用率平衡，目标为归一化成本加利用率偏离均值的二次项。模型省略的常数在应用目标中补回。相对目标间隙与回读目标差分列，任务比例和、比例边界、容量、利用率边界与负载平衡分别给出最大误差。结果不是整数指派。

划分：等分约束、对角为1且行和为0的半定松弛。按实际秩列表严格检查因子长度，用列主序恢复 `X=VVᵀ`；先验证四点图，再验证32点SNAP图。因子列数不是数值秩。松弛目标等于原尺度求解器目标加边权和的一半；离散割权按原边表复算，不表示任意输入上的离散全局最优。

三组示例保留原始9份输入及来源，详见 `examples/*/case.json`。带宽与调度来自Google OR-Tools公开示例；划分使用Stanford SNAP邮件网络交互次数代理，不是集群实测流量。正式阈值预先写入 [configs/acceptance.json](configs/acceptance.json)，应用动态容差公式和用途见[测试方案](docs/h100-experiment/适配测试方案.md)。

## 沐曦配置和证据状态

保留单卡平台兼容实现。目标机设置真实 `CUCC_PATH`、`MACA_PATH` 或 `HPCC_PATH`，以及SDK对应CMake入口，再执行 `python3 scripts/build.py --platform muxi`，运行时选择 `--platform muxi --gpu 现场授权编号`。不依赖仓库里的绝对工具链软链接。新路径在沐曦上的编译和厂商跟踪仍待目标机复验，本次只验收H100，不把H100结果填写成沐曦结果。

历史沐曦报告保留在 [docs/muxi-experiment](docs/muxi-experiment/适配测试报告.md)，受SDP截断影响的旧结论标记待复验。[H100本轮报告](docs/h100-experiment/适配测试报告.md)记录当前代码的结果和内部归档位置；[逐项回传](docs/h100-experiment/任务完成回传.md)列出完成项及目标机剩余工作。

## 来源、改造与归档

三类引擎基于现有求解器改造，原算法与新增应用层、平台移植和缺陷修复的边界见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 和 [改造说明](docs/改造说明.md)。保留原始版权、许可、NOTICE和引用，不重新宣称算法所有权。

`archives/` 保存上一批不同算例交付和历史工具链链接，仅供历史追溯，不能作为当前构建入口。旧版本按原分支/提交检出复核。公开发行包排除archives、旧validation日志、构建缓存、临时解和原始runs；使用 `python3 scripts/package_release.py` 生成当前源码与材料包。

[下载H100源码与交付材料包](releases/cluster-resource-communication-opt-h100-20261219.tar.gz)，校验值见 [RELEASE_SHA256SUMS](releases/RELEASE_SHA256SUMS)。解压后从源码构建；专有SDK、驱动和原始运行证据不在包内。

主线已并行发布另一提交上的沐曦修复复验；本分支H100版本与主线的关系见 [并行更新说明](docs/h100-experiment/主线并行更新说明.md)。本分支未覆盖main，集成时须保留主线最新实验记录。
