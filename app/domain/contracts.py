PROFILE = {
    'title': '晴桦信用社·会员问答入口流量守护',
    'direction': '家庭分流、披露互斥与投诉率熔断',
    'summary': '社区信用社会员服务台上线公共入会资格问答的分步导航。按家庭标识稳定分流，保留披露实验的独立流量。客服复核的投诉统计异常时恢复标准入口。仅提供公开入会材料和咨询去向。',
    'object': '公共入会FAQ入口、家庭分流桶与客服复核统计窗口',
    'outcome': '带家庭稳定分组、互斥归属和投诉停止原因的公共问答导航入口',
    'workflow': ['以家庭匿名标识查询当前FAQ入口。', '按一份分流契约确定唯一实验归属。', '客服复核已曝光的各组投诉窗口。', '运营签发复核统计并计算投诉率差。', '异常时保持标准入口，整改后限量试开并复核投诉率才恢复。'],
}
RECORDS = [
    {'id':'FAQ-A','kind':'entry','arm':'control','text':'入会资格所需材料','route':['membership','documents','desk'],'enabled':True},
    {'id':'FAQ-B','kind':'entry','arm':'guided','text':'分步查看入会材料','route':['residence','association','documents','desk'],'enabled':True},
    {'id':'GUARD','kind':'guard','version':1,'paused':False,'reason':'','windows':[],'probe_end':0,'probe_ticket':None,'probe_passed':None},
]
POLICY = {'edition':1,'salt':'faq-v1','disclosure_end':2000,'guided_end':6000,'min_exposed':40,'lift_bps':300,'complaint_limit_bps':800}
OTHER_POLICY = {**POLICY, 'min_exposed':60}
DEMOS = [({'household':'household-1','topic':'membership'},'FAQ-B'),({'household':'household-2','topic':'membership'},'FAQ-A'),({'household':'household-1','topic':'loan-price'},None)]
COMMANDS = {'verify_window':'登记客服复核窗口并应用投诉阈值。','start_probe':'复核整改后以稳定家庭子集限量试开。','resume_guidance':'人工复核限量试开结果后恢复引导组入口。'}


WALKTHROUGH = {'dirty_status': 200, 'dirty_items': 0, 'expected_top': 'FAQ-A'}
