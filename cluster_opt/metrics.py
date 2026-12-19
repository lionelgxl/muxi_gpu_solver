"""Record stopping criteria separately from application feasibility checks."""
import hashlib
import json
import math
from pathlib import Path
import shutil
from cluster_opt.common import AppError, repo_root, write_json

def capture_inputs(source, out):
    target=out/'input';target.mkdir()
    hashes={}
    for p in sorted(source.iterdir()):
        if p.is_file() and p.suffix in ('.csv','.json'):
            shutil.copy2(p,target/p.name)
            hashes[p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
    write_json(out/'input_sha256.json',hashes)
    return hashes

def stopping_metrics(app, summary):
    rules=json.loads((repo_root()/'configs/acceptance.json').read_text())[app]
    names=(['dRelPrimalFeas','dRelDualFeas','dRelDualityGap'] if app=='bandwidth' else
           ['Relative Primal Residual','Relative Dual Residual','Relative Objective Gap'])
    limits=['solver_relative_primal_limit','solver_relative_dual_limit','solver_relative_gap_limit']
    result={}
    for name,rule in zip(names,limits):
        try:value=abs(float(summary[name]))
        except (KeyError,TypeError,ValueError) as exc:raise AppError('缺少求解器相对停止指标：'+name) from exc
        passed=math.isfinite(value) and value<=rules[rule]
        result[name]={'value':value,'limit':rules[rule],'pass':passed}
    if not all(x['pass'] for x in result.values()):
        raise AppError('求解器相对停止指标未达预先固定阈值', solver_stopping_metrics=result)
    return result
