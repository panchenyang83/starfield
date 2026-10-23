import assert from 'node:assert/strict';
import test from 'node:test';
import {
  VIEW_KEY, DRAFT_KEY, DRAFT_HTML_LIMIT,
  normalizeView, viewControls, listSummary, cardLabel,
  draftPayload, draftIsEmpty, readDraft, draftNotice,
} from '../dist/view-state.js';

test('the stored view is normalised to exactly two states', () => {
  assert.equal(normalizeView('list'), 'list');
  assert.equal(normalizeView('map'), 'map');
  assert.equal(normalizeView(null), 'map');
  assert.equal(normalizeView('grid'), 'map');
  assert.equal(VIEW_KEY, 'xingyu.view.v1');
});

test('the toggle button and both surfaces stay in sync', () => {
  const map = viewControls('map');
  assert.deepEqual(map, {label:'列表', title:'切换到列表视图', pressed:false, listHidden:true, mapHidden:false});
  const list = viewControls('list');
  assert.deepEqual(list, {label:'星图', title:'切换到星图视图', pressed:true, listHidden:false, mapHidden:true});
});

test('the list summary reports count, cluster and query without empty separators', () => {
  assert.equal(listSummary({count:12}), '12 个星系');
  assert.equal(listSummary({count:12, clusterName:'数学'}), '12 个星系 · 数学星团');
  assert.equal(listSummary({count:3, query:'几何'}), '3 个星系 · 搜索「几何」');
  assert.equal(listSummary(), '0 个星系');
});

test('a card label names the node, its owner and its size for screen readers', () => {
  const label = cardLabel({name:'凌晨两点的数学书房', owner:'alice', tags:['数学','几何'], children:[{},{}]});
  assert.equal(label, '凌晨两点的数学书房，@ alice，2 个标签，2 个空间');
  assert.equal(cardLabel({name:'空', owner:'bob'}), '空，@ bob，0 个空间');
  assert.equal(cardLabel(), '，@ ，0 个空间');
});

test('a draft keeps the fields the editor needs', () => {
  const draft = draftPayload({mode:'edit', name:'数学书房', bio:'几何与数论', tags:'数学，几何', template:'math', html:'<h1>hi</h1>'});
  assert.deepEqual(draft, {
    version:1, mode:'edit', name:'数学书房', bio:'几何与数论', tags:'数学，几何',
    template:'math', html:'<h1>hi</h1>', htmlDropped:false,
  });
});

test('unknown modes collapse to create and a missing template falls back', () => {
  assert.equal(draftPayload({mode:'whatever'}).mode, 'create');
  assert.equal(draftPayload({mode:'child'}).mode, 'child');
  assert.equal(draftPayload({}).template, 'journal');
});

test('a huge HTML page is dropped from the draft instead of freezing the tab', () => {
  const html = 'x'.repeat(DRAFT_HTML_LIMIT + 1);
  const draft = draftPayload({mode:'create', name:'大页面', html});
  assert.equal(draft.html, '');
  assert.equal(draft.htmlDropped, true);
  assert.equal(draft.name, '大页面', 'the text fields survive');
  const exact = draftPayload({mode:'create', html:'y'.repeat(DRAFT_HTML_LIMIT)});
  assert.equal(exact.html.length, DRAFT_HTML_LIMIT);
  assert.equal(exact.htmlDropped, false);
});

test('a draft with nothing typed into it is empty', () => {
  assert.equal(draftIsEmpty(null), true);
  assert.equal(draftIsEmpty({}), true);
  assert.equal(draftIsEmpty({name:'  ', bio:'', tags:' ', html:''}), true);
  assert.equal(draftIsEmpty({name:'星'}), false);
  assert.equal(draftIsEmpty({html:'<p>x</p>'}), false);
});

test('reading a draft rejects garbage, old versions and empty drafts', () => {
  assert.equal(readDraft('{not json'), null);
  assert.equal(readDraft('null'), null);
  assert.equal(readDraft(JSON.stringify({version:2, name:'旧'})), null);
  assert.equal(readDraft(JSON.stringify({version:1, name:'', bio:''})), null);
});

test('reading a draft normalises every field to a string', () => {
  const draft = readDraft(JSON.stringify({version:1, name:'星', bio:null, tags:3, template:null, html:undefined, mode:'child'}));
  assert.deepEqual(draft, {
    version:1, mode:'child', name:'星', bio:'', tags:'3', template:'journal', html:'', htmlDropped:false,
  });
});

test('the restore notice explains a dropped HTML file', () => {
  assert.equal(draftNotice({htmlDropped:false}), '已恢复上次未保存的草稿。');
  assert.match(draftNotice({htmlDropped:true}), /HTML 文件较大/);
  assert.match(draftNotice(), /已恢复/);
  assert.equal(DRAFT_KEY, 'xingyu.draft.v1');
});
