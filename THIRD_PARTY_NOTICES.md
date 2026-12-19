# 第三方来源与许可

本项目交付三个应用工具，底层沿用实际改造过的优化实现。下列名称用于来源、版权和内部API，不作为对外交付产品名。没有将本次工作宣称为全新求解算法。

| 当前目录 | 上游/来源基线 | 许可与声明 | 本项目实际改造 |
|---|---|---|---|
| engines/bandwidth | COPT-Public/cuPDLP-C，原工作区基线f81f459235c948b4a53fc96f359847eaedd4f0a9；项目移植bfc1520 | LICENSE、THIRD_PARTY_NOTICES、LICENSES/、AUTHORS、引用文件 | 最大流建模/方案恢复；保留共享内存归约和平台编译；工具链入口及CLI输出名 |
| engines/scheduling | COPT-Public/PDHCG，原工作区基线b7b4e13c133c37b74f44ebe19f5998f775d33e2b；项目移植bfc1520 | Apache-2.0，LICENSE、OWNERSHIP.txt、THIRD_PARTY_NOTICES | 连续调度模型/目标常数恢复；平台主机函数表/兼容头；可选SpMV接口探测；新CLI输出名 |
| engines/partition | COPT-Public/CARDAL，原工作区基线533dcb3ce3be99eab4b9d15dd6406f15552cb279；项目移植bfc1520 | Apache-2.0，LICENSE、NOTICE、源码头与引用 | 通信图SDP与分组恢复；平台设备辅助函数；增秩布局/完整因子导出修复；新CLI名与高精度摘要 |
| engines/bandwidth/ThirdParty/HiGHS | 保留的HiGHS1.6.0源码 | 该目录LICENSE及第三方许可 | 本地构建；补回原忽略规则遗漏、CMake必要的4个src/test文件 |

项目移植来源：https://github.com/lionelgxl/muxi_gpu_solver ，提交bfc1520218ff3df41374158a0d20161d34836ad0；应用层基线3a39bfdd68e20e684f4ecbd53c4e8ed69f3c5545；原报告基线cccc12469430dd916431bbbc07b50ba9499fe7cc；上一批H100材料eb45f01c74447c83782332e277177955a5ea9d77。Git历史和本轮构建清单共同标识实际执行版本。

cuPDLP-C中稀疏组件的LGPL-2.1-or-later声明和来源证明保留在其LICENSES/及THIRD_PARTY_NOTICES；不能将所有依赖概括为MIT。其他可选接口保留来源，但未启用的MPI、PreFOS、Python绑定、QUBO和MATIO不属于本轮验收功能。CPU兼容特征分解不用于本次调度QP的GPU迭代证明。

CUDA、cuBLAS、cuSPARSE、cuSOLVER、驱动、Nsight和沐曦专有SDK由目标环境提供，不随源码包分发。标准库应用层不新增第三方运行依赖；CPU独立复算可选使用SciPy，其环境单独配置。

各引擎保留的SOURCE_MANIFEST/SOURCE_PROVENANCE属于原来源记录，不是迁移后整仓的当前校验清单；当前构建来源以build_manifest.json及本轮材料SHA-256为准。保留原作者和许可证不代表新增版权转让或第三方授权承诺。

统一集成还保留main提交52162d8的沐曦运行环境/设备总线记录，平台专用入口位于cluster_opt/muxi_runtime.py；SDP公开长度检查接口和更严格尺度一致性检查合入cluster_opt/partition.py。主线0ab2e6b上的实验报告原样保留，不登记为本次集成代码的沐曦复验。
