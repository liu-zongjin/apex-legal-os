// The welcome lesson and the guide share a static diagram. Its switch is an
// illustration only. Stella cannot inspect trust or activation in WorkBuddy.
(() => {
  function diagram() {
    const figure = document.createElement('figure');
    figure.className = 'wb-connector-map';
    figure.innerHTML = `
      <figcaption><img src="/static/workbuddy-brand.png" width="22" height="22" alt="">
        <strong>WorkBuddy 桌面版</strong><span>操作示意</span></figcaption>
      <div class="wb-map-body">
        <div class="wb-map-sidebar">
          <strong class="wb-map-step"><b>1</b>左侧栏</strong>
          <span>专家·技能·连接器</span>
          <strong class="wb-map-selection">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 15 6-6m-5-3 2-2a5.66 5.66 0 0 1 8 8l-2 2m-4 4-2 2a5.66 5.66 0 0 1-8-8l2-2"/></svg>
            连接器
          </strong>
        </div>
        <div class="wb-map-main">
          <div class="wb-map-header">
            <strong class="wb-map-step"><b>2</b>右上角</strong>
            <strong class="wb-map-selection">自定义连接器</strong>
          </div>
          <strong class="wb-map-step"><b>3</b>MCP 服务管理</strong>
          <div class="wb-map-connector">
            <strong>stella-local</strong>
            <span>开启</span><i aria-hidden="true"></i>
          </div>
          <span>核对名称，打开这一行右侧的开关。如有信任提示，确认来源后再允许。</span>
        </div>
      </div>`;
    return figure;
  }

  const guide = document.querySelector('.workbuddy-guide');
  function update(data) {
    const registered = data.registered ?? data.enabled;
    const ready = data.enabled && registered;
    const tips = {
      unavailable:'在这台电脑上安装并登录 WorkBuddy，再到「连接管理」点「重新检查」。',
      conflict:'WorkBuddy 已连接另一套 Stella。请先核对并解除原连接，再到「连接管理」重新检查。',
      invalid:'本机配置无法自动合并。请到「连接管理」按提示手动添加 stella-local。',
    };
    guide.querySelector('#wb-guide-status').textContent = ready
      ? '本机已配置。首次使用还需在 WorkBuddy 确认开关和信任提示。'
      : registered ? '本机已有连接配置。请到「连接管理」点「重新选择权限」恢复授权。'
      : tips[data.connection_state] || (data.enabled
        ? '当前权限已保存。到「连接管理」点「重新连接」，再到 WorkBuddy 核对开关。'
        : '登录电脑上的 WorkBuddy，再到「连接管理」点「连接 WorkBuddy」。');
    guide.querySelector('#wb-guide-open').hidden = !ready;
    guide.querySelector('#wb-guide-connect').hidden = ready;
  }
  if (guide) {
    guide.querySelector('#wb-guide-map').append(diagram());
    guide.querySelector('#wb-guide-open').onclick = () => document.getElementById('workbuddy-open-app').click();
  }
  window.StellaWorkBuddyGuide = { diagram, update };
})();
