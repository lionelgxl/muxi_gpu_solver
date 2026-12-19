# 异构算力集群资源调度与通信优化工具集

提供集群网络带宽分配、异构计算资源分配和分布式通信图划分三个离线应用。读取公开示例或同格式输入，建立LP、凸QP或SDP松弛模型，在目标GPU上求解并恢复应用结果。当前仓库地址为 [lionelgxl/muxi_gpu_solver](https://github.com/lionelgxl/muxi_gpu_solver)。

## 当前交付：统一仓库、分平台实测版本

沐曦保留已实测的 [0ab2e6b](https://github.com/lionelgxl/muxi_gpu_solver/tree/tested/muxi-0ab2e6b)，H100采用已实测的 [5a39b96](https://github.com/lionelgxl/muxi_gpu_solver/tree/tested/h100-5a39b96)。两平台使用同一批九份输入，分别追溯实际提交；不要求为了统一版本额外重跑。版本标签、独立检出、HPCC/HiGHS部署、原件收集、统一离线复核及逐项待确认内容见 [分平台交付入口](docs/platform-delivery/交付入口.md)。

H100原件已核验；沐曦历史报告记载原件位于目标机，当前H100机器尚未取得，完整性与全部原始指标仍待核对。以下H100集成源码构建说明继续保留；复现既有实测版本时，先按上述入口固定源码提交。本轮不新增算例、性能测试或沐曦GPU运行。

| 应用 | 源码 | 安装程序 | Python命令 | 输入 | 应用输出 |
|---|---|---|---|---|---|
| 集群网络带宽分配与流量优化 | engines/bandwidth | cluster-bandwidth | bandwidth | links.csv、case.json | bandwidth.csv：链路流量、利用率、总吞吐量 |
| 异构计算资源分配与负载均衡 | engines/scheduling | cluster-scheduling | scheduling | nodes.csv、tasks.csv、costs.csv、case.json | allocation.csv、node_utilization.csv：任务比例、负载 |
| 分布式任务划分与通信成本优化 | engines/partition | cluster-partition | partition | edges.csv、nodes.csv、case.json | groups.csv：两组节点、松弛目标、离散割权 |

## 干净检出与H100构建

需要Linux、Python≥3.10、GCC/G++、zlib开发包、CMake≥3.24、CUDA和Nsight Systems。H100使用计算架构90。保留的HiGHS源码直接离线构建；关闭MPI、PreFOS、Python绑定和MATIO，不下载可选算法依赖。

```bash
git clone --branch fix/h100-unified-main-20261219 https://github.com/lionelgxl/muxi_gpu_solver.git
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

本分支合入main提交52162d8及H100修复，保留原设备枚举、PCI记录、SDK库路径、应用新配置和指标字段。原主线实测在0ab2e6b完成，报告与CSV原样保存于 [docs/muxi-experiment](docs/muxi-experiment/适配测试报告.md)。表内H100待运行属于那个历史提交；本集成版本的H100结果见[当前报告](docs/h100-experiment/适配测试报告.md)。不能将历史沐曦实测登记为本集成版本已重跑。

沐曦原工具链的已实测配置与命令见[主线保留方案](docs/muxi-experiment/适配测试方案.md)。新入口选择 `--platform muxi`；可继续使用BANDWIDTH_BIN、SCHEDULING_BIN、PARTITION_BIN、cluster_opt.json及指向三条新程序的SOLVER_INSTALL_ROOT。正式入口不接受旧程序名，也不回退H100或CPU。沐曦未显式指定--gpu时沿用ht-smi空闲设备选择，指定时使用现场授权编号。元数据继续保留设备名与PCI总线；完整厂商原始内核/进程关联审计仍需目标机验证。

MACA/cu-bridge环境可使用 `python3 scripts/build.py --platform muxi` 准备入口；HPCC/mxtoolkit环境应沿用主线方案里的实际编译包装器、CUCC_TARGETS和SDK配置，尚未在本机重验该构建。H100工具链和CUDA12可选接口探测不移除原有平台兼容代码。

## 来源、改造与归档

三类引擎基于现有求解器改造，原算法与新增应用层、平台移植和缺陷修复的边界见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 和 [改造说明](docs/改造说明.md)。保留原始版权、许可、NOTICE和引用，不重新宣称算法所有权。

`archives/` 保存上一批不同算例交付和历史工具链链接，仅供历史追溯，不能作为当前构建入口。旧版本按原分支/提交检出复核。公开发行包排除archives、旧validation日志、构建缓存、临时解和原始runs；使用 `python3 scripts/package_release.py` 生成当前源码与材料包。

[下载H100源码与交付材料包](releases/cluster-resource-communication-opt-h100-20261219.tar.gz)，校验值见 [RELEASE_SHA256SUMS](releases/RELEASE_SHA256SUMS)。解压后从源码构建；专有SDK、驱动和原始运行证据不在包内。

当前H100技术素材：[带宽分配](docs/h100-experiment/技术文档素材/带宽分配.md)、[资源调度](docs/h100-experiment/技术文档素材/资源调度.md)、[通信划分](docs/h100-experiment/技术文档素材/通信划分.md)，分别给出输入、模型、命令、输出、逐项校验和本次证据链接。

主线沐曦修复已合入本分支；代码合并与实验版本边界见 [集成说明](docs/h100-experiment/主线并行更新说明.md)。不向main强制推送，历史记录保留。
