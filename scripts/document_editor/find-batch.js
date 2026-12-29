// A private, non-serializable request. The public query is empty, so losing
// the restriction during dispatch cannot turn it into a document-wide edit.
export const confirmedFind=Symbol('Stella confirmed matches');

// Keep only engine-produced matches, in engine order, and require every
// confirmed address to still exist. A truncated result can prove a subset,
// never the absence of further matches.
export function confirmedSubset(found,hits){
  const matches=[];
  for(const actual of found.matches){
    const expected=hits[matches.length];
    if(!expected)break;
    if(actual.blockId===expected.blockId&&actual.start===expected.start&&
       actual.length===expected.length&&actual.text===expected.text)matches.push(actual);
  }
  return matches.length&&matches.length===hits.length?{matches,truncated:false}:null;
}
