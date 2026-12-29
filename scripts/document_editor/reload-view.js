import {zoomDocument,autoColumns} from './article-zoom.js';

// Called only at navigation, never in the scroll or typing path. The visible
// sheet can be many pages away from the caret. Anchor to its top in paper units.
export function captureEditorView(ed, mount, beforeOriginal) {
  const viewport = mount.querySelector('.docx-editor__scroll-container');
  const zoom = ed.getZoom(), mode = ed.getZoomMode();
  const page = ed.getCurrentPage('viewport');
  const sheet = viewport.querySelector('.docx-page[data-page-index="'+(page-1)+'"]');
  const {editingMode, reviewDisplayMode} = ed.snapshot();
  return {
    columns:ed.surface?.publishedLayout().stellaGrid?.columns, fitColumns:autoColumns(ed),
    zoom, mode, page, top:viewport.scrollTop, left:viewport.scrollLeft,
    offset:sheet && (sheet.getBoundingClientRect().top - viewport.getBoundingClientRect().top) / zoom,
    tracking:(beforeOriginal?.editing || editingMode) === 'suggesting',
    display:beforeOriginal?.mode || reviewDisplayMode
  };
}

export function restoreEditorView(ed, mount, saved) {
  if (!Number.isFinite(saved?.zoom) || saved.zoom < .25 || saved.zoom > 4 ||
      !Number.isSafeInteger(saved.page) || saved.page < 1 || !Number.isFinite(saved.top)) return;
  const viewport = mount.querySelector('.docx-editor__scroll-container');
  const surface = viewport.querySelector('.docx-paginated-surface');
  if (!surface) return;
  const events = new AbortController();
  let frame;
  const observer = new ResizeObserver(schedule);
  const timeout = setTimeout(stop, 5000);
  function stop() {
    observer.disconnect();
    clearTimeout(timeout);
    cancelAnimationFrame(frame);
    events.abort();
  }
  // The engine may populate a long document in several batches. Recheck when
  // it grows, and give control back immediately on the user's first gesture.
  function schedule() {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      if (!viewport.isConnected || !viewport.clientHeight) return stop();
      const zoom = ed.getZoom();
      viewport.scrollTop = saved.top * zoom / saved.zoom;
      viewport.scrollLeft = (saved.left || 0) * zoom / saved.zoom;
      frame = requestAnimationFrame(() => {
        if (!viewport.isConnected) return stop();
        const sheet = viewport.querySelector('.docx-page[data-page-index="'+(saved.page-1)+'"]');
        if (sheet && Number.isFinite(saved.offset)) {
          viewport.scrollTop += sheet.getBoundingClientRect().top - viewport.getBoundingClientRect().top - saved.offset * ed.getZoom();
        }
      });
    });
  }
  for (const type of ['wheel','pointerdown','keydown','touchstart']) {
    document.addEventListener(type, stop, {capture:true, passive:true, signal:events.signal});
  }
  // The React mount applies its default fit after onReady. Reuse the same
  // command as the status bar once the engine has committed this first fit.
  frame = requestAnimationFrame(() => {
    if (!viewport.isConnected) return stop();
    if (saved.columns===2 || saved.columns===3) {
      zoomDocument(ed,saved.columns===2?'multiple':'three');
      if (!saved.fitColumns) zoomDocument(ed,saved.zoom);
      ed.scrollToPage(saved.page);
    } else zoomDocument(ed, saved.mode?.type === 'fit' ? saved.mode : saved.zoom);
    observer.observe(surface);
    observer.observe(viewport);
    schedule();
  });
  return stop;
}
