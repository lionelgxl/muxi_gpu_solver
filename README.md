# 异构算力集群资源调度与通信优化工具集

这个仓库提供三个离线优化入口。输入链路、任务或通信记录后，程序建立对应模型，调用已经适配沐曦 GPU 的求解器，再把本次求解结果恢复成带宽分配、任务比例或节点分组。

当前可访问地址是 [muxi_gpu_solver](https://github.com/lionelgxl/muxi_gpu_solver)。

| 应用 | 命令 | 安装程序 | 输出 |
|---|---|---|---|
| 集群网络带宽分配与流量优化工具 | `bandwidth` | `cluster-bandwidth` | 各链路流量、利用率和总吞吐量 |
| 异构计算资源分配与负载均衡工具 | `scheduling` | `cluster-scheduling` | 任务分配比例、节点负载和利用率 |
| 分布式任务划分与通信成本优化工具 | `partition` | `cluster-partition` | 两组节点和跨组通信权重 |

Python 包名是 `cluster_opt`。上游名称、许可证和本次改造见 `THIRD_PARTY_NOTICES.md`。

## 从新检出到运行

需要 Python 3.10 或更新版本。应用本身没有第三方 Python 包，`requirements.txt` 只说明这一点。三个求解器使用仓库里已经保留的沐曦单卡编译配置，本应用不改写它们的内核。

1. 在沐曦环境中设置工具链，再从干净构建目录编译三个程序。`HPCC_PATH` 指向厂商开发包。`tools/muxi/setup_overlay.sh` 生成 `CUDA_HOME`，其中的 `nvcc` 是本仓库补的包装脚本，设备编译交给 `$HPCC_PATH/tools/cu-bridge`。生成目录还要把 `nvvm` 链到本机的 `nvvm/libdevice`，CMake 3.22 用它判断 CUDA 库根目录。HiGHS 从 `engines/bandwidth/ThirdParty/HiGHS` 安装，步骤见 `docs/muxi-experiment/部署说明.md`。

   ```bash
   export HPCC_PATH=/opt/hpcc
   export CUCC_TARGETS=htcore1000
   tools/muxi/setup_overlay.sh "$PWD/.muxi-cuda"
   export CUDA_HOME="$PWD/.muxi-cuda"
   export CUDA_PATH="$HPCC_PATH/tools/cu-bridge"
   export PATH="$CUDA_HOME/bin:$HPCC_PATH/htgpu_llvm/bin:$PATH"
   export LD_LIBRARY_PATH="$HPCC_PATH/lib:$HPCC_PATH/htgpu_llvm/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
   export HIGHS_HOME="$PWD/engines/bandwidth/.coinor-deps/highs"
   cmake -S engines/bandwidth -B engines/bandwidth/build-mx -DCMAKE_BUILD_TYPE=Release -DBUILD_CUDA=ON -DCMAKE_CUDA_COMPILER="$CUDA_HOME/bin/nvcc" -DCMAKE_CUDA_ARCHITECTURES=80 -DCMAKE_EXE_LINKER_FLAGS=-no-pie
   cmake --build engines/bandwidth/build-mx -j
   cmake -S engines/scheduling -B engines/scheduling/build-mx -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_COMPILER="$CUDA_HOME/bin/nvcc" -DCMAKE_CUDA_ARCHITECTURES=80 -DCMAKE_EXE_LINKER_FLAGS=-no-pie -DPDHCG_BUILD_SHARED_LIB=OFF -DPDHCG_BUILD_PYTHON=OFF -DPDHCG_BUILD_TESTS=OFF
   cmake --build engines/scheduling/build-mx -j
   cmake -S engines/partition -B engines/partition/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_COMPILER="$CUDA_HOME/bin/nvcc" -DCMAKE_CUDA_ARCHITECTURES=80 -DCMAKE_EXE_LINKER_FLAGS=-no-pie -DENABLE_MPI=OFF -DCARDAL_BUILD_QUBO=OFF
   cmake --build engines/partition/build -j
   ```

   带宽程序还要能加载 `libhighs.so.1`。HiGHS 放在 `engines/bandwidth/.coinor-deps/highs/lib` 时，运行器会把它和 `$HPCC_PATH/lib`、`$HPCC_PATH/htgpu_llvm/lib` 加入 `LD_LIBRARY_PATH`。

2. 程序不在默认相对路径时：

   - `SOLVER_INSTALL_ROOT` 的 `bin` 下要有 `cluster-bandwidth`、`cluster-scheduling`、`cluster-partition`
   - 或分别设置 `BANDWIDTH_BIN`、`SCHEDULING_BIN`、`PARTITION_BIN`
   - 或在仓库根目录写 `cluster_opt.json`，键为 `bandwidth`、`scheduling`、`partition`

   正式运行不回退到旧程序名。只有显式设置 `CLUSTER_OPT_ALLOW_LEGACY=1` 才会再查找迁移前的路径。

3. 在仓库根目录准备示例并求解。未设置 `CUDA_VISIBLE_DEVICES` 时，程序用 `ht-smi` 选择空闲显存最多的一张卡。输出目录必须是空的。

```bash
python scripts/prepare_examples.py --all --dest examples
run_id=$(date +%Y%m%d-%H%M%S)
for app in bandwidth scheduling partition; do
  python -m cluster_opt "$app" --input "examples/$app" --out "runs/muxi/$run_id/$app" || exit 1
done
```

可以只准备一个模块，例如 `--module bandwidth`。SNAP 下载失败时，另外两个示例仍然会写完。离线导入通信数据：

```bash
python scripts/prepare_examples.py --module partition --dest examples \
  --snap /path/to/email-Eu-core-temporal-Dept1.txt.gz
```

输出目录已有内容时程序拒绝覆盖，因此不会读到上一次留下的解。输入不合法、求解器缺失、进程失败、没有可用最优解或约束检查失败时，退出码非零，原因写在标准错误和该目录的 `summary.json`。

## 输入和输出

### 网络带宽分配

`links.csv` 至少包含 `src,dst,capacity`。可选 `id`；缺省时按行生成 `e000` 这种编号。平行边和相反方向的边都保留。`case.json` 必须给出 `source`、`sink` 和 `capacity_unit`，建模代码不把示例里的源汇编号写死。可选 `published_max_flow`，只在提供时才和吞吐量比较。

模型是单源单汇、流量可拆分的最大流：最大化吞吐量 `F`，`0 ≤ f_e ≤ c_e`，源点净流出为 `F`，汇点净流出为 `-F`，其余节点守恒。程序写成最小化 `-F` 的 MPS，调用

`cluster-bandwidth -fname ... -ifPre 0 -savesol 1`

并检查全部节点。容量为 0 的边不计算利用率。`bandwidth.csv` 的 `raw_flow` 是求解器原始流量，检查用它；`flow` 是消去环流后的源汇分配，`utilization` 对应该列。

`summary.json` 记录 `status`、`throughput`、`conservation_error`、`capacity_error`、`relative_gap`、`absolute_gap`、`solve_path` 和 `gpu_kernel_executed`。`dGapTol` 比较的是相对对偶间隙。`solve_path` 为 `highs_presolve` 时，问题是由 HiGHS 预处理直接解出的，不能据此认为 GPU 内核已经执行。`gpu_main_loop` 表示日志里出现了带宽求解器的主迭代。

### 节点资源调度与负载均衡

`nodes.csv` 含 `id,capacity`，`tasks.csv` 含 `id,demand`，`costs.csv` 含 `node,task,cost`。编号和容量都从这些文件读取。`case.json` 的 `lambda` 缺省为 1，且必须非负。可选 `allowed`，每一项是 `{"node": ..., "task": ...}`；未列出的节点-任务对固定为 0。不写 `allowed` 时，所有组合都要有成本。

`x_ij` 是节点 `i` 承担任务 `j` 的连续比例，不是整数指派。约束为 `0 ≤ x_ij ≤ 1`、每个任务比例之和为 1、`C_i u_i` 等于该节点承担的需求，并且 `0 ≤ u_i ≤ 1`。目标是

`sum c_ij x_ij / (n c_max) + λ sum (u_i - ū)^2 / m`

其中 `n` 是任务数，`m` 是节点数，`c_max` 是最大绝对成本与 1 的较大值，`ū` 是需求之和除以容量之和。二次项只加在利用率上。按 `x^T Q x / 2 + c^T x` 写出 QPS 时，利用率对角元是 `2λ/m`，线性项是 `-2λū/m`，常数 `λū^2` 不写入文件。

`allocation.csv` 的字段是 `node_id,task_id,fraction,cost,demand,assigned_demand`。`node_utilization.csv` 的字段是 `node_id,capacity,load,utilization`。比例保持连续值。`summary.json` 里的 `qps_objective` 是求解器目标，`application_objective` 把省略的常数加回去。`solver_relative_gap` 是求解器相对目标间隙，`readback_objective_gap` 是回读解与求解器目标之差。任务和、边界、容量和负荷平衡的误差分开记录。

### 通信图划分

`edges.csv` 含 `src,dst,weight`。有 `nodes.csv` 时，用其中的 `local_id` 或 `id` 作为边端点，`original_id` 用来输出原始编号。没有节点表时，端点按编号排序后重新编号。节点数必须是偶数，并且至少有一条正权重边。双向边会按无序对合并。

准备脚本对 SNAP 的 `email-Eu-core-temporal-Dept1.txt.gz` 做这些转换：忽略 `#` 注释和自环，把每条 `sender receiver timestamp` 计为一次交互，按无序对累加，再按全图加权度从高到低、编号从小到大取前 32 个节点的导出子图。这是公开邮件网络上的通信频次代理，不是集群实测流量或字节数。来源、字段、转换和 SHA256 写在 `examples/partition/case.json`。

模型是等分组、最小化跨组权重的半定松弛：

`min 1/2 sum_{i<j} w_ij (1 - X_ij)`，`X` 半正定，`X_ii = 1`，`X 1 = 0`。

SDPA 文件按 CARDAL 的读入约定书写：目标矩阵在文件里写 `+w/4`，因为 `mat_idx == 0` 时解析器会取负；每条边只写上三角。对角约束写 `1`，行和约束的对角写 `1`、每个非对角写 `1/2`。程序会用标签为 1 到 4、边为 `(1,2)` 和 `(3,4)` 的四点图检查割成本 0 和 2，并在同一求解器上确认目标方向。这个四点问题只存在运行目录的 `model_check/`，不是应用结果。

求解命令是 `cluster-partition -f partition.dat-s -O <目录> -T 180 -e 1e-4`。恢复时按列主序读取 `partition_primal_factor.txt`，用 `X = V V^T`。先检查对角和行和残差，再做取整。32 个投影方向里，第一个是因子的主方向，其余由种子 `20260315` 的标准正态随机数生成。按 `Vr` 排序后前后各半，保留跨组权重最小的分组。

`groups.csv` 的字段是 `original_id,local_id,group`。`id_map.csv` 保存局部编号和原始编号。因子按列主序存放，长度必须等于节点数乘以 `rank_list` 中的秩；长度不符时程序失败，不用文件长度反推秩。`summary.json` 的 `relaxation_objective` 是松弛目标，并与求解器目标加上边权之和的一半比较。`discrete_cross_weight` 是取整后按原始边权直接复算的跨组权重。二者都不表示离散问题的全局最优。

## 本次新增的功能

- 解析链路表、任务成本和通信边表，并生成可替换的示例。
- 把三个应用写成 MPS、QPS 和 SDPA，变量名与原始编号的对应关系写入 `variable_map.json` 或 `id_map.csv`。
- 回读本次运行产生的解，恢复吞吐量、分配比例或分组。
- 检查容量、守恒、任务完成、利用率、对角和行和，并在有公开最大流数值时进行核对。
- 记录求解状态、残差、目标含义，以及带宽问题实际走的是主迭代还是预处理。

修改容量、需求或边权会改变导出模型里的对应系数。调度入口在求解前用一份不落盘的容量变体确认每个节点使用自己的容量。多解都算通过，不要求某个变量等于唯一参考值。

## 底层算法和沐曦单卡适配

三个应用分别调用 `engines/bandwidth`、`engines/scheduling`、`engines/partition` 里的改造版求解器。沐曦编译选项和平台兼容修改留在这些目录中。应用层只负责建模、调用命令行和读回结果，不开启求解器自带的 Python 绑定，也不做多卡性能测试或在线调度。

带宽求解器日志中的 `Cuda device 0` 是 `CUDA_VISIBLE_DEVICES` 映射后的第 0 号设备。每次运行还会在求解日志开头写入当时 `ht-smi` 看到的设备编号和型号。

## 沐曦实验记录

沐曦三组的测试方案、测试报告和汇总表在 `docs/muxi-experiment/`。表里的 H100 三行仍是待运行。原始求解日志和解文件在本机 `runs/`，已忽略，不进入仓库。重新配置 HiGHS、HPCC 和编译入口见 `docs/muxi-experiment/部署说明.md`。两个平台各自的实测提交见 `docs/实测版本入口.md`。

## 历史记录、许可证和引用

`engines/scheduling/validation/` 与 `engines/bandwidth/validation/` 里的日志和摘要是求解器移植时留下的上游或平台记录，不是这三个应用的运行结果。打包时不要把 `runs/` 里的日志、解文件或构建目录算进去。

许可证、版权和第三方声明见 `THIRD_PARTY_NOTICES.md`。数据来源是 Google OR-Tools 的公开示例和 Stanford SNAP 的 email-Eu-core temporal 数据集。
