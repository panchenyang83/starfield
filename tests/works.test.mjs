import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { worksSummary, workCardLabel, workPreview } from '../dist/view-state.js';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const read = (name) => fs.readFileSync(path.join(ROOT, 'dist', name), 'utf8');

test('worksSummary counts works and names the filter', () => {
  assert.equal(worksSummary({ count: 3 }), '3 个作品');
  assert.equal(worksSummary({ count: 0 }), '0 个作品');
  assert.equal(worksSummary({ count: 2, kindLabel: '文案' }), '2 个作品 · 只看文案');
  assert.equal(worksSummary(), '0 个作品');
});

test('workCardLabel reads like a sentence for screen readers', () => {
  assert.equal(workCardLabel({ kindLabel: '文案', title: '夏夜的三角', owner: 'tester_1' }), '文案，夏夜的三角，@ tester_1');
  assert.equal(workCardLabel({ title: '无主' }), '空间，无主');
  assert.equal(workCardLabel(), '空间，');
});

test('workPreview collapses whitespace and stops at 96 characters', () => {
  assert.equal(workPreview({ preview: '  两行\n文字  在这里 ' }), '两行 文字 在这里');
  const long = '字'.repeat(120);
  const preview = workPreview({ preview: long });
  assert.equal(preview.length, 97);
  assert.ok(preview.endsWith('…'));
  assert.equal(workPreview({}), '');
});

test('the list header offers a works scope next to all and mine', () => {
  const html = read('index.html');
  const tools = html.slice(html.indexOf('star-list-tools'), html.indexOf('recentStrip'));
  assert.match(tools, /id="scopeAll"/);
  assert.match(tools, /id="scopeMine"/);
  assert.match(tools, /id="scopeWorks"[^>]*aria-pressed="false"[^>]*>作品</);
});

test('app.js fetches the gallery once and opens spaces from the cards', () => {
  const app = read('app.js');
  assert.match(app, /fetch\('\/api\/gallery\?limit=20'/);
  assert.match(app, /worksToken/);
  assert.match(app, /spacesUI\.go\(space\.id\)/);
  assert.match(app, /listScope === 'works' \? '最近作品'/);
  assert.match(app, /if \(listScope === 'works'\) \{ paintWorks\(\); if \(!works\) loadWorks\(\); return; \}/);
  assert.match(app, /listScope === 'mine' \|\| listScope === 'works' \? \[\]/);
});

test('setScope keeps one pressed button across three scopes', () => {
  const app = read('app.js');
  const start = app.indexOf('function setScope(scope) {');
  const body = app.slice(start, app.indexOf('function makeWorkCard', start));
  assert.match(body, /\['mine','works'\]\.includes\(scope\) \? scope : 'all'/);
  assert.match(body, /for \(const name of \['scopeAll','scopeMine','scopeWorks'\]\)/);
  assert.match(body, /setAttribute\('aria-pressed', String\(on\)\)/);
});

test('work cards reuse the list grid and clamp the preview', () => {
  const css = read('style.css');
  assert.match(css, /\.work-card\{grid-template-columns:1fr;grid-template-areas:/);
  assert.match(css, /\.work-card-kind\{color:var\(--gold\)/);
  const app = read('app.js');
  assert.match(app, /const card = button\('', 'star-card work-card'/);
  assert.match(app, /card\.setAttribute\('aria-label', workCardLabel\(space\)\)/);
});
