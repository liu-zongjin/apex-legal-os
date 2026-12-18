"""Public research planning without topic branches, case IDs or canned answers."""
import re

from .case_issue import build_search_constraints


def support_request(question):
    """An explicit request for authorities supporting a proposition is directional."""
    if re.search(r'正反|相反|双向|反例|支持[和及与、或].{0,3}(?:不支持|反对)|不同观点', question):
        return False
    return bool(re.search(r'^[^。；？！\n]{0,36}(?<!不)支持(?:以下|下列|上述|这个|这一|该|此|如下|[“《"])'
                          r'|(?:检索|查找|搜集|找出|提供|找)(?:只|仅)?(?:能|可|能够)?支持(?:的|案例|判决|裁判)', question))


def instrument_terms(question, aliases=()):
    """Identify a particular named instrument, separate from the law applied to it."""
    names = list(dict.fromkeys(re.findall(r'《([\u4e00-\u9fff]{2,20}(?:书|单|协议|合同|证明|凭证|单据|收据|凭单|函))》', question)))
    if len(names) != 1 or re.search(r'类比|不限于|类似文件|其他文件', question):
        return []
    name = names[0]
    stem = re.sub(r'协议书$|协议$|书$|单$|合同$', '', name)
    result = [name]
    if len(stem) >= 2 and name.endswith(('书','协议')):
        result.extend(stem + suffix for suffix in ('书','协议','协议书'))
    # An instrument alias must share a distinctive word with the requested one.
    if isinstance(aliases,list):
        for alias in aliases[:6]:
            if (isinstance(alias,str) and re.fullmatch(r'[\u4e00-\u9fff]{3,20}',alias)
                    and any(name[i:i+2] not in ('协议','议书','合同','证明','凭证','单据','确认','申请')
                            and name[i:i+2] in alias for i in range(len(name)-1))):
                result.append(alias)
    return list(dict.fromkeys(result))


def instrument_matches(terms, text):
    compact = re.sub(r'\s+', '', text)
    return not terms or any(name in compact for name in terms)


def authority_queries(question, value, terms):
    """Keep cited article numbers in discovery without making them proof conditions."""
    from .case_material_research import search_phrase
    if not terms:
        return []
    result = []
    for law, article in re.findall(r'《([\u4e00-\u9fff]{2,28}(?:法|条例|规定|解释|规则))》\s*(第[一二三四五六七八九十百零〇\d]{1,8}条)',question):
        if search_phrase(law, question) and search_phrase(terms[0],question):
            result.append(' '.join([terms[0], law, article]))
    # The last contested legal effect is often litigated in a different
    # proceeding. Keep the user's terminology even if the planner drops it.
    effects = re.findall(r'(?:属于|构成|符合|具备|视为|认定为)(?:合法有效的?|有效的?|合法的?)?'
                         r'([\u4e00-\u9fff]{2,14}?(?:合同|协议|凭证|条件|要件|权利|效力|责任))(?=[，。、；！？\s]|$)',question)
    if effects:
        effect = search_phrase(terms[0]+' '+effects[-1],question)
        if effect and effects[-1] not in terms:
            result.append(effect)
    raw = value.get('application_queries')
    for q in reversed(raw[:2]) if isinstance(raw,list) else []:
        phrase = search_phrase(q,question)
        if phrase and instrument_matches(terms,phrase):
            result.append(phrase)
    return list(dict.fromkeys(result))[:4]


def scope_text(question):
    """An issuing court in a cited norm is not the requested trial court."""
    text = re.sub(r'《(?:[^《》\n]|《[^《》\n]*》){1,180}》', ' ', question)
    return re.sub(r'(?:最高人民法院|最高法|最高院)\s*关于[^，。；！？\n]{2,100}?'
                  r'(?:解释|规定|批复|意见|通知|纪要|办法)(?=第|中|的|[，。；、\s]|$)', ' ', text)


def generic_case_plan(question):
    question=str(question or '').strip()
    return {'original_query':question,'core_issue':question,'essential_terms':[],
            'required_term_groups':[],'strict_issue_match':False,'fact_fingerprint':{},
            'queries':[{'id':'original','query':question[:220],'viewpoint':'neutral'}],
            'search_constraints':build_search_constraints(scope_text(question))}


def evidence_queries(value, question, groups):
    """Search for component rules without treating them as alternative facts."""
    from .case_material_research import search_phrase
    raw = value.get('evidence_queries', [])
    queries = []
    for item in raw[:6] if isinstance(raw, list) else []:
        phrase = search_phrase(item, question)
        if phrase and not re.search(r'旧裁判表述|旧法表述|另一事实表现|法院常用语|第一条查询|第二条查询', phrase) and any(word in question for word in phrase.split()):
            queries.append(phrase)
    # The model may supply only lengthy conjunctive queries. Pair distinct
    # facts with the disputed legal concept, omitting incidental conditions.
    if len(groups) >= 2:
        for group in groups[1:4]:
            phrase = search_phrase(groups[0][0] + ' ' + group[0], question)
            if phrase and any(word in question for word in phrase.split()):
                queries.append(phrase)
    return list(dict.fromkeys(queries))[:4]


def refined_paths(paths, value, used_queries, anchors=(), corpus=''):
    """Only query wording may change; fact requirements and path IDs stay fixed."""
    from .public_case_web import _CASE_NUMBER_RE
    def key(query):
        if anchors and not has_relation_anchor(query, anchors):query=anchors[0]+' '+query
        return re.sub(r'\s+','',query)
    used={key(q) for q in used_queries if isinstance(q,str)}
    raw=value.get('paths',[]) if isinstance(value,dict) else []
    proposed={}
    for row in raw[:6] if isinstance(raw,list) else []:
        if isinstance(row,dict) and isinstance(row.get('id'),str) and isinstance(row.get('queries'),list):proposed[row['id']]=row['queries']
    result=[]
    for path in paths:
        queries=[]
        for query in proposed.get(path['id'],[])+path.get('discovery_queries',[])+path['queries']:
            if not isinstance(query,str) or not 3<len(query.strip())<=180:continue
            query=query.strip()
            if any(number not in corpus for number in _CASE_NUMBER_RE.findall(query)):continue
            normalized=key(query)
            if normalized in used:continue
            used.add(normalized);queries.append(query)
            if len(queries)>=2:break
        if queries:
            # Refined wording has already passed novelty and observed-docket checks.
            # Keep one unexpanded angle so the same anchor cannot suppress recall again.
            result.append(dict(path,queries=queries,discovery_queries=queries[:1]))
    return result


def distinct_fact_paths(paths, question=''):
    """Different labels do not make identical proof requirements independent."""
    sets=[frozenset(p.get('required_facts',[])) for p in paths]
    if not sets or any(not facts for facts in sets):return False
    if len(sets)==1:return True
    if question:
        spans = [p.get('question_span', '') for p in paths]
        if any(not span or span not in question for span in spans):
            return False
        if any(left in right for i, left in enumerate(spans) for j, right in enumerate(spans) if i != j):
            return False
    shared=set.intersection(*(set(facts) for facts in sets))
    return len(set(sets))==len(sets) and all(set(facts)-shared for facts in sets)


def path_balanced_indices(indices, assessments, path_ids):
    """Reserve an existing verified/assessed representative per requested path."""
    indices=list(indices);selected=[]
    def matches(index,path_id):
        item=assessments.get(index,{})
        return item.get('path_id')==path_id or any(v.get('path_id')==path_id for v in item.get('verified_paths',[]))
    for path_id in path_ids:
        if any(matches(i,path_id) for i in selected):continue
        candidate=next((i for i in indices if i not in selected and matches(i,path_id)),None)
        if candidate is not None:selected.append(candidate)
    return selected+[i for i in indices if i not in selected]


def has_relation_anchor(query, anchors):
    # Generic remedies cannot replace a concrete legal relationship. Short
    # aliases are ambiguous; the primary anchor remains authoritative for them.
    return any(anchor in query for i, anchor in enumerate(anchors) if i == 0 or len(anchor) >= 4)


def recall_query_family(queries, anchors=(), *, include_broad=True):
    """Reserve a broad discovery query without weakening proof requirements."""
    import re
    result = []
    for query in queries:
        pieces = re.findall(r'"[^"\n]+"|\S+', query)
        overlaps = anchors and any(len(piece.strip('"')) >= 4 and piece.strip('"') in anchors[0] for piece in pieces)
        if anchors and not overlaps and not has_relation_anchor(query, anchors):
            query = anchors[0] + ' ' + query
        if query not in result:
            result.append(query)
    if result and include_broad:
        terms = re.findall(r'"[^"\n]+"|\S+', result[0])
        if len(terms) > 2:
            broad = ' '.join(terms[:2]).replace('"', '')
            result = [broad] + [q for q in result if q != broad]
    return result[:4]
