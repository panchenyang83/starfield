import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8');
const html = read('../dist/index.html');
const css = read('../dist/style.css');
const app = read('../dist/app.js');
const panels = read('../dist/panels.js');

test('a keyboard user can skip the 3D canvas and land in the list', () => {
  assert.match(html, /<a class="skip-link" href="#fallbackNodes">跳到星系列表<\/a>/);
  assert.match(html, /<section id="fallback" class="star-list" aria-labelledby="listTitle"/);
  assert.match(html, /<div id="fallbackNodes" class="star-list-body" role="list"/);
  assert.match(css, /\.skip-link:focus-visible\{top:16px\}/);
});

test('the map/list switch is a real toggle button, not a bare canvas', () => {
  assert.match(html, /<button id="viewToggle" class="view-toggle" type="button" aria-pressed="false" aria-label="切换到列表视图"/);
  assert.match(html, /<span id="viewToggleLabel" class="view-toggle-text">列表<\/span>/);
  assert.match(html, /<button id="listBackToMap" class="control" type="button"/);
  assert.match(app, /\$\('viewToggle'\)\.setAttribute\('aria-pressed'/);
  assert.match(app, /\$\('universe'\)\.setAttribute\('aria-hidden'/);
});

test('the list view hides the map chrome and the canvas from assistive tech', () => {
  assert.match(css, /body\.list-view #universe,body\.list-view \.vignette,body\.list-view \.map-caption/);
  assert.match(app, /document\.body\.classList\.toggle\('list-view'/);
});

test('the list survives a device without WebGL', () => {
  assert.match(app, /setView\('list'\)/);
  assert.doesNotMatch(app, /renderFallback/);
  assert.match(app, /if\(!universe\)\{notify\('此设备暂时无法显示三维星图/);
});

test('Escape and the close button keep the draft instead of discarding it', () => {
  assert.match(app, /\$\('editorDialog'\)\.addEventListener\('cancel',\(\)=>\{saveDraft\(\);\}\)/);
  assert.match(app, /querySelectorAll\('\.close-editor'\)\.forEach\(el=>el\.addEventListener\('click',\(\)=>\{saveDraft\(\);/);
  assert.match(app, /restoreDraft\(\);/);
  assert.match(app, /clearDraft\(\);editorDirty=false;/);
});

test('the search results are reachable with the arrow keys', () => {
  assert.match(app, /ArrowDown/);
  assert.match(app, /ArrowUp/);
  assert.match(app, /results\[\(index\+step\+results\.length\)%results\.length\]\.focus\(\)/);
  assert.match(app, /\$\('searchResults'\)\.addEventListener\('keydown'/);
});

test('the mobile breakpoint is 700px everywhere', () => {
  assert.match(css, /\(max-width:700px\)/);
  assert.doesNotMatch(css, /\(max-width:650px\)/);
  assert.doesNotMatch(css, /\(min-width:651px\)/);
  assert.match(panels, /max-width:700px/);
  assert.match(css, /\(min-width:701px\)/, 'the pair of the 700px query stays consistent');
});

test('mobile form controls are 16px so iOS does not zoom the page', () => {
  assert.match(css, /input,textarea,select\{font-size:16px\}/);
  assert.match(css, /\.search-wrap input\{font-size:16px\}/);
});

test('every element id used by app.js exists in index.html', () => {
  const ids = new Set();
  for (const match of app.matchAll(/\$\('([A-Za-z][A-Za-z0-9]*)'\)/g)) ids.add(match[1]);
  const missing = [...ids].filter(id => !new RegExp('id="' + id + '"').test(html));
  assert.deepEqual(missing, [], 'app.js looks up ids that the page never defines');
});

test('the list header offers scope and a recently-lit strip', () => {
  assert.match(html, /<div class="list-scope" role="group" aria-label="列表范围">/);
  assert.match(html, /<button id="scopeAll" class="control active" type="button" aria-pressed="true">全部<\/button>/);
  assert.match(html, /<button id="scopeMine" class="control" type="button" aria-pressed="false">我的<\/button>/);
  assert.match(html, /<div id="recentStrip" class="recent-strip" hidden>/);
  assert.match(html, /<div id="recentCards" class="recent-cards" role="list"/);
  assert.match(app, /listScope === 'mine' \? list\.filter\(isOwn\) : list/);
  assert.match(app, /\.slice\(0, 5\)/);
});

test('space search is debounced and drops late answers', () => {
  assert.match(app, /fetch\('\/api\/search\?q=' \+ encodeURIComponent\(query\)/);
  assert.match(app, /const token = \+\+searchToken;/);
  assert.match(app, /if \(token !== searchToken \|\| !response\.ok\) return;/);
  assert.match(app, /searchTimer = setTimeout\(async \(\) => \{/);
  assert.match(app, /spacesUI\.go\(space\.id\)/);
  assert.match(css, /\.search-group-label\{/);
});

test('the signed-in reader can open their own constellation from the list', () => {
  assert.match(html, /id="mySeat"/);
  assert.match(html, /id="mySeatName"/);
  assert.match(html, /id="mySeatMeta"/);
  assert.match(html, /id="mySeatOpen"[^>]*>打开我的星系</);
  assert.match(html, /id="mySeatEdit"[^>]*>编辑我的星系</);
  assert.match(app, /info = mySeat\(account\.user, personal\)/);
  assert.match(app, /\$\('mySeatOpen'\)\.addEventListener\('click', \(\) => \{ if \(personal\) selectNode\(personal, false\); \}\)/);
  assert.match(app, /\$\('mySeatEdit'\)\.addEventListener\('click', \(\) => openEditor\('edit'\)\)/);
  assert.match(css, /\.my-seat\{/);
  assert.match(css, /@media \(max-width:700px\)\{\.my-seat\{/);
});

test('the space-reopen slice still contains only openSpace', () => {
  const slice = app.slice(app.indexOf('function openSpace('), app.indexOf('function updateTemplates('));
  assert.equal([...slice.matchAll(/^function /gm)].length, 1);
  assert.match(slice, /^function openSpace\(/);
});
