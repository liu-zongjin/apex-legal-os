// Compile the ordered frontend sources into the existing browser assets.
const fs = require('fs');
const { createHash } = require('crypto');
const path = require('path');
const acorn = require('acorn');
const terser = require('terser');
const postcss = require('postcss');
const cssnano = require('cssnano');
const root = path.resolve(__dirname, '..');
const sourceBundles = require('../frontend/source-bundles.json');

// These entry points keep their classic-script wrappers while their bodies load on demand.
const lazyFunctionNames = new Set([
  'loadAskSearchUsage',
  'loadAskSearchProviders',
  'toggleAskSearchMenu',
  'selectAskSearchProvider',
  'openAskCapabilityMap',
  'loadActiveAskStrategy',
  'saveAskStrategy',
  'simulateAskStrategy',
  'runAskStrategyForReal',
  'loadAskStrategyVersions',
  'restoreAskStrategyVersion',
  'refreshAskMcpRoutingSources',
  'refreshAskYuandianBalance',
  'loadAskSkillList',
  'toggleAskSkillMenu',
  'refreshAskQuarkFolderScopes',
  'searchAskQuarkScopeItems',
  'loadAskQuarkScopeBrowse',
  'locateAskQuarkScopeFolder',
  'saveAskQuarkScopes',
  'loadCaseSearchSourceDefault',
  'setCaseSearchSourceDefault',
  'ensureAskHistoryLoaded',
  'deleteAskHistoryEntry',
  'createNewAskConversation',
  'handleAskLocalFiles',
  'openAskCaseFilePicker',
  'renderAskCaseChoices',
  'selectAskCaseForFiles',
  'loadAskTreeChildren',
  'toggleAskTreeFolder',
  'locateAskTreeFolder',
  'confirmAskCaseFiles',
  'pushAskRecord',
  'deleteAskRecord',
  'clearAskHistory',
  'setCaseAiFocus',
  'openCaseAiWorkModal',
  'confirmCaseAiWork',
  'openAskCaseCitationPreview',
  'openWikiCasePreview',
  'selectCaseHubQuestion',
  'loadAskWordCustomLayouts',
  'openAskWordExportModal',
  'openResearchWordExportModal',
  'exportAskAnswer',
  'clearAllAskHistory',
  'copyAskAnswer',
  'openAskCaseLinkModal',
  'openAskHistoryCasePicker',
  'showAskCaseLinkPicker',
  'loadAskCaseLinkCases',
  'saveAskHistoryCase',
  'saveAskCaseLink',
  'appendAskMessage',
  'stopAskTask',
  'recoverPendingAskTask',
  'loadAskModelCatalog',
  'refreshAskAccountBalance',
  'toggleAskPresetMenu',
  'saveAskPreset',
  'applyAskPreset',
  'deleteAskPreset',
  'initAskModelSelect',
  'sendAskQuestion',
  'waitForRestartedServer',
]);

function readText(file) {
  return fs.readFileSync(path.join(root, file), 'utf8').replace(/\r\n/g, '\n');
}

function readSourceBundle(name) {
  return sourceBundles[name].map(file => readText(`frontend/${file}`)).join('');
}

// A native reload may fetch a bumped shell version before its bundles are built.
// Publish the actual revisions in both entry points after writing the bundles.
function caseAssetRevisions(outputs) {
  const page = 'frontend/case-manager.html';
  const worker = 'frontend/case-manager-sw.js';
  let html = readText(page);
  let script = readText(worker);
  for (const name of ['case-manager.js', 'case-manager.css', 'case-intake.js']) {
    const file = `frontend/${name}`;
    const rev = createHash('sha256').update(outputs[file] ?? readText(file)).digest('hex').slice(0, 16);
    const url = new RegExp(`(/static/${name.replace('.', '\\.')}\\?v=[\\w.-]+)(?:&(?:amp;)?rev=[\\w-]+)?(?=["'])`, 'g');
    if (html.match(url)?.length !== 1 || script.match(url)?.length !== 1) {
      throw new Error(`Expected one versioned reference to ${name} in the case page and offline worker`);
    }
    html = html.replace(url, `$1&amp;rev=${rev}`);
    script = script.replace(url, `$1&rev=${rev}`);
  }
  return { [page]: html, [worker]: script };
}

function updateOutputs(outputs, check) {
  const stale = Object.entries(outputs).filter(([file, expected]) => {
    try {
      return readText(file) !== expected;
    } catch (error) {
      if (error.code === 'ENOENT') return true;
      throw error;
    }
  });
  if (check && stale.length) {
    throw new Error(`Run npm run build:frontend to refresh ${stale.map(([file]) => file).join(', ')}`);
  }
  // The runtime source monitor uses file modification times.
  for (const [file, content] of stale) {
    fs.writeFileSync(path.join(root, file), content);
  }
}

async function build(check) {
  // Assemble one classic script so global bindings, hoisting, and listener order stay intact.
  const source = readSourceBundle('app.js');
  const caseManager = readSourceBundle('case-manager.js');
  const tree = acorn.parse(source,{ecmaVersion:'latest'});
  const functions = tree.body.filter(node => node.type === 'FunctionDeclaration' && lazyFunctionNames.has(node.id.name));
  const found = new Set(functions.map(node => node.id.name));
  const missing = [...lazyFunctionNames].filter(name => !found.has(name));
  if (missing.length) throw new Error(`Missing lazy declarations: ${missing.join(', ')}`);
  if (functions.length !== found.size || functions.some(node => !node.async)) {
    throw new Error('Each lazy declaration must be one top-level async function');
  }
  const chunk = ['window.StellaAsyncFeatures = window.StellaAsyncFeatures || {};'];
  let core=source;
  for(const node of [...functions].reverse()) {
    const name=node.id.name;
    chunk.push(`window.StellaAsyncFeatures[${JSON.stringify(name)}]=(${source.slice(node.start,node.end)});`);
    core=core.slice(0,node.start)+`async function ${name}(...args){await window.StellaFeatures.loadAI();return window.StellaAsyncFeatures[${JSON.stringify(name)}].apply(this,args);}`+core.slice(node.end);
  }
  // Classic-script globals are shared with inline handlers and independently loaded pages.
  const options={compress:false,mangle:{toplevel:false,keep_fnames:true,keep_classnames:true},format:{comments:false}};
  const output = await terser.minify(core,options);
  const lazy = await terser.minify(chunk.join('\n'),options);
  const generatedJs = '// Generated by npm run build:frontend from frontend/source-bundles.json.\n';
  const css = readSourceBundle('style.css');
  const generatedCss = '/* Generated by npm run build:frontend from frontend/source-bundles.json. */\n';
  // Generate record typography from the knowledge article/editor source rules.
  // Keep one typography implementation while isolating case-modal geometry.
  const typography=postcss.root();
  const rootProperties=/^(?:font(?:-.+)?|line-height|letter-spacing|color|white-space|text-indent|text-align|word-break|overflow-wrap)$/;
  function typographyNodes(container, output) {
    for(const node of container.nodes || []) {
      if(node.type==='atrule' && node.nodes) {
        const copy=node.clone({nodes:[]});typographyNodes(node,copy);
        if(copy.nodes.length)output.append(copy);
      } else if(node.type==='rule') {
        const selectors=node.selectors.filter(selector=>/\.tab-article-body-text\b|\.body-editor(?=[.#:\s>]|$)/.test(selector));
        for(const selector of selectors) {
          const mapped=selector.replace(/\.body-editor-page(?:\.continuous-mode|:not\(\.continuous-mode\))?/g,'.case-record-content')
            .replace(/\.body-editor-modal/g,'.case-record-content')
            .replace(/\.tab-article-body-text/g,'.case-record-preview')
            .replace(/\.body-editor(?=[.#:\s>]|$)/g,'.case-record-preview');
          const rule=node.clone({selector:mapped});
          if(/\.case-record-preview(?:\.case-record-preview)?$/.test(mapped))
            rule.walkDecls(decl=>{if(!rootProperties.test(decl.prop))decl.remove();});
          if(rule.nodes.length)output.append(rule);
        }
      }
    }
  }
  typographyNodes(postcss.parse(css),typography);
  const optimized=await postcss([cssnano({preset:['default',{normalizeUrl:false,discardUnused:false}]})]).process(css,{from:undefined});
  const sizes={source:Buffer.byteLength(source),bootstrap:Buffer.byteLength(output.code),lazy:Buffer.byteLength(lazy.code),lazyFunctions:functions.length,cssSource:Buffer.byteLength(css),css:Buffer.byteLength(optimized.css)};
  const outputs = {
    'frontend/app.js': generatedJs + source,
    'frontend/case-manager.js': generatedJs + caseManager,
    'frontend/app-bootstrap.js': output.code + '\n',
    'frontend/app-ai-lazy.js': lazy.code + '\n',
    'frontend/style.css': generatedCss + css,
    'frontend/case-manager.css': generatedCss + readSourceBundle('case-manager.css'),
    'frontend/apex-record-typography.css': '/* Generated from canonical knowledge article/editor rules. */\n' + typography.toString() + '\n',
    'frontend/style.min.css': optimized.css + '\n',
    'docs/architecture/frontend-build.json': JSON.stringify(sizes, null, 2) + '\n',
  };
  updateOutputs({ ...outputs, ...caseAssetRevisions(outputs) }, check);
  console.log(JSON.stringify(sizes));
}
build(process.argv.includes('--check')).catch(e=>{console.error(e);process.exit(1)});
