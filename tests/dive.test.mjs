import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
const scene = read('../dist/scene.js');
const app = read('../dist/app.js');

test('the new constellation is pinned to the clicked star before it is rebuilt', () => {
  assert.match(scene, /if \(hasOrigin\) content\.position\.copy\(target\);\n        swap\(\);/);
  assert.match(scene, /fromContent: hasOrigin \? content\.position\.clone\(\) : null/);
  assert.match(scene, /toContent: hasOrigin \? new THREE\.Vector3\(\) : null/);
  assert.match(scene, /const distance = revealDistance\(\{ extent, fov: camera\.fov/);
});

test('the camera starts inside the bloom and ends on the resting overview', () => {
  assert.match(scene, /camera\.position\.copy\(target\)\.add\(direction\.clone\(\)\.multiplyScalar\(distance\)\)/);
  assert.match(scene, /fov: 43,\n          fromVeil: config\.veil/);
});

test('the group offset is undone before any move that assumes world coordinates', () => {
  assert.match(scene, /function settleContent\(\)/);
  assert.match(scene, /camera\.position\.sub\(content\.position\)/);
  assert.match(scene, /controls\.target\.sub\(content\.position\)/);
  assert.match(scene, /content\.position\.set\(0, 0, 0\)/);
  assert.match(scene, /settleContent\(\);\n    animateCamera\(overviewTarget/);
  const moves = (scene.match(/settleContent\(\)/g) || []).length;
  assert.ok(moves >= 6, 'every camera entry point settles the offset first, saw ' + moves);
});

test('the label layer, the bridges and the selection ring follow the group', () => {
  assert.match(scene, /content\.add\(bridgeGroup\)/);
  assert.match(scene, /const point = project\(record\.position, content\.position\)/);
  assert.match(scene, /worldScratch\.copy\(record\.position\)\.add\(content\.position\)/);
  assert.match(scene, /selection\.position\.copy\(record\.position\)\.add\(content\.position\)/);
});

test('the clicked star is still the origin handed to the transition', () => {
  assert.ok(app.includes('transition({dive:origin||null,swap,destination:mapViews.get(id)||null})'));
});
