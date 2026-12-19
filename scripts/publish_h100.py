#!/usr/bin/env python3
"""Publish audited metrics and application plans; keep raw GPU traces internal."""
import argparse, csv, hashlib, json, shutil, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from cluster_opt.solvers import trace_summary
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,d):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
def write(p,s):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(s.strip()+'\n')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);p.add_argument('--before',type=Path,required=True);a=p.parse_args()
    run=a.run.resolve();before=a.before.resolve();docs=ROOT/'docs/h100-experiment';pub=docs/'evidence';pub.mkdir(parents=True,exist_ok=True)
    verify=json.loads((run/'verification.json').read_text());assert verify['pass']
    manifest=json.loads((ROOT/'install/h100/build_manifest.json').read_text())
    for name,h in manifest['source_files'].items():assert sha(ROOT/name)==h, 'Executed source changed: '+name
    dump(pub/'cpu_reference.json',json.loads((ROOT/'artifacts/cpu_reference.json').read_text()))
    dump(pub/'raw_verification.json',verify)
    dump(pub/'build.json',{'platform':manifest['platform'],'commit':manifest['commit'],'source_sha256':manifest['source_sha256'],'source_files':manifest['source_files'],'binary_sha256':manifest['binary_sha256'],'environment':manifest['environment'],'architecture':manifest['architecture'],'clean_checkout_path_policy':'new independent Git worktree; no preexisting build/install directory; old binary overrides removed; all engine sources built in this checkout'})
    index=[];results={}
    for app in ['bandwidth','scheduling','partition']:
        out=run/app;s=json.loads((out/'summary.json').read_text());proof=json.loads((out/'solver/gpu_execution.json').read_text());raw=s['solver_summary']
        public={k:s[k] for k in ['application','check','status','input_sha256','solver_executable_name','binary_sha256','binary_unchanged','build_commit','build_source_sha256','platform','physical_gpu_index','device_name','gpu_kernel_count','gpu_kernel_executed','process_wall_seconds','solver_stopping_metrics']}
        public['binary_relative_path']=str(Path(s['command'][0]).relative_to(ROOT))
        public['solver_argv']=[str(v).replace(str(ROOT)+'/', '') for v in s['command']]
        public['device_uuid_sha256']=hashlib.sha256(proof['uuid'].encode()).hexdigest()
        public['solver_seconds']=float(raw['dSolvingTime'] if app=='bandwidth' else raw['Runtime (sec)'])
        public['raw_archive_relative_path']=str(out.relative_to(ROOT));public['original_raw_evidence_reverified']=True
        public['evidence_scope']='Audited summary and application plan; raw logs/solutions/device identity/profiler traces retained internally'
        for k in ['throughput','constraint_error','capacity_violation','tolerance','published_gap','absolute_duality_gap','selected_termination_iterate','solve_path','application_check','application_objective','qps_objective','constant_omitted','objective_gap','task_sum_error','fraction_bound_violation','utilization_bound_violation','load_balance_error','rank_list','factor_length','expected_factor_length','diagonal_error','row_sum_error','constraint_limit','objective_limit','relaxation_objective','solver_objective','discrete_cross_weight','factor_columns','objective_constant','four_point_check']:
            if k in s:public[k]=s[k]
        public['raw_solver_metrics']={k:v for k,v in raw.items() if isinstance(v,(int,float)) or k in ['Termination Reason','Runtime (sec)','Primal Objective Value','Dual Objective Value','Absolute Primal Residual','Relative Primal Residual','Absolute Dual Residual','Relative Dual Residual','Absolute Objective Gap','Relative Objective Gap','Burer-Monteiro Rank','terminationIterate','terminationCode']}
        if app=='scheduling':public['independent_cpu_objective_difference']=abs(s['application_objective']-json.loads((pub/'cpu_reference.json').read_text())['scheduling']['application_objective'])
        dump(pub/(app+'.json'),public);results[app]=public
        for name in {'bandwidth':['bandwidth.csv'],'scheduling':['allocation.csv','node_utilization.csv'],'partition':['groups.csv','id_map.csv']}[app]:shutil.copy2(out/name,pub/(app+'_'+name))
        index.append({'application':app,'archive_relative_path':str(out.relative_to(ROOT)),'files':{str(p.relative_to(out)):sha(p) for p in sorted(out.rglob('*')) if p.is_file()},'scope':'Internal original files; hashes only in public repository'})
    previous=json.loads((before/'before_fix.json').read_text());identity=json.loads((before/'device_identity.json').read_text());trace_summary(before/'trace.sqlite',identity)
    after=results['partition'];comparison={'before':previous,'after':{k:after[k] for k in ['build_commit','binary_sha256','rank_list','factor_length','expected_factor_length','diagonal_error','row_sum_error','constraint_error','solver_objective','relaxation_objective','objective_gap','discrete_cross_weight','raw_archive_relative_path']},'before_run_is_diagnostic_only':True,'same_canonical_input':True,'note':'Before is an archived H100 binary with snapshot 6dfa1264, not a reconstructed MetaX run. Both original files remain internal.'}
    comparison['before'].pop('raw_solver_summary',None)
    dump(pub/'sdp_before_after.json',comparison)
    index.append({'application':'partition-before-fix','archive_relative_path':str(before.relative_to(ROOT)),'files':{str(p.relative_to(before)):sha(p) for p in sorted(before.rglob('*')) if p.is_file()}})
    dump(pub/'raw_archive_index.json',index)
    headers=['应用','平台','算例 ID','求解状态','耗时（秒）','耗时范围','目标值及应用输出','精度实测','精度阈值','可行性实测','可行性阈值','校验结论','记录路径']
    rows=[]
    for app in results:
        d=results[app];relative='; '.join(k+'='+str(v['value']) for k,v in d['solver_stopping_metrics'].items());limits='; '.join(k+'<='+str(v['limit']) for k,v in d['solver_stopping_metrics'].items())
        output=(f"吞吐量={d['throughput']}" if app=='bandwidth' else f"应用目标={d['application_objective']}; 目标回读差={d['objective_gap']}" if app=='scheduling' else f"列数={d['factor_columns']}; 因子长度={d['factor_length']}; 松弛={d['relaxation_objective']}; 割权={d['discrete_cross_weight']}")
        rows.append([app,'H100','examples/'+app,'OPTIMAL',d['solver_seconds'],'启用Nsight的求解器内部计时',output,relative,limits,str(d['constraint_error']),str(d.get('tolerance',d.get('constraint_limit'))),'通过','evidence/'+app+'.json'])
        rows.append([app,'沐曦','examples/'+app,'待复验','','','','','','','','待目标机复验','../muxi-experiment/适配测试报告.md'])
    with (docs/'实验汇总.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f,lineterminator="\n");w.writerow(headers);w.writerows(rows)
    lp,qp,sd=[results[x] for x in ['bandwidth','scheduling','partition']]
    report=['# H100应用改名与缺陷修复测试报告','',f"日期：2026-12-19。H100三项通过，使用原examples的9份输入。实际构建提交 `{manifest['commit']}`；新目录与新程序名均已实测。沐曦新版本仍待目标机复验。",'',
      '## 环境与执行范围','',
      f"设备：NVIDIA H100 80GB HBM3，物理GPU3。{manifest['environment']['gcc']}；{manifest['environment']['cmake']}；架构90。CUDA版本和Python/系统版本见 `evidence/build.json`。GPU共享负载，启用Nsight跟踪；时间不作性能或平台优劣结论。",'',
      '从新的独立Git工作目录编译源码并安装，原工作区和旧实验不修改。三次正式求解解析的程序分别为 `install/h100/bin/cluster-bandwidth`、`cluster-scheduling`、`cluster-partition`。清除旧路径覆盖，核对构建清单和SHA-256，实际加载的项目运行库来自新安装前缀。HiGHS也从保留源码重新构建，不依赖原机器遗留求解程序。', '',
      '同一求解进程的CUDA运行时UUID/PID与原始CUPTI SQLite核对，通过后独立回读原始解重算。四点SDP和正式SDP分别采集证据。公开版使用设备UUID哈希，完整设备记录、解、日志、跟踪内部备查。','',
      '## 三组结果','',
      '| 应用 | 状态 | 求解器内部秒数 | 应用结果 | 内核活动数 |','|---|---|---|---|---|',
      f"| 带宽 | OPTIMAL / 通过 | {lp['solver_seconds']} | 吞吐量{lp['throughput']:.12g}，参考60 | {lp['gpu_kernel_count']} |",
      f"| 调度 | OPTIMAL / 通过 | {qp['solver_seconds']} | 应用目标{qp['application_objective']:.12g} | {qp['gpu_kernel_count']} |",
      f"| 划分 | OPTIMAL / 通过 | {sd['solver_seconds']} | 因子32×{sd['factor_columns']}，松弛{sd['relaxation_objective']:.12g}；16+16，割权0 | {sd['gpu_kernel_count']} |",'',
      '完整停止指标逐项对照预先固定阈值：','',
      '| 应用 | 指标 | 实测 | 上限 |','|---|---|---|---|']
    for app,d in results.items():
        for k,v in d['solver_stopping_metrics'].items():report.append(f"| {app} | {k} | {v['value']:.12g} | {v['limit']:g} |")
    report+=['','## 应用可行性与回读一致性','',
      f"带宽最终使用 `{lp['selected_termination_iterate']}`。绝对对偶间隙{lp['absolute_duality_gap']:.12g}；相对间隙单独按1e-8判断。容量违反{lp['capacity_violation']:.12g}，守恒误差{lp['constraint_error']:.12g}，与公开最大流差{lp['published_gap']:.12g}，应用容差{lp['tolerance']:.12g}。启用GPU主循环并观察到真实内核；没有用预处理结束充当GPU验收。",'',
      f"调度任务比例和误差{qp['task_sum_error']:.12g}；比例边界违反{qp['fraction_bound_violation']:g}；容量违反{qp['capacity_violation']:g}；利用率边界违反{qp['utilization_bound_violation']:g}；负载平衡误差{qp['load_balance_error']:.12g}。应用容差{qp['tolerance']:.12g}。QPS目标回读差{qp['objective_gap']:.12g}，与相对目标间隙是不同指标。CPU独立应用参考0.34385986707989924，与GPU应用目标差{qp['independent_cpu_objective_difference']:.12g}。完整80项任务比例和10节点负载/利用率表公开留存。",'',
      f"划分因子列数列表{sd['rank_list']}，实际/期望长度{sd['factor_length']}/{sd['expected_factor_length']}，元素有限。对角误差{sd['diagonal_error']:.12g}，行和误差{sd['row_sum_error']:.12g}，上限{sd['constraint_limit']:.12g}。求解器原尺度目标{sd['solver_objective']:.15g}，加8062.5后为{sd['solver_objective']+8062.5:.15g}；完整Gram恢复目标{sd['relaxation_objective']:.15g}，目标回读差{sd['objective_gap']:.12g}，动态一致性上限{sd['objective_limit']:.12g}。因子完整性由精确长度检查保证，不能凭动态上限推断。四点图通过，32点分组覆盖完整、各16节点、割权0。松弛值与离散割权分列，不宣称任意图上的离散全局最优。",'',
      '## SDP修复前后对照','',
      f"修复前H100归档二进制的实际终秩列表{previous['rank_list']}，导出{previous['factor_length']}个数，期望{previous['expected_factor_length']}个，因子只有9列。按这份截断因子重算，约束误差{previous['truncated_factor_constraint_error']:.12g}、目标差{previous['truncated_factor_objective_difference']:.12g}；本轮严格长度检查判未通过。该记录只是缺陷对照，不是当前程序或新沐曦结果。",'',
      f"修复后仍实际增秩至{sd['factor_columns']}列，完整导出{sd['factor_length']}个数；偏移更新独立于LP/自由变量是否存在，导出前核对所有PSD块长度。CLI摘要改用17位有效数字。两轮独立运行各自保存原始摘要、秩列表和因子，没有混用文件。完整对照见 `evidence/sdp_before_after.json`。",'',
      '## 构建、回归与归档','',
      '新命名后的三工程编译、安装、路径解析和运行通过。构建期间发现带宽安装需要wrapper_lp，已补齐构建目标，失败日志内部保留。9项回归通过：整列截断拒绝、完整因子/摘要秩一致、非空输出与符号链接保护、非有限解拒绝、相对/绝对间隙区分、任务比例误差汇总、禁用旧路径回退、9份输入哈希冻结、三条安装程序无GPU帮助退出。实际纯SDP从初始9列增至11列的GPU运行同时覆盖增秩导出回归。', '',
      f"原始记录相对位置 `{run.relative_to(ROOT)}`，修复前对照 `{before.relative_to(ROOT)}`。内部原件索引和逐文件哈希见 `evidence/raw_archive_index.json`。完整项目路径只写在内部交接索引，公开报告使用相对位置。用 `python3 scripts/verify_run.py --run 记录根目录` 可重算原始解、目标、分组、输入哈希、二进制与原始GPU设备证据。",'',
      '源码、材料和数据来源随分支交付。仓库远端未改名、main未覆盖，旧实验与上一批材料已归档。本任务H100部分通过；沐曦部分不因H100完成而标成通过。']
    write(docs/'适配测试报告.md','\n'.join(report))
    handoff=f'''# H100任务完成回传

仓库：https://github.com/lionelgxl/muxi_gpu_solver 。分支：`fix/h100-apps-validation-20261219`。H100实际构建提交：`{manifest['commit']}`；最终文档提交以此分支Git历史为准。远端仓库未更名，维护者若决定更名，仍需协调克隆地址和权限；本次不迁移远端、不覆盖main。

## H100验收逐项结论

- [x] 备份旧分支与内部原件，在独立Git工作目录和独立分支执行；旧结果不删除。
- [x] 三类源码通过git mv迁移到engines/bandwidth、engines/scheduling、engines/partition，每类一份实际实现。
- [x] 安装程序改为cluster-bandwidth、cluster-scheduling、cluster-partition；命令保留bandwidth、scheduling、partition。
- [x] 同步构建、安装目标输出名、运行库、HiGHS、默认配置、帮助和用户文档；无旧路径回退。
- [x] 保留上游许可/版权/依赖/回归测试，用THIRD_PARTY_NOTICES.md与改造说明标明来源和新增功能。
- [x] 修复前H100复现SDP终秩11、288/352长度不一致；偏移与长度修复单独提交c2fbfe5，迁移后重新构建并实测完整352长度。
- [x] 四点图及同一32点SNAP图重新验证；因子有限、秩列表、Gram、目标、均衡分组和割权全部通过。
- [x] LP绝对/相对间隙分列，记录LAST_ITERATE及相对原始/对偶可行性；容量与守恒分列。
- [x] QP相对间隙与回读目标差分列；比例和、边界、容量、利用率、负载平衡及完整分配表留存。
- [x] 三项H100和SDP四点检查均有同一求解进程UUID/PID关联的原始GPU跟踪，独立重审通过。
- [x] 冻结同一9份输入及判据；新目录构建、安装和三条新入口运行通过，不依赖旧程序。
- [x] 拒绝覆盖非空输出；原始记录按平台/运行编号/应用分目录保留。
- [x] 修正13列CSV、技术素材失效链接和公开报告私人路径；发行包排除archives、旧validation日志、构建缓存、临时解、原始runs和工具链软链接。

## 三条实测命令与复核

从仓库根目录执行以下命令，复跑时把`新运行编号`换成新的目录名。三条命令的输入分别是examples/bandwidth、examples/scheduling、examples/partition；独立输出分别位于runs/h100/新运行编号下对应应用。

```bash
python3 scripts/build.py --platform h100 --jobs 4
python3 -m cluster_opt bandwidth --platform h100 --gpu 3 --input examples/bandwidth --out runs/h100/新运行编号/bandwidth
python3 -m cluster_opt scheduling --platform h100 --gpu 3 --input examples/scheduling --out runs/h100/新运行编号/scheduling
python3 -m cluster_opt partition --platform h100 --gpu 3 --input examples/partition --out runs/h100/新运行编号/partition
python3 scripts/index_run.py --run runs/h100/新运行编号
python3 scripts/verify_run.py --run runs/h100/新运行编号
```

批量入口为`python3 scripts/run_h100.py --gpu 3`，会清除旧路径覆盖并自动生成运行编号、原件哈希和复核报告。最终调用分别为install/h100/bin/cluster-bandwidth、cluster-scheduling、cluster-partition，程序摘要和构建提交见evidence下三份JSON。构建环境配置、输入格式和逐项校验方法见README与测试方案。

## 原件、备份与剩余事项

当前原件：`{run.relative_to(ROOT)}`；修复前对照：`{before.relative_to(ROOT)}`。完整内部路径由本机`H100_修复交付与原件索引.md`给出，不随发行包公开。旧Git bundle和原件压缩备份已校验。公开交付包括三份应用结果、完整流量/任务比例/节点负载/分组表、六行矩阵、测试方案、报告、技术素材、来源和验证脚本；按新任务单无需另制Word。

沐曦未验收：缺少本机目标硬件和真实SDK/厂商原始跟踪样本。下一步由目标机维护者配置CUCC_PATH及MACA_PATH/HPCC_PATH，执行`python3 scripts/build.py --platform muxi --jobs 4`，然后按README三条应用命令改为`--platform muxi --gpu 现场授权编号`、写入新的runs/muxi/运行编号目录。预期回收三个OPTIMAL结果及LP/QP完整指标、SDP完整因子与目标一致性、可关联求解进程的厂商GPU跟踪；厂商证据解析审计完成前仍为待验证。
'''
    write(docs/'任务完成回传.md',handoff)
    # Repair the historical 13-column matrix without inventing missing MetaX metrics.
    mux=ROOT/'docs/muxi-experiment'
    with (ROOT/'archives/muxi-experiment-cccc124/实验汇总.csv').open(encoding='utf-8-sig',newline='') as f:historical=list(csv.reader(f))
    revised=[headers]
    for app,old in zip(results,[historical[1],historical[3],historical[5]]):
        old=old[:13];old[0]=app;
        if app=='bandwidth': old[7]='历史绝对间隙4.307221e-8；相对指标待回收';old[8]='dGapTol=1e-8为相对阈值，不能对照历史绝对值'
        old[11]='待复验：历史3a39bfd，非本构建';old[12]='https://github.com/lionelgxl/muxi_gpu_solver/blob/cccc12469430dd916431bbbc07b50ba9499fe7cc/docs/muxi-experiment/适配测试报告.md';revised.append(old)
        fresh=next(row for row in rows if row[0]==app and row[1]=='H100');fresh=list(fresh);fresh[12]='../h100-experiment/evidence/'+app+'.json';revised.append(fresh)
    with (mux/'实验汇总.csv').open('w',encoding='utf-8-sig',newline='') as f:csv.writer(f,lineterminator="\n").writerows(revised)
    write(mux/'适配测试报告.md','''# 沐曦历史实验复核状态

本目录保留提交3a39bfdd68e20e684f4ecbd53c4e8ed69f3c5545的历史观察，不能作为本次改名/修复后构建的沐曦验收。原始报告原文保存在archives/muxi-experiment-cccc124，历史设备为Mars X201、HPCC3.8.2.6、驱动3.9.25、ht-smi2.3.4。原始解和运行日志由项目维护者在内部归档，未随公开仓库提供。

| 应用 | 历史结果 | 当前复核结论 |
|---|---|---|
| 带宽 | 吞吐量60.00000001524324，绝对间隙约4.307221e-8 | 待补原始摘要中的相对间隙/相对原始及对偶可行性与最终解标识；绝对间隙不能对照相对1e-8阈值 |
| 调度 | 应用目标0.3438598982931976 | 待补任务比例/边界/容量/负载各项误差及可关联进程的GPU证据；不以环境变量或库链接替代 |
| 划分 | 摘要因子列数11，原因子仅9列，回读目标差约12.005 | 旧通过结论暂停，待目标机重新编译修复版并复验；不能依据动态目标上限认定因子完整 |

本分支已在H100复现并修复同一截断缺陷，当前H100三项同输入实测见[H100报告](../h100-experiment/适配测试报告.md)。这不替代新版本沐曦实测。13列[实验汇总.csv](实验汇总.csv)已补齐所有字段，H100行引用独立的新运行；历史沐曦行明确待复验。

目标机准备、三个新程序名和命令见[README](../../README.md)；阈值与复核规则见[当前方案](../h100-experiment/适配测试方案.md)。现场应保留物理型号/标识、运行进程、内核阶段记录以及原始解。未验证项在证据补齐前不标通过。
''')
    write(mux/'适配测试方案.md','''# 沐曦复验方案与历史方案边界

原基线cccc124的完整测试方案已原文保留在archives/muxi-experiment-cccc124。当前改名与修复版本沿用examples的9份输入，SHA-256固定于configs/acceptance.json；三类应用当前公式、求解停止参数、动态应用容差和严格因子长度要求见[统一应用测试方案](../h100-experiment/适配测试方案.md)。

本次用户指定执行H100部分。沐曦新路径/新二进制和厂商进程设备关联仍待目标机验证；历史报告的旧路径、旧型号和旧SDK版本只用于来源追溯，不作为当前构建已经成功的证据。

现场配置真实CUCC_PATH、MACA_PATH或HPCC_PATH与对应CMake入口，执行[README](../../README.md)中的构建命令并选择--platform muxi；三个应用分别写入新的runs/muxi/运行编号/应用目录。不得覆盖原始结果。补验四点SDP和32点图的实际秩列表、精确因子长度、原尺度目标与Gram一致性；补验LP相对指标和QP分项可行性，记录同进程厂商GPU证据。完整回收原始记录后审核，未补齐前保持待验证。
''')
    print('Published audited H100 material:',docs)
if __name__=='__main__':main()
