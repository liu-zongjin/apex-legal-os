// Run with node --test tests/document_editor_note_ranges.js.
const assert = require('node:assert/strict');
const test = require('node:test');
const {linkedNotes, noteIndex, selectedQuote} = require('../scripts/document_editor/note-ranges.js');

function editor(text, start) {
  const blockId = '/word/document.xml#0';
  return {
    getParagraphs: () => [{
      blockId, text, acceptedText: text,
      acceptedSpans: [{start: 0, acceptedStart: 0, length: text.length}]
    }],
    getSelectionRange: () => ({anchor: {blockId, offset: start}, head: {blockId, offset: start + 2}})
  };
}

test('a replaced quote stays unlinked until undo, even when another occurrence survives', () => {
  const original = editor('甲付款时，乙付款前', 1);
  const note = {id: 1, ...selectedQuote(original)};
  const highlights = ed => linkedNotes(ed, [note], [])[0].ranges;
  assert.equal(highlights(original)[0].start, 1);
  assert.deepEqual(highlights(editor('甲收款时，乙付款前')), []);
  assert.deepEqual(highlights(editor('甲时，乙付款前')), []);
  assert.deepEqual(highlights(editor('甲已付清时，乙付款前')), []);
  assert.deepEqual(highlights(editor('补充：甲收款时，乙付款前')), []);
  assert.equal(highlights(original)[0].start, 1);
});

test('edits to the last occurrence do not transfer the note to the first one', () => {
  const last = selectedQuote(editor('甲付款时，乙付款前', 6));
  assert.equal(noteIndex(['甲付款时，乙已付清前']).locate(last), null);
  assert.equal(noteIndex(['补充：甲付款时，乙前']).locate(last), null);
  assert.equal(noteIndex(['甲付款时，乙应当付款前']).locate(last).start, 8);
});

test('document edges and compact offsets also identify a replacement', () => {
  const first = selectedQuote(editor('付款后，再付款', 0));
  const last = selectedQuote(editor('付款后，再付款', 5));
  assert.equal(noteIndex(['收 款后，', '再付款']).locate(first), null);
  assert.equal(noteIndex(['付款后，', '再\uFFFC收款']).locate(last), null);
});

test('moving intact text and locating older notes still work', () => {
  const note = selectedQuote(editor('甲付款时，乙付款前', 1));
  const moved = noteIndex(['补充', '甲 付', '款时，乙付款前']).locate(note);
  assert.deepEqual(moved.first, {index: 1, offset: 2});
  assert.deepEqual(moved.last, {index: 2, offset: 0});
  assert.equal(noteIndex(['甲收款时，乙付款前']).locate({selected_text: '付款'}).start, 6);
  assert.equal(noteIndex(['甲付款时，乙付款前']).locate({selected_text: '付款'}), null);
});

test('an intact passage can move even if its old neighbours are now adjacent', () => {
  const note = selectedQuote(editor('甲付款乙', 1));
  assert.equal(noteIndex(['甲', '乙', '付款']).locate(note).start, 2);
  assert.equal(noteIndex(['付款', '甲', '乙']).locate(note).start, 0);
});
