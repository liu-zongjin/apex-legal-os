"""Exercise geometric boundary cases in the relationship routing collision check."""
import argparse
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check(executable=None):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(**({'executable_path': executable} if executable else {}))
        try:
            page = browser.new_page()
            page.set_content('<main></main>')
            source = (ROOT / 'frontend/case-visualization-renderer.js').read_text()
            entry = 'window.StellaCaseVisualizationRenderer = { render, serialize'
            assert entry in source
            source = source.replace(entry, 'window.StellaCaseVisualizationRenderer = { sharesConnector, render, serialize', 1)
            page.add_script_tag(content=source)
            result = page.evaluate(r'''() => {
              const check = window.StellaCaseVisualizationRenderer.sharesConnector;
              const from = {node:{id:'a'}}, to = {node:{id:'b'}}, lookup = new Map();
              const collide = (points,a,b) => check(points,[{a,b,endpoints:[]}],from,to,lookup);
              const p = (x,y) => ({x,y});
              return {
                proper:collide([p(0,0),p(100,0)],p(50,-20),p(50,20)),
                tee:collide([p(0,0),p(100,0)],p(50,0),p(50,20)),
                corner:collide([p(0,0),p(50,0),p(50,50)],p(50,0),p(100,0)),
                shortOverlap:collide([p(0,0),p(100,0)],p(97,0),p(104,0)),
                shortCross:collide([p(0,0),p(5,0)],p(3,-1),p(3,1)),
                zeroSegmentsIgnored:!collide([p(0,0),p(0,0),p(100,0)],p(200,0),p(200,0)),
                separate:!collide([p(0,0),p(100,0)],p(0,30),p(100,30)),
              };
            }''')
            failures = [name for name, passed in result.items() if not passed]
            assert not failures, ', '.join(failures)
        finally:
            browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--executable')
    check(parser.parse_args().executable)
