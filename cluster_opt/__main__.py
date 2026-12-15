"""python -m cluster_opt <bandwidth|scheduling|partition>"""

from __future__ import annotations

import argparse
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
        "bandwidth": ("网络带宽分配，调用 cuPDLP-C / plc", run_bandwidth),
        "scheduling": ("节点资源调度与负载均衡，调用 PDHCG", run_scheduling),
        "partition": ("通信图等分，调用 CARDAL", run_partition),
    }
    for name, (help_text, _runner) in commands.items():
        item = sub.add_parser(name, help=help_text)
        item.add_argument("--input", required=True, help="该应用的数据目录")
        item.add_argument("--out", required=True, help="本次运行的输出目录；已有内容会先清空")
    args = parser.parse_args(argv)
    _help, runner = commands[args.command]
    runner(Path(args.input), Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
