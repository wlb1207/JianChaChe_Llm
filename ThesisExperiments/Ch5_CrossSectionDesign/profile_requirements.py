"""Evidence-bound natural-language input. An LLM can locate quantities and intent,
but dimensional conversion, conflicts, hard constraints and selection stay local."""
import re, json, math
from design_contract import load_to_kn
from bridge_outline import ensure

TERMS={
 'deck_total_width_mm':'桥面总宽|桥面全宽|桥面宽度|桥面宽|桥梁全宽|桥梁总宽|全桥宽|桥宽|顶板宽',
 'bottom_width_mm':'箱梁底板宽|梁底宽度|箱底宽|底板宽度|梁底宽|底板宽|底宽',
 'web_top_width_mm':'腹板顶部宽度|腹板顶宽度|腹板顶宽|腹板上口宽|腹板顶间距',
 'girder_height_mm':'主梁高度|箱梁高度|梁高度|主梁高|箱梁高|梁高',
 'wing_root_thick_mm':'翼缘根部厚度|翼缘根部厚|翼板根厚|翼缘根厚|根部板厚|根部厚|根厚',
 'wing_tip_thick_mm':'翼缘端部厚度|翼缘端部厚|翼缘端厚|翼缘尖厚|翼板端厚|外端厚|端部厚|端厚',
 'nose_tip_height_mm':'风嘴尖端高出梁底|风嘴距梁底|风嘴尖高|风嘴高度|风嘴高|鼻尖高',
 'rail_gauge_mm':'固定轨道间距|轨道中心距|固定轨距|轨道间距|轨距',
 'walkway_to_soffit_mm':'梁底到走道高度|走道至梁底净高|走道至梁底高度|梁底至走道净高|梁底到走道|走道距梁底|步道至梁底|梁底距走道|走道至梁底|梁底至走道|踏板至梁底|步道净高|走道净高|走道高度|作业面距梁底',
 'min_clearance_mm':'最小安全净距|最小净距|最小间距|车桥净距|桥车净距|避让距离|净空要求|净距',
 'max_reach_mm':'最大检修距离|最远检修距离|最大作业距离|最远可达距离|最大可达距离|检修距离|可达距离',
 'rated_load_kn':'额定总载荷|总额定载荷|额定载荷|额定荷载|设计载荷|额定负载|总载荷|总荷载|载重量|载重|荷载|载荷|承重',
 'max_width_mm':'整车最大宽度|整车宽度上限|车宽上限|整车宽度|整车宽',
 'min_reserve_mm':'净距额外余量|净距余量|额外余量',
 'max_arm_mm':'每侧微调上限|斜臂微调上限|微调上限|微调范围',
 'step_mm':'微调步长|搜索步长|长度步长',
 'max_platform_delta_mm':'最大平台高差|平台高差上限|平台高差',
}
OPT={'max_width_mm','min_reserve_mm','max_arm_mm','step_mm','max_platform_delta_mm'}
LENGTH={'m':1000,'米':1000,'毫米':1,'mm':1,'cm':10,'厘米':10}
LOAD={'千牛':'kn','千牛顿':'kn','牛顿':'n','牛':'n','千克':'kg','吨':'t','公斤':'kg','kg':'kg','t':'t','kn':'kn','n':'n'}
UNITS=sorted(set(LENGTH)|set(LOAD),key=len,reverse=True)
QUANTITY=re.compile(r'(?P<num>[+\-−]?\s*\d+(?:\.\d+)?)\s*(?P<u>'+'|'.join(UNITS)+r')(?![A-Za-z²³23])',re.I)
INTENTS={
 'is_streamlined_box':{'无风嘴':False,'不设风嘴':False,'不带风嘴':False,'不采用风嘴':False,'没有风嘴':False,
                       '不用风嘴':False,'不设置风嘴':False,'不安装风嘴':False,'无需风嘴':False,
                       '风嘴':True,'流线型':True,'流线形':True,'普通箱梁':False,'常规箱梁':False,'梯形箱梁':False,'直腹板箱梁':False},
 'rail_mode':{'自由布轨':'free','自由轨距':'free','轨距自由':'free','新设轨道':'free','轨距可选':'free','不固定轨距':'free','轨距不固定':'free','固定轨距':'fixed','固定轨道':'fixed','既有轨道':'fixed','锁定轨距':'fixed'},
 'objective':{'净距优先':'reserve','净距余量优先':'reserve','最大净距':'reserve','检修优先':'access','覆盖优先':'access','登临优先':'landing','少改动':'compact','少节段':'compact','尽量少改':'compact','紧凑优先':'compact'},
 'allow_arm':{'只用整节':False,'只允许整节':False,'不微调':False,'允许微调':True,'允许调长':True,'可微调':True,
              **{prefix+part+action:False for prefix in ('不允许','禁止','不准','不得','不可','不能')
                 for part in ('','斜臂') for action in ('微调','调长')}},
 'require_corner':{'必须到达桥缘':True,'必须满足登临半径':True,'不要求登临':False,'要求登临':True,'登临只作提示':False},
}
REGIONS={'soffit':'梁底|(?<!翼缘)(?<!翼板)底板|(?<!翼缘)(?<!翼板)底面','web':'腹板|侧腹|斜面','wing_soffit':'翼板|翼缘|翼底'}
# Scalar extraction alone cannot identify labelled edges on a particular side.
# Explicit side targets belong to the signed outline.
SINGLE_SIDE=re.compile(r'单侧|一侧|(?:左|(?<!左)右)(?:侧|边|幅|(?=腹板|翼缘|翼板))')
TARGET_ACTION=re.compile(r'检修(?!距离|车|优先|平台)|检查(?!车)|覆盖(?!优先)|仅避让|只避让')
SYSTEM="""你是桥梁检查车需求抽取器。仅输出 JSON 对象，含 facts 数组和 unresolved 数组。每条 fact 仅含 key 和 quote 两个字段。
quote 为原文连续片段，包含一个字段的完整语义和唯一一个带单位的数值。不能补全尺寸、换算、推理材料、采用默认值或输出可执行指令。
字段（括号中为示例同义词，仅用于理解）为
""" + '\n'.join(k+'（'+v+'）' for k,v in TERMS.items())+"""
含糊、互相矛盾或不属于以上尺寸的未满足工程约束放入 unresolved 字符串数组。梁型、布轨模式、检修目标和排序偏好由本地另行处理。
不得用一句话的多个数字拼出一个事实。对要求尺寸改变的指令只提取明确的新值。"""

def amount(key,match):
    num=float(match['num'].replace('−','-').replace(' ','').strip())
    u=match['u'].lower()
    ensure(math.isfinite(num) and num>=0,'尺寸或载荷不能为负数')
    if key=='rated_load_kn':
        ensure(u in LOAD,'载荷单位不正确')
        return load_to_kn(num,LOAD[u])
    ensure(u in LENGTH,'长度单位不正确')
    return round(num*LENGTH[u],8)

def extract(text,model=None):
    ensure(isinstance(text,str) and 0<len(text.strip())<=12000,'请输入不超过 12000 字的需求')
    result={'source':'LLM_WITH_LOCAL_CHECKS' if model is not None else 'LOCAL_RULES',
            'bridge':{},'options':{},'evidence':[],'review':[]}
    covered=[];conflicts=set();bounds=[]
    def add(k,value,quote,option=False):
        group='options' if option else 'bridge'
        if k in result[group] and value!=result[group][k]:
            conflicts.add(k)
            result['review'].append('同一字段存在不同取值，请核对「'+quote+'」')
        if k not in result[group] or value!=result[group][k]:
            result['evidence'].append({'field':k,'quote':quote,'value':value})
        result[group][k]=value
    # A bare percentage (e.g. a weight change) is not a deflection requirement.
    # Bind it to a local phrase in either word order. Never silently discard a percentage.
    for m in re.finditer(r'(?<![\d.])[-−+]?\d+(?:\.\d+)?\s*[%％]',text):
        before=re.split(r'[，,。；;\n]',text[:m.start()])[-1]
        after=re.split(r'[，,。；;\n]',text[m.end():])[0]
        left=re.search(r'(?:悬臂)?挠度\s*(?:余量|裕量|储备|安全余量)?(?:至少|不小于|不少于|不低于|保留|预留|留出|留有|留|要求|达到|为|≥|[=:：]|\s)*$',before)
        right=re.match(r'\s*的?\s*(?:悬臂)?挠度\s*(?:余量|裕量|储备)',after)
        value=float(re.sub(r'[%％\s]','',m.group()).replace('−','-'))
        if (not (left or right) or not 0<=value<100 or
                re.search(r'至多|最多|不要|不需|不必|无需|不用|取消|不超过|不得超过|不大于|小于等于|少于(?!保留)|低于|≤|[<>]',before.replace('不低于','').replace('不少于','')) or
                re.match(r'\s*(?:以下|以内|到|至|~|～|—|-)',after)):
            result['review'].append('请核对百分比的含义和上下限「'+m.group()+'」')
            continue
        quote=(left.group() if left else '')+m.group()+(right.group() if right else '')
        add('deflection_reserve_pct',value,quote,True)
    for m in re.finditer(r'(?:走道净高|安装高度|走道距梁底|走道至梁底|梁底至走道)(?:范围|允许|可调|可在|在|为|从|为|调整|至|\s)*(\d+(?:\.\d+)?)\s*(mm|米|毫米|m)?\s*(?:至|到|~|～|—|-)\s*(\d+(?:\.\d+)?)\s*(mm|毫米|米|m)',text):
        lo=round(float(m[1])*LENGTH[m[2]or m[4]],6);hi=round(float(m[3])*LENGTH[m[4]],6)
        ensure(lo<=hi,'安装范围上下限顺序有误')
        add('walkway_range_mm',[lo,hi],m.group(),True)
        bounds.append(m.span());covered.append(m.span())
    if model is not None:
        if isinstance(model,str):
            candidate=re.sub(r'^```(?:json)?\s*|\s*```$','',model.strip(),flags=re.I)
            model=json.loads(candidate)
        ensure(isinstance(model,dict) and isinstance(model.get('facts'),list),'模型没有给出可核实的字段证据')
        for fact in model['facts']:
            if not isinstance(fact,dict):raise ValueError('模型字段格式有误')
            k=fact.get('key'); quote=fact.get('quote')
            ensure(isinstance(k,str) and k in TERMS and isinstance(quote,str) and 0<len(quote)<=120 and quote in text,'模型包含原文没有的尺寸、字段或引文，未采用')
            matches=list(QUANTITY.finditer(quote))
            ensure(len(matches)==1,'数值引文应包含且只包含一个带单位的量')
            labels=[name for name,terms in TERMS.items() if re.search(terms,quote)]
            ensure(not labels or k in labels,'模型引用的尺寸名称与目标字段不符，请改用表单核实')
            ensure(any('\u4e00'<=x<='\u9fff' for x in QUANTITY.sub('',quote)),'请在量值前给出字段名')
            if k in ('max_reach_mm','max_platform_delta_mm','max_width_mm','max_arm_mm') and re.search('至少|不小于|不少于|不低于|≥|以上',quote):
                result['review'].append('不能把下限当上限「'+quote+'」')
            add(k,amount(k,matches[0]),quote,k in OPT)
            start=text.index(quote)
            covered.append((start+matches[0].start(),start+matches[0].end()))
        result['review'].extend(str(v)[:150] for v in model.get('unresolved',[]) if isinstance(v,str))
    for k,terms in TERMS.items():
        rx=re.compile('(?:'+terms+r')\s*(?:(?:设为|改成|改为|调整为|取值|固定为|固定|达到|为|按|至少|至多|取|是|约|需|不小于|不低于|不少于|不大于|不超过|控制在|[=：:≥≤±])\s*)*'+QUANTITY.pattern,re.I)
        for match in rx.finditer(text):
            if any(a<=match.start()<end for a,end in bounds):continue
            quote=match.group()
            if '约' in quote or (re.match(r'\s*(?:以上|以下|(?:至|到)(?=\s*[0-9])|[~～])',text[match.end():]) and k not in ('min_clearance_mm','max_reach_mm')):
                result['review'].append('范围或近似值需明确后再设计「'+quote+'」')
                conflicts.add(k)
            phrase=quote+text[match.end():match.end()+2]
            if (re.search('不超过|不大于|至多|≤|以下',phrase) and k in ('min_clearance_mm','rated_load_kn','min_reserve_mm') or
                    re.search('至少|不小于|不少于|不低于|≥|以上',phrase) and k in ('max_reach_mm','max_width_mm','max_platform_delta_mm','max_arm_mm')):
                result['review'].append('请核对约束方向「'+quote+'」')
                conflicts.add(k)
            add(k,amount(k,match),quote,k in OPT)
            covered.append((match.start('num'),match.end('u')))
    for k,terms in INTENTS.items():
        for m in re.finditer('|'.join(sorted(terms,key=len,reverse=True)),text):
            if re.search(r'(?:不|不可|不能|不许|禁止|否定|无需|并非|不要|取消|无|未|不采用|不设|没有|不含|不带|不用|不需要|不设置|不安装)\s*$',text[max(0,m.start()-5):m.start()]):
                result['review'].append('含否定要求，请核对「'+m.group()+'」')
                continue
            add(k,terms[m.group()],m.group(),k not in ('rail_mode','is_streamlined_box'))
    b=result['bridge']
    if bounds and 'walkway_to_soffit_mm' not in b:
        b['walkway_to_soffit_mm']=result['options']['walkway_range_mm'][0]
        result['evidence'].append({'field':'walkway_to_soffit_mm','quote':'未指明首选高度，从区间下限开始','value':b['walkway_to_soffit_mm']})
    if 'rail_gauge_mm' in b:
        if b.get('rail_mode')=='free':conflicts.update(('rail_mode','rail_gauge_mm'));result['review'].append('同时要求自由布轨和指定轨距')
        else:b['rail_mode']='fixed'
    explicit=re.search(r'双箱梁|双幅箱梁|多肋|[TＴ]\s*[形型]?\s*梁|不对称(?:箱梁|断面|截面)|非对称(?:箱梁|断面|截面)',text,re.I)
    if explicit:
        b.pop("is_streamlined_box",None)
        result["review"].append("请提供"+explicit.group()+"的逐边轮廓、轨道基准及左右挂轨面。图纸来源还须确认比例和障碍物。")
    elif 'is_streamlined_box' not in b and '箱梁' in text and 'web_top_width_mm' in b and 'nose_tip_height_mm' not in b:
        add('is_streamlined_box',False,'箱梁')
    zones=set()
    side_specific=any(SINGLE_SIDE.search(part) and TARGET_ACTION.search(part)
                      for part in re.split(r'[，,。；;\n]',text))
    if side_specific:
        result['review'].append('请在断面轮廓中分别指定左右检修目标，并逐侧核对段名')
    if re.search(r'(?:不|无需|不要|取消|不必|排除|不用|不要求|不需要)(?:再|做)?(?:梁底|底板|腹板|翼缘底面|翼缘|翼板)?(?:检修|检查|覆盖)|(?:翼缘|腹板|梁底|底板)(?:底面|底|面)?(?:无需|不要|不|不用)',text):
        result['review'].append('检修要求含排除项，请在表单中明确勾选需要检修的区域')
    for clause in re.split('[。；;\\n]',text):
        for m in re.finditer(r'(?:检修部位|检查范围|检查部位|检修区域|检修对象|检修范围|目标区域|检修|检查|覆盖)(?!距离|车|优先|平台)\s*[为是：:]?\s*((?:梁底|底板|底面|腹板|侧腹|斜面|翼缘底面|翼缘底|翼板|翼缘|翼底|左右两侧|左右侧|两侧|双侧|斜腹板|和|与|及|、|，|,|\s|/)+)',clause):
            if re.search('免|不|无需',clause[max(0,m.start()-2):m.start()]):
                result['review'].append('含排除指令，请在检修部位中明确勾选')
                continue
            zones.update(k for k,rx in REGIONS.items() if re.search(rx,m.group(1)))
        for m in re.finditer(r'(梁底|底板|腹板|斜面|翼缘底面|翼缘底|翼板|翼缘|翼底)(?:均|都|必须|要求|需要|须|能够|可以|可){1,4}(?:检修|检查|覆盖)',clause):
            zones.update(k for k,rx in REGIONS.items() if re.search(rx,m.group(1)))
    if zones and not side_specific:add('inspection_targets',sorted(zones),'检修部位')
    for m in QUANTITY.finditer(text):
        if not any(a<=m.start('num')+1 and b0>=m.end() for a,b0 in covered):
            result['review'].append('以下数值未绑定字段「'+m.group().strip()+'」')
    for m in re.finditer(r'(?:桥宽|梁底宽|腹板顶宽|梁高|轨距|净距|载荷|翼缘根厚|端厚|走道距梁底|最大检修距离)\s*(?:为|改为|取|=|：)?\s*([0-9.]+)',text):
        if not any(a<=m.start(1)+1 and b0>=m.end(1)for a,b0 in covered):
            result['review'].append('请明确数值单位「'+m.group()+'」')
    if re.search(r'质量|减重|限重|风压|风速|低温|疲劳寿命|偏载|抗风|铝合金|不锈钢|防腐|横坡|地震|规范等级|双层|伸缩式|减轻|承载能力|非对称载荷',text):
        result['review'].append('存在本窗口未建模的材料、工况或构造要求，请单独处理')
    for k in conflicts:
        result['bridge'].pop(k,None)
        result['options'].pop(k,None)
    result['conflict']=bool(conflicts)
    return result
