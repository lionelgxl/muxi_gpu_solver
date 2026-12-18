# 第三方与改造说明

对外名称是三个应用。下表的上游名称只用于追溯许可证和算法来源，不是安装程序名。

| 应用目录 | 安装程序 | 上游 | 许可 | 来源 |
|---|---|---|---|---|
| `engines/bandwidth` | `cluster-bandwidth` | cuPDLP-C | MIT，见 `engines/bandwidth/LICENSE` | 版权声明包含 Dongdong Ge 与 COPT-Public。引用见 `CITATION.cff`。第三方声明在 `engines/bandwidth/LICENSES/` |
| `engines/scheduling` | `cluster-scheduling` | PDHCG | Apache License 2.0，见 `engines/scheduling/LICENSE` | 目录内保留原版权与引用 |
| `engines/partition` | `cluster-partition` | CARDAL | Apache License 2.0，见 `engines/partition/LICENSE` | 目录内保留原版权与引用 |

仓库 `cu-bridge/` 是一组指向系统编译器的符号链接，不是沐曦工具链本身。实际编译使用环境变量 `CUDA_HOME` 指向的厂商 CUDA 兼容编译器。构建通过前不要删除求解器源码和 HiGHS 依赖。

## 已有算法与本次新增

上游求解器负责 LP、凸二次规划和半定规划的迭代。本仓库新增的是 `cluster_opt`：读取链路、任务或通信边，写成 MPS、QPS 或 SDPA，调用上面的命令行程序，再把本次解恢复成带宽、调度或分组并做约束检查。

平台适配保留在三个引擎目录的构建配置里，包括沐曦编译器识别、HPCC 头文件和静态链接所需的 `-no-pie`。这些改动随提交 `bfc1520` 进入仓库。

提交 `dede7a8` 修复纯 SDP 在增秩之后因子导出长度不更新的问题。`cluster_opt/partition.py` 改为按秩列表核对因子长度，长度不符就失败，不再用文件长度反推秩。
