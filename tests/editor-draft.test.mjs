import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import { DRAFT_KEY, draftPayload, draftIsEmpty, readDraft, draftNotice } from '../dist/view-state.js';

const source = readFileSync(new URL('../dist/app.js', import.meta.url), 'utf8');
// The draft helpers are plain functions over a few elements; run them in a vm so
// the real implementations (not copies) are exercised.
const block = source.slice(source.indexOf('function draftSnapshot'), source.indexOf('function openEditor('));

function harness() {
  const elements = {
    constellationName: {value:''}, nodeBio: {value:''}, nodeTags: {value:''},
    fileStatus: {textContent:''}, clearFile: {hidden:true}, formError: {textContent:''},
    editorDialog: {open:true},
  };
  const store = new Map();
  const context = vm.createContext({
    $: id => elements[id],
    localStorage: {
      getItem: key => (store.has(key) ? store.get(key) : null),
      setItem: (key, value) => store.set(key, String(value)),
      removeItem: key => store.delete(key),
    },
    clearTimeout: () => {},
    setTimeout: () => 0,
    draftPayload, draftIsEmpty, readDraft, draftNotice, DRAFT_KEY,
    updateTemplates: () => { context.templatePainted = true; },
    updateFileStatus: () => { context.fileStatusPainted = true; },
  });
  // var (not let): top-level let in a vm script stays in the script's lexical
  // scope and never becomes a property of the context, so assignments made from
  // the test would not be visible to the functions under test.
  vm.runInContext('var editorMode="create", template="journal", importedHtml="", importedName="", editorDirty=false, draftTimer=null;', context);
  vm.runInContext(block, context);
  return {context, elements, store};
}

test('closing a dirty editor stores what was typed and restores it', () => {
  const {context, elements, store} = harness();
  elements.constellationName.value = '凌晨两点的数学书房';
  elements.nodeBio.value = '几何与数论';
  elements.nodeTags.value = '数学，几何';
  context.editorMode = 'create';
  vm.runInContext('editorDirty=true;template="math";', context);
  assert.equal(context.saveDraft(), true);
  const raw = store.get(DRAFT_KEY);
  assert.match(raw, /凌晨两点的数学书房/);

  elements.constellationName.value = '';
  elements.nodeBio.value = '';
  vm.runInContext('editorDirty=false;', context);
  assert.equal(context.restoreDraft(), true);
  assert.equal(elements.constellationName.value, '凌晨两点的数学书房');
  assert.equal(elements.nodeBio.value, '几何与数论');
  assert.equal(elements.nodeTags.value, '数学，几何');
  assert.equal(context.template, 'math');
  assert.equal(context.editorDirty, true, 'a restored draft counts as unsaved work');
  assert.match(elements.formError.textContent, /已恢复上次未保存的草稿/);
});

test('a draft from another mode is not forced into this one', () => {
  const {context, elements, store} = harness();
  store.set(DRAFT_KEY, JSON.stringify(draftPayload({mode:'edit', name:'另一个模式'})));
  elements.constellationName.value = '当前';
  context.editorMode = 'child';
  assert.equal(context.restoreDraft(), false);
  assert.equal(elements.constellationName.value, '当前');
  assert.equal(context.editorDirty, false);
});

test('the save button clears the draft so it cannot come back', () => {
  const {context, elements, store} = harness();
  elements.constellationName.value = '星';
  vm.runInContext('editorDirty=true;', context);
  context.saveDraft();
  assert.ok(store.has(DRAFT_KEY));
  context.clearDraft();
  assert.equal(store.has(DRAFT_KEY), false);
});

test('an untouched editor never writes a draft', () => {
  const {context, store} = harness();
  assert.equal(context.saveDraft(), false);
  assert.equal(store.size, 0);
});

test('whitespace only is not a draft', () => {
  const {context, elements, store} = harness();
  elements.constellationName.value = '   ';
  vm.runInContext('editorDirty=true;', context);
  assert.equal(context.saveDraft(), false);
  assert.equal(store.size, 0, 'an empty draft is dropped instead of stored');
});

test('a closed dialog does not persist anything', () => {
  const {context, elements, store} = harness();
  elements.editorDialog.open = false;
  elements.constellationName.value = '星';
  vm.runInContext('editorDirty=true;', context);
  assert.equal(context.saveDraft(), false);
  assert.equal(store.size, 0);
});

test('a huge HTML file is restored as a request to pick it again', () => {
  const {context, elements, store} = harness();
  context.importedHtml = 'x'.repeat(300001);
  elements.constellationName.value = '大页面';
  vm.runInContext('editorDirty=true;', context);
  context.saveDraft();
  const saved = JSON.parse(store.get(DRAFT_KEY));
  assert.equal(saved.html, '');
  assert.equal(saved.htmlDropped, true);

  context.importedHtml = 'stale';
  vm.runInContext('editorDirty=false;', context);
  assert.equal(context.restoreDraft(), true);
  assert.equal(context.importedHtml, '');
  assert.match(elements.formError.textContent, /HTML 文件较大/);
});
