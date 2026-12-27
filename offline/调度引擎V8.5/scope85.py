"""Map every historical question to the evidence actually available in the new workflow."""
from report85 import read,save
from engine85 import v
EXACT='本轮有直接证据'
PART='本轮仅覆盖部分'
OLD='本轮仅在继承模块复验'
spec={}
def add(ids,scope,note,ref):
    for k in ids.split():
        v.require(k not in spec,k)
        spec[k]=[scope,note,ref]

f='复核/候选逐条复核.csv'
g='复核/工期下界路径.csv'
u='软件测试.txt'
r='跨版本对照.csv'
b='浏览器验收.json'
add('1 2b 4',EXACT,'使用固定计划号、窗口、委托及维标工序。缺工序直接拒收。',f)
add('3 12 13',PART,'使用输入标准号及设备号，缺前置节点会拒算。开单唯一性与点检确认仍依赖上游。','allocator85.py')
add('5 6 7 8',EXACT,'按起止节点重建依赖，检查汇合前置与跨单搭接。',g)
add('9 10 11',PART,'维标节点与本次追加的工序边分开处理。追加边只约束所选工序，未写回维标。','allocator85.py / serve85.py')
add('14 15a 15b',PART,'样例只包含窗口内任务，默认停机前准备已完成，不测提前量推算。','复核/原始样例复核.csv')
add('16 17 20 25 26 27 28 29 38 39 40 53 54 55 57 58 66',EXACT,
    '实名派工统一复算个人时间轴与已有任务，交底按实际参与工号并集核对。边界反例仍参阅旧模块。',f+' / 复核/复核说明.md')
add('18 19 21 47 73',PART,'按标准项目履历、主工种和已参与委托倾向选人。未假定扫码能识别工序。未重做扫码入库或班组权重校准。','allocator85.py')
add('24 31 32 33 34',PART,'读取已给的正常及加班时段，最终复核班次和夜间限制，未跑多日换班和班次模板生成。',f)
add('30 50 112',PART,'在最短工期候选内比较人数及加班转场。未证明全局最少人，未在页面重做原容差优化。',r)
add('35 36 37 41 43 44 45 46',PART,'新构造按工序整段执行，自然等待不派人。换人优化针对整段岗位，未在长工序内拆段交接。',f)
add('49 51 52 56',PART,'人员模型保留工种、人数、峰值、交底和个人明细，未验全部历史图表、临时补交底及设备扩展。',b)
add('67 81 97 100 104 109 111',PART,'固定窗口保留所有单和锁定日修，允许在本批多机组间改派。移期、选单、在施调整、管理审批、数据补录不在本轮。',r)
add('93 95',EXACT,'对常规人员、指定保驾、停用、资格时段及已锁定任务进行正反向验证。',u)
add('96 101',EXACT,'相同输入比较单位自排与公司统筹，按交付及试车时间复算复机。',r)
add('98 99',PART,'单日四台、三档规模，精确匹配时可复核历史班表。未测多日大型年修，未以此估算记忆提速倍数。',r+' / '+b)
add('108',EXACT,'按维标等级和人数逐段复核岗位。',f)
add('113',PART,'新版位于独立目录，旧版归档核对，未重走所有历史交付流程。','regression/验收说明.md')

if __name__=='__main__':
    rows=read('regression/原116项逐条复验.csv')
    default=[OLD,'该业务沿用旧模块单独用例，本轮固定清单借调试算未验此功能。','regression/原116项逐条复验.csv']
    v.require(len(rows)==116 and set(spec)<={r['题号'] for r in rows},'题号')
    detail=[[r['题号'],r['业务口径'],r['本次独立重跑'],*spec.get(r['题号'],default),r['代表测试']] for r in rows]
    save('116条新旧入口核对.csv',['题号','业务口径','继承用例','V8.5验证范围','说明与限制','本轮证据','旧版代表用例'],detail)
    from collections import Counter
    print(Counter(r[3] for r in detail))
