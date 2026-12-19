"""单源单汇、可拆分带宽分配，调用cluster-bandwidth。"""

from __future__ import annotations

import json
from pathlib import Path

from cluster_opt.common import (
    AppError,
    check_tol,
    fresh_output,
    norm_id,
    read_json,
    read_table,
    write_json,
    write_table,
)
from cluster_opt.metrics import capture_inputs, stopping_metrics
from cluster_opt.solvers import command_record, locate_solver, run_solver


def _mps_record(fields: list[str]) -> str:
    spans = [(1, 3), (4, 12), (14, 22), (24, 36), (39, 47), (49, 61)]
    buf = [" "] * 61
    for (start, end), text in zip(spans, fields):
        text = "" if text is None else str(text)
        if len(text) > end - start:
            raise AppError(f"MPS 字段超过固定宽度：{text}")
        for offset, char in enumerate(text):
            buf[start + offset] = char
    return "".join(buf).rstrip()


def load_case(source: Path) -> tuple[dict, list[dict]]:
    case = read_json(source / "case.json")
    for key in ("source", "sink", "capacity_unit"):
        if key not in case:
            raise AppError(f"case.json 必须给出 {key}")
    origin = norm_id(case["source"])
    sink = norm_id(case["sink"])
    if origin == sink:
        raise AppError("source 和 sink 不能是同一个节点")
    unit = str(case["capacity_unit"]).strip()
    if not unit:
        raise AppError("capacity_unit 不能为空")
    edges = []
    seen = set()
    for row in read_table(source / "links.csv", ["src", "dst", "capacity"]):
        edge_id = row["id"] if row.get("id") else f"e{len(edges):03d}"
        if edge_id in seen:
            raise AppError(f"链路编号重复：{edge_id}")
        seen.add(edge_id)
        capacity = float(row["capacity"])
        if capacity < 0:
            raise AppError(f"链路 {edge_id} 的容量是负数")
        edges.append(
            {
                "id": edge_id,
                "src": norm_id(row["src"]),
                "dst": norm_id(row["dst"]),
                "capacity": capacity,
            }
        )
    nodes = {edge["src"] for edge in edges} | {edge["dst"] for edge in edges} | {origin, sink}
    return {
        "source": origin,
        "sink": sink,
        "capacity_unit": unit,
        "published_max_flow": case.get("published_max_flow"),
        "nodes": sorted(nodes, key=lambda item: (str(type(item)), str(item))),
    }, edges


def build_model(case: dict, edges: list[dict]) -> dict:
    kept = [node for node in case["nodes"] if node != case["sink"]]
    row_of = {node: f"R{index:03d}" for index, node in enumerate(kept)}
    names = ["A000"] + [f"A{index:03d}" for index in range(1, len(edges) + 1)]
    columns = {name: {} for name in names}
    # 流出减流入在源点等于 F，所以 F 在源点行的系数是 -1。
    columns["A000"][row_of[case["source"]]] = -1.0
    for index, edge in enumerate(edges):
        name = names[index + 1]
        if edge["src"] in row_of:
            columns[name][row_of[edge["src"]]] = columns[name].get(row_of[edge["src"]], 0.0) + 1.0
        if edge["dst"] in row_of:
            columns[name][row_of[edge["dst"]]] = columns[name].get(row_of[edge["dst"]], 0.0) - 1.0
    bounds = {"A000": (0.0, None)}
    for index, edge in enumerate(edges):
        bounds[names[index + 1]] = (0.0, edge["capacity"])
    return {
        "names": names,
        "flow_name": "A000",
        "edge_names": names[1:],
        "rows": [row_of[node] for node in kept],
        "row_nodes": kept,
        "columns": columns,
        "bounds": bounds,
        "objective": {"A000": -1.0},
    }


def assert_model_follows_input(case: dict, edges: list[dict]) -> None:
    model = build_model(case, edges)
    if model["objective"].get("A000") != -1.0:
        raise AppError("吞吐量的目标系数不是 -1")
    source_row = model["rows"][model["row_nodes"].index(case["source"])]
    if abs(model["columns"]["A000"].get(source_row, 0.0) + 1.0) > 1e-12:
        raise AppError("源点守恒行没有把吞吐量写成流出减流入")
    changed = [dict(edge) for edge in edges]
    changed[0]["capacity"] = edges[0]["capacity"] + 5.0
    other = build_model(case, changed)
    if other["bounds"][other["edge_names"][0]][1] != changed[0]["capacity"]:
        raise AppError("修改容量后，模型上界没有跟着变化")
    if model["bounds"][model["edge_names"][0]][1] == other["bounds"][other["edge_names"][0]][1]:
        raise AppError("两条不同容量写进了相同的上界")


def write_mps(path: Path, model: dict) -> None:
    lines = ["NAME          FLOW", "ROWS", _mps_record(["N", "COST"])]
    for row in model["rows"]:
        lines.append(_mps_record(["E", row]))
    lines.append("COLUMNS")
    lines.append(_mps_record(["", "A000", "COST", "-1"]))
    for name in model["names"]:
        if name == "A000":
            entries = [(row, value) for row, value in model["columns"][name].items() if abs(value) > 0]
        else:
            entries = [(row, value) for row, value in model["columns"][name].items() if abs(value) > 0]
            if not entries:
                entries = [("COST", 0.0)]
        for row, value in entries:
            lines.append(_mps_record(["", name, row, f"{value:.8g}"]))
    lines.append("RHS")
    for row in model["rows"]:
        lines.append(_mps_record(["", "RHS1", row, "0"]))
    lines.append("BOUNDS")
    for name, (lower, upper) in model["bounds"].items():
        lines.append(_mps_record(["LO", "BND1", name, f"{lower:.8g}"]))
        if upper is not None:
            lines.append(_mps_record(["UP", "BND1", name, f"{upper:.8g}"]))
    lines.append("ENDATA")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cancel_cycles(nodes: list, edges: list[tuple], flow: list[float], tol: float) -> list[float]:
    flow = [0.0 if abs(value) <= tol else float(value) for value in flow]
    guard = 0
    limit = max(8, len(edges) * len(edges) + 4)
    while guard < limit:
        guard += 1
        adj = {node: [] for node in nodes}
        for index, (src, dst) in enumerate(edges):
            if flow[index] > tol:
                adj.setdefault(src, []).append((dst, index))
                adj.setdefault(dst, [])
        color = {node: 0 for node in adj}
        parent = {}
        cycle = None

        def walk(node) -> bool:
            nonlocal cycle
            color[node] = 1
            for nxt, edge_index in adj.get(node, []):
                if color.get(nxt, 0) == 0:
                    parent[nxt] = (node, edge_index)
                    if walk(nxt):
                        return True
                elif color.get(nxt) == 1:
                    found = [edge_index]
                    cursor = node
                    seen = set()
                    while cursor != nxt:
                        if cursor in seen or cursor not in parent:
                            return False
                        seen.add(cursor)
                        found.append(parent[cursor][1])
                        cursor = parent[cursor][0]
                    cycle = found
                    return True
            color[node] = 2
            return False

        found_cycle = False
        for start in list(adj):
            if color[start] == 0 and walk(start):
                found_cycle = True
                break
        if not found_cycle or not cycle:
            break
        delta = min(flow[index] for index in cycle)
        if delta <= tol:
            break
        for index in cycle:
            flow[index] -= delta
            if flow[index] <= tol:
                flow[index] = 0.0
    return flow


def _self_check_cycles() -> None:
    nodes = [0, 1, 2, 3]
    edges = [(0, 1), (1, 2), (2, 0), (0, 3)]
    cancelled = cancel_cycles(nodes, edges, [5.0, 5.0, 5.0, 2.0], 1e-8)
    if any(abs(cancelled[index]) > 1e-8 for index in (0, 1, 2)) or abs(cancelled[3] - 2.0) > 1e-8:
        raise AppError(f"环流消去自检失败：{cancelled}")


def _balance(edges: list[dict], flow: list[float], node) -> float:
    outbound = sum(value for edge, value in zip(edges, flow) if edge["src"] == node)
    inbound = sum(value for edge, value in zip(edges, flow) if edge["dst"] == node)
    return outbound - inbound


def recover(case: dict, edges: list[dict], model: dict, values: list[float], summary: dict, log: str) -> dict:
    if len(values) != len(model["names"]):
        raise AppError(
            f"解的变量个数是 {len(values)}，模型写出了 {len(model['names'])} 个。"
            "不能把这个向量按链路编号解释。"
        )
    import math
    if not all(math.isfinite(x) for x in values): raise AppError("流量解含有非有限数值")
    throughput = values[0]
    raw = values[1:]
    scale = max([abs(throughput), case.get("published_max_flow") or 0.0] + [edge["capacity"] for edge in edges] + [1.0])
    residual = summary.get("dPrimalFeas")
    tol = check_tol(scale, float(residual) if residual is not None else None)
    violations = []
    for edge, value in zip(edges, raw):
        if value < -tol or value > edge["capacity"] + tol:
            violations.append(f"{edge['id']} 的流量 {value} 超出容量 [0, {edge['capacity']}]")
    for node in case["nodes"]:
        gap = _balance(edges, raw, node)
        if node == case["source"]:
            expect = throughput
        elif node == case["sink"]:
            expect = -throughput
        else:
            expect = 0.0
        if abs(gap - expect) > tol:
            violations.append(f"节点 {node} 的净流出 {gap}，期望 {expect}")
    if abs(_balance(edges, raw, case["source"]) - (-_balance(edges, raw, case["sink"]))) > tol:
        violations.append("源点和汇点的吞吐量不一致")
    published = case.get("published_max_flow")
    published_gap = None
    if published is not None and published != "":
        published = float(published)
        published_gap = abs(throughput - published)
        if published_gap > tol:
            violations.append(f"吞吐量 {throughput} 与公开最大流 {published} 相差 {published_gap}")
    if violations:
        raise AppError("带宽分配校验失败：" + "；".join(violations), constraint_error=max(tol, 1.0))
    cancelled = cancel_cycles(
        case["nodes"],
        [(edge["src"], edge["dst"]) for edge in edges],
        raw,
        1e-8,
    )
    rows = []
    max_balance = 0.0
    for node in case["nodes"]:
        if node == case["source"]:
            expect = throughput
        elif node == case["sink"]:
            expect = -throughput
        else:
            expect = 0.0
        max_balance = max(max_balance, abs(_balance(edges, raw, node) - expect))
    for edge, raw_flow, flow in zip(edges, raw, cancelled):
        if edge["capacity"] == 0:
            utilization = ""
        else:
            utilization = f"{flow / edge['capacity']:.10g}"
        rows.append(
            {
                "edge_id": edge["id"],
                "src": edge["src"],
                "dst": edge["dst"],
                "capacity": f"{edge['capacity']:.10g}",
                "raw_flow": f"{raw_flow:.10g}",
                "flow": f"{flow:.10g}",
                "utilization": utilization,
            }
        )
    solve_path = "unknown"
    gpu = False
    if "Solved by HiGHS presolver." in log:
        solve_path = "highs_presolve"
    elif "enter main solve loop" in log:
        solve_path = "gpu_main_loop"
        gpu = True
    return {
        "rows": rows,
        "throughput": throughput,
        "constraint_error": max_balance,
        "capacity_violation": max([0.] + [max(-v, v-e["capacity"]) for e,v in zip(edges,raw)]),
        "tolerance": tol,
        "published_gap": published_gap,
        "solve_path": solve_path,
        "gpu_kernel_executed": gpu,
        "zero_capacity_edges": [edge["id"] for edge in edges if edge["capacity"] == 0],
    }


def run(source: Path, out: Path) -> dict:
    source = source.expanduser().resolve()
    out = fresh_output(out, source)
    inputs = capture_inputs(source, out)
    summary = {
        "input_sha256": inputs,
        "application": "bandwidth",
        "solver": "cluster-bandwidth",
        "upstream_solver": "cuPDLP-C",
        "solver_executable_name": "cluster-bandwidth",
        "check": "fail",
        "objective_meaning": "最大化单源单汇可拆分吞吐量 F。求解器最小化 -F。flow 是消去环流后的有效分配，raw_flow 是校验用的原始解。",
    }
    try:
        _self_check_cycles()
        case, edges = load_case(source)
        assert_model_follows_input(case, edges)
        model = build_model(case, edges)
        solver_dir = out / "solver"
        solver_dir.mkdir()
        mps_path = solver_dir / "bandwidth.mps"
        write_mps(mps_path, model)
        write_json(
            out / "variable_map.json",
            {
                "order": model["names"],
                "throughput": "A000",
                "edges": {name: edge["id"] for name, edge in zip(model["edge_names"], edges)},
                "dropped_conservation_node": case["sink"],
            },
        )
        plc = locate_solver("bandwidth")
        summary_path = solver_dir / "summary.json"
        solution_path = solver_dir / "solution.json"
        log_path = solver_dir / "solver.log"
        _text, meta = run_solver(
            [
                str(plc),
                "-fname",
                str(mps_path),
                "-ifPre",
                "0",
                "-savesol",
                "1",
                "-out",
                str(summary_path),
                "-outSol",
                str(solution_path),
                "-dPrimalTol",
                "1e-6",
                "-dDualTol",
                "1e-8",
                "-dGapTol",
                "1e-8",
                "-nIterLim",
                "10000",
                "-dTimeLim",
                "60",
            ],
            log_path,
        )
        summary.update(command_record(meta))
        if not solution_path.is_file() or not summary_path.is_file():
            raise AppError("cluster-bandwidth 没有同时写下 summary.json 和 solution.json")
        solver_summary = json.loads(summary_path.read_text(encoding="utf-8"))
        solution = json.loads(solution_path.read_text(encoding="utf-8"))
        status = str(solver_summary.get("terminationCode", ""))
        summary["status"] = status
        summary["solver_summary"] = {
            key: solver_summary.get(key)
            for key in ("terminationCode", "terminationIterate", "dSolvingTime", "dPrimalFeas", "dDualFeas", "dDualityGap", "dPrimalObj", "dDualObj", "dPrimalObjAverage", "dDualObjAverage", "dDualityGapAverage", "dRelPrimalFeas", "dRelDualFeas", "dRelDualityGap")
            if key in solver_summary
        }
        if status != "OPTIMAL":
            raise AppError(f"cluster-bandwidth 的终止状态是 {status or '未知'}，没有可用的最优解")
        summary["solver_stopping_metrics"] = stopping_metrics("bandwidth", solver_summary)
        selected_suffix = "Average" if "AVERAGE" in str(solver_summary.get("terminationIterate", "")).upper() else ""
        summary["absolute_duality_gap"] = abs(float(solver_summary["dDualityGap" + selected_suffix]))
        summary["selected_termination_iterate"] = solver_summary.get("terminationIterate")
        log = log_path.read_text(encoding="utf-8", errors="replace")
        recovered = recover(case, edges, model, solution["col_value"], solver_summary, log)
        write_table(
            out / "bandwidth.csv",
            ["edge_id", "src", "dst", "capacity", "raw_flow", "flow", "utilization"],
            recovered["rows"],
        )
        summary.update(
            {
                "check": "pass",
                "status": status,
                "capacity_unit": case["capacity_unit"],
                "source": case["source"],
                "sink": case["sink"],
                "throughput": recovered["throughput"],
                "constraint_error": recovered["constraint_error"],
                "capacity_violation": recovered["capacity_violation"],
                "capacity_error": recovered["capacity_violation"],
                "conservation_error": recovered["constraint_error"],
                "relative_gap": solver_summary["dRelDualityGap"],
                "relative_primal_feasibility": solver_summary["dRelPrimalFeas"],
                "relative_dual_feasibility": solver_summary["dRelDualFeas"],
                "absolute_gap": summary["absolute_duality_gap"],
                "termination_iterate": summary["selected_termination_iterate"],
                "gap_tolerance": 1e-8,
                "application_check": "pass",
                "gpu_kernel_executed": meta.get("gpu_kernel_executed", False),
                "tolerance": recovered["tolerance"],
                "published_max_flow": case.get("published_max_flow"),
                "published_gap": recovered["published_gap"],
                "solve_path": recovered["solve_path"],
                "gpu_kernel_executed": meta.get("gpu_kernel_executed", False),
                "zero_capacity_edges": recovered["zero_capacity_edges"],
            }
        )
        if not summary["gpu_kernel_executed"]:
            summary["gpu_note"] = "本次没有进入 cuPDLP 主迭代。不能据此认定 GPU 内核已执行。"
        write_json(out / "summary.json", summary)
        print(
            f"bandwidth: pass  throughput={recovered['throughput']:.10g}  "
            f"solve_path={recovered['solve_path']}  device={summary.get('cuda_visible_devices', '')}"
        )
        return summary
    except AppError as exc:
        summary["check"] = "fail"
        summary["error"] = str(exc)
        summary.update(exc.info)
        write_json(out / "summary.json", summary)
        print(f"bandwidth: fail  {exc}")
        raise SystemExit(1) from exc
