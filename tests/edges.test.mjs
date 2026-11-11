import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const read = (name) => fs.readFileSync(path.join(ROOT, 'dist', name), 'utf8');
const spaces = read('spaces.js');
const slice = (from, to) => spaces.slice(spaces.indexOf(from), to ? spaces.indexOf(to) : undefined);

test('a space page renders a references section for real, public-or-own spaces', () => {
  assert.match(spaces, /async function renderReferences\(space\)/);
  assert.match(slice('async function renderReferences', 'function modal('), /section\.id='spReferences'/);
  assert.match(slice('async function renderReferences', 'function modal('), /space\.demo\|\|!String\(space\.id\)\.startsWith\('s-'\)\)return/);
  assert.match(slice('async function renderReferences', 'function modal('), /api\(`\/spaces\/\$\{space\.id\}\/edges`\)/);
});

test('the references section is mounted after the space body is rendered', () => {
  assert.match(spaces, /renderReferences\(space\);\s*\}\s*catch\(error\)/);
});

test('removing a reference confirms first and sends a DELETE with a body', () => {
  const body = slice('async function remove(id)', 'async function load()');
  assert.match(body, /confirm\('移除这条引用？'\)/);
  assert.match(body, /method:'DELETE',body:\{\},csrf:true/);
});

test('only the owner sees the add and remove affordances', () => {
  assert.match(spaces, /if\(space\.own\)head\.append\(button\('＋ 引用'/);
  assert.match(spaces, /if\(side==='outgoing'&&space\.own\)/);
});

test('picking a reference searches public spaces with a debounce and a stale-response guard', () => {
  const picker = slice('function pickReference(space,done)', 'function modal(');
  assert.match(picker, /api\(`\/search\?q=\$\{encodeURIComponent\(query\)\}`\)/);
  assert.match(picker, /setTimeout\(\(\)=>search\(query\),250\)/);
  assert.match(picker, /if\(epoch!==token\)return;/);
  assert.match(picker, /method:'POST',body:\{to:id\},csrf:true/);
  assert.match(picker, /data\.spaces\.filter\(item=>item\.id!==space\.id\)/);
});

test('a reference opens the cited space from inside the panel', () => {
  assert.match(spaces, /button\('',\(\)=>go\(item\.space\.id\),'sp-refs-link'\)/);
});

test('the panel styles exist and collapse on a phone', () => {
  const css = read('style.css');
  for (const rule of ['.sp-refs{', '.sp-refs-head{', '.sp-refs-link{', '.sp-refs-remove{', '.sp-refs-input{', '.sp-refs-pick{']) {
    assert.ok(css.includes(rule), rule);
  }
  const mobile = css.slice(css.indexOf('@media(max-width:700px){.sp-refs'));
  assert.match(mobile, /\.sp-refs\{left:14px;right:14px/);
  assert.match(mobile, /\.sp-refs-input\{font-size:16px\}/);
});
