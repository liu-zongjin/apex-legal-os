// Keep the existing form values and option IDs as the single source of truth.
// Event delegation covers new party cards and changing official material slots.
(() => {
  'use strict';
  const settings = document.querySelector('[data-settings-choices]');
  const selector = settings ? '[data-settings-choices] select:not([multiple])' : '.filing-workspace select:not([multiple]), #certificateModal select:not([multiple])';
  let menu;

  function close(restoreFocus = false) {
    if (!menu) return;
    const {field, panel} = menu;
    menu = null;
    panel.remove();
    field.removeAttribute('aria-controls');
    field.removeAttribute('aria-expanded');
    if (restoreFocus && field.isConnected) field.focus({preventScroll: true});
  }

  function open(field) {
    if (menu?.field === field) return close(true);
    close();
    const panel = document.createElement('div');
    panel.className = settings ? 'settings-choices' : 'filing-choices';
    const list = document.createElement('div');
    list.id = settings ? 'settings-options' : 'filingOptions';
    list.tabIndex = -1;
    list.setAttribute('role', 'listbox');
    const label = field.getAttribute('aria-label') || (settings && (field.title || field.labels?.[0]?.querySelector('span')?.textContent))
      || field.closest('label')?.firstChild?.textContent?.trim() || '请选择';
    list.setAttribute('aria-label', label);
    const options = Array.from(field.options).filter(option => !option.hidden && !option.disabled);
    const search = options.length > 10 ? document.createElement('input') : null;
    if (search) {
      search.type = 'search';
      search.placeholder = '搜索选项';
      search.setAttribute('aria-label', '搜索' + label);
      search.setAttribute('role', 'combobox');
      search.setAttribute('aria-controls', list.id);
      search.setAttribute('aria-expanded', 'true');
      panel.append(search);
    }
    panel.append(list);
    (field.closest('#settings-modal-overlay') || document.body).append(panel);
    field.setAttribute('aria-expanded', 'true');
    field.setAttribute('aria-controls', list.id);
    const box = field.getBoundingClientRect();
    menu = {field, panel, box};
    const above = box.top > innerHeight - box.bottom && innerHeight - box.bottom < 280;
    const width = Math.min(innerWidth - 24, Math.max(box.width, settings && search ? 320 : 220));
    panel.style.width = width + 'px';
    panel.style.left = Math.max(12, Math.min(box.left, innerWidth - width - 12)) + 'px';
    panel.style[above ? 'bottom' : 'top'] = (above ? innerHeight - box.top : box.bottom) + 5 + 'px';
    panel.style.maxHeight = Math.min(324, (above ? box.top : innerHeight - box.bottom) - 16) + 'px';

    let visible, index;
    const keyboard = search || list;
    function highlight(next) {
      list.children[index]?.classList.remove('highlight');
      if (!visible.length) return keyboard.removeAttribute('aria-activedescendant');
      index = Math.max(0, Math.min(next, visible.length - 1));
      const row = list.children[index];
      row.classList.add('highlight');
      keyboard.setAttribute('aria-activedescendant', row.id);
      row.scrollIntoView({block: 'nearest'});
    }
    function render() {
      const query = search?.value.trim().toLowerCase() || '';
      visible = options.filter(option => option.label.toLowerCase().includes(query));
      list.replaceChildren();
      visible.forEach((option, i) => {
        const row = document.createElement('div');
        row.id = settings ? 'settings-option-' + i : 'filingOption' + i;
        if (settings && option.parentElement.tagName === 'OPTGROUP') {
          const group = document.createElement('small');
          group.textContent = option.parentElement.label;
          row.append(group);
        }
        row.append(option.label);
        row.setAttribute('role', 'option');
        row.setAttribute('aria-selected', String(option.selected));
        row.addEventListener('click', () => commit(option));
        list.append(row);
      });
      if (!visible.length) list.textContent = '没有匹配的选项';
      highlight(visible.findIndex(option => option.selected));
    }
    function commit(option) {
      if (!option || option.closest('select') !== field || field.disabled || !field.isConnected) return close();
      close(true);
      if (option.selected) return;
      field.selectedIndex = option.index;
      field.dispatchEvent(new Event('input', {bubbles: true}));
      field.dispatchEvent(new Event('change', {bubbles: true}));
    }
    search?.addEventListener('input', render);
    panel.addEventListener('keydown', event => {
      if (event.isComposing) return;
      if (event.key === 'Tab') return close(true);
      if (event.key === 'Escape') close(true);
      else if (event.key === 'ArrowDown') highlight(index + 1);
      else if (event.key === 'ArrowUp') highlight(index - 1);
      else if (!search && event.key === 'Home') highlight(0);
      else if (!search && event.key === 'End') highlight(visible.length - 1);
      else if (event.key === 'Enter' || (!search && event.key === ' ')) commit(visible[index]);
      else return;
      event.preventDefault();
      event.stopPropagation();
    });
    render();
    keyboard.focus({preventScroll: true});
  }
  function isTrigger(target) {
    return target.matches?.(selector) && !target.disabled && getComputedStyle(target).getPropertyValue(settings ? '--settings-options' : '--filing-options');
  }
  document.addEventListener('pointerdown', event => {
    if (menu && !menu.panel.contains(event.target) && event.target !== menu.field) close();
    if (event.button !== 0 || !isTrigger(event.target)) return;
    event.preventDefault();
    open(event.target);
  }, true);
  document.addEventListener('click', event => {
    if (!isTrigger(event.target)) return;
    event.preventDefault();
    if (event.detail === 0 && !menu) open(event.target);
  }, true);
  document.addEventListener('keydown', event => {
    if (!isTrigger(event.target) || event.metaKey || event.ctrlKey) return;
    if (!['ArrowUp', 'ArrowDown', ' ', 'Enter', 'Home', 'End', 'F4'].includes(event.key)) return;
    event.preventDefault();
    open(event.target);
  }, true);
  document.addEventListener('focusin', event => {
    if (menu && !menu.panel.contains(event.target) && event.target !== menu.field) close();
  });
  document.addEventListener('scroll', event => {
    if (!menu || menu.panel.contains(event.target)) return;
    // A queued scroll event can arrive after the field has already moved into view.
    if (settings) {
      const rect = menu.field.getBoundingClientRect();
      if (rect.top === menu.box.top && rect.left === menu.box.left) return;
    }
    close();
  }, true);
  window.addEventListener('resize', () => close());
  window.addEventListener('blur', () => close());
  document.addEventListener('filing-view-change', () => close());
  if (settings) settings.classList.add('settings-menus');
  else document.documentElement.classList.add('filing-menus');
})();
