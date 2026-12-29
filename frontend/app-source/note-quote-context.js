// Work in the same compact UTF-16 coordinates as the reader. The widest
// surviving pair of contexts allows arbitrary insertions before the quote
// or a move of the entire passage, even when its neighbours repeat.
function noteQuoteReplaced(body,quote,prefix,suffix,start){
  if(!Number.isInteger(start)||start<prefix.length||(!prefix&&start!==0)||(!prefix&&!suffix))return false;
  if(body.startsWith(quote,start)&&body.startsWith(prefix,start-prefix.length)&&
      body.startsWith(suffix,start+quote.length))return false;
  // With both document ends in view, a quote absent from the captured
  // neighbours was unique. It may simply have moved to another paragraph.
  if(start===prefix.length&&suffix.length<64&&!prefix.includes(quote)&&!suffix.includes(quote))return false;
  const left=body.indexOf(prefix),right=body.lastIndexOf(suffix);
  if(left<0||right<left+prefix.length)return false;
  const hit=body.indexOf(quote,left+prefix.length);
  return hit<0||hit+quote.length>right;
}

// This classic reader script also ships in the separately bundled Word editor.
if (typeof module === 'object' && module.exports) module.exports = noteQuoteReplaced;
