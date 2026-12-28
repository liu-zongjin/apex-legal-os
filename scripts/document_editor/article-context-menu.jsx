import React from 'react';
import {ContextMenuCopyFormatting,DocxEditor} from '@docx-editor.dev/react';
import {Icon} from './ribbon-icons.jsx';

const Menu = DocxEditor.ContextMenu;

// The built-in menu handles vertical navigation. WebKit otherwise sends
// horizontal arrows back into the document while the menu stays open.
function attachMenuKeys(tools) {
  const menu = tools.closest('[role="menu"]');
  // The engine positions against the iframe. Its bottom edge includes the
  // status bar, which paints above the editor. Keep its own anchor and move
  // only the part that would fall outside the document viewport.
  const viewport = menu.closest('.docx-editor__scroll-container') || menu.closest('#mount');
  function fit() {
    const bounds = viewport.getBoundingClientRect();
    const top = Math.max(0, bounds.top) + 6;
    const bottom = Math.min(innerHeight, bounds.bottom) - 6;
    menu.style.setProperty('--context-room', Math.max(1, bottom - top) + 'px');
    const y = parseFloat(menu.style.top);
    if (!Number.isFinite(y)) return;
    const shift = Math.max(top - y, Math.min(0, bottom - y - menu.offsetHeight));
    menu.style.marginTop = shift + 'px';
  }
  const resize = new ResizeObserver(fit);
  resize.observe(viewport);
  resize.observe(menu);
  const frame = requestAnimationFrame(fit);
  function navigate(event) {
    const {key, target} = event;
    if (event.isComposing || (key !== 'ArrowLeft' && key !== 'ArrowRight')) return;
    event.preventDefault();
    // Let the editor open and close its table submenus with these keys.
    if (target.closest('.docx-menubar__submenu')) return;
    event.stopPropagation();
    if (target !== menu && !tools.contains(target)) return;
    const items = [...tools.querySelectorAll('button:not(:disabled, [aria-disabled="true"])')];
    if (!items.length) return;
    const index = items.indexOf(target);
    const step = key === 'ArrowRight' ? 1 : -1;
    const start = index < 0 && step < 0 ? 0 : index;
    items[(start + step + items.length) % items.length].focus();
  }
  menu.addEventListener('keydown', navigate);
  return () => {
    cancelAnimationFrame(frame);
    resize.disconnect();
    menu.removeEventListener('keydown', navigate);
  };
}

// Use the editor's own menu and command slots. They keep the selection,
// shortcuts, disabled states and undo history in sync with the Word toolbar.
export function wordContextMenu(article, actions) {
  return {
    className: article ? 'article-context-menu' : 'word-context-menu',
    children: <>
    <Menu.Start>
      <div className="article-context-tools" ref={attachMenuKeys}>
        <div role="group" aria-label="文字格式">
          <Menu.Slot slotId="text.bold" labelKey="formattingBar.bold"/>
          <Menu.Slot slotId="text.italic" labelKey="formattingBar.italic"/>
          <Menu.Slot slotId="text.underline" labelKey="formattingBar.underline"/>
          <Menu.Slot slotId="text.strike"/>
        </div>
        <div role="group" aria-label="段落对齐">
          <Menu.Slot slotId="alignment.left"/>
          <Menu.Slot slotId="alignment.center"/>
          <Menu.Slot slotId="alignment.right"/>
          <Menu.Slot slotId="alignment.justify"/>
        </div>
      </div>
    </Menu.Start>
    <ContextMenuCopyFormatting shortcutKey="contextMenu.copyFormattingShortcut"/>
    <Menu.Slot slotId="format.clear"/>
    <Menu.Separator/>
    <Menu.Item label="字体与字符间距…" icon={<Icon name="font" size={16}/>} onSelect={()=>actions.current?.font()}/>
    <Menu.Item label="页面设置…" icon={<Icon name="margin" size={16}/>} onSelect={()=>actions.current?.pageSetup()}/>
    <Menu.Item label="新建批注" icon={<Icon name="comment" size={16}/>} onSelect={()=>actions.current?.comment()}/>
    {article && <Menu.Slot slotId="review.addComment" hidden/>}
    </>,
  };
}
