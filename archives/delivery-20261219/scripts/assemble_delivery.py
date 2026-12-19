#!/usr/bin/env python3
"""Build factual six-row reports and editable Word documents from local evidence."""
import csv, datetime, hashlib, html, json, re, shutil, subprocess, zipfile
from pathlib import Path
from docx import Document
from docx.shared import Inches, Pt
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from run import source_snapshot
from audit_delivery import audit_run

ROOT=Path(__file__).resolve().parents[2]; DEL=ROOT/'delivery'; DOC=DEL/'docs'
LABEL={'lp':'LP','qp':'QP','sdp':'SDP'}

def dump(path,data):path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def csv_write(path,records):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(records[0]));w.writeheader();w.writerows(records)
def plain(s):return re.sub(r'\[([^\]]+)\]\(([^)]+)\)',r'\1 (\2)',s).replace('**','').replace('`','')

def to_word(src):
    doc=Document();section=doc.sections[0];section.top_margin=Inches(.75);section.bottom_margin=Inches(.7);section.left_margin=section.right_margin=Inches(.7)
    normal=doc.styles['Normal'];normal.font.name='Calibri';normal.font.size=Pt(10)
    normal.element.rPr.rFonts.set(qn('w:eastAsia'),'Microsoft YaHei')
    normal.paragraph_format.space_after=Pt(6)
    footer=section.footer.paragraphs[0];footer.alignment=2
    footer.add_run('项目交付材料 · 2026-12-19 · ')
    field=OxmlElement('w:fldSimple');field.set(qn('w:instr'),'PAGE');footer._p.append(field)
    code=False;table_lines=[]
    def flush():
        if not table_lines:return
        rows=[[plain(c.strip()) for c in x.strip().strip('|').split('|')] for x in table_lines]
        rows=[row for row in rows if not all(re.fullmatch(r'[:\- ]+',c or '-') for c in row)]
        table=doc.add_table(rows=0, cols=max(map(len,rows)));table.style='Table Grid'
        for i,row in enumerate(rows):
            cells=table.add_row().cells
            for j,value in enumerate(row):
                cells[j].text=value
                for p in cells[j].paragraphs:
                    for run in p.runs:run.font.size=Pt(8);run.bold=i==0
            if i==0:
                repeat=OxmlElement('w:tblHeader');table.rows[i]._tr.get_or_add_trPr().append(repeat)
        doc.add_paragraph();table_lines.clear()
    for line in src.read_text().splitlines():
        if line.startswith('```'):flush();code=not code;continue
        if not code and line.strip().startswith('|'):table_lines.append(line);continue
        flush()
        if not line.strip():continue
        if code:
            p=doc.add_paragraph();r=p.add_run(line);r.font.name='Consolas';r.font.size=Pt(8)
            p.paragraph_format.space_after=Pt(0)
        elif line.startswith('#'):
            level=len(line)-len(line.lstrip('#'));doc.add_heading(plain(line[level:].strip()),level=min(level,3))
        elif re.match(r'^\d+\. ',line):doc.add_paragraph(plain(re.sub(r'^\d+\. ','',line)),style='List Number')
        elif line.startswith('- '):doc.add_paragraph(plain(line[2:]),style='List Bullet')
        else:doc.add_paragraph(plain(line))
    flush();target=src.with_suffix('.docx');doc.save(target)
    reopened=Document(target)
    if not reopened.paragraphs:raise RuntimeError('Empty Word export '+str(target))
    with zipfile.ZipFile(target) as z:
        if z.testzip():raise RuntimeError('Invalid DOCX ZIP '+str(target))
    return {'file':str(target.relative_to(DEL)),'paragraphs':len(reopened.paragraphs),'tables':len(reopened.tables),'zip_xml_readable':True}

def main():
    DOC.mkdir(exist_ok=True);(DEL/'evidence').mkdir(exist_ok=True)
    source=source_snapshot();dump(DEL/'evidence/release_source_snapshot.json',source)
    attempts=[];selected={};audits=[];rows=[];chosen=[]
    for p in (DEL/'evidence/runs').glob('*/verification.json'):
        r=json.loads(p.read_text());r['_dir']=p.parent;attempts.append(r)
    attempts.sort(key=lambda d:d['timestamp_utc'])
    if not attempts:
        raise SystemExit('No local raw runs. Published summaries are in delivery/evidence/published/. Run the GPU applications or restore the internal archive before regenerating a raw-run report.')
    for app in LABEL:
        for platform in ['h100','muxi']:
            key=app+'-'+platform;valid=[]
            for r in attempts:
                if r['application']==app and r['platform']==platform and r.get('pass') and (r['_dir']/'device_identity.json').exists():
                    a=audit_run(r['_dir'])
                    if a['pass']:valid.append((r,a))
            if valid:
                r,a=valid[-1];audits.append(a);chosen.append(r);selected[key]=str(r['_dir'].relative_to(ROOT))
                output=r['application_output'];metrics=r['metrics'];gpu=json.loads((r['_dir']/'gpu_execution.json').read_text())
                summary=(f"吞吐量 {output['throughput_gbit_s']:.10g} Gbit/s" if app=='lp' else
                         '节点利用率 '+', '.join(f'{x:.8f}' for x in output['node_utilizations']) if app=='qp' else
                         f"松弛目标 {output['relaxation_objective']:.10g}；分组12+12；通信边权 {output['cross_group_communication_weight']:.10g}")
                row={'application':LABEL[app],'platform':'H100','case_id':r['case_id'],'solver_status':r['status'],
                    'solver_seconds':r['solver_seconds'],'process_wall_seconds':r['process_wall_seconds'],'objective':r['objective'],
                    'application_output':summary,'metrics_with_thresholds':json.dumps(metrics,ensure_ascii=False),'conclusion':'PASS',
                    'record_path':selected[key],'device':r['device_name'],'device_uuid':r['device_uuid'],'kernel_count':gpu['kernel_count'],'snapshot_id':r['snapshot_id']}
            else:
                selected[key]=None;case=json.loads((DEL/'cases'/({'lp':'network','qp':'allocation','sdp':'partition'}[app]+'.json')).read_text())
                row={'application':LABEL[app],'platform':'沐曦' if platform=='muxi' else 'H100','case_id':case['case_id'],
                    'solver_status':'NOT_RUN','solver_seconds':'','process_wall_seconds':'','objective':'',
                    'application_output':'待目标机真实运行','metrics_with_thresholds':'未测量；判据见acceptance.json','conclusion':'BLOCKED',
                    'record_path':'delivery/evidence/runs/'+next((r['_dir'].name for r in reversed(attempts) if r['application']==app and r['platform']==platform),'未执行'),
                    'device':'未测量','device_uuid':'','kernel_count':'','snapshot_id':''}
            rows.append(row)
    dump(DEL/'evidence/selected_runs.json',selected);dump(DEL/'evidence/experiment_summary.json',rows);csv_write(DEL/'evidence/experiment_summary.csv',rows)
    csv_write(DEL/'evidence/all_attempts.csv',[{'timestamp':r['timestamp_shanghai'],'application':r['application'],'platform':r['platform'],
        'gpu_index':r['gpu_index'],'state':r['state'],'pass':r['pass'],'status':r.get('status',''),
        'failed_checks':';'.join(k for k,v in r.get('checks',{}).items() if not v),'error':r.get('error',''),
        'record_path':str(r['_dir'].relative_to(ROOT))} for r in attempts])
    passed=sum(r['conclusion']=='PASS' for r in rows)
    sections=['# 资源调度与通信优化工具双平台适配测试报告','',
      f'编制日期：2026-12-17。材料版本：应用交付v1。当前六个目标组合中 **{passed}/6通过**。当前主机仅提供H100，沐曦三项尚未真实运行，**双平台验证未完成**。',
      '', '## 1. 测试依据与环境','',
      '依据原合作研发任务清单、Xiaolei交接单及本包《适配测试方案》执行。输入、判据、组件版本及运行参数逐次归档。正式记录采用与当前求解器源文件一致、原始证据重新审计通过的最新运行；全部历史尝试保留在all_attempts.csv。',
      '', '已在GPU0和GPU3两张NVIDIA H100 80GB HBM3上完成实际求解。重复H100运行用于复核，不算成沐曦组合。启用Nsight Systems/CUPTI记录内核活动，并在同一求解器进程观察设备UUID和PID，避免把CUDA可见序号0直接当成物理GPU0。',
      '', '构建采用CUDA12.2.91、GCC11.4和CMake4.5.1；关闭分布式、PreFOS、Python绑定，SDP关闭MATIO。实际驱动、操作系统、Python和依赖版本见每行environment.json及device_inventory.json。沐曦构建预检缺少cucc，运行预检缺少mx-smi；未完成部署或求解，不填推测时间、精度或设备型号。',
      '', '## 2. 六组实验汇总','', '| 应用 | 平台 | 状态 | 求解秒数 | 目标值 | 结论 |','|---|---|---|---|---|---|']
    for r in rows:sections.append(f"| {r['application']} | {r['platform']} | {r['solver_status']} | {r['solver_seconds'] if r['solver_seconds']!='' else '未测'} | {r['objective'] if r['objective']!='' else '未测'} | {r['conclusion']} |")
    sections+=['','求解秒数为启用跟踪时求解器内部报告的时间；进程墙钟另列于CSV，其中还包含初始化与跟踪收尾。不同组件内部计时范围不完全相同。所有时间仅供参考，不作平台性能结论。',
               '', '## 3. 正式记录与应用方案','']
    for r in chosen:
        rel=str(r['_dir'].relative_to(ROOT));o=r['application_output'];gpu=json.loads((r['_dir']/'gpu_execution.json').read_text())
        sections += [f"### {LABEL[r['application']]} · H100",'',f"记录：`{rel}`。设备：{r['device_name']}，物理GPU{r['gpu_index']}，UUID `{r['device_uuid']}`。内核活动{gpu['kernel_count']}次，来自运行时身份记录所指的同一求解器PID。",'',
          f"算例：`{r['case_id']}`。代码快照：`{r['snapshot_id']}`。命令、输入哈希、二进制哈希和原始解均位于该记录目录。",'']
        if r['application']=='lp':sections += [f"复算吞吐量{o['throughput_gbit_s']:.12g} Gbit/s；完整120条链路方案见application_output.json。参考最大流为73 Gbit/s。",'']
        elif r['application']=='qp':sections += ['节点负载：'+', '.join(f'{v:.10g}' for v in o['node_loads'])+'；利用率：'+', '.join(f'{v:.10g}' for v in o['node_utilizations'])+'。完整12×4分配比例见application_output.json。','']
        else:sections += [f"松弛目标{o['relaxation_objective']:.12g}；候选组跨组边权{o['cross_group_communication_weight']:.12g}，两组各12个任务。组0：{o['groups'][0]}；组1：{o['groups'][1]}。分组代价由原图重算，不宣称离散全局最优。",'']
        sections += ['| 指标 | 实测 | 阈值 |','|---|---|---|']
        for name,m in r['metrics'].items():sections.append(f"| {name} | {m['value']:.10g} | ≤{m['limit']:.10g} |")
        sections += ['', '所有本行应用约束、数值精度、正常退出、OPTIMAL状态、有限值、固定输入、新输出和实际GPU证据条件同时满足。','']
    sections+=['## 4. 问题定位与修复记录','',
      '首次构建发现CUDA12.2未声明可选cusparseSpMV_preprocess，已加入接口探测；缺少时使用普通GPU SpMV。随后合并项目原仓库的沐曦移植，保留统一算法源树，并排除原生CUDA构建中的兼容cuSOLVER源码；最终H100重新构建和求解。',
      '', 'SDP首次独立对偶检查因原生ALM乘子与标准对偶变量符号不同而失败。校验层明确采用y=-lambda，原始解和失败记录保留，未修改模型或放宽阈值。',
      '', '首次GPU3证据检查把CUPTI可见序号0和物理清单序号0直接连接，导致设备核验失败。补充同进程运行时UUID和PID观察后，按真实UUID映射并重新运行；保留旧失败记录，不回写成成功。',
      '', '校验回归覆盖输入序列化、凸性与解析证书、逐字节再生成、真实解复算，以及负流量、NaN、非最优终止、错误SDP因子/对偶符号和错误设备UUID的拒绝。结果见checker_tests.txt/json；这些检查不替代目标平台实测。',
      '', '## 5. 沐曦剩余工作及补测方式','',
      '当前机器没有沐曦GPU、MACA/HPCC工具链和cu-bridge编译器；厂商原始跟踪解析及物理设备绑定尚无真实样本可验证。入口已按官方mcTracer命令提供直接采集路径，目标机可执行求解、保存原始跟踪并进行数值复算；证据未经验证前保持PENDING_EVIDENCE_REVIEW，不自动判通过。移植源码或H100运行不能代替沐曦通过证据。',
      '', '目标机按《双平台部署与复现说明》配置真实SDK和mcTracer，执行build.py --platform muxi，再运行run.py --platform muxi --app all --gpu 0。输入和判据沿用本包冻结版本。回收整个运行目录，完成厂商原始跟踪解析与设备映射审计，重生成六组汇总和报告。具体命令和输出位置已列入部署说明。',
      '', '## 6. 结论与内部归档','',
      f'本轮三类应用在H100上功能和数值验证通过，六组目标矩阵通过{passed}/6。沐曦三项仍待目标机真实运行；项目双平台验证未完成。技术文档、方案、报告、算例、运行及校验脚本、版本授权说明和内部证据可供交接。',
      '', '原始记录留存在项目delivery/evidence/，被选记录索引为selected_runs.json，全部尝试清单为all_attempts.csv。最终材料包及内部复现快照见delivery/packages/，包校验值见同目录SHA256SUMS。没有进行远程推送或算法对外提交。','']
    (DOC/'06_适配测试报告.md').write_text('\n'.join(sections))
    original=ROOT/'国产化AI算力适配测试中心项目合作研发任务清单_双平台修改稿.docx'
    shutil.copy2(original,DOC/'00_合作研发任务清单_原修改稿.docx')
    paras=[p.text for p in Document(original).paragraphs if p.text.strip()]
    (DOC/'00_合作研发任务清单_原修改稿.md').write_text('# 合作研发任务清单（原修改稿转录）\n\n'+'\n\n'.join(paras)+'\n')
    for repo in ['cuPDLP-C','PDHCG','CARDAL']:
        dest=DOC/'licenses'/repo;dest.mkdir(parents=True,exist_ok=True)
        for name in ['LICENSE','NOTICE','THIRD_PARTY_NOTICES','OWNERSHIP.txt']:
            if (ROOT/repo/name).is_file():shutil.copy2(ROOT/repo/name,dest/name)
    word=[]
    for src in sorted(DOC.glob('*.md')):
        # Keep the original task-list DOCX byte-for-byte; do not replace it
        # with a reconstructed Word rendering.
        if src.name.startswith('00_'):continue
        word.append(to_word(src))
    dump(DEL/'evidence/document_checks.json',{'exports':word,'original_task_docx_preserved':hashlib.sha256(original.read_bytes()).hexdigest()==hashlib.sha256((DOC/'00_合作研发任务清单_原修改稿.docx').read_bytes()).hexdigest(),
         'validation':'DOCX reopened, paragraphs/tables inspected, ZIP/XML readable; no Office renderer available for visual pagination verification'})
    checklist=[{'requirement':'合作研发任务清单1份','state':'PREPARED','evidence':'docs/00_合作研发任务清单_原修改稿.docx'},
      {'requirement':'三份应用技术文档','state':'PREPARED','evidence':'docs/01、02、03，Markdown和DOCX'},
      {'requirement':'统一源树、平台配置、版本及授权说明','state':'PREPARED_WITH_UNVERIFIED_METAX_RUNTIME','evidence':'组件源码、configs、release_source_snapshot.json、docs/08'},
      {'requirement':'适配测试方案1份','state':'PREPARED_EXTERNAL_CRITERIA_CONFIRMATION_PENDING','evidence':'docs/05、configs/acceptance.json'},
      {'requirement':'适配测试报告1份','state':'PREPARED_FACTUAL_PARTIAL_PLATFORM_RESULTS','evidence':'docs/06、experiment_summary.csv'},
      {'requirement':'算例及验证材料1套','state':'PREPARED','evidence':'cases、scripts、docs/07、checker_tests.json'},
      {'requirement':'H100三类真实GPU运行并通过','state':'PASS' if len(chosen)==3 else 'INCOMPLETE','evidence':'selected_runs.json'},
      {'requirement':'沐曦三类真实GPU运行并通过','state':'BLOCKED_NO_HARDWARE_TOOLCHAIN_VENDOR_TRACE_PARSER','evidence':'muxi预检记录和docs/04、06'},
      {'requirement':'完整双平台六组验证','state':'INCOMPLETE','evidence':f'{passed}/6个目标组合通过'},
      {'requirement':'算法对外提交','state':'EXCLUDED_BY_USER','evidence':'未进行远程发布或提交'}]
    dump(DEL/'evidence/requirements_audit.json',checklist)
    index=['# 项目交付材料入口','',f'已准备三份技术文档、测试方案、测试报告、任务清单、算例及验证材料和版本说明。真实目标组合通过 **{passed}/6**；沐曦三项仍待目标机，双平台验证未完成。','',
      '## 阅读入口','', '- [适配测试报告](docs/06_适配测试报告.md)','- [双平台部署与复现说明](docs/04_双平台部署与复现说明.md)',
      '- [适配测试方案](docs/05_适配测试方案.md)','- [网络带宽工具技术文档](docs/01_网络带宽分配与流量优化工具技术文档.md)',
      '- [资源分配工具技术文档](docs/02_异构计算资源分配与负载均衡工具技术文档.md)','- [任务划分工具技术文档](docs/03_分布式任务划分与通信成本优化工具技术文档.md)',
      '- [算例及验证材料说明](docs/07_算例及验证材料说明.md)','- [软件版本与授权范围说明](docs/08_软件版本与授权范围说明.md)',
      '', '同名DOCX可编辑；任务清单原DOCX完整保留。CSV带UTF-8 BOM，可用于表格软件。','',
      '## 版本、证据和归档','',f"当前集成源树指纹：`{source['snapshot_id']}`。每次运行另存当时的完整源文件清单和哈希。",'',
      '- 六组汇总：evidence/experiment_summary.csv、experiment_summary.json','- 正式记录：evidence/selected_runs.json；全部尝试：evidence/all_attempts.csv',
      '- 数值与证据审计：evidence/delivery_audit.json；需求逐项核对：evidence/requirements_audit.json',
      '- 校验回归：evidence/checker_tests.txt/json；文档文件检查：evidence/document_checks.json',
      '- 材料包、内部证据和源码复现快照：packages/；包校验值：packages/SHA256SUMS','',
      '当前缺少沐曦设备、SDK和经过验证的厂商跟踪解析/设备绑定。目标机具体命令、输出回收方式及限制见部署说明。没有远程推送或算法对外提交。','']
    (DEL/'README.md').write_text('\n'.join(index))
    print(json.dumps({'rows':len(rows),'passed_target_combinations':passed,'word_exports':len(word),'source_snapshot_id':source['snapshot_id']},indent=2))

if __name__=='__main__':main()
