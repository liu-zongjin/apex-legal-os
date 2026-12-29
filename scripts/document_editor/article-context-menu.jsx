import React from 'react';
import {ContextMenuCopyFormatting,DocxEditor} from '@docx-editor.dev/react';
import {Icon} from './ribbon-icons.jsx';

import {fitLabels} from './table-layout.js';

import './table-menu.css';

const Menu = DocxEditor.ContextMenu;

// Keep the panel in the menu's DOM tree for keyboard navigation and outside
// clicks. A fixed descendant of the scrolling popover gets clipped in WebKit.
// Give the panel its own top-layer box only while the flyout is mounted.
function attachFlyout(content) {
  const panel = content.parentElement;
  const trigger = panel.previousElementSibling;
  const menu = trigger.closest('[role="menu"]');
  if (panel.showPopover && !panel.hasAttribute('popover')) {
    panel.setAttribute('popover', 'manual');
    panel.showPopover();
  }
  function place() {
    const bounds = menu.getBoundingClientRect();
    const anchor = trigger.getBoundingClientRect();
    const width = panel.offsetWidth, height = panel.offsetHeight;
    const rightRoom = innerWidth - anchor.right - 6;
    const opensLeft = rightRoom < width && anchor.left - 6 > rightRoom;
    // Overlap the trigger slightly so a pointer crossing the join stays
    // inside the submenu, even with fractional pixel widths or a scrollbar.
    const x = opensLeft ? anchor.left - width + 2 : anchor.right - 2;
    const y = anchor.top - 5;
    panel.style.setProperty('--flyout-x', Math.max(6, Math.min(x, innerWidth - width - 6)) + 'px');
    panel.style.setProperty('--flyout-y', Math.max(bounds.top, Math.min(y, bounds.bottom - height)) + 'px');
    panel.toggleAttribute('data-offscreen', anchor.bottom <= bounds.top || anchor.top >= bounds.bottom);
    trigger.toggleAttribute('data-opens-left', opensLeft);
  }
  place();
  const resize = new ResizeObserver(place);
  resize.observe(menu);
  resize.observe(panel);
  menu.addEventListener('scroll', place, {passive:true});
  return () => {
    resize.disconnect();
    menu.removeEventListener('scroll', place);
    trigger.removeAttribute('data-opens-left');
  };
}

function TableSubmenu({label, paths, children}) {
  return <Menu.Submenu label={label} paths={paths} className="wr-table-submenu">
    <div role="none" ref={attachFlyout}>{children}</div>
  </Menu.Submenu>;
}

function TableActions({actions}){
  const table=actions.current?.table();
  if(!table)return null;
  return <>
    <TableSubmenu label="插入" paths={['M440-760h80v240h240v80H520v240h-80v-240H200v-80h240z']}>
      <Menu.InsertRowAbove/><Menu.InsertRowBelow/>
      <Menu.Separator/>
      <Menu.InsertColumnLeft/><Menu.InsertColumnRight/>
    </TableSubmenu>
    <TableSubmenu label="自动调整" paths={['M100-800h60v640h-60zm700 0h60v640h-60zM190-480l150-150 42 42-78 78h352l-78-78 42-42 150 150-150 150-42-42 78-78H304l78 78-42 42z']}>
      {Object.entries(fitLabels).map(([mode,label])=>
        <Menu.Item key={mode} label={label} onSelect={()=>table.fit(mode)}/>)}
    </TableSubmenu>
    <Menu.Item label="全选表格" shortcut={/Mac/.test(navigator.platform)?'⌘A':'Ctrl+A'}
      icon={<Icon name="table" size={16}/>} onSelect={table.exec('selectTableRegion',{region:'table'})}/>
    <TableSubmenu label="选择与移动">
      <Menu.SelectCell/><Menu.SelectRow/><Menu.SelectColumn/>
      <Menu.Separator/>
      <Menu.MoveRowUp/><Menu.MoveRowDown/><Menu.MoveColumnLeft/><Menu.MoveColumnRight/>
    </TableSubmenu>
    <Menu.MergeCells/><Menu.SplitCell/>
    <TableSubmenu label="删除行列">
      <Menu.DeleteTableRow/><Menu.DeleteTableColumn/>
      <Menu.Separator/><Menu.DeleteTable/>
    </TableSubmenu>
    <Menu.Separator/>
    <TableSubmenu label="单元格对齐方式">
      <Menu.Slot slotId="alignment.left"/><Menu.Slot slotId="alignment.center"/>
      <Menu.Slot slotId="alignment.right"/><Menu.Slot slotId="alignment.justify"/>
      <Menu.Separator/><Menu.CellVerticalAlignment/>
    </TableSubmenu>
    <Menu.RepeatHeaderRow/>
    <Menu.Item label="表格定位…" icon={<Icon name="margin" size={16}/>} onSelect={()=>table.tableProperties('position')}/>
    <Menu.Item label="表格属性…" icon={<Icon name="table" size={16}/>} onSelect={()=>table.tableProperties()}/>
    <Menu.Item label="更多表格样式" icon={<Icon name="borders" size={16}/>} onSelect={table.tableDesign}/>
    <Menu.Separator/>
  </>;
}

// Override the original row in place so ordinary text keeps its normal
// command order and a table never offers two different Select All scopes.
function DocumentSelectAll({actions}) {
  return actions.current?.table() ? null : <Menu.SelectAll/>;
}
DocumentSelectAll.docxRow = Menu.SelectAll.docxRow;

// The built-in menu handles vertical navigation. WebKit otherwise sends
// horizontal arrows back into the document while the menu stays open.
function attachMenuKeys(tools) {
  const menu = tools.closest('[role="menu"]');
  // The engine positions against the iframe. The status bar and side panes
  // can cover part of that area. Clamp the menu to the actual paper viewport.
  const viewport = menu.closest('.docx-editor__scroll-container') || menu.closest('#mount');
  function fit() {
    const bounds = viewport.getBoundingClientRect();
    const top = Math.max(0, bounds.top) + 6;
    const bottom = Math.min(innerHeight, bounds.bottom) - 6;
    const left = Math.max(0, bounds.left) + 6;
    const right = Math.min(innerWidth, bounds.right) - 6;
    menu.style.setProperty('--context-room', Math.max(1, bottom - top) + 'px');
    menu.style.maxWidth = Math.max(1, right - left) + 'px';
    const x = parseFloat(menu.style.left);
    const y = parseFloat(menu.style.top);
    if (Number.isFinite(x)) menu.style.marginLeft = Math.max(left - x, Math.min(0, right - x - menu.offsetWidth)) + 'px';
    if (Number.isFinite(y)) menu.style.marginTop = Math.max(top - y, Math.min(0, bottom - y - menu.offsetHeight)) + 'px';
  }
  const resize = new ResizeObserver(fit);
  resize.observe(viewport);
  resize.observe(menu);
  const frame = requestAnimationFrame(fit);
  function navigate(event) {
    const {key, target} = event;
    if (event.isComposing || event.keyCode===229 || (key !== 'ArrowLeft' && key !== 'ArrowRight')) return;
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
      <TableActions actions={actions}/>
    </Menu.Start>
    <DocumentSelectAll actions={actions}/>
    <Menu.SelectSubmenu hidden/><Menu.RowsSubmenu hidden/>
    <Menu.ColumnsSubmenu hidden/><Menu.CellsSubmenu hidden/><Menu.DeleteTable hidden/>
    <ContextMenuCopyFormatting shortcutKey="contextMenu.copyFormattingShortcut"/>
    <Menu.Paragraph onSelect={()=>actions.current?.paragraph()}/>
    <Menu.Slot slotId="format.clear"/>
    <Menu.Separator/>
    <Menu.Item label="字体与字符间距…" shortcut={/Mac/.test(navigator.platform)?'⌘D':'Ctrl+D'} icon={<Icon name="font" size={16}/>} onSelect={()=>actions.current?.font()}/>
    <Menu.Item label="页面设置…" icon={<Icon name="margin" size={16}/>} onSelect={()=>actions.current?.pageSetup()}/>
    <Menu.Item label="新建批注" shortcut={/Mac/.test(navigator.platform)?'⇧⌘M':'Ctrl+Shift+M'} icon={<Icon name="comment" size={16}/>} onSelect={()=>actions.current?.comment()}/>
    {article && <Menu.Slot slotId="review.addComment" hidden/>}
    </>,
  };
}
