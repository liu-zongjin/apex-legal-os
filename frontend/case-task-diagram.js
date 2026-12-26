// Feed authorized, typed results to the existing case visualization state.
(() => {
  'use strict';
  async function merge(caseId, originals, rows) {
    const records = window.StellaCaseTaskResults;
    if (!rows?.length) return {diagrams:originals};
    const batches = await Promise.all(rows.map(row=>records.read(row).catch(()=>null)));
    const incoming = batches.flatMap(batch=>(batch?.diagrams||[]).map(doc=>({
      ...doc,delivery:batch.delivery,requested:batch.requested
    })));
    const diagrams = records.merge(originals,incoming);
    const preferred = batches.find(batch=>batch?.requested) || batches.find(Boolean);
    const selected = preferred?.delivery.case_id===caseId ? preferred : null;
    return {diagrams,selected};
  }
  function apply(state,batch) {
    if (!batch || state.dirty.size) return;
    state.batchWarnings = batch.warnings || [];
    if (batch.recommendations) {
      state.recommendations = batch.recommendations;
      state.category = state.query = '';
      state.fullLibrary = false;
    }
    state.libraryAuthor = batch.diagrams.length ? '' : batch.generated_by;
    if (batch.requested || !state.active) {
      state.active = batch.diagrams[0]?.id || state.active;
      state.setup = !batch.diagrams.length;
    }
  }
  window.StellaCaseTaskDiagram = {merge,apply};
})();
