"""可拆分工作量的静态调度，调用cluster-scheduling。"""

from __future__ import annotations

from pathlib import Path

from cluster_opt.common import (
    AppError,
    check_tol,
    fresh_output,
    norm_id,
    parse_kv_text,
    read_json,
    read_number_lines,
    read_table,
    write_json,
    write_table,
)
from cluster_opt.metrics import capture_inputs, stopping_metrics
from cluster_opt.solvers import command_record, locate_solver, run_solver


def load_case(source: Path) -> dict:
    case = read_json(source / "case.json") if (source / "case.json").is_file() else {}
    lam = float(case.get("lambda", 1.0))
    if lam < 0:
        raise AppError("lambda 必须是非负数")
    nodes = []
    seen_nodes = set()
    for row in read_table(source / "nodes.csv", ["id", "capacity"]):
        node_id = norm_id(row["id"])
        if node_id in seen_nodes:
            raise AppError(f"节点编号重复：{node_id}")
        seen_nodes.add(node_id)
        capacity = float(row["capacity"])
        if capacity <= 0:
            raise AppError(f"节点 {node_id} 的容量必须为正")
        nodes.append({"id": node_id, "capacity": capacity})
    tasks = []
    seen_tasks = set()
    for row in read_table(source / "tasks.csv", ["id", "demand"]):
        task_id = norm_id(row["id"])
        if task_id in seen_tasks:
            raise AppError(f"任务编号重复：{task_id}")
        seen_tasks.add(task_id)
        demand = float(row["demand"])
        if demand < 0:
            raise AppError(f"任务 {task_id} 的需求是负数")
        tasks.append({"id": task_id, "demand": demand})
    costs = {}
    for row in read_table(source / "costs.csv", ["node", "task", "cost"]):
        key = (norm_id(row["node"]), norm_id(row["task"]))
        if key in costs:
            raise AppError(f"成本重复：节点 {key[0]} 任务 {key[1]}")
        if key[0] not in seen_nodes or key[1] not in seen_tasks:
            raise AppError(f"成本引用了未知节点或任务：{key}")
        costs[key] = float(row["cost"])
    allowed = None
    if "allowed" in case and case["allowed"] is not None:
        allowed = set()
        for item in case["allowed"]:
            if isinstance(item, dict):
                pair = (norm_id(item["node"]), norm_id(item["task"]))
            elif isinstance(item, (list, tuple)) and len(item) == 2:
                pair = (norm_id(item[0]), norm_id(item[1]))
            else:
                raise AppError("allowed 的每一项必须是 {node, task} 或二元组")
            if pair[0] not in seen_nodes or pair[1] not in seen_tasks:
                raise AppError(f"allowed 引用了未知节点或任务：{pair}")
            allowed.add(pair)
    for node in nodes:
        for task in tasks:
            pair = (node["id"], task["id"])
            if allowed is not None and pair not in allowed:
                costs.setdefault(pair, 0.0)
            elif pair not in costs:
                raise AppError(f"缺少节点 {pair[0]} 执行任务 {pair[1]} 的成本")
    return {"lambda": lam, "nodes": nodes, "tasks": tasks, "costs": costs, "allowed": allowed}


def build_model(data: dict) -> dict:
    nodes = data["nodes"]
    tasks = data["tasks"]
    m = len(nodes)
    n = len(tasks)
    if m == 0 or n == 0:
        raise AppError("节点和任务都不能是空的")
    cmax = max([1.0] + [abs(value) for value in data["costs"].values()])
    total_capacity = sum(node["capacity"] for node in nodes)
    total_demand = sum(task["demand"] for task in tasks)
    if total_capacity <= 0:
        raise AppError("节点容量之和必须为正")
    ubar = total_demand / total_capacity
    lam = data["lambda"]
    names = []
    roles = []
    linear = []
    bounds = {}
    quad = {}
    for node in nodes:
        for task in tasks:
            names.append(f"X{len(names):04d}")
            roles.append(("x", node["id"], task["id"]))
            linear.append(data["costs"][(node["id"], task["id"])] / (n * cmax))
            pair = (node["id"], task["id"])
            if data["allowed"] is not None and pair not in data["allowed"]:
                bounds[names[-1]] = (0.0, 0.0)
            else:
                bounds[names[-1]] = (0.0, 1.0)
    u_names = {}
    for node in nodes:
        names.append(f"U{len(u_names):03d}")
        roles.append(("u", node["id"]))
        linear.append(-2.0 * lam * ubar / m)
        bounds[names[-1]] = (0.0, 1.0)
        quad[names[-1]] = 2.0 * lam / m
        u_names[node["id"]] = names[-1]
    rows = []
    for task in tasks:
        coeffs = {}
        for name, role in zip(names, roles):
            if role[0] == "x" and role[2] == task["id"]:
                coeffs[name] = 1.0
        rows.append({"name": f"T{len(rows):03d}", "kind": "task", "key": task["id"], "rhs": 1.0, "coeffs": coeffs})
    for node in nodes:
        coeffs = {u_names[node["id"]]: -node["capacity"]}
        for name, role in zip(names, roles):
            if role[0] == "x" and role[1] == node["id"]:
                demand = next(task["demand"] for task in tasks if task["id"] == role[2])
                coeffs[name] = demand
        rows.append({"name": f"B{len(rows):03d}", "kind": "balance", "key": node["id"], "rhs": 0.0, "coeffs": coeffs})
    return {
        "names": names,
        "roles": roles,
        "linear": linear,
        "bounds": bounds,
        "quad": quad,
        "rows": rows,
        "n": n,
        "m": m,
        "cmax": cmax,
        "ubar": ubar,
        "lambda": lam,
        "constant_omitted": lam * ubar * ubar,
    }


def assert_capacity_sensitivity(data: dict) -> None:
    original = build_model(data)
    mutated = {
        "lambda": data["lambda"],
        "nodes": [dict(node) for node in data["nodes"]],
        "tasks": [dict(task) for task in data["tasks"]],
        "costs": dict(data["costs"]),
        "allowed": data["allowed"],
    }
    def changed(capacity: float, preferred: float) -> float:
        return preferred if abs(capacity - preferred) > 1e-8 else capacity + 5.0

    mutated["nodes"][0]["capacity"] = changed(data["nodes"][0]["capacity"], 10.0)
    if len(mutated["nodes"]) > 1:
        mutated["nodes"][1]["capacity"] = changed(data["nodes"][1]["capacity"], 20.0)
    variant = build_model(mutated)
    for model, source_nodes in ((original, data["nodes"]), (variant, mutated["nodes"])):
        for node in source_nodes:
            row = next(item for item in model["rows"] if item["kind"] == "balance" and item["key"] == node["id"])
            u_name = next(name for name, role in zip(model["names"], model["roles"]) if role == ("u", node["id"]))
            if abs(row["coeffs"][u_name] + node["capacity"]) > 1e-9:
                raise AppError(f"节点 {node['id']} 的利用率系数不是 {-node['capacity']}")
            if abs(model["quad"][u_name] - 2.0 * model["lambda"] / model["m"]) > 1e-9:
                raise AppError("利用率二次项没有按 2λ/m 写入")
            u_index = model["names"].index(u_name)
            expect = -2.0 * model["lambda"] * model["ubar"] / model["m"]
            if abs(model["linear"][u_index] - expect) > 1e-9:
                raise AppError("利用率线性项没有按 -2λū/m 写入")
    first = data["nodes"][0]["id"]
    original_u = next(name for name, role in zip(original["names"], original["roles"]) if role == ("u", first))
    variant_u = next(name for name, role in zip(variant["names"], variant["roles"]) if role == ("u", first))
    original_row = next(item for item in original["rows"] if item["kind"] == "balance" and item["key"] == first)
    variant_row = next(item for item in variant["rows"] if item["kind"] == "balance" and item["key"] == first)
    if abs(original_row["coeffs"][original_u] - variant_row["coeffs"][variant_u]) < 1e-9:
        raise AppError("把节点容量改为 10 后，平衡约束系数没有变化")
    demand_probe = {
        "lambda": data["lambda"],
        "nodes": [dict(node) for node in data["nodes"]],
        "tasks": [dict(task) for task in data["tasks"]],
        "costs": dict(data["costs"]),
        "allowed": data["allowed"],
    }
    demand_probe["tasks"][0]["demand"] = data["tasks"][0]["demand"] + 4.0
    shifted = build_model(demand_probe)
    task_id = data["tasks"][0]["id"]
    x_name = next(name for name, role in zip(shifted["names"], shifted["roles"]) if role[:2] == ("x", first) and role[2] == task_id)
    row = next(item for item in shifted["rows"] if item["kind"] == "balance" and item["key"] == first)
    if abs(row["coeffs"][x_name] - demand_probe["tasks"][0]["demand"]) > 1e-9:
        raise AppError("修改任务需求后，平衡约束里的需求系数没有变化")


def write_qps(path: Path, model: dict) -> None:
    lines = ["NAME          SCHED", "ROWS", " N  COST"]
    for row in model["rows"]:
        lines.append(f" E  {row['name']}")
    lines.append("COLUMNS")
    # 每个变量都先在目标行出现一次，保证解向量顺序与 names 一致。
    for name, coeff in zip(model["names"], model["linear"]):
        lines.append(f"    {name:<8}  COST      {coeff:.16g}")
    for row in model["rows"]:
        for name, value in row["coeffs"].items():
            lines.append(f"    {name:<8}  {row['name']:<8}  {value:.16g}")
    lines.append("RHS")
    for row in model["rows"]:
        lines.append(f"    RHS1      {row['name']:<8}  {row['rhs']:.16g}")
    lines.append("BOUNDS")
    for name, (lower, upper) in model["bounds"].items():
        lines.append(f" LO BND1      {name:<8}  {lower:.16g}")
        lines.append(f" UP BND1      {name:<8}  {upper:.16g}")
    lines.append("QUADOBJ")
    for name, value in model["quad"].items():
        lines.append(f"    {name:<8}  {name:<8}  {value:.16g}")
    lines.append("ENDATA")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def recover(data: dict, model: dict, values: list[float], solver_summary: dict) -> dict:
    if len(values) != len(model["names"]):
        raise AppError(f"解有 {len(values)} 个数，模型有 {len(model['names'])} 个变量")
    import math
    if not all(math.isfinite(x) for x in values): raise AppError("调度解含有非有限数值")
    assignment = {}
    utilization = {}
    for name, role, value in zip(model["names"], model["roles"], values):
        if role[0] == "x":
            assignment[(role[1], role[2])] = value
        else:
            utilization[role[1]] = value
    reported = solver_summary.get("Absolute Primal Residual")
    scale = max(model["cmax"], max(node["capacity"] for node in data["nodes"]), 1.0)
    tol = check_tol(scale, float(reported) if reported not in (None, "") else None)
    violations = []
    for task in data["tasks"]:
        total = sum(assignment[(node["id"], task["id"])] for node in data["nodes"])
        if abs(total - 1.0) > tol:
            violations.append(f"任务 {task['id']} 的分配比例之和是 {total}")
    loads = []
    for node in data["nodes"]:
        load = sum(task["demand"] * assignment[(node["id"], task["id"])] for task in data["tasks"])
        used = utilization[node["id"]]
        if load < -tol or load > node["capacity"] + tol:
            violations.append(f"节点 {node['id']} 的负载 {load} 超出容量 {node['capacity']}")
        if used < -tol or used > 1.0 + tol:
            violations.append(f"节点 {node['id']} 的利用率 {used} 不在 [0, 1]")
        if abs(node["capacity"] * used - load) > tol:
            violations.append(f"节点 {node['id']} 的利用率与负载不一致")
        for task in data["tasks"]:
            fraction = assignment[(node["id"], task["id"])]
            upper = 0.0 if data["allowed"] is not None and (node["id"], task["id"]) not in data["allowed"] else 1.0
            if fraction < -tol or fraction > upper + tol:
                violations.append(f"节点 {node['id']} 任务 {task['id']} 的比例 {fraction} 超出边界")
        loads.append({"id": node["id"], "capacity": node["capacity"], "load": load, "utilization": used})
    qps_objective = 0.0
    for coeff, value in zip(model["linear"], values):
        qps_objective += coeff * value
    for name, q_value in model["quad"].items():
        value = values[model["names"].index(name)]
        qps_objective += 0.5 * q_value * value * value
    reported_obj = solver_summary.get("Primal Objective Value")
    objective_gap = None
    if reported_obj not in (None, ""):
        objective_gap = abs(float(reported_obj) - qps_objective)
        if objective_gap > tol:
            violations.append(f"回读解的目标值 {qps_objective} 与求解器报告的 {reported_obj} 不一致")
    if violations:
        raise AppError("调度校验失败：" + "；".join(violations))
    allocation = []
    for node in data["nodes"]:
        for task in data["tasks"]:
            fraction = assignment[(node["id"], task["id"])]
            allocation.append(
                {
                    "node_id": node["id"],
                    "task_id": task["id"],
                    "fraction": f"{fraction:.10g}",
                    "cost": f"{data['costs'][(node['id'], task['id'])]:.10g}",
                    "demand": f"{task['demand']:.10g}",
                    "assigned_demand": f"{(task['demand'] * fraction):.10g}",
                }
            )
    node_rows = [
        {
            "node_id": item["id"],
            "capacity": f"{item['capacity']:.10g}",
            "load": f"{item['load']:.10g}",
            "utilization": f"{item['utilization']:.10g}",
        }
        for item in loads
    ]
    task_error = max(abs(sum(assignment[(node["id"], task["id"])] for node in data["nodes"]) - 1.) for task in data["tasks"])
    bound_error = max([0.] + [max(-assignment[(node["id"], task["id"])], assignment[(node["id"], task["id"])] - (0. if data["allowed"] is not None and (node["id"],task["id"]) not in data["allowed"] else 1.)) for node in data["nodes"] for task in data["tasks"]])
    capacity_error = max([0.] + [max(-item["load"], item["load"]-item["capacity"]) for item in loads])
    utilization_error = max([0.] + [max(-item["utilization"],item["utilization"]-1.) for item in loads])
    balance_error = max(abs(item["capacity"] * item["utilization"] - item["load"]) for item in loads)
    return {
        "task_sum_error": task_error,
        "fraction_bound_violation": bound_error,
        "capacity_violation": capacity_error,
        "utilization_bound_violation": utilization_error,
        "load_balance_error": balance_error,
        "allocation": allocation,
        "nodes": node_rows,
        "constraint_error": max(task_error,bound_error,capacity_error,utilization_error,balance_error),
        "tolerance": tol,
        "qps_objective": qps_objective,
        "application_objective": qps_objective + model["constant_omitted"],
        "objective_gap": objective_gap,
    }


def run(source: Path, out: Path) -> dict:
    source = source.expanduser().resolve()
    out = fresh_output(out, source)
    inputs = capture_inputs(source, out)
    summary = {
        "input_sha256": inputs,
        "application": "scheduling",
        "solver": "cluster-scheduling",
        "upstream_solver": "PDHCG",
        "solver_executable_name": "cluster-scheduling",
        "check": "fail",
        "objective_meaning": (
            "连续可拆分调度的凸二次目标。solver 目标省略了常数 λū²；"
            "application_objective 含该常数。比例是连续值，不是整数指派。"
        ),
    }
    try:
        data = load_case(source)
        assert_capacity_sensitivity(data)
        model = build_model(data)
        solver_dir = out / "solver"
        solver_dir.mkdir()
        qps_path = solver_dir / "schedule.qps"
        write_qps(qps_path, model)
        write_json(
            out / "variable_map.json",
            {
                "order": [
                    {"name": name, "role": list(role)} for name, role in zip(model["names"], model["roles"])
                ]
            },
        )
        binary = locate_solver("scheduling")
        log_path = solver_dir / "solver.log"
        _text, meta = run_solver(
            [
                str(binary),
                str(qps_path),
                str(solver_dir),
                "--presolve",
                "0",
                "--eps_opt",
                "1e-6",
                "--eps_feas",
                "1e-6",
                "--time_limit",
                "60",
                "--iter_limit",
                "100000",
            ],
            log_path,
        )
        summary.update(command_record(meta))
        summary_path = solver_dir / "schedule_summary.txt"
        solution_path = solver_dir / "schedule_primal_solution.txt"
        solver_summary = parse_kv_text(summary_path.read_text(encoding="utf-8", errors="replace"))
        status = solver_summary.get("Termination Reason", "")
        summary["status"] = status
        summary["solver_summary"] = solver_summary
        if status != "OPTIMAL":
            raise AppError(f"cluster-scheduling 的终止状态是 {status or '未知'}，没有可用的最优解")
        summary["solver_stopping_metrics"] = stopping_metrics("scheduling", solver_summary)
        values = read_number_lines(solution_path)
        recovered = recover(data, model, values, solver_summary)
        write_table(
            out / "allocation.csv",
            ["node_id", "task_id", "fraction", "cost", "demand", "assigned_demand"],
            recovered["allocation"],
        )
        write_table(
            out / "node_utilization.csv",
            ["node_id", "capacity", "load", "utilization"],
            recovered["nodes"],
        )
        summary.update(
            {
                "check": "pass",
                "status": status,
                "lambda": model["lambda"],
                "ubar": model["ubar"],
                "cmax": model["cmax"],
                "constant_omitted": model["constant_omitted"],
                "qps_objective": recovered["qps_objective"],
                "application_objective": recovered["application_objective"],
                "objective_gap": recovered["objective_gap"],
                "readback_objective_gap": recovered["objective_gap"],
                "solver_relative_gap": solver_summary.get("Relative Objective Gap"),
                "capacity_error": recovered["capacity_violation"],
                "bound_error": max(recovered["fraction_bound_violation"],recovered["utilization_bound_violation"]),
                "balance_error": recovered["load_balance_error"],
                "constraint_error": recovered["constraint_error"],
                **{key:recovered[key] for key in ["task_sum_error","fraction_bound_violation","capacity_violation","utilization_bound_violation","load_balance_error"]},
                "tolerance": recovered["tolerance"],
                "schedule_kind": "continuous_splittable",
            }
        )
        write_json(out / "summary.json", summary)
        print(
            f"scheduling: pass  qps_objective={recovered['qps_objective']:.10g}  "
            f"device={summary.get('cuda_visible_devices', '')}"
        )
        return summary
    except AppError as exc:
        summary["check"] = "fail"
        summary["error"] = str(exc)
        summary.update({key: value for key, value in exc.info.items() if key not in summary})
        write_json(out / "summary.json", summary)
        print(f"scheduling: fail  {exc}")
        raise SystemExit(1) from exc
