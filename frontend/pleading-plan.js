// A plan lives in the task tab only. The editor and accepted sections share one text.
window.StellaPleadingPlan = function({node,button,api,prefill,getCurrent,onDraftStarted}) {
  const edits = new Map();
  function sections(parts) {
    return parts.map((part,i)=>{
      const content=i===parts.length-1 ? part : part.trimEnd();
      return {text:content,after:part.slice(content.length),included:true};
    });
  }
  function join(rows) {
    const included=rows.filter(r=>r.included);
    return included.map((r,i)=>r.text+(i+1<included.length?r.after:'')).join('');
  }
  function replaceFull(draft,next) {
    // A local edit can be mapped back to one accepted section. A structural
    // change freezes the earlier rows for comparison until the user re-splits.
    const before=draft.full;
    draft.full=next;
    if(next===join(draft.rows)) {draft.detached=false;return;}
    if(draft.detached) return;
    let start=0,a=before.length,b=next.length;
    while(start<a && start<b && before[start]===next[start]) ++start;
    while(a>start && b>start && before[a-1]===next[b-1]) {--a;--b;}
    let offset=0;
    for(const row of draft.rows) {
      if(!row.included) continue;
      const end=offset+row.text.length;
      if(start>=offset && a<=end) {
        const updated=next.slice(offset,end+b-a);
        if(updated.trim() && updated.split(/\n\s*\n/).length===row.text.split(/\n\s*\n/).length) {
          row.text=updated;row.analysis=null;
          return;
        }
        break;
      }
      offset=end+row.after.length;
    }
    draft.detached=true;
  }
  return function review(panel,info,task) {
    const key=info.review_key;
    if(window.StellaWorkBuddy?.harness?.readOnly()) {
      panel.append(node('strong','起草方案 · 只读'),node('p',info.plan));return;
    }
    let d=edits.get(key);
    if(!d) {
      const full=info.plan.replace(/\r\n?/g,'\n');
      const parts=full.split(/\n\n(?=争点　)/);
      const rows=sections(parts.length<=80 ? parts.map((s,i)=>i+1===parts.length?s:s+'\n\n') : [full]);
      d={full,rows,view:'rows',revision:0,serial:0,edit:-1};
      edits.set(key,d);
      if(edits.size>16) edits.delete(edits.keys().next().value);
    }
    const live=task.state==='done' && !!task.id && !task.archived && task.remaining>0;
    const active=()=>panel.isConnected && getCurrent().agentKey==='harness' &&
      !window.StellaWorkBuddy?.harness?.readOnly() && edits.get(key)===d;
    const box=(cls,...children)=>{
      const el=node('div','','pl-'+cls);
      el.append(...children);return el;
    };
    const status=node('small','','pl-review-status'), body=box('review-body'), proposal=box('proposal');
    status.setAttribute('role','status');
    const header=box('row',node('strong','审阅起草方案'));
    const count=node('small');
    const tabs=box('choices');
    const latest=button('全文编辑',()=>view('full'));
    const points=button('逐项审阅',()=>view('rows'));
    tabs.append(points,latest);
    header.append(count,tabs);
    const footer=box('row');
    const split=button('一键重新拆分',resplit);
    const cancel=button('取消拆分',()=>{
      ++d.serial;d.pending=false;d.refresh=null;
      d.notice='已取消采用本次结果，保留现有方案。已发出的请求可能仍会计费。';update();
    },'wb-link');
    const confirm=button(live?'确认方案并起草':'带入最新全文并重新选材',submit,'btn-primary');
    const restart=button('带入全文重新选材',newDraft,'wb-link');
    footer.append(split,cancel,restart,confirm);
    panel.classList.add('pl-review');
    panel.append(header,body,proposal,status,
      node('small','重新拆分仅将当前全文交给 DeepSeek Harness，不读取原件。建议采纳后再更新分项。'),
      footer);
    if(!live) panel.append(node('small','历史方案仅沿用文字。起草前请重新核对案件、选材及保存位置。'));
    function update() {
      count.textContent=d.detached?'以最新全文为准':'已采纳 '+d.rows.filter(r=>r.included).length+' / '+d.rows.length+' 项';
      points.textContent=d.detached?'原分项对照':'逐项审阅';
      points.setAttribute('aria-pressed',String(d.view==='rows'));
      latest.setAttribute('aria-pressed',String(d.view==='full'));
      const blank=!d.full.trim(),tooLong=d.full.length>120000;
      panel.inert=!!d.sending;
      split.hidden=!!(d.pending || d.proposal);
      cancel.hidden=!d.pending;
      restart.hidden=!d.reselect || !live;
      split.disabled=blank||tooLong;
      confirm.disabled=blank||tooLong||!!d.pending||!!d.proposal||!!task.running;
      status.textContent=blank?'请填写起草方案，或采纳至少一项。':tooLong?'方案超过 12 万字，请精简后再试。':
        d.sending?'正在核对材料及保存范围…':d.pending?'正在按当前全文整理争点和依据…':d.notice||
        (d.detached?'分项与全文已无法一一对应。可按最新全文起草，或重新拆分。':'');
    }
    function changed() {
      ++d.revision;
      d.notice='';
      if(d.proposal || d.pending) {
        ++d.serial;d.pending=false;d.refresh=null;d.proposal=null;
        proposal.replaceChildren();d.notice='全文已修改，上次拆分结果已过期，请按最新全文重新拆分。';
      }
      update();
    }
    function editable(value,label,fn) {
      const area=node('textarea','','pl-plan');
      area.setAttribute('aria-label',label);
      area.value=value;
      area.oninput=()=>{fn(area.value);changed();};
      return area;
    }
    function view(mode) {
      d.view=mode;
      body.replaceChildren();
      if(mode==='full') {
        body.append(editable(d.full,'起草方案全文',value=>replaceFull(d,value)));
      } else {
        if(d.detached) body.append(node('small','以下为修改前的分项，仅供对照。确认时采用最新全文。'));
        d.rows.forEach((row,i)=>{
          const title=node('strong','第 '+(i+1)+' 项'), bar=box('row',title);
          const card=box('point',bar);
          card.classList.toggle('pl-excluded',!row.included);
          if(!d.detached) {
            const take=button(row.included?'排除':'采纳',()=>{
              row.included=!row.included;d.edit=-1;d.full=join(d.rows);
              changed();view('rows');
              body.children[i].querySelector('button').focus({preventScroll:true});
            });
            take.setAttribute('aria-label',(row.included?'排除':'采纳')+'第 '+(i+1)+' 项');
            bar.append(take);
            if(row.included) {
              const edit=button(d.edit===i?'完成修改':'修改',()=>{
                d.edit=d.edit===i?-1:i;
                view('rows');
                const updated=body.children[i];
                (updated.querySelector('textarea')||updated.querySelector('button:last-child')).focus({preventScroll:true});
              },'wb-link');
              edit.setAttribute('aria-label',edit.textContent+'第 '+(i+1)+' 项');
              bar.append(edit);
            }
          }
          if(!row.included) bar.append(node('small','已排除'));
          if(row.analysis && d.edit!==i) {
            const a=row.analysis, hint=node('details','','pl-analysis');
            hint.append(node('summary','审阅提示 · '+a.issue),
              node('p','意见　'+a.opinion+'\n出处　'+a.source+'\n疑点　'+a.doubt),
              node('small','仅供对照，以下方原文为准。'));
            card.append(hint);
          }
          if(!d.detached && d.edit===i && row.included) {
            card.append(editable(row.text,'第 '+(i+1)+' 项方案',value=>{row.analysis=null;row.text=value;d.full=join(d.rows);}));
          } else card.append(node('p',row.text));
          body.append(card);
        });
      }
      update();
    }
    function preview() {
      proposal.replaceChildren();
      const suggested=d.proposal;
      if(!suggested) return;
      proposal.append(node('strong','拆分建议 · '+suggested.rows.length+' 项'),
        node('small','以下概括仅供核对，采纳后按原文分段，不会把概括写入全文或自动起草。'));
      for(const row of suggested.rows) {
        const part=node('details','','pl-point');
        part.append(node('summary',row.issue),node('p','意见　'+row.opinion+'\n出处　'+row.source+'\n疑点　'+row.doubt),
          node('small','对应原文'),node('p',row.text));
        proposal.append(part);
      }
      proposal.append(box('row',button('采纳拆分',()=>{
        if(!active() || d.proposal!==suggested || d.revision!==suggested.revision) return;
        d.rows=sections(suggested.rows.map(r=>r.text));
        d.rows.forEach((row,i)=>{row.analysis=suggested.rows[i];});
        d.detached=false;d.edit=-1;d.proposal=null;
        d.notice='已按最新全文重新拆分，原文已保留。请核对后确认起草。';
        preview();view('rows');points.focus();
      }),button('不采纳',()=>{
        d.proposal=null;d.notice='已保留全文和原分项。';preview();update();split.focus();
      },'wb-link')));
    }
    // Background refreshes can replace the card while a request is in flight.
    // Only keep a callback to the latest mounted view during that request.
    function watch() {
      d.refresh=()=>{if(active()) {preview();update();}};
    }
    async function resplit() {
      if(!active() || d.pending || d.sending || d.proposal || !d.full.trim()) return;
      const serial=++d.serial, revision=d.revision, plan=d.full;
      d.pending=true;d.notice='';watch();update();
      try {
        const result=await api('pleading-resplit',{plan, review_key:key});
        if(d.serial!==serial || d.revision!==revision) return;
        if(!result.points?.length || result.points.map(row=>row.text).join('')!==plan)
          throw new Error('拆分结果未能对应原文，已保留手改方案。');
        d.proposal={rows:result.points,revision};
      } catch(e) {
        if(d.serial===serial) d.notice=e.message;
      } finally {
        if(serial===d.serial) {
          d.pending=false;
          d.refresh?.();d.refresh=null;
        }
      }
    }
    function newDraft() {
      if(!active() || !d.full.trim()) return;
      // Do not borrow the old prompt, files, directory selection or permissions.
      prefill({kind:'case_workflow',workflow:'pleadings',text:d.full,savedInstruction:true,
        caseId:task.case_id||task.case?.case_id,caseTitle:task.case?.title,paths:[],scope:null,resume:{linking:true}});
    }
    async function submit() {
      if(!active() || d.sending || confirm.disabled) return;
      if(!live) return newDraft();
      d.sending=true;watch();update();
      try {
        const result=await api('pleading-confirm',{id:task.id,plan:d.full,review_key:key});
        if(active()) onDraftStarted(result);
        edits.delete(key);
      } catch(e) {
        d.notice=e.message;d.reselect=true;
      } finally {
        d.sending=false;
        d.refresh?.();d.refresh=null;
      }
    }
    if(d.pending || d.sending) watch();
    view(d.view);preview();
  };
};
