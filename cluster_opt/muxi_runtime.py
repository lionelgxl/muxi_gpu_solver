"""定位 cluster-bandwidth、cluster-scheduling、cluster-partition，并在沐曦单卡环境中启动它们。"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from cluster_opt.common import AppError, repo_root, write_json


def _existing_executable(path: Path | None) -> Path | None:
    if path is None:
        return None
    candidate = Path(os.path.expanduser(str(path)))
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return candidate.resolve()
    return None


_SOLVERS = {
    "bandwidth": {
        "binary": "cluster-bandwidth",
        "env": "BANDWIDTH_BIN",
        "relative": ("engines", "bandwidth", "build-mx", "bin", "cluster-bandwidth"),
    },
    "scheduling": {
        "binary": "cluster-scheduling",
        "env": "SCHEDULING_BIN",
        "relative": ("engines", "scheduling", "build-mx", "cluster-scheduling"),
    },
    "partition": {
        "binary": "cluster-partition",
        "env": "PARTITION_BIN",
        "relative": ("engines", "partition", "build", "cluster-partition"),
    },
}


def locate_solver(name: str) -> Path:
    spec = _SOLVERS.get(name)
    if spec is None:
        raise AppError(f"未知应用：{name}")
    root = repo_root()
    config_path = root / "cluster_opt.json"
    config = {}
    if config_path.is_file():
        import json

        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise AppError(f"{config_path} 不是合法 JSON：{exc}") from exc
        if not isinstance(config, dict):
            raise AppError(f"{config_path} 必须是 JSON 对象")

    install_root = os.environ.get("SOLVER_INSTALL_ROOT", "").strip()
    relative = root.joinpath(*spec["relative"])
    candidates = []
    if install_root:
        candidates.append(Path(install_root) / "bin" / spec["binary"])
    env_name = os.environ.get(spec["env"], "").strip()
    if env_name:
        candidates.append(Path(env_name))
    configured = config.get(name) or config.get(spec["binary"])
    if configured:
        candidates.append(Path(str(configured)))
    candidates.append(relative)
    tried = []
    for candidate in candidates:
        tried.append(str(candidate))
        found = _existing_executable(candidate)
        if found is not None:
            if found.name != spec["binary"]:
                raise AppError("正式入口仅接受新程序名：" + spec["binary"])
            return found
    raise AppError(
        f"找不到可执行的 {spec['binary']}。已查找：{'; '.join(tried)}。"
        "请按 README 编译对应工程，或设置 SOLVER_INSTALL_ROOT、"
        f"{spec['env']}，或在 {config_path} 中写明路径。"
        "正式验证不回退到旧的 plc、pdhcg、cardal 路径。"
    )


def pick_gpu() -> str:
    if os.environ.get("CUDA_VISIBLE_DEVICES", "").strip():
        return os.environ["CUDA_VISIBLE_DEVICES"].strip()
    ht_smi = shutil.which("ht-smi")
    if ht_smi is None:
        return "1"
    try:
        text = subprocess.check_output([ht_smi], text=True, stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return "1"
    current = None
    best = None
    for line in text.splitlines():
        header = re.search(r"\|\s*(\d+)\s+Mars\b", line)
        if header:
            current = header.group(1)
            continue
        memory = re.search(r"(\d+)\s*/\s*(\d+)\s*MiB", line)
        if current is not None and memory:
            used = int(memory.group(1))
            total = int(memory.group(2))
            free = total - used
            if best is None or free > best[0]:
                best = (free, current)
            current = None
    return best[1] if best else "1"


def solver_env() -> dict[str, str]:
    env = os.environ.copy()
    root = repo_root()
    highs = root / "engines" / "bandwidth" / ".coinor-deps" / "highs" / "lib"
    prefix = [
        path
        for path in ("/opt/hpcc/lib", "/opt/hpcc/htgpu_llvm/lib", str(highs))
        if Path(path).is_dir()
    ]
    old = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = ":".join(prefix + ([old] if old else []))
    env["CUDA_VISIBLE_DEVICES"] = env.get("CLUSTER_GPU") or pick_gpu()
    return env


def describe_selected_gpu(index: str) -> str:
    ht_smi = shutil.which("ht-smi")
    if ht_smi is None:
        return f"index={index} ht-smi=missing"
    try:
        text = subprocess.check_output([ht_smi], text=True, stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return f"index={index} ht-smi=failed"
    current = None
    name = ""
    bus = ""
    for line in text.splitlines():
        header = re.search(r"\|\s*(\d+)\s+(Mars\s+\S+)", line)
        if header:
            current = header.group(1)
            name = header.group(2)
            if current == index:
                found = re.search(r"(\d{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.\d)", line)
                if found:
                    bus = found.group(1)
                    break
            continue
        if current == index:
            found = re.search(r"(\d{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.\d)", line)
            if found:
                bus = found.group(1)
                break
    if not name:
        return f"index={index} name=unknown"
    return f"index={index} name={name} bus={bus}".strip()


def run_solver(cmd: list[str], log_path: Path, cwd: Path | None = None) -> tuple[str, dict]:
    env = solver_env()
    smi = shutil.which("ht-smi") or shutil.which("mx-smi")
    if not smi:
        raise AppError("缺少真实沐曦设备枚举工具；不回退到H100或CPU")
    try:
        inventory = subprocess.check_output([smi], text=True, stderr=subprocess.STDOUT, timeout=20)
    except (OSError, subprocess.SubprocessError) as exc:
        raise AppError("沐曦设备枚举失败") from exc
    if not re.search(r"Mars|MetaX|MXC|Metax", inventory, re.I):
        raise AppError("设备枚举未识别到真实沐曦平台")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    device_record = describe_selected_gpu(env.get("CUDA_VISIBLE_DEVICES", ""))
    with log_path.open("w", encoding="utf-8") as handle:
        handle.write(f"cluster_opt device: {device_record}\n")
        handle.flush()
        proc = subprocess.run(
            cmd,
            stdout=handle,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=str(cwd) if cwd else None,
        )
    text = log_path.read_text(encoding="utf-8", errors="replace")
    meta = {
        "returncode": proc.returncode,
        "cuda_visible_devices": env.get("CUDA_VISIBLE_DEVICES", ""),
        "device_record": device_record,
        "command": cmd,
        "log": str(log_path),
    }
    device = re.search(r"Cuda device\s+\d+:\s+.*", text)
    if device:
        meta["device_line"] = device.group(0).strip()
    if "Mars" in text and "device_line" not in meta:
        for line in text.splitlines():
            if "Mars" in line:
                meta["device_line"] = line.strip()
                break
    if proc.returncode != 0:
        tail = "\n".join(text.splitlines()[-40:])
        raise AppError(f"求解器退出码为 {proc.returncode}。日志末尾：\n{tail}", **meta)
    meta.update(platform="muxi", binary_sha256=__import__("hashlib").sha256(Path(cmd[0]).read_bytes()).hexdigest(),
                gpu_kernel_executed=False, gpu_evidence_status="PENDING_VENDOR_TRACE_REVIEW")
    write_json(log_path.parent / "device_inventory.json", {"method":smi,"output":inventory,"selected":device_record})
    write_json(log_path.parent / "execution.json", meta)
    return text, meta


def command_record(meta: dict) -> dict:
    recorded = {
        "solver_argv": meta.get("command", []),
        "cuda_visible_devices": meta.get("cuda_visible_devices", ""),
        "device_record": meta.get("device_record", ""),
        "log": meta.get("log", ""),
        "returncode": meta.get("returncode", 0),
    }
    if meta.get("device_line"):
        recorded["device_line"] = meta["device_line"]
    return recorded


def dump_failure(out: Path, summary: dict) -> None:
    write_json(out / "summary.json", summary)
