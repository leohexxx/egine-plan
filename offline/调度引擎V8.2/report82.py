"""Build an offline summary from the measured rows. There is no server or CDN."""
from html import escape
import base82,verify82 as v
from export82 import STYLE,grid,table
from base82 import HOME
from bench import read

DEST=HOME/'V8.2验收报告.html'
CSS="""
header a{color:#91ecda;text-decoration:none;margin-right:20px;display:inline-block}
h1{font-size:clamp(24px,4vw,36px);font-weight:650;margin:10px 0}
h2{font-size:22px;margin-bottom:10px}h3{font-size:17px;margin:16px 0 7px}
section{scroll-margin-top:10px}.safe{color:#006a59}td{white-space:normal;min-width:72px}
.list td:nth-child(2){min-width:210px}.list td:nth-child(3){min-width:260px}.list .scroll{max-height:550px}
.list th:nth-child(1){min-width:70px}b{color:#006254}a{overflow-wrap:anywhere}
details p{margin:12px 0}article small{line-height:1.4;display:block}a:hover{text-decoration:underline}
footer{padding:12px 4px 36px;color:#536475}p{max-width:90ch}
figure{display:grid;grid-template-columns:125px 1fr 100px;align-items:center;gap:8px;margin:8px 0}
figure div{height:22px;border-radius:3px;overflow:hidden;display:flex;background:#e5edf2}
figure i{height:100%;background:#264c66}figure i:nth-child(2){background:#009080}
figure i:nth-child(3){background:#e3b454}figure b{text-align:right}
@media(max-width:700px){figure{grid-template-columns:90px 1fr 65px;font-size:13px}h2{font-size:19px}}
"""
JS="""
for (const sec of document.querySelectorAll('section.list')){
 const input=sec.querySelector('input'),count=sec.querySelector('b')
 input.oninput=()=>{let n=0;for (const r of sec.querySelectorAll('tbody tr')){
 r.hidden=!r.textContent.toLowerCase().includes(input.value.trim().toLowerCase())
 if(!r.hidden)n++}count.textContent=n+' 项'}
 input.oninput()
}
"""


def report():
    root=HOME/'班表示例'
    data=read(root/'对比.json')
    new=v.rows(v.E/'18项专项验收.csv')[1:]
    old=v.rows(v.E/'regression/原116项复验.csv')[1:]
    tests=read(v.E/'新版本回归.json')
    perf=read(v.E/'诊断开销.json')
    witness=read(v.E/'专项见证.json.gz')
    rows=[]
    for c,entry in data.items():
        for k,t in v.export82.MODES.items():
            if k not in entry['comparison']:continue
            x=entry['comparison'][k]
            rows.append([c,t,f"{entry['orders']} / {entry['all']}",entry['base']['workers'],entry['base']['used'],
                    x['retained'],x['original_unused'],x['net_new'],x['release'],
                    x['utilization']['overtime']-entry['base']['overtime'],'已证最少' if x['proven'] else '可行'])
    buf=['<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,"><title>检修人效与同单减员 · V8.2 验收</title><style>'+STYLE+CSS+'</style><body><main>']
    buf.append('''<header><span>检修调度　/　V8.2　　离线合成验收</span>
<h1>同一批委托单，同样工期，能调出多少人？</h1>
<nav><a href="#capacity">减员班表</a><a href="#reason">核算依据</a><a href="#six">六项人效</a><a href="#scenes">18 个场景</a><a href="#rules">116 条要求</a><a href="#tests">复验记录</a></nav></header>
<section id="capacity"><h2>先看 T04 的 359 张已排委托单</h2><div class="boxes">''')
    sample=data['T04']
    opt=sample['comparison']
    for label,n in [('原名册人数',sample['base']['workers']),('原施工人数',sample['base']['used']),
        ('固定时刻 · 新增释放',opt['fixed']['net_new']),('允许调时 · 新增释放',opt['retimed']['net_new'])]:
        buf.append(f'<article><small>{label}</small><strong>{n} 人</strong></article>')
    buf.append('</div><p>深蓝为保留施工人员，绿色为新增释放，黄色为原未派工的 11 人。两套调整方案分别与原案对比，不能相加。</p>')
    for label,n,x in [('V8.1 原案',689,0),('固定工序时刻',622,67),('窗口内调时',318,371)]:
        buf.append(f'<figure><span>{label}</span><div>'+''.join(f'<i style="width:{j/7}%"></i>' for j in [n,x,11])+f'</div><b>留 {n} 人</b></figure>')
    buf.append('''<aside>停机 480 分钟，交付与试车各占 30 分钟。调时后 318 人中有 279 人做满全部 420 分钟，剩余容量仅 1,260 人分钟。该方案对转场、工种替代和现场波动很敏感。建议先核查固定时刻方案的 67 人，再对照具体班表评估调时空间。</aside>
<h3>四组同单复验</h3><small>新增释放为原施工去重人数减去新施工人数。共可释放另含测算范围内原未派工人数。加班变化以人分钟计。</small>''')
    buf.append(grid('样本 方式 已排/总数 名册 原施工 保留 原未派工 新增释放 共可释放 加班变化 结论',rows))
    buf.append('<p>打开可筛选名单　'+'　'.join(f'<a href="班表示例/{c}/人效诊断.html">{c} 班表</a>' for c in data)+'　<a href="班表示例/同单减员.csv">汇总 CSV</a></p>')
    buf.append('''<p>J100K 中 W019 部分时段不可用，按保守规则从释放测算中单列，名册仍计 180 人。联合班表仅合并既有人员在不同时间的任务，保留交底，设备容量未启用。两次 4 秒搜索分别新增释放 12 和 14 人，所附第二次方案多用 390 人分钟加班。联合结果仅证明这份班表可行。</p></section>
<section id="reason"><h2>为什么不能再少一人？</h2>
<p>先固定 V8.1 的已排单号，保留所有工序、顺序、工种要求和复机时限。把未保留人员从单机组副本移除，再用原来的业务校验器验算。固定工序时刻时，145 人和 622 人的施工峰值就是相应下限，均有可执行班表达到。</p>
<details open><summary>T04 · 至少 318 人</summary><p>第一格有 319 个可开工岗位，39 对互斥项目互不重复，最多同时容纳 280 人。即使余下 13 个半小时都排满 317 人，也只有 (280 + 13 × 317) × 30 = 132,030 人分钟，低于 132,300 的施工需求。318 人的班表满足全部已启用约束，复机时刻不变，加班为零。</p></details>
<details><summary>T03 · 至少 124 人</summary><p>首尾半小时都只能安排钳工，每段最多 90 人。123 人的容量最多 (90 × 2 + 123 × 12) × 30 = 49,680 人分钟，仍比 49,770 少 90。124 人班表的净窗利用率为 95.56%。</p></details>
<p>两例均以 30 分钟为粒度。T03 有 14 对、T04 有 41 对不共单的互斥项目无法在 420 分钟内成对完成。减员前后相同的 14 和 41 张单仍未排入。不能按全清单完工签收。</p>
<h3>文档使用的 V8 与本次 V8.1 分开核算</h3>''')
    buf.append(grid('样本 档案 施工人分钟 施工去重 峰值 整班利用率 净窗利用率',
        ([c,name,x['posted'],x['used'],x['peak'],f"{x['whole_pct']:.2f}%",f"{x['net_pct']:.2f}%"]
            for c in ['T03','T04'] for name,k in [('V8','archive_v8'),('V8.1','base')] for x in [data[c][k]])))
    buf.append('''<small>T04 两版各有 8 张委托单不同，本次仅在 V8.1 同一份班表内比较。名册未随派工人数缩小。减员方案的利用率用于单独评估实际移除人员后的剩余容量。</small></section>
<section id="six"><h2>六项人效与现场签收条件</h2>''')
    buf.append(grid('业务问题 合成验收 现场仍需核对',[
        ['工期下界','通过 · 1A–1C','工序依赖、作业面、交付与试车的实际扣除'],
        ['施工利用率','通过 · 2A–2C','投入名单、借调、可用区间、释放记录和加班审批'],
        ['异常放大','通过 · 3A–3C','同类实际工期及人工方案，用来校准预警阈值'],
        ['时间去向','通过 · 4A–4C','到岗、转场和等待的起止、原因及证据'],
        ['单项及组合调整','通过 · 5A–5C','设备和作业面容量、许可及可协调条件'],
        ['投入与工期','通过 · 6A–6C','增援资格、时间、调出影响和可比成本']]))
    buf.append('''<h3>同样 100 天，原因可能不同</h3>
<p>200 个项目需要 400 工日。20 人全程保留，按每天 2 项排满 100 天，直接利用率只有 20%。在作业面充足的整日样例中，已有 20 天完整班表。若每天只有 2 个作业面，100 天就是下限，优先复核每天要留下多少人。这里验证了跨日计量和整日样例，未验证任意 100 天复杂计划的整包最优求解。</p>
<h3>10 个作业面，增员到哪里见效？</h3>''')
    buf.append(grid('名册人数 最低工期（工作日） 班表工期（工作日） 区间每增一人节时（工作日）',
        ([a['available'],a['lower_days'],a['effective']['days'],a['marginal_days_per_person'] if i else '起点']
            for i,a in enumerate(witness['6A']['tiers']))))
    buf.append('''<p><a href="试算样例/对照/人效/人效诊断.html">作业面和行车组合试算</a>　<a href="试算样例/增员/人效/人效诊断.html">岗位等级与增员对照</a></p></section>''')
    for target,label,href,head,records in [
        ('scenes','18 个专项场景','evidence/18项专项验收.csv','编号 主题 核查结果 结论',[[r[0],r[1],r[3],r[2]] for r in new]),
        ('rules','116 条原业务要求','evidence/regression/原116项复验.csv','编号 业务口径 核查内容及限制 结论',[[r[0],r[1],r[10],r[-2]] for r in old])]:
        buf.append(f'<section class="list" id="{target}"><h2>{label}</h2><input type="search" aria-label="搜索{label}" placeholder="查编号、主题或限制"><b></b>　<a href="{href}">含用例映射的 CSV</a>'+grid(head,records)+'</section>')
    buf.append(f'''<section id="tests"><h2>复验与额外开销</h2>
<p>V7 的 565 项、V8 的 69 项、V8.1 的 30 项和 V8.2 的 {tests["passed"]} 项测试通过。18 和 116 是场景与业务映射，不能再与测试条数相加。60 份冷启动和历史回放档案中，54 份完成两案对账。T02 的 6 份缺工时规则，均被拦下待核。</p>
<small>单核读取已存班表后的新增诊断开销。计时和 Python 内存跟踪分别运行，不含首次排程、导出、减员搜索和外部求解器原生内存。</small>''')
    buf.append(grid('样本 诊断秒数 Python跟踪峰值（MiB）',([x['case'],round(x['seconds'],3),round(x['python_peak_bytes']/2**20,2)] for x in perf)))
    buf.append('</section><footer>合成数据及历史合成班表复核　·　现场未签收　·　未下发调度或修改正式业务记录</footer></main><script>'+JS+'</script></body></html>\n')
    return ''.join(buf)


if __name__=='__main__':
    DEST.write_bytes(report().encode('utf8'))
