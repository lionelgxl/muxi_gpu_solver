"""通信图二等分。调用 CARDAL，恢复低秩因子后再取整。"""

from __future__ import annotations

import math
import random
from pathlib import Path

from cluster_opt.common import (
    AppError,
    fresh_output,
    norm_id,
    parse_kv_text,
    read_number_lines,
    read_table,
    write_json,
    write_table,
)
from cluster_opt.metrics import capture_inputs, stopping_metrics
from cluster_opt.solvers import command_record, locate_solver, run_solver

PROJECTION_SEED = 20260315
PROJECTION_COUNT = 32


def sdpa_entries(n: int, edges: list[tuple[int, int, float]]) -> list[tuple[int, int, int, float]]:
    """文件中的单三角条目。目标矩阵写 +w/4，解析器会把它取负。"""
    acc: dict[tuple[int, int, int], float] = {}

    def add(mat: int, i: int, j: int, value: float) -> None:
        if abs(value) == 0:
            return
        if i > j:
            i, j = j, i
        key = (mat, i, j)
        acc[key] = acc.get(key, 0.0) + value

    for i, j, weight in edges:
        add(0, i, j, weight / 4.0)
    for i in range(n):
        add(1 + i, i, i, 1.0)
    for i in range(n):
        mat = 1 + n + i
        add(mat, i, i, 1.0)
        for j in range(n):
            if i != j:
                add(mat, i, j, 0.5)
    return [(mat, i, j, value) for (mat, i, j), value in sorted(acc.items())]


def write_sdpa(path: Path, n: int, edges: list[tuple[int, int, float]]) -> None:
    if n <= 0:
        raise AppError("半定矩阵阶数必须为正")
    entries = sdpa_entries(n, edges)
    lines = [
        "* equal-size bipartition, file objective off-diagonal is +w/4",
        str(2 * n),
        "1",
        str(n),
    ]
    rhs = [1.0] * n + [0.0] * n
    for start in range(0, len(rhs), 8):
        lines.append(" ".join(f"{value:.16g}" for value in rhs[start : start + 8]))
    for mat, i, j, value in entries:
        lines.append(f"{mat} 1 {i + 1} {j + 1} {value:.16g}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _dense_from_entries(n: int, entries: list[tuple[int, int, int, float]]) -> dict[int, list[list[float]]]:
    mats: dict[int, list[list[float]]] = {}
    for mat, i, j, value in entries:
        stored = -value if mat == 0 else value
        matrix = mats.setdefault(mat, [[0.0] * n for _ in range(n)])
        matrix[i][j] += stored
        if i != j:
            matrix[j][i] += stored
    return mats


def _inner(matrix: list[list[float]], gram: list[list[float]]) -> float:
    total = 0.0
    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            total += value * gram[i][j]
    return total


def _gram(signs: list[int]) -> list[list[float]]:
    return [[float(signs[i] * signs[j]) for j in range(len(signs))] for i in range(len(signs))]


def _cut(groups: list[int], edges: list[tuple[int, int, float]]) -> float:
    return sum(weight for i, j, weight in edges if groups[i] != groups[j])


def algebraic_self_check() -> None:
    """四点图：标签 1..4 对应下标 0..3。两个已知等分的割成本必须是 0 和 2。"""
    edges = [(0, 1, 1.0), (2, 3, 1.0)]
    if abs(_cut([0, 0, 1, 1], edges)) > 1e-12 or abs(_cut([0, 1, 0, 1], edges) - 2.0) > 1e-12:
        raise AppError("四点图的两个已知分组没有得到割成本 0 和 2")
    entries = sdpa_entries(4, edges)
    mats = _dense_from_entries(4, entries)
    inside = _gram([1, 1, -1, -1])
    across = _gram([1, -1, 1, -1])
    for gram, expect in ((inside, -1.0), (across, 1.0)):
        value = _inner(mats[0], gram)
        if abs(value - expect) > 1e-9:
            raise AppError(f"目标矩阵内积是 {value}，按 +w/4 写文件应得到 {expect}")
    for i in range(4):
        if abs(_inner(mats[1 + i], inside) - 1.0) > 1e-9:
            raise AppError(f"对角约束 {i + 1} 的系数不是 1")
        if abs(_inner(mats[5 + i], inside)) > 1e-9:
            raise AppError(f"行和约束 {i + 1} 没有把已知等分向量映到 0")
    heavier = sdpa_entries(4, [(0, 1, 2.0), (2, 3, 1.0)])
    base = {(mat, i, j): value for mat, i, j, value in entries}
    changed = {(mat, i, j): value for mat, i, j, value in heavier}
    if abs(changed[(0, 0, 1)] - 0.5) > 1e-12 or abs(base[(0, 0, 1)] - 0.25) > 1e-12:
        raise AppError("边权变化没有按 w/4 进入目标矩阵")
    if abs(changed[(5, 0, 1)] - base[(5, 0, 1)]) > 1e-12:
        raise AppError("边权变化不应改写行和约束")


def load_graph(source: Path) -> tuple[list, list[tuple[int, int, float]]]:
    edge_rows = read_table(source / "edges.csv", ["src", "dst", "weight"])
    nodes_path = source / "nodes.csv"
    if nodes_path.is_file():
        with nodes_path.open(newline="", encoding="utf-8") as handle:
            import csv

            reader = csv.DictReader(handle)
            fields = reader.fieldnames or []
            rows = [row for row in reader if any(str(value or "").strip() for value in row.values())]
        if not rows:
            raise AppError(f"{nodes_path} 没有数据行")
        if "local_id" in fields:
            id_key = "local_id"
            original_key = "original_id" if "original_id" in fields else "local_id"
        elif "id" in fields:
            id_key = "id"
            original_key = "original_id" if "original_id" in fields else "id"
        else:
            raise AppError("nodes.csv 需要 local_id 或 id 字段")
        rows = sorted(rows, key=lambda row: norm_id(row[id_key]))
        seen = set()
        nodes = []
        id_to_index = {}
        for row in rows:
            node_id = norm_id(row[id_key])
            if node_id in seen:
                raise AppError(f"节点编号重复：{node_id}")
            seen.add(node_id)
            id_to_index[node_id] = len(nodes)
            nodes.append(
                {
                    "local_id": len(nodes),
                    "original_id": norm_id(row[original_key]),
                    "file_id": node_id,
                }
            )
    else:
        endpoints = set()
        for row in edge_rows:
            src = norm_id(row["src"])
            dst = norm_id(row["dst"])
            if src != dst and float(row["weight"]) > 0:
                endpoints.add(src)
                endpoints.add(dst)
        ordered = sorted(endpoints, key=lambda item: (str(type(item)), str(item)))
        nodes = [{"local_id": index, "original_id": node_id, "file_id": node_id} for index, node_id in enumerate(ordered)]
        id_to_index = {node["file_id"]: node["local_id"] for node in nodes}

    combined: dict[tuple[int, int], float] = {}
    for row in edge_rows:
        src = norm_id(row["src"])
        dst = norm_id(row["dst"])
        weight = float(row["weight"])
        if src == dst or weight == 0:
            continue
        if weight < 0:
            raise AppError(f"边 ({src}, {dst}) 的权重是负数")
        if src not in id_to_index or dst not in id_to_index:
            raise AppError(f"边 ({src}, {dst}) 的端点不在节点表中")
        i = id_to_index[src]
        j = id_to_index[dst]
        if i == j:
            continue
        if i > j:
            i, j = j, i
        combined[(i, j)] = combined.get((i, j), 0.0) + weight
    edges = [(i, j, weight) for (i, j), weight in sorted(combined.items()) if weight > 0]
    n = len(nodes)
    if n == 0 or n % 2 != 0:
        raise AppError(f"节点数必须是正偶数，当前是 {n}")
    if not edges:
        raise AppError("至少需要一条正权重边")
    return nodes, edges


def _factor_matrix(values: list[float], n: int, rank: int) -> list[list[float]]:
    if rank <= 0 or len(values) != n * rank:
        raise AppError(f"低秩因子长度是 {len(values)}，不能排成 {n}×{rank}")
    return [[values[col * n + row] for col in range(rank)] for row in range(n)]


def _gram_from_factor(factor: list[list[float]]) -> list[list[float]]:
    n = len(factor)
    rank = len(factor[0]) if factor else 0
    return [
        [sum(factor[i][k] * factor[j][k] for k in range(rank)) for j in range(n)]
        for i in range(n)
    ]


def _constraint_error(gram: list[list[float]]) -> float:
    n = len(gram)
    diag = max(abs(gram[i][i] - 1.0) for i in range(n))
    rows = max(abs(sum(gram[i])) for i in range(n))
    return max(diag, rows)


def _relaxation(edges: list[tuple[int, int, float]], gram: list[list[float]]) -> float:
    return 0.5 * sum(weight * (1.0 - gram[i][j]) for i, j, weight in edges)


def _solver_inner(edges: list[tuple[int, int, float]], gram: list[list[float]]) -> float:
    return -0.5 * sum(weight * gram[i][j] for i, j, weight in edges)


def _leading_direction(factor: list[list[float]]) -> list[float]:
    n = len(factor)
    rank = len(factor[0])
    state = [1.0] * n
    for _ in range(40):
        projected = [sum(factor[i][k] * state[i] for i in range(n)) for k in range(rank)]
        nxt = [sum(factor[i][k] * projected[k] for k in range(rank)) for i in range(n)]
        norm = math.sqrt(sum(value * value for value in nxt))
        if norm < 1e-15:
            break
        state = [value / norm for value in nxt]
    return [sum(factor[i][k] * state[i] for i in range(n)) for k in range(rank)]


def best_groups(factor: list[list[float]], edges: list[tuple[int, int, float]]) -> tuple[float, list[int]]:
    n = len(factor)
    rank = len(factor[0])
    rng = random.Random(PROJECTION_SEED)
    directions = [_leading_direction(factor)]
    while len(directions) < PROJECTION_COUNT:
        directions.append([rng.gauss(0.0, 1.0) for _ in range(rank)])
    best_weight = None
    best_group = None
    for direction in directions:
        if math.sqrt(sum(value * value for value in direction)) < 1e-15:
            continue
        scores = [sum(factor[i][k] * direction[k] for k in range(rank)) for i in range(n)]
        order = sorted(range(n), key=lambda index: (scores[index], index))
        group = [0] * n
        for index in order[n // 2 :]:
            group[index] = 1
        weight = _cut(group, edges)
        if best_weight is None or weight < best_weight:
            best_weight = weight
            best_group = group
    if best_group is None:
        raise AppError("没有得到可用的投影方向")
    if sum(best_group) != n // 2:
        raise AppError("分组大小不相等")
    return best_weight, best_group


def solve_sdpa(binary: Path, dat_path: Path, out_dir: Path, time_limit: int) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "solver.log"
    _text, meta = run_solver(
        [str(binary), "-f", str(dat_path), "-O", str(out_dir), "-T", str(time_limit), "-e", "1e-4"],
        log_path,
    )
    stem = dat_path.name.split(".", 1)[0]
    summary_path = out_dir / f"{stem}_summary.txt"
    factor_path = out_dir / f"{stem}_primal_factor.txt"
    if not summary_path.is_file():
        raise AppError(f"cluster-partition 没有写下 {summary_path.name}")
    solver_summary = parse_kv_text(summary_path.read_text(encoding="utf-8", errors="replace"))
    values = read_number_lines(factor_path)
    ranks = read_number_lines(out_dir / f"{stem}_rank_list.txt")
    if any(value <= 0 or not value.is_integer() for value in ranks):
        raise AppError("PSD因子列数列表必须是正整数")
    return {
        "summary": solver_summary,
        "values": values,
        "rank_list": [int(value) for value in ranks],
        "meta": meta,
        "log": log_path.read_text(encoding="utf-8", errors="replace"),
    }


def require_factor_length(n: int, values: list[float], rank_list: list[int]) -> int:
    """Keep the mainline public check and reject whole-column truncation."""
    if not rank_list or len(rank_list) != 1:
        raise AppError("通信划分需要单个PSD块的实际因子列数列表")
    rank = rank_list[0]
    if type(rank) is not int or rank <= 0 or rank > n or len(values) != n * rank:
        raise AppError(f"PSD因子截断或秩不一致：实际{len(values)}，秩列表{rank_list}，应为{n * rank}")
    return rank


def _evaluate(n: int, edges: list[tuple[int, int, float]], solved: dict) -> dict:
    length = len(solved["values"])
    ranks = solved.get("rank_list")
    rank = require_factor_length(n, solved['values'], ranks)
    reported_rank = solved["summary"].get("Burer-Monteiro Rank")
    if reported_rank is not None and int(reported_rank) != rank:
        raise AppError("摘要因子列数与秩列表不一致")
    if not all(math.isfinite(v) for v in solved["values"]):
        raise AppError("低秩因子含有非有限数值")
    factor = _factor_matrix(solved["values"], n, rank)
    gram = _gram_from_factor(factor)
    error = _constraint_error(gram)
    if not math.isfinite(error):
        raise AppError("低秩因子含有非有限数值")
    status = solved["summary"].get("Termination Reason", "")
    residual_text = solved["summary"].get("Absolute Primal Residual", "")
    reported = float(residual_text) if residual_text else None
    limit = 1e-2 if status == "OPTIMAL" else 1e-3
    if reported is not None:
        limit = max(limit, min(5e-2, 20.0 * abs(reported)))
    if status != "OPTIMAL":
        raise AppError(f"cluster-partition 的终止状态是 {status or '未知'}，没有可用的松弛解")
    if error > limit:
        raise AppError(f"取整前对角或行和残差是 {error}，超过 {limit}")
    weight_sum = sum(weight for _i, _j, weight in edges)
    objective_gap = abs(float(solved["summary"].get("Primal Objective Value", "nan")) - _solver_inner(edges, gram))
    objective_limit = max(1e-2, weight_sum * max(error, 1e-6))
    # Preserve mainline's tighter scale check in addition to the H100 checks.
    scale_gap = abs(_relaxation(edges, gram) -
                    (float(solved['summary'].get('Primal Objective Value', 'nan')) + weight_sum / 2))
    scale_limit = max(1e-2, 100 * abs(reported or 0.))
    if not math.isfinite(scale_gap) or scale_gap > scale_limit:
        raise AppError(f"回读松弛目标与原尺度摘要不一致：{scale_gap}，上限{scale_limit}")
    if not math.isfinite(objective_gap) or objective_gap > objective_limit:
        raise AppError(
            f"回读矩阵与求解器目标不一致，差距 {objective_gap}。"
            "这通常表示目标符号、三角计数或因子排列不对。"
        )
    cut, groups = best_groups(factor, edges)
    if any(item not in (0, 1) for item in groups) or groups.count(0) != groups.count(1):
        raise AppError("取整后的两组大小不同")
    return {
        "rank": rank,
        "factor_length": length,
        "expected_factor_length": n * rank,
        "rank_list": ranks,
        "diagonal_error": max(abs(gram[i][i] - 1) for i in range(n)),
        "row_sum_error": max(abs(sum(row)) for row in gram),
        "constraint_limit": limit,
        "objective_limit": objective_limit,
        "scale_gap": scale_gap,
        "scale_limit": scale_limit,
        "constraint_error": error,
        "relaxation_objective": _relaxation(edges, gram),
        "solver_inner": _solver_inner(edges, gram),
        "objective_gap": objective_gap,
        "discrete_cross_weight": cut,
        "groups": groups,
        "status": status,
    }


def four_point_solver_check(binary: Path, out_dir: Path) -> None:
    edges = [(0, 1, 1.0), (2, 3, 1.0)]
    dat_path = out_dir / "four.dat-s"
    write_sdpa(dat_path, 4, edges)
    solved = solve_sdpa(binary, dat_path, out_dir, 60)
    # 覆盖秩推断：四点模型的阶数是 4。
    result = _evaluate(4, edges, solved)
    stopping_metrics("partition", solved["summary"])
    write_json(out_dir / "verification.json", result)
    if abs(result["discrete_cross_weight"]) > 1e-6:
        raise AppError(
            f"四点模型取整后的跨组权重是 {result['discrete_cross_weight']}，已知最优等分的割成本是 0"
        )
    reported = float(solved["summary"].get("Primal Objective Value", "nan"))
    if reported > -0.5:
        raise AppError(f"四点模型的求解器目标是 {reported}，符号或尺度与最小化跨组权重不一致")


def run(source: Path, out: Path) -> dict:
    source = source.expanduser().resolve()
    out = fresh_output(out, source)
    inputs = capture_inputs(source, out)
    summary = {
        "input_sha256": inputs,
        "application": "partition",
        "solver": "cluster-partition",
        "upstream_solver": "CARDAL",
        "solver_executable_name": "cluster-partition",
        "check": "fail",
        "objective_meaning": (
            "relaxation_objective 是等分半定松弛的跨组权重，不含全局最优保证；"
            "discrete_cross_weight 是固定种子投影取整后直接复算的跨组权重。"
        ),
        "projection_seed": PROJECTION_SEED,
        "projection_count": PROJECTION_COUNT,
    }
    try:
        algebraic_self_check()
        nodes, edges = load_graph(source)
        binary = locate_solver("partition")
        four_point_solver_check(binary, out / "model_check")
        summary["four_point_check"] = "pass"
        solver_dir = out / "solver"
        dat_path = solver_dir / "partition.dat-s"
        solver_dir.mkdir()
        write_sdpa(dat_path, len(nodes), edges)
        write_table(
            out / "id_map.csv",
            ["local_id", "original_id"],
            [{"local_id": node["local_id"], "original_id": node["original_id"]} for node in nodes],
        )
        solved = solve_sdpa(binary, dat_path, solver_dir, 180)
        summary.update(command_record(solved["meta"]))
        summary["solver_summary"] = solved["summary"]
        result = _evaluate(len(nodes), edges, solved)
        summary["solver_stopping_metrics"] = stopping_metrics("partition", solved["summary"])
        originals = [node["original_id"] for node in nodes]
        if len(originals) != len(set(map(str, originals))):
            raise AppError("原始节点编号有重复，不能作为分组输出")
        group_rows = [
            {"original_id": node["original_id"], "local_id": node["local_id"], "group": result["groups"][node["local_id"]]}
            for node in nodes
        ]
        group_rows.sort(key=lambda row: str(row["original_id"]))
        seen_groups = {row["group"] for row in group_rows}
        if seen_groups != {0, 1}:
            raise AppError("分组结果没有正好两组")
        write_table(out / "groups.csv", ["original_id", "local_id", "group"], group_rows)
        summary.update(
            {
                "check": "pass",
                "status": result["status"],
                "node_count": len(nodes),
                "edge_count": len(edges),
                "rank": result["rank"],
                **{key:result[key] for key in ["rank_list","factor_length","expected_factor_length","diagonal_error","row_sum_error","constraint_limit","objective_limit","scale_gap","scale_limit"]},
                "constraint_error": result["constraint_error"],
                "relaxation_objective": result["relaxation_objective"],
                "solver_objective": float(solved["summary"].get("Primal Objective Value", "nan")),
                "objective_gap": result["objective_gap"],
                "discrete_cross_weight": result["discrete_cross_weight"],
                "globally_optimal": False,
                "factor_columns": result["rank"],
                "objective_constant": sum(w for i,j,w in edges)/2.,
            }
        )
        write_json(out / "summary.json", summary)
        print(
            f"partition: pass  cross_weight={result['discrete_cross_weight']:.10g}  "
            f"relaxation={result['relaxation_objective']:.10g}  "
            f"device={summary.get('cuda_visible_devices', '')}"
        )
        return summary
    except AppError as exc:
        summary["check"] = "fail"
        summary["error"] = str(exc)
        write_json(out / "summary.json", summary)
        print(f"partition: fail  {exc}")
        raise SystemExit(1) from exc
