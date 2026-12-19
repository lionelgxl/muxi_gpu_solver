# 项目交付材料（2026-12-19）

H100 的 LP、QP、SDP 均已真实运行并通过校验。本批次同算例双平台矩阵完成3/6；仓库已有另一批沐曦实验，输入不同，不能合并宣称6/6。

- [交付范围与双平台对齐说明](交付范围与双平台对齐说明.md)：与主线既有材料的关系、剩余补测。
- [适配测试报告](docs/06_适配测试报告.md)：真实结果、指标、阈值与证据范围。
- [双平台部署与复现说明](docs/04_双平台部署与复现说明.md)：构建、GPU运行、原件复算。
- `docs/00`：原任务清单；`01`—`03`：三类工具技术文档；`05`：测试方案；`07`：算例说明；`08`：软件版本和授权。共9份Word及对应Markdown。
- `cases/`、`configs/`、`scripts/`：冻结输入、判据和复现入口。
- `evidence/published/`：H100结果摘要、完整应用分配/流量/分组方案、内部原件哈希及执行源码指纹。
- [可下载交付包](packages/项目交付材料_20261219.zip)；校验见 `packages/SHA256SUMS`。

在仓库根目录、已安装 `delivery/requirements.lock` 依赖的Python环境中执行：

```bash
python delivery/scripts/check_materials.py
python delivery/scripts/test_watch_gpu.py
python delivery/scripts/test_delivery.py
```

公开材料检查不重审未发布的原始GPU跟踪。排队回归8项通过；交付回归4项通过，5项因依赖内部原件明确跳过。H100真实运行已在公开前审计内部原件，3项通过。原始日志、解文件、完整设备身份和Nsight跟踪内部备查，索引为 `evidence/published/raw_archive_index.json`；不是缺失文件仍可自动通过审计。

完整构建从仓库根目录执行 `python delivery/scripts/build.py --platform h100 --jobs 4`。GPU自动队列见 [操作说明](GPU自动排队运行说明.md)，仅监测获授权的GPU0和GPU3，检测空闲后启动真实实验，通过后释放资源。此次队列已于2026-12-19完成并退出，公开克隆没有正在运行的队列。

底层求解器和原有应用留在仓库既有目录，保留各组件许可。此分支提交应用材料和复现兼容修复，不包含新算法研究成果申报。原任务清单和交接单也保留在仓库根目录。
