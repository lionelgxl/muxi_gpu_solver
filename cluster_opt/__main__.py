"""python -m cluster_opt <bandwidth|scheduling|partition>"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from cluster_opt.bandwidth import run as run_bandwidth
from cluster_opt.partition import run as run_partition
from cluster_opt.scheduling import run as run_scheduling


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cluster_opt",
        description="异构算力集群资源调度与通信优化工具集",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    commands = {
        "bandwidth": ("集群网络带宽分配与流量优化", run_bandwidth),
        "scheduling": ("异构计算资源分配与负载均衡", run_scheduling),
        "partition": ("分布式任务划分与通信成本优化", run_partition),
    }
    for name, (help_text, _runner) in commands.items():
        item = sub.add_parser(name, help=help_text)
        item.add_argument("--input", required=True, help="该应用的数据目录")
        item.add_argument("--out", required=True, help="本次独立输出目录；拒绝覆盖非空目录")
        item.add_argument("--platform", choices=['h100','muxi'], default=os.environ.get('CLUSTER_PLATFORM','h100'))
        item.add_argument("--gpu", type=int, default=int(os.environ['CLUSTER_GPU']) if 'CLUSTER_GPU' in os.environ else None, help="物理设备编号；H100仅允许0或3")
    args = parser.parse_args(argv)
    _help, runner = commands[args.command]
    os.environ['CLUSTER_PLATFORM'] = args.platform
    if args.gpu is not None:
        os.environ['CLUSTER_GPU'] = str(args.gpu)
    elif args.platform == 'h100':
        os.environ['CLUSTER_GPU'] = '0'
    runner(Path(args.input), Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
