import React from 'react';
import {ContextMenuCopyFormatting,DocxEditor} from '@docx-editor.dev/react';

const Menu = DocxEditor.ContextMenu;

// The built-in menu handles vertical navigation. WebKit otherwise sends
// horizontal arrows back into the document while the menu stays open.
function attachMenuKeys(tools) {
  const menu = tools.closest('[role="menu"]');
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
  return () => menu.removeEventListener('keydown', navigate);
}

// Use the editor's own menu and command slots. They keep the selection,
// shortcuts, disabled states and undo history in sync with the Word toolbar.
function contextMenu(article) {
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
    {!article && <ContextMenuCopyFormatting shortcutKey="contextMenu.copyFormattingShortcut"/>}
    <Menu.Slot slotId="format.clear"/>
    {/* Article HTML cannot store Word comments or hard page breaks. */}
    {article && <Menu.Slot slotId="review.addComment" hidden/>}
    {article && <Menu.Slot slotId="insert.pageBreak" hidden/>}
    </>,
  };
}

export const articleContextMenu = contextMenu(true);
export const documentContextMenu = contextMenu(false);
