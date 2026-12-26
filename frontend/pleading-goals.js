// No backend call or document reading here. A judgment alone says nothing about who appealed.
window.StellaPleadingGoals = (() => {
  const goals = {
    complaint:['提起诉讼','合同、函件、履行和付款材料',true],
    arbitration:['申请仲裁','仲裁约定、合同及履行材料',true],
    defence:['一审答辩','对方起诉状、对方证据及我方反证',true],
    arb_defence:['仲裁答辩','对方仲裁申请书、对方证据及我方反证',true],
    appeal:['提起上诉','一审判决和双方一审文书、证据'],
    response:['二审答辩','对方上诉状、一审判决和双方材料',true],
    retrial:['申请再审','一审、二审裁判和双方两审材料'],
    jurisdiction:['提出管辖异议','对方起诉状、证据和管辖约定'],
    agreement:['确认仲裁协议效力','对方仲裁申请书、证据和仲裁条款原文'],
    challenge:['准备质证','对方证据清单、证据册'],
    hearing:['准备庭审','双方文书、证据和争议焦点'],
    brief:['撰写代理词','庭审笔录和双方文书、证据'],
    counterclaim:['提起反诉','本诉材料、反诉请求及证据'],
    arb_counter:['提出仲裁反请求','本请求材料、反请求及证据'],
    list:['单做证据清单','我方证据及拟证明的事实'],
    folder:['单做证据合集','我方原件及已有清单（如有）'],
    custom:['其他文书','补充文书名称和具体目的']
  };
  const stages=['一审','仲裁','二审','再审'];
  function stage(ctx,identity) {
    const current = ctx.current_stage || '';
    return stages.find(s=>current.includes(s)) || (/再审/.test(identity)?'再审':/上诉/.test(identity)?'二审':
      /仲裁/.test(identity+ctx.case_type+current)?'仲裁':/原告|被告/.test(identity)?'一审':'');
  }
  // Match names only as a direct request or a stand-alone list. An input
  // document mentioned in the reasoning or named as a sample isn't an output.
  const documents = {
    complaint:/^(?:民事)?起诉状/, arbitration:/^仲裁申请书/, appeal:/^(?:民事)?上诉状/,
    defence:/^(?:一审(?:民事)?答辩状?|民事答辩状)/, response:/^(?:二审(?:民事)?|上诉)答辩状?/,
    arb_defence:/^仲裁答辩[状书]?/, reply:/^答辩状/,
    retrial:/^(?:民事)?再审申请书/, jurisdiction:/^管辖权?异议(?:申请书)?/,
    agreement:/^确认仲裁协议效力(?:申请书)?/, challenge:/^质证意见[书]?/,
    hearing:/^(?:庭审|开庭)提纲/, brief:/^代理词/, counterclaim:/^(?:民事)?反诉状/,
    arb_counter:/^(?:仲裁)?反请求(?:申请)?书/,
    list:/^(?:二审)?证据(?:清单|目录)/, folder:/^(?:二审)?证据(?:合集|文件夹)/,
    custom:/^(?:(?:诉前|诉中)?财产保全|证据保全|调查取证|强制执行|撤诉|延期举证|延期开庭)申请书/
  };
  function requested(clause) {
    const items=[];
    const parts=clause.split(/、|和|与|以及|及|并且?|同时|[+＋]/);
    for(const [i,part] of parts.entries()) {
      const verb=part.match(/起草|撰写|拟写|写|代拟|拟定|拟|生成|制作|做|准备|整理|附上|出具/);
      if(!verb && i && !items.length) continue;
      const name=(verb ? part.slice(verb.index+verb[0].length) : part.replace(/^(?:请|只|仅|单独|需要)/,''))
        .replace(/^(?:一|1)?(?:份|篇|版|个)?(?:我方的?)?/,'');
      for(const [id,pattern] of Object.entries(documents)) {
        const title=name.match(pattern)?.[0];
        if(title && (name===title || (verb && /^(?:重点|主要|要求|请|用于|反驳|回应|吧|即可|[：:])/.test(name.slice(title.length))))) {
          items.push({id,title});
          break;
        }
      }
      // A named but unfamiliar pleading should never trigger a different filing by role.
      if(verb && !items.length && /^[\u4e00-\u9fff]{2,22}(?:申请书|意见书|通知书|答辩书|异议书|律师函|起诉状|答辩状|上诉状)$/.test(name))
        items.push({id:'unknown',title:name});
    }
    return items;
  }
  function recommend(identity,stage,files,notes) {
    const rows = new Map();
    function add(id,why,selected=false,extra=false) {
      if (!rows.has(id)) rows.set(id,{id,why,selected,extra});
    }
    const names = files.join('\n');
    const self = identity.replace(/被上诉人/g,'应诉人').replace(/被申请人/g,'被申请方');
    const arb = stage==='仲裁';
    const intent = {
      complaint:/^(?:我方(?:拟|要)?)?(?:起诉$|提起诉讼)/,
      arbitration:/^(?:我方(?:拟|要)?)?申请仲裁/,
      appeal:/^(?:我方(?:也|亦|拟|要)?)?(?:提起上诉|上诉$)|双方(?:均|都)?(?:提起)?上诉/,
      response:/我方(?:是|为)?被上诉人|双方(?:均|都)?(?:提起)?上诉/,
      retrial:/^(?:我方)?申请再审/, counterclaim:/^(?:我方)?提起反诉/, arb_counter:/^(?:我方)?提出仲裁反请求/
    };
    // Separate the opposing party's actions from the client's instructions.
    const incoming = new Map(), requests = [];
    let withheld = false;
    const clauses=notes.replace(/[ \t《》]/g,'').split(/[。，；,;！!\n]|(?:并且?|但)(?=不|无需|无须|暂不)/);
    for(const t of clauses) {
      if(/暂不|不必|不要|无需|无须|不做|不提|不写|不再|不予|不申请|不上诉|不起诉|不答辩|不考虑|放弃|不起草|不生成|不需要/.test(t)) {
        withheld ||= /起诉|上诉|仲裁|答辩|再审|质证|提起|申请/.test(t);
        continue;
      }
      if(/^(?:对方|他方)/.test(t)) {
        if(/被上诉人|被告|被申请人/.test(t)) continue;
        if(/上诉(?!状)/.test(t)) incoming.set('response','对方上诉');
        else if(/申请仲裁|提起仲裁/.test(t)) incoming.set('arb_defence','对方申请仲裁');
        else if(/起诉(?!状)|提起诉讼/.test(t)) incoming.set('defence','对方起诉');
      } else requests.push(t);
    }
    const named=requests.flatMap(requested);
    const customTitles=new Set(named.filter(item=>item.id==='custom').map(item=>item.title));
    for(let {id,title} of named) {
      if(id==='unknown') { withheld=true;continue; }
      // Only one custom title can be delivered. Leave conflicting names unselected.
      if(id==='custom' && customTitles.size>1) {withheld=true;continue;}
      if(id==='reply') {
        const appeal=stage==='二审'||/二审阶段|二审案件|我方已上诉|对方的?上诉状/.test(notes);
        const arbitration=arb||/仲裁案件|仲裁阶段|仲裁通知|对方的?仲裁申请书/.test(notes);
        if(incoming.size>1 || stage==='再审' || (appeal && arbitration)) {withheld=true;continue;}
        if(incoming.size) id=incoming.keys().next().value;
        else if(arbitration) id='arb_defence';
        else id=appeal||/对方.*上诉状/.test(names)?'response':'defence';
      }
      add(id,'本次要求',true);
      if(id==='custom') rows.get(id).title=title;
    }
    if(!rows.size && !named.length) for(const [id,pattern] of Object.entries(intent)) {
      if(requests.some(t=>pattern.test(t))) add(id,'诉讼意向',true);
    }
    const conflicting=(/被告/.test(identity)&&/原告/.test(identity))||
      (/被申请人/.test(identity)&&/申请人/.test(self));
    const infer = !rows.size && !conflicting && !withheld;
    const alsoAppeal = rows.has('appeal') && requests.some(t=>/我方(?:也|亦)/.test(t));
    for(const [id,why] of incoming) add(id,why,infer || (id==='response' && alsoAppeal));
    const auto = infer && !incoming.size;
    if(incoming.has('response')||stage==='二审'||(!stage&&/上诉/.test(identity+names))||(/对方.*上诉状/.test(names)&&stage==='一审')) {
      if(/上诉人|双方(?:均|都)?上诉/.test(self)) add('appeal','我方为上诉人',auto);
      if(/被上诉人|双方(?:均|都)?上诉/.test(identity)) add('response','我方为被上诉人',auto);
      if(/(?:对方|他方).*上诉状/.test(names)) add('response','发现对方上诉状',auto);
      if(!rows.has('appeal')&&!rows.has('response')) {
        add('appeal','如我方也要上诉');
        add('response','如对方已上诉');
      }
    } else if(stage==='再审') {
      add('retrial','当前为再审阶段',auto && /再审申请人/.test(self));
    } else if(arb||incoming.has('arb_defence')) {
      if(/被申请/.test(identity)) add('arb_defence','我方为被申请人',auto);
      if(/申请人/.test(self)) add('arbitration','我方为申请人',auto);
      if(!rows.has('arbitration')&&/仲裁申请书/.test(names)) add('arb_defence','发现仲裁申请书，请核对提交方');
      if(rows.has('arb_defence')) add('agreement','如对仲裁约定有争议');
      if(!rows.has('arb_defence')) add('arbitration','仲裁案件');
      if(!/申请人/.test(self)) add('arb_defence','仲裁案件');
    } else {
      if(/被告/.test(identity)) add('defence','我方为被告',auto);
      if(/原告/.test(identity)) add('complaint','我方为原告',auto);
      // A pleading in the client's own folder may be their own filing.
      if(!/原告/.test(identity)&&/起诉状/.test(names)) add('defence','发现起诉状，请核对提交方');
      if(!/原告|被告/.test(identity)&&/仲裁申请书/.test(names)) add('arb_defence','发现仲裁申请书，请核对提交方');
      if(rows.has('defence')) add('jurisdiction','如需提出管辖异议');
      if(/一审.*判决/.test(names)) add('appeal','已有一审判决，是否上诉由你决定',false,true);
      if(!rows.size) ['complaint','defence','arbitration','arb_defence'].forEach(id=>add(id,'选择办理目的'));
    }
    if(/庭审笔录|开庭笔录/.test(names)) add('brief','发现庭审笔录');
    if(/证据清单|证据册/.test(names)) add('challenge','发现证据清单或证据册');
    ['challenge','hearing','brief'].forEach(id=>add(id,'双方均可办理'));
    return [...rows.values()];
  }
  const evidence = ['list','folder'];
  const common = ['challenge','hearing','brief'];
  const groups = [
    ['民事诉讼',['complaint','defence','jurisdiction','counterclaim','appeal','response','retrial']],
    ['仲裁',['arbitration','arb_defence','agreement','arb_counter']],
    ['庭审与其他',[...common,'custom']]
  ];
  function suggested(rows,notes) {
    const ids=rows.filter(row=>row.selected).map(row=>row.id);
    if(ids.some(id=>goals[id][2]) && !rows.some(r=>r.why==='本次要求') && !/(只|仅|单独)(写|做|生成|出|起草).{0,6}(状|申请书)/.test(notes)) {
      if(!/(不需要|不要|不做|不生成|无需|不附|不写)(证据|我方证据)(清单|目录)/.test(notes)) ids.push('list');
      if(!/(不需要|不要|不做|不生成|无需|不附)(证据|我方证据)(合集|文件夹)/.test(notes)) ids.push('folder');
    }
    return new Set(ids);
  }
  return {goals,stages,stage,recommend,suggested,groups,evidence,common};
})();
