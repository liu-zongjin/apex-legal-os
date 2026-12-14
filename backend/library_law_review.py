"""Local rules for choosing and comparing normative documents."""
import re
from difflib import SequenceMatcher

_DRAFT = re.compile(r'征求意见稿|修订草案|草案|送审稿')
_COMMENTARY = re.compile(r'培训|课件|pptx?\b|解读|详解|答记者问|案例|裁判要旨|汇编|条文释义|研讨|实务|会议讲话|研究报告|[？?｜|：:]')
_ENDING = re.compile(r'(?:法典|法|条例|解释|规定|办法|规则|细则|批复|决定|指引|意见|公告|通知|纪要)$')
_EDITION = re.compile(r'[（(](?:[一二三四五六七八九十\d]+|\d{4}年?修[正订]|试行|暂行|\d{4}年)[）)]$')
_ARTICLE = re.compile(r'第[一二三四五六七八九十百千零〇两0-9]+条(?:之[一二三四五六七八九十0-9]+)?')


def meeting_minutes_source(title):
    """Match a small set of independently verified official court sources."""
    name = re.sub(r'\s+', '', title or '')
    if _DRAFT.search(name) or _COMMENTARY.search(name):
        return None
    name = re.sub(r'^【(?:九民|八民)(?:会)?纪要】', '', name).strip('《》')
    nine = '全国法院民商事审判工作会议纪要'
    eight = '第八次全国法院民事商事审判工作会议（民事部分）纪要'
    def exact(document):
        return name in {document, f'最高人民法院关于印发《{document}》的通知',
                        f'最高人民法院关于印发{document}的通知'}
    if exact(nine):
        return {'key': 'nine', 'title': '全国法院民商事审判工作会议纪要', 'url': 'https://www.court.gov.cn/zixun/xiangqing/199691.html', 'source': '最高人民法院'}
    if exact(eight):
        return {'key': 'eight', 'title': '第八次全国法院民事商事审判工作会议（民事部分）纪要', 'url': 'https://www.sdcourt.gov.cn/dzdcqfy/391933/392086/1456599/index.html', 'source': '山东法院网'}
    return None


def law_candidate(row):
    if row.get('bbbs'):
        return True
    title = (row.get('title') or '').strip().strip('《》')
    if not title or _DRAFT.search(title) or _COMMENTARY.search(title) or _COMMENTARY.search(row.get('source_filename') or ''):
        return False
    title = _EDITION.sub('', title)
    return bool(_ENDING.search(title) and (
        title.endswith(('法', '法典', '条例', '规定', '办法', '细则', '规则'))
        or re.match(r'^(?:最高人民法院|最高人民检察院|全国人民代表大会|国务院|关于(?:审理|适用|印发|进一步|企业))', title)
        or re.search(r'(?:委员会|人民法院|人民政府|税务局|管理局)', title[:35])
    ))


# The home directory is a read-only view. A document can belong here without
# being eligible for the separate national-database version check.
# Legal subjects follow the NPC's 2026-08-28 现行有效法律目录. Institution
# rules have their own branch, separate from legislation governing arbitration.
LAW_BRANCHES = (
    '宪法及宪法相关法', '民法商法', '行政法', '经济法', '社会法', '生态环境法', '刑法',
    '诉讼与非诉讼程序法', '仲裁规则', '其他规范性文件',
)
_BRANCH_RULES = (
    ('宪法及宪法相关法', r'宪法|立法法|(?<!经济)组织法|选举法|代表法|民族区域自治|特别行政区(?:基本|驻军)法|国[籍旗徽歌]法|'
                     r'监察官?法|国家赔偿法|国家安全法|反分裂国家法|国防法|法官法|检察官法|人民陪审员|对外关系|反外国制裁|'
                     r'代表大会.*(?:议事规则|监督法)|豁免|政务处分|爱国主义|法治宣传|英雄烈士|国界|民族团结|国家发展规划'),
    # Procedure takes precedence over substantive law, e.g. 刑事诉讼法.
    ('诉讼与非诉讼程序法', r'诉讼|[民刑行]诉法|执行异议|执行复议|强制执行|民事执行|财产保全|管辖|证据|人民调解|仲裁|审判程序|再审|引渡|司法协助'),
    ('刑法', r'刑法|刑事|(?<!预防未成年人)犯罪|量刑|追诉|定罪|罪名|监狱|反间谍|反恐怖|社区矫正|诈骗'),
    ('社会法', r'劳动|工伤|工会|就业|工资|社会保险|社会保障|社会救助|医疗保障|未成年人|残疾人|妇女|老年人|慈善|安全生产|法律援助|'
             r'职业病|反家庭暴力|家庭教育|无障碍环境|军人保险|退役军人|归侨|公益事业|母婴|非政府组织|(?:矿山|特种设备|危险化学品)安全'),
    ('经济法', r'税|财政|预算|会计|审计|反垄断|反不正当竞争|产品质量|国有资产|价格法|政府采购|外商投资|投资保护|贸易|中国人民银行|银行业监督|'
             r'建筑法|城乡规划|房地产管理|网络安全|数据安全|个人信息保护|电子商务|民营经济|中小企业|反洗钱|广告法|统计法|市场监督|'
             r'资产评估|计量|标准化|进出口|出口管制|农业|乡村振兴|邮政|公路|铁路|民用航空|旅游|电力'),
    ('民法商法', r'民法(?!院)|民事|商法|合同|担保|物权|侵权|婚姻|收养|继承|公司|合伙|破产|票据|证券|保险|信托|商业银行|海商|著作权|专利|商标|知识产权|'
               r'借贷|租赁|建设工程|建工解释|买卖|股权|人身损害|不动产|房屋|人格权|民商事|消费者权益|招标投标|拍卖|农村土地承包|电子签名|期货|个人独资|农村集体经济|合作社|法律适用法'),
    ('生态环境法', r'环境|生态|污染|土地管理|矿产资源|森林法|草原法|渔业法|水法|水土保持|能源|野生动物|生物安全|长江保护|黄河保护|湿地|耕地保护|'
                 r'土地保护|国家公园|循环经济|煤炭|原子能|海域|海岛|防沙'),
    ('行政法', r'行政|治安|公务员|警察|政府信息|建筑业|消防|教育|教师|学位|体育|文物|文化|档案|海关|户口|兵役|军事|科技成果|'
             r'卫生|食品|药品|医药|医师|疫苗|传染病|交通|律师法|公证法|护照法|出境入境|国家秘密|居民身份证|突发事件|管理(?:办法|条例|法)'),
)
_DIRECTORY_EDITION = re.compile(r'[（(](?:全文|现行有效|修订|修正|修正案|(?:\d{4}年?)?(?:版|修订版|修正版|修订本|修正本))[）)]$')
_DIRECTORY_EXCLUDE = re.compile(r'笔记|心得|学习|浅析|解析|评析|如何|读懂|看懂|图解|解说|草稿|理解与适用|'
                                r'^(?:谈谈|浅谈|漫谈|试论|论|再论|细说|我看|我读)|[方做看想写]法$|(?<!预)算法$')
_DIRECTORY_LEGAL_TITLE = re.compile(r'法修正案$|(?:司法|法|法典|制度|建工)解释$|^关于.+的解释$')
_ARBITRATION_BODY = r'(?:cietac|shiac|scia|hkiac|siac|icc|lcia|uncitral)'
_DIRECTORY_SITE = re.compile(
    r'[-_—|｜]+(?:[^-_—|｜]*(?:网|网站|人民法院|人民政府|检察院|委员会|公报|数据库|仲裁中心[）)]?|仲裁院)'
    rf'|{_ARBITRATION_BODY})$'
)
_ARBITRATION_RULES = re.compile(
    r'(?:仲裁规则|^(?:\d{4})?' + _ARBITRATION_BODY +
    r'(?:(?:administered)?arbitrationrules|rulesofarbitration|rules))》?'
    r'—?[（(【\[]?(?:自?\d{4}(?:年?(?:\d{1,2}月(?:\d{1,2}日)?)?|\d{4}|\.\d{1,2}\.\d{1,2}))?'
    r'(?:修订版?|修正版?|版|edition|起?施行|起?实施|起?生效|中英?文版|英文版)?[）)】\]]?$'
)
_ARBITRATION_COMMENTARY = re.compile(
    r'评注|评述|点评|对比|比较|分析|简析|导读|要点|讲解|问答|探讨|研究|浅议|一文|新旧|怎样|怎么|为何|为什么|能否'
)


def _directory_title(value):
    name = re.sub(r'\s+', '', value or '').lower()
    name = re.sub(r'\.(?:docx?|pdf|txt|html?|rtf|wps)$', '', name)
    name = _DIRECTORY_SITE.sub('', name)
    name = _EDITION.sub('', _DIRECTORY_EDITION.sub('', name.strip('《》'))).strip('《》')
    # Short forms like 公司法解释二 and filenames like 公司法司法解释（二）（2020年修正）.
    return re.sub(r'(?<=解释)[（(]?[一二三四五六七八九十\d]+[）)]?$', '', name)


def law_directory_branch(row):
    """Classify from legislation metadata and filenames, never from quoted text."""
    name = _directory_title(row.get('official_title') or row.get('title'))
    official = row.get('bbbs') or row.get('source_type') == 'national_law'
    candidates = (name,) if official else (name, _directory_title(row.get('source_filename')))
    if not official and any(_DRAFT.search(s) or _COMMENTARY.search(s) or _DIRECTORY_EXCLUDE.search(s)
                            for s in candidates):
        return ''
    for candidate in candidates:
        if _ARBITRATION_RULES.search(candidate.replace('-', '').replace('_', '')):
            if not official and any(_ARBITRATION_COMMENTARY.search(s) for s in candidates):
                return ''
            return '仲裁规则'
        if official or law_candidate({'title': candidate}) or _DIRECTORY_LEGAL_TITLE.search(candidate):
            name = candidate
            break
    else:
        return ''
    for branch, pattern in _BRANCH_RULES:
        if re.search(pattern, name):
            return branch
    return '其他规范性文件'


_OFFICIAL_KINDS = {
    '宪法', '宪法修正案', '法律', '法律解释', '立法解释', '行政法规', '行政法规解释',
    '监察法规', '司法解释', '地方性法规', '自治条例', '单行条例', '自治条例和单行条例',
    '经济特区法规', '部门规章', '地方政府规章', '军事法规', '军事规章',
    '有关法律问题和重大问题的决定', '修改、废止法律的决定',
}
_DEPARTMENT = (
    r'(?:外交|国防|教育|科学技术|工业和信息化|公安|国家安全|民政|司法|财政|人力资源和社会保障|'
    r'自然资源|生态环境|住房和城乡建设|建设|交通运输|水利|农业农村|商务|文化和旅游|退役军人事务|应急管理)部'
    r'|国家[\u4e00-\u9fff]{1,16}(?:局|委员会|署|委)|中国人民银行|审计署|海关总署|'
    r'中国证券监督管理委员会|中国银行保险监督管理委员会'
)
_PROMULGATION = re.compile(
    r'(?:^|文号[:：]|发文字号[:：]|[（(])(?:\d{4}年\d{1,2}月\d{1,2}日)?(?:中华人民共和国)?'
    r'(?:(?P<state>国务院)|(?P<supervisory>国家监察委员会)|'
    r'(?P<local>[\u4e00-\u9fff]{2,16}(?:省|市|自治区|自治州)人民政府)|'
    r'(?P<department>' + _DEPARTMENT + r'))令[（(]?第?[〇零一二三四五六七八九十百千\d]+号'
)
_ORDER_KINDS = {'state': '行政法规', 'supervisory': '监察法规', 'local': '地方政府规章', 'department': '部门规章'}


def law_document_kind(row, preamble=''):
    """Identify the document itself, independently of scan eligibility and validity."""
    official = bool(row.get('bbbs'))
    category = (row.get('category') or '').strip() if official else ''
    if category in _OFFICIAL_KINDS:
        return category
    name = _directory_title(row.get('official_title') or row.get('title'))
    filename = _directory_title(row.get('source_filename'))
    if not official and any(_DRAFT.search(s) or _COMMENTARY.search(s) or _DIRECTORY_EXCLUDE.search(s)
                            for s in (name, filename)):
        return ''
    if _ARBITRATION_RULES.search(name) and not _ARBITRATION_COMMENTARY.search(name):
        return '仲裁规则'
    if meeting_minutes_source(name) or re.fullmatch(
        r'(?:最高人民法院)?(?:关于印发《)?全国法院.+(?:会议|座谈会)纪要(?:》的通知)?', name
    ):
        return '会议纪要'
    if name in ('中华人民共和国宪法', '宪法'):
        return '宪法'
    if name == '中华人民共和国宪法修正案':
        return '宪法修正案'
    if re.fullmatch(r'全国人民代表大会常务委员会关于.+的解释', name):
        return '法律解释'
    if re.fullmatch(r'中华人民共和国[^《》]+(?:法典|法|法修正案)', name) and not name.endswith('办法'):
        return '法律'

    # Limit publication evidence to the heading before the operative provisions.
    # Never classify a commentary or a lower-level instrument by a law it cites.
    head = re.sub(r'\s+', '', preamble)[:650]
    head = re.split(r'第一条|第一章|目录', head, maxsplit=1)[0]
    if name and head.startswith(name):
        head = head[len(name):]
    judicial = re.match(r'^(?:最高人民法院|最高人民检察院|两高)', name)
    if judicial and re.search(r'关于.+的解释$', name):
        return '司法解释'
    if not law_candidate({'title': name}) and not _DIRECTORY_LEGAL_TITLE.search(name):
        return ''
    if name.endswith(('解释', '规定', '批复', '决定', '规则')):
        if re.search(r'(?:^|文号[：:]|公告|号令|》|公布。|施行。)(?:法释|高检发释字?)[〔【［\[(（]\d{4}[〕】］\])）]第?\d+号', head):
            return '司法解释'
        if (judicial or name in head) and re.search(
            r'(?:最高人民法院审判委员会|最高人民检察院检察委员会)第\d+次会议(?:审议)?通过', head
        ):
            return '司法解释'
    if (judicial or '最高人民法院' in head[:120]) and re.search(r'法(?:发)?〔\d{4}〕\d+号', head):
        return '司法文件'
    if re.match(r'^.+人民法院.+(?:指导意见|工作指引)$', name):
        return '司法文件'
    if name.startswith('国务院办公厅') and re.match(r'国办(?:发|函)〔\d{4}〕\d+号', head):
        return '国务院办公厅文件'
    if name.endswith(('通知', '意见', '批复', '指引', '公告', '纪要')):
        return ''
    order = _PROMULGATION.search(head)
    if order:
        return _ORDER_KINDS[order.lastgroup]
    # Some editions omit the entire promulgation page. 建设部令第88号,
    # https://www.mohurd.gov.cn/gongkai/zhengce/gzk/art/2022/art_17337_763912.html
    if name == '商品房销售管理办法':
        return '部门规章'
    if re.search(r'国务院第.{1,12}次常务会议(?:审议)?通过', head):
        return '行政法规'
    if re.search(r'全国人民代表大会(?:常务委员会)?.{0,20}会议(?:审议)?通过', head) and name.endswith(('法', '法典')):
        return '法律'
    local_legislature = re.search(
        r'(?:省|市|自治区|自治州|自治县)(?:第.{1,6}届)?人民代表大会(?:常务委员会)?.{0,24}会议(?:审议)?通过', head
    )
    if local_legislature or (category == '地方法规' and '人民代表大会' in (row.get('issuer') or '')):
        if name.endswith('自治条例'):
            return '自治条例'
        if name.endswith('单行条例'):
            return '单行条例'
        if '经济特区' in name:
            return '经济特区法规'
        if not re.search(r'自治[州县]', name):
            return '地方性法规'
    return ''


def strip_printed_contents(text):
    """Remove a front-matter contents list only when every entry is a heading."""
    article = re.search(r'(?m)^ *' + _ARTICLE.pattern, text)
    marker = re.search(r'(?m)^\s*目[ \t　]*录[ \t　]*$', text[:article.start()] if article else '')
    if not marker:
        return text
    headings = [line.strip() for line in text[marker.end():article.start()].splitlines() if line.strip()]
    if len(headings) >= 2 and all(re.match(r'^第[一二三四五六七八九十百千零〇两0-9]+[编章节部分]', line) for line in headings):
        return text[:marker.start()].rstrip() + '\n' + text[article.start():]
    return text


def law_text_evidence(local, official):
    """Bounded excerpts, grouped by article when both texts have numbered provisions."""
    def sections(text):
        return [segment.strip() for segment in re.split(r'(?m)(?=^\s*' + _ARTICLE.pattern + r')', text) if segment.strip()]

    def compact(text):
        return re.sub(r'\s+', '', text)

    if compact(local) == compact(official):
        return []
    if re.search(r'(?m)^\s*目[ \t　]*录[ \t　]*$', local) or re.search(r'(?m)^\s*目[ \t　]*录[ \t　]*$', official):
        def without_opening_heading(text):
            first = re.search(r'(?m)^ *' + _ARTICLE.pattern, text)
            if not first:
                return text
            intro = re.sub(r'(?m)^ *第[一二三四五六七八九十百千零〇两0-9]+[编章节部分][^\n]*$', '', text[:first.start()])
            return intro + text[first.start():]

        normalized = [strip_printed_contents(text) for text in (local, official)]
        if normalized != [local, official] and compact(without_opening_heading(normalized[0])) == compact(without_opening_heading(normalized[1])):
            return []

    old, new = sections(local), sections(official)
    if len(old) < 2 or len(new) < 2 or max(len(old), len(new)) > 2500:
        old, new = [local], [official]
    changes = []
    for operation, a, b, c, d in SequenceMatcher(None, list(map(compact, old)), list(map(compact, new)), autojunk=False).get_opcodes():
        if operation == 'equal':
            continue
        before, after = ''.join(old[a:b]), ''.join(new[c:d])
        left, right = compact(before), compact(after)
        start = 0
        while start < min(len(left), len(right)) and left[start] == right[start]:
            start += 1
        end = max(0, start - 45)
        changes.append({'local': left[end:start + 160], 'official': right[end:start + 160],
                        'location': (_ARTICLE.match(before or after).group() if _ARTICLE.match(before or after) else '正文片段')})
        if len(changes) == 8:
            break
    return changes


def meeting_minutes_evidence(local, official):
    """Compare numbered meeting points individually when both texts have them."""
    pattern = re.compile(r'(?m)^\s*(\d{1,3})[.．、]')
    def split(text):
        matches = list(pattern.finditer(text))
        numbers = [int(match.group(1)) for match in matches]
        if len(matches) < 3 or numbers != sorted(set(numbers)):
            return None
        result = {0: text[:matches[0].start()]}
        for i, match in enumerate(matches):
            result[numbers[i]] = text[match.start():matches[i + 1].start() if i + 1 < len(matches) else len(text)]
        return result
    old, new = split(local), split(official)
    if old is None or new is None:
        return law_text_evidence(local, official)
    changes = []
    for number in sorted(old.keys() | new.keys()):
        before = re.sub(r'\s+', '', old.get(number, ''))
        after = re.sub(r'\s+', '', new.get(number, ''))
        if before == after:
            continue
        start = 0
        while start < min(len(before), len(after)) and before[start] == after[start]:
            start += 1
        left = max(0, start - 45)
        changes.append({'location': '引言或印发通知' if number == 0 else f'第 {number} 点',
                        'local': before[left:start + 160], 'official': after[left:start + 160]})
        if len(changes) == 8:
            break
    return changes
