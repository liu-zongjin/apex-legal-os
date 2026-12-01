(() => {
  const main = document.querySelector('main');
  if (!main) return;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'apex-settings-return';
  button.innerHTML = '<span aria-hidden="true">←</span> 返回设置';
  button.addEventListener('click', () => {
    if (window.parent !== window) window.parent.postMessage({type:'apex:return-extension-settings', version:1}, location.origin);
    else window.location.assign('/?settings=ai-extensions');
  });
  main.prepend(button);
})();
