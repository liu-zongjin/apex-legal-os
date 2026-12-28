// Both guides show the same WorkBuddy captures. Only WorkBuddy knows its live switch state.
(() => {
  function diagram() {
    const figure = document.createElement('figure');
    figure.className = 'wb-connector-map';
    const page = '/static/workbuddy-guide/mac-5.13-connectors.png';
    const service = '/static/workbuddy-guide/mac-5.13-service.png';
    figure.innerHTML = `
      <ol class="wb-map-path" role="list">
        <li><b>1</b>左栏点「专家·技能·连接器」</li>
        <li><b>2</b>在页面顶部选「连接器」</li>
        <li><b>3</b>点右上角「自定义连接器」</li>
      </ol>
      <div class="wb-map-window">
        <img src="${page}" alt="WorkBuddy 连接器页。顶部的「连接器」在「技能」右边，「自定义连接器」在搜索框右边。" width="2498" height="538" loading="lazy">
        <i class="wb-map-side" aria-hidden="true"><b>1</b></i>
        <i class="wb-map-tab" aria-hidden="true"><b>2</b></i>
        <i class="wb-map-custom" aria-hidden="true"><b>3</b></i>
      </div>
      <div class="wb-map-mcp">
        <ol start="4" role="list">
          <li><b>4</b><strong>在弹窗里搜索 <span>stella-local</span></strong>
            <small>在「MCP 服务管理」的「搜索 MCP」框输入名称。上一页的「搜索连接器」可以跳过。</small></li>
          <li><b>5</b><strong>打开这一行最右侧的开关</strong>
            <small>开关已经是绿色就不用再点。若出现信任提示，核对来源后再允许。</small></li>
        </ol>
        <div class="wb-map-window">
          <div class="wb-map-search">
            <img src="/static/workbuddy-guide/mac-5.13-manager.png" alt="MCP 服务管理弹窗，标题下方是「搜索 MCP」输入框。" width="1276" height="342" loading="lazy">
            <i aria-hidden="true"><b>4</b></i>
          </div>
          <div class="wb-map-service">
            <img src="${service}" alt="我的 MCP 中的 stella-local，名称下方显示工具已启用，右侧开关为绿色。" width="1200" height="112" loading="lazy">
            <i aria-hidden="true"><b>5</b></i>
          </div>
        </div>
      </div>
      <figcaption>WorkBuddy 5.13.2 · Mac 实机截图，开关状态以你的 WorkBuddy 为准。</figcaption>`;
    figure.style.setProperty('--wb-map-page', `url("${page}")`);
    figure.style.setProperty('--wb-map-service', `url("${service}")`);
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
      ? '本机已配置。请切到 WorkBuddy 桌面版，按图确认开关，再发送测试指令。'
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
