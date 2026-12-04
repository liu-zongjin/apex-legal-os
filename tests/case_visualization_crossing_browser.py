"""Check an anonymous version of the reported crossing in rendered and exported SVG."""
import argparse
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check(executable=None):
    with sync_playwright() as playwright:
        options = {'executable_path': executable} if executable else {}
        browser = playwright.chromium.launch(**options)
        try:
            page = browser.new_page()
            page.set_content('<main></main>')
            page.add_script_tag(path=str(ROOT / 'frontend/case-visualization-renderer.js'))
            result = page.evaluate(r'''() => {
              const diagram = {title:'匿名关系图',layout:'network',nodes:[
                {id:'buyer',type:'subject',label:'买方',x:80,y:180},
                {id:'seller',type:'subject',label:'卖方',x:840,y:180},
                {id:'asset',type:'object',label:'涉案标的',x:460,y:380},
                {id:'claimant',type:'subject',label:'申请方',x:840,y:380},
                {id:'order',type:'outcome',label:'执行结果',x:80,y:580},
                {id:'request',type:'issue',label:'保全请求',x:460,y:580},
              ],edges:[
                {id:'sale',from:'buyer',to:'seller',label:'签订合同'},
                {id:'sale2',from:'buyer',to:'seller',label:'主张签订认购书',status:'claimed'},
                {id:'ownership',from:'buyer',to:'asset',label:'主张排除执行',status:'claimed'},
                {id:'builder',from:'claimant',to:'seller',label:'建设合同纠纷'},
                {id:'freeze',from:'claimant',to:'asset',label:'申请查封'},
                {id:'order-asset',from:'order',to:'asset',label:'中止执行'},
                {id:'request-asset',from:'request',to:'asset',label:'请求继续保全查封'},
                {id:'claim-order',from:'claimant',to:'order',label:'主张程序违法',status:'claimed'},
                {id:'claim-request',from:'claimant',to:'request',label:'提出请求'},
              ]};
              const r = window.StellaCaseVisualizationRenderer;
              const output = r.render(diagram,{presentation:'connections'});
              document.querySelector('main').replaceChildren(output.svg);
              const points = d => [...(d || '').matchAll(/[ML]\s+([-+\d.eE]+)\s+([-+\d.eE]+)/g)]
                .map(([,x,y]) => ({x:+x,y:+y}));
              const paths = diagram.edges.map(edge => ({edge, path:output.svg.querySelector(
                `[data-diagram-kind="edge"][data-diagram-id="${edge.id}"] path[fill="none"][stroke]:not([stroke="transparent"]):not([data-diagram-outline])`)}));
              const cross = (p,q,r) => (q.x-p.x)*(r.y-p.y)-(q.y-p.y)*(r.x-p.x);
              const between = (a,b,v) => v >= Math.min(a,b)-.01 && v <= Math.max(a,b)+.01;
              const on = (a,b,p) => Math.abs(cross(a,b,p)) < .01 && between(a.x,b.x,p.x) && between(a.y,b.y,p.y);
              function intersects(a,b,c,d) {
                const x = cross(a,b,c), y = cross(a,b,d), z = cross(c,d,a), w = cross(c,d,b);
                return (x*y < -.01 && z*w < -.01) || on(a,b,c) || on(a,b,d) || on(c,d,a) || on(c,d,b);
              }
              const intersectionCases = [
                [{x:0,y:0},{x:20,y:0},{x:10,y:0},{x:10,y:10}], // T junction at endpoint
                [{x:0,y:0},{x:20,y:0},{x:10,y:-10},{x:10,y:0}], // elbow touching another line
                [{x:0,y:0},{x:20,y:0},{x:18,y:0},{x:22,y:0}], // short collinear overlap
              ].every(points => intersects(...points));
              const collisions = [];
              for (let i=0;i<paths.length;i++) for (let j=i+1;j<paths.length;j++) {
                const a=paths[i], b=paths[j], ap=points(a.path?.getAttribute('d')), bp=points(b.path?.getAttribute('d'));
                for (let x=1;x<ap.length;x++) for (let y=1;y<bp.length;y++) {
                  if (intersects(ap[x-1],ap[x],bp[y-1],bp[y])) collisions.push(`${a.edge.id}:${b.edge.id}`);
                }
              }
              const markup = r.serialize(diagram,{presentation:'connections'});
              const exported = new DOMParser().parseFromString(markup,'image/svg+xml');
              const exportedPaths = new Set([...exported.querySelectorAll('path[fill="none"][stroke]')].map(path => path.getAttribute('d')));
              return {collisions, intersectionCases, keyPaths:['request-asset','claim-order'].every(id => paths.find(item => item.edge.id===id).path),
                exportedPathsMatch:paths.filter(item => item.path).every(item => exportedPaths.has(item.path.getAttribute('d'))),
                labelsPresent:diagram.edges.every(edge => output.svg.textContent.replace(/\s+/g,'').includes(edge.label) &&
                  exported.documentElement.textContent.replace(/\s+/g,'').includes(edge.label))};
            }''')
            assert result['keyPaths'], result
            assert result['intersectionCases'], result
            assert not result['collisions'], result
            assert result['exportedPathsMatch'] and result['labelsPresent'], result
        finally:
            browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--executable')
    args = parser.parse_args()
    check(args.executable)
