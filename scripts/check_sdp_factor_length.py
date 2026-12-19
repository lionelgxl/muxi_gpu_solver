"""纯 SDP 因子长度回归：秩列表与文件长度不一致时必须失败。"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_opt.common import AppError
from cluster_opt.partition import require_factor_length


def main() -> int:
    rank = require_factor_length(32, [0.0] * 352, [11])
    if rank != 11:
        raise SystemExit(f"完整因子应接受 11 列，实际返回 {rank}")
    try:
        require_factor_length(32, [0.0] * 288, [11])
    except AppError as exc:
        if "288" not in str(exc) or "11" not in str(exc):
            raise SystemExit(f"截断因子的报错没有说明长度和秩：{exc}") from exc
    else:
        raise SystemExit("288 个数配 11 列时没有报错")
    print("check_sdp_factor_length: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
