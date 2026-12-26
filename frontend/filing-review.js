// Presentation only. Never add local profile data to the task sent to an agent.
window.StellaFilingReview = (() => {
  const labels = {
    filing_draft:'本地立案草稿', facts:'案件信息', case_name:'案件名称', court_name:'法院', cause:'案由',
    representation_mode:'代理方式', agents:'代理人', practice_number:'律师执业证号', law_firm:'律师事务所',
    represented_numbers:'委托人证件号码', legal_aid:'法律援助', electronic_delivery:'同意电子送达',
    plaintiffs:'原告', defendants:'被告', third_parties:'第三人', applicants:'申请执行人', respondents:'被执行人',
    name:'姓名或名称', title:'职务', document_type:'证件类型', document_number:'证件号码', document_candidates:'其他证件',
    identity_type:'主体类型', nationality:'国别或地区', gender:'性别', mobile:'手机号码', address:'地址',
    legal_representative:'法定代表人或负责人', service_contact:'送达信息', email:'邮箱',
    lawsuit_request:'诉讼请求', claim_amount:'诉请标的额', facts_reason:'事实与理由', hearing_procedure:'审理程序',
    prior_case:'既往关联案件', basis_type:'执行依据类别', basis_number:'原审案号', basis_issuer:'作出执行依据单位',
    basis_document_number:'执行依据文号', request:'执行请求', execution_reason:'执行理由', target_types:'执行标的类型',
    monetary_amount:'申请执行金额', target_behavior:'执行行为', target_property_rights:'财产权利',
    target_movable:'动产', target_immovable:'不动产', payment_account:'收款账户', holder:'户名',
    account_number:'账号', bank_name:'开户行', contact_phone:'联系电话', application_texts:'执行申请书转录',
    text:'原文', materials:'材料清单', file_id:'材料编号', category:'材料类别', selected:'是否选用',
    assigned_agent:'对应代理人', property_respondents:'对应被执行人证件号码', property_clues:'财产线索明细',
    content:'线索内容', pages:'原件页码', review_notes:'待核对事项'
  };
  const options = {
    representation_mode:{lawyer_agent:'律师代理', legal_representative:'法定代表人', employee_agent:'员工代理', self:'当事人本人', unknown:'待核对'},
    identity_type:{natural_person:'自然人', legal_entity:'法人或其他组织', unknown:'待核对'},
    category:{complaint:'民事起诉状', evidence_index:'证据目录', evidence:'证据材料', identity:'当事人主体资格证明',
      service_address:'送达地址确认书', authority:'授权委托书', lawyer_certificate:'律师执业证', law_firm_letter:'律师事务所函',
      agent_identity:'代理人身份证明', other:'其他材料', execution_application:'执行申请书', effectiveness_proof:'生效证明',
      enforcement_basis:'执行依据', property_clues:'财产线索', payment_account_source:'收款账户资料（仅识别）',
      payment_account_confirmation:'收款账户确认书'}
  };
  function note(text) {
    return String(text).replace(/\bfile_id\s*[:：=]?\s*(\d+)/gi,'材料 $1')
      .replace(/\b[a-z]+(?:_[a-z]+)+\b/g,key => Object.hasOwn(labels,key) ? labels[key] : key);
  }
  const isEthnicity = value => /^[\u4e00-\u9fff]{1,8}族$/.test(String(value || '').trim());
  return {labels,options,note,isEthnicity};
})();
