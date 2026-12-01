(() => {
  const main = document.querySelector('main');
  const heading = main?.querySelector('h1');
  if (!heading) return;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'apex-settings-return';
  button.innerHTML = '<span aria-hidden="true">←</span> 返回设置';
  button.addEventListener('click', () => {
    if (window.parent !== window) window.parent.postMessage({type:'apex:return-extension-settings', version:1}, location.origin);
    else window.location.assign('/?settings=ai-extensions');
  });
  const titleRow = document.createElement('div');
  titleRow.className = 'apex-settings-title-row';
  heading.before(titleRow);
  titleRow.append(heading, button);
})();
