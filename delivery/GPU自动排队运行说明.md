# GPU 自动检测与实验排队

启动日期：2026-12-19。脚本：`delivery/scripts/watch_gpu.py`。

按当前授权，仅监测物理GPU0、GPU3，选择先空闲的H100运行LP、QP、SDP。每10秒检测一次，要求连续3次满足：无计算进程、利用率≤5%、已用显存≤1024MiB、空闲显存≥4096MiB。驱动查询失败或返回未知指标时继续等待。

检测通过后取得本项目的GPU协作锁，并再次检查，再立即启动真实实验。协作锁只协调本脚本的其他实例，不能阻止无关用户同时启动任务。实验本身使用显存与算力；每次结果单独保存，通过后自动释放并退出。每项失败最多尝试2次，重试前等待60秒；通过的项目不会重复启动。

本队列是用户本次要求启动的H100复核。此前H100三项已通过；双平台项目尚缺沐曦三项，本机H100结果不能替代它们。沐曦部署和补测见 `docs/04_双平台部署与复现说明.md`。

2026-12-19 本轮已在GPU3完成三项，07:34:20（上海时间）状态DONE并退出。GitHub公开克隆仅包含脚本与摘要，没有已启动的监测进程；以下命令用于需要时主动开始新一轮。

## 操作命令

从项目根目录执行：

```bash
.venv-delivery/bin/python delivery/scripts/watch_gpu.py --start
.venv-delivery/bin/python delivery/scripts/watch_gpu.py --status
.venv-delivery/bin/python delivery/scripts/watch_gpu.py --stop
```

`--start` 创建脱离当前终端的后台进程，重复启动不会创建同一队列的第二个实例。`--status` 显示真实PID存活状态、各任务状态和最近GPU指标。`--stop` 请求停止检测，并终止该队列正在运行的实验进程组；不会操作其他用户进程。

默认目录为 `delivery/evidence/gpu_queue/h100-recheck-20261219/`：

- `state.json`：实时状态、PID、启动标识、GPU最近指标、任务命令和结果位置。
- `watcher.log`：启动、设备选择、实验完成和异常记录。
- `runs/`：各任务各次尝试的启动日志及完整实验证据。

终态 `DONE` 表示本次队列三项均通过；`FAILED` 表示某些项目耗尽重试；`STOPPED` 表示用户停止；`ERROR` 需查看记录。仅脚本存活、GPU空闲或启动成功都不表示实验通过。

若需要开始一轮全新复核，显式使用新目录，三个命令均传相同目录：

```bash
.venv-delivery/bin/python delivery/scripts/watch_gpu.py --start --state-dir delivery/evidence/gpu_queue/新一轮目录
```

CPU调度回归检查为 `delivery/scripts/test_watch_gpu.py`，只验证排队逻辑和异常处理，不作为真实GPU实验结果。历史2026-12-17交付包保持原样；本轮运行另行留存。
