// Extend the same validated transaction as width, alignment and row heights.
// Only the private tableLayout symbol can request extra properties.
const path=require('node:path');
exports.writer=function(src){
  const anchor='let x=new Map,g=new Map;if(t.columnWidthsTwips)';
  if(src.split(anchor).length!==2)throw Error('Check the DOCX floating table writer integration.');
  const file=name=>JSON.stringify(path.join(__dirname,name));
  return 'import {tableLayout as stellaLayout} from '+file('table-layout.js')+';\n'+
    'import {writeTablePosition} from '+file('table-position.js')+';\n'+
    src.replace(anchor,'if(t[stellaLayout]?.placement)p=writeTablePosition(p,t[stellaLayout].placement,'+
      '{child:j,make:u,merge:m,put:f,ns:b});'+anchor);
};
