#!/usr/bin/env python3
"""根据公开数值生成三个应用的示例，并整理 SNAP 通信图。"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import sys
import urllib.request
from collections import defaultdict, deque
from pathlib import Path

# Google OR-Tools simple_max_flow_program.py
# https://github.com/google/or-tools/blob/stable/ortools/graph/samples/simple_max_flow_program.py
# https://developers.google.com/optimization/flow/maxflow
MAXFLOW_START = [0, 0, 0, 1, 1, 2, 2, 3, 3]
MAXFLOW_END = [1, 2, 3, 2, 4, 3, 4, 2, 4]
MAXFLOW_CAPACITY = [20, 30, 10, 40, 30, 10, 20, 5, 20]
MAXFLOW_SOURCE = 0
MAXFLOW_SINK = 4
MAXFLOW_PUBLISHED = 60

# Google OR-Tools assignment_task_sizes_sat.py
# https://github.com/google/or-tools/blob/stable/ortools/sat/samples/assignment_task_sizes_sat.py
# https://developers.google.com/optimization/assignment/assignment_cp
SCHEDULE_COSTS = [
    [90, 76, 75, 70, 50, 74, 12, 68],
    [35, 85, 55, 65, 48, 101, 70, 83],
    [125, 95, 90, 105, 59, 120, 36, 73],
    [45, 110, 95, 115, 104, 83, 37, 71],
    [60, 105, 80, 75, 59, 62, 93, 88],
    [45, 65, 110, 95, 47, 31, 81, 34],
    [38, 51, 107, 41, 69, 99, 115, 48],
    [47, 85, 57, 71, 92, 77, 109, 36],
    [39, 63, 97, 49, 118, 56, 92, 61],
    [47, 101, 71, 60, 88, 109, 52, 90],
]
SCHEDULE_DEMAND = [10, 7, 3, 12, 15, 4, 11, 5]
SCHEDULE_CAPACITY = 15

SNAP_URL = "https://snap.stanford.edu/data/email-Eu-core-temporal-Dept1.txt.gz"
SNAP_NAME = "email-Eu-core-temporal-Dept1.txt.gz"
SNAP_PAGE = "https://snap.stanford.edu/data/email-Eu-core-temporal.html"


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def max_flow_value(edges: list[tuple[int, int, float]], source: int, sink: int) -> float:
    residual = defaultdict(lambda: defaultdict(float))
    for src, dst, capacity in edges:
        residual[src][dst] += capacity
    total = 0.0
    while True:
        parent = {source: None}
        queue = deque([source])
        while queue:
            node = queue.popleft()
            for nxt, capacity in residual[node].items():
                if nxt not in parent and capacity > 1e-9:
                    parent[nxt] = node
                    queue.append(nxt)
        if sink not in parent:
            break
        cursor = sink
        bottle = float("inf")
        while cursor != source:
            prev = parent[cursor]
            bottle = min(bottle, residual[prev][cursor])
            cursor = prev
        cursor = sink
        while cursor != source:
            prev = parent[cursor]
            residual[prev][cursor] -= bottle
            residual[cursor][prev] += bottle
            cursor = prev
        total += bottle
    return total


def prepare_bandwidth(dest: Path) -> None:
    edges = list(zip(MAXFLOW_START, MAXFLOW_END, MAXFLOW_CAPACITY))
    value = max_flow_value(edges, MAXFLOW_SOURCE, MAXFLOW_SINK)
    if abs(value - MAXFLOW_PUBLISHED) > 1e-6:
        raise RuntimeError(f"公开最大流示例的复算结果是 {value}，与 {MAXFLOW_PUBLISHED} 不一致")
    folder = dest / "bandwidth"
    write_csv(
        folder / "links.csv",
        ["id", "src", "dst", "capacity"],
        [
            {"id": f"e{index:03d}", "src": src, "dst": dst, "capacity": capacity}
            for index, (src, dst, capacity) in enumerate(edges)
        ],
    )
    write_json(
        folder / "case.json",
        {
            "source": MAXFLOW_SOURCE,
            "sink": MAXFLOW_SINK,
            "capacity_unit": "OR-Tools example unit",
            "published_max_flow": MAXFLOW_PUBLISHED,
            "fields": "links.csv 的 src、dst、capacity 来自 OR-Tools 的 start_nodes、end_nodes、capacities；id 是按行生成的链路编号。相反方向的边保持独立。",
            "source_url": "https://developers.google.com/optimization/flow/maxflow",
            "source_code": "https://github.com/google/or-tools/blob/stable/ortools/graph/samples/simple_max_flow_program.py",
            "terms": "数值来自公开示例，容量单位不是实测带宽。published_max_flow 只用于核对这一份示例。",
        },
    )
    print(f"bandwidth: {folder}")


def prepare_scheduling(dest: Path) -> None:
    if len(SCHEDULE_COSTS) != 10 or any(len(row) != 8 for row in SCHEDULE_COSTS):
        raise RuntimeError("调度成本矩阵不是 10×8")
    if len(SCHEDULE_DEMAND) != 8:
        raise RuntimeError("任务需求的个数不是 8")
    folder = dest / "scheduling"
    write_csv(
        folder / "nodes.csv",
        ["id", "capacity"],
        [{"id": index, "capacity": SCHEDULE_CAPACITY} for index in range(len(SCHEDULE_COSTS))],
    )
    write_csv(
        folder / "tasks.csv",
        ["id", "demand"],
        [{"id": index, "demand": demand} for index, demand in enumerate(SCHEDULE_DEMAND)],
    )
    write_csv(
        folder / "costs.csv",
        ["node", "task", "cost"],
        [
            {"node": node, "task": task, "cost": cost}
            for node, row in enumerate(SCHEDULE_COSTS)
            for task, cost in enumerate(row)
        ],
    )
    write_json(
        folder / "case.json",
        {
            "lambda": 1.0,
            "fields": "nodes.csv 是执行单元和容量，tasks.csv 是任务需求，costs.csv 的行方向与公开 costs[worker][task] 一致。",
            "source_url": "https://developers.google.com/optimization/assignment/assignment_cp",
            "source_code": "https://github.com/google/or-tools/blob/stable/ortools/sat/samples/assignment_task_sizes_sat.py",
            "terms": "原示例是整数指派。本目录只保存同一组 costs、task_sizes 和 total_size_max，求解时改成连续可拆分凸二次规划。",
        },
    )
    print(f"scheduling: {folder}")


def open_snap(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return path.open("r", encoding="utf-8", errors="replace")


def prepare_partition(dest: Path, snap: Path | None) -> None:
    folder = dest / "partition"
    cache = folder / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    if snap is None:
        downloaded = cache / SNAP_NAME
        if not downloaded.is_file() or downloaded.stat().st_size == 0:
            print(f"下载 {SNAP_URL}")
            urllib.request.urlretrieve(SNAP_URL, downloaded)
        source_file = downloaded
    else:
        source_file = snap.expanduser().resolve()
        if not source_file.is_file():
            raise RuntimeError(f"找不到 SNAP 文件：{source_file}")
    digest = hashlib.sha256(source_file.read_bytes()).hexdigest()
    weights = defaultdict(float)
    degree = defaultdict(float)
    with open_snap(source_file) as handle:
        for line in handle:
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            parts = text.split()
            if len(parts) < 2:
                continue
            src = int(parts[0])
            dst = int(parts[1])
            if src == dst:
                continue
            left, right = (src, dst) if src < dst else (dst, src)
            weights[(left, right)] += 1.0
            degree[src] += 1.0
            degree[dst] += 1.0
    order = sorted(degree, key=lambda node: (-degree[node], node))[:32]
    if len(order) != 32:
        raise RuntimeError(f"加权度只能排出 {len(order)} 个节点，不足 32 个")
    chosen_set = set(order)
    local_of = {node: index for index, node in enumerate(order)}
    induced_edges = []
    for (src, dst), weight in sorted(weights.items()):
        if src in chosen_set and dst in chosen_set and weight > 0:
            i = local_of[src]
            j = local_of[dst]
            if i > j:
                i, j = j, i
            induced_edges.append((i, j, weight, src, dst))
    if not induced_edges:
        raise RuntimeError("导出子图没有正权重边")
    write_csv(
        folder / "nodes.csv",
        ["local_id", "original_id", "weighted_degree"],
        [
            {"local_id": index, "original_id": node, "weighted_degree": degree[node]}
            for index, node in enumerate(order)
        ],
    )
    write_csv(
        folder / "edges.csv",
        ["src", "dst", "weight"],
        [{"src": i, "dst": j, "weight": weight} for i, j, weight, _src, _dst in induced_edges],
    )
    write_json(
        folder / "case.json",
        {
            "fields": "原始文件每行是 sender、receiver、timestamp。edges.csv 使用导出子图的 local_id，weight 是双向交互次数。",
            "transform": "去掉自环；无序节点对累加双向次数；按全图加权度从高到低、编号从小到大选取节点；只保留导出子图里加权度仍为正的 32 个节点。",
            "source_url": SNAP_PAGE,
            "source_file": SNAP_NAME,
            "source_sha256": digest,
            "node_count": 32,
            "edge_count": len(induced_edges),
            "terms": "这是 Stanford SNAP 的公开邮件交互网络，用来代理通信频次。它不是本项目集群的实测流量或字节数。使用时请引用 SNAP 及原始论文。",
        },
    )
    print(f"partition: {folder}  edges={len(induced_edges)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="准备 bandwidth、scheduling、partition 的公开示例")
    parser.add_argument("--all", action="store_true", help="准备全部三个模块")
    parser.add_argument(
        "--module",
        action="append",
        choices=["bandwidth", "scheduling", "partition"],
        help="只准备指定模块，可重复",
    )
    parser.add_argument("--dest", default="examples", help="示例根目录")
    parser.add_argument("--snap", help="离线导入 SNAP Dept1 的 .txt 或 .txt.gz")
    args = parser.parse_args(argv)
    modules = args.module or (["bandwidth", "scheduling", "partition"] if args.all else [])
    if not modules:
        parser.error("请指定 --all 或 --module")
    dest = Path(args.dest)
    failures = []
    for name in modules:
        try:
            if name == "bandwidth":
                prepare_bandwidth(dest)
            elif name == "scheduling":
                prepare_scheduling(dest)
            else:
                prepare_partition(dest, Path(args.snap) if args.snap else None)
        except Exception as exc:
            failures.append(f"{name}: {exc}")
            print(f"{name}: 准备失败：{exc}", file=sys.stderr)
    if failures:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
