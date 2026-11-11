import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
const scene = read('../dist/scene.js');
const app = read('../dist/app.js');
const viewState = read('../dist/view-state.js');

test('the new constellation is pinned to the clicked star before it is rebuilt', () => {
  assert.match(scene, /if \(hasOrigin\) content\.position\.copy\(centre\);\n        swap\(\);/);
  assert.match(scene, /systemExtent = constellationExtent\(records\.map\(\(record\) => record\.position\.toArray\(\)\)\)/);
});

test('the fall into a star runs along the line of sight, from the reader side', () => {
  // The old line ran from the world centre to the camera, so the star slid in
  // from the edge of the screen instead of growing in the middle.
  assert.match(scene, /approach\.copy\(centre\)\.sub\(camera\.position\);/);
  assert.match(scene, /const position = hasOrigin\n      \? centre\.clone\(\)\.sub\(approach\.clone\(\)\.multiplyScalar\(DIVE_DISTANCE\)\)/);
  assert.doesNotMatch(scene, /const direction = camera\.position\.clone\(\)\.sub\(controls\.target\);\n    if \(direction\.lengthSq\(\) < 1e-6\) direction\.set\(0, 0, 1\);\n    direction\.normalize\(\);\n    const position = hasOrigin \? target/);
});

test('the emerge lands on a frame sized for the new system, not the world overview', () => {
  assert.match(scene, /const view = frameSystem\(\{ extent, aspect, bias: panelBias\(\{ width, panel \}\) \}\);/);
  assert.match(scene, /animateCamera\(view\.target, view\.position, \{\n          duration: config\.emergeMs/);
  assert.match(scene, /onDone: settleFrame,/);
  // The framed path must not fall back to the world overview camera.
  assert.doesNotMatch(scene, /const emergeTarget = destination \? vector\(destination\.target\)/);
  assert.doesNotMatch(scene, /fromContent: hasOrigin \? content\.position\.clone\(\) : null/);
});

test('the group offset is undone with the same vector the camera moved', () => {
  assert.match(scene, /function settleContent\(\)/);
  assert.match(scene, /camera\.position\.sub\(content\.position\)/);
  assert.match(scene, /controls\.target\.sub\(content\.position\)/);
  assert.match(scene, /content\.position\.set\(0, 0, 0\)/);
  assert.match(scene, /camera\.position\.sub\(centre\);\n      controls\.target\.sub\(centre\);\n      content\.position\.set\(0, 0, 0\);/);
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

test('labels survive the longer camera distance of a framed system', () => {
  assert.match(scene, /const labelReach = systemMode \? Math\.max\(78, framed \* 1\.15\) : 78;/);
  assert.match(scene, /const near = cameraDistance < reach && camera\.position\.distanceTo\(worldScratch\) < reach \+ 22;/);
  assert.match(scene, /height - \(systemMode && width <= 700 \? 96 : 65\)/);
});

test('labels move by sub-pixel amounts and remember whether they are drawn', () => {
  // Rounding to whole pixels made a turning galaxy look like it stuttered.
  assert.match(scene, /const subpixel = \(value\) => Math\.round\(value \* 100\) \/ 100;/);
  assert.match(scene, /translate3d\(\$\{subpixel\(x\)\}px,\$\{subpixel\(y\)\}px,0\)/);
  assert.match(scene, /translate3d\(\$\{subpixel\(point\.x\)\}px,\$\{subpixel\(point\.y\)\}px,0\)/);
  assert.doesNotMatch(scene, /translate3d\(\$\{Math\.round\(/, 'no label is snapped to a pixel grid');
  // Hysteresis: shown labels keep more room, hidden ones need extra clearance.
  assert.match(scene, /const shown = record\.labelShown === true;/);
  assert.match(scene, /const slack = shown \? -6 : 6;/);
  assert.match(scene, /const reach = shown \? labelReach \+ 8 : labelReach;/);
  assert.match(scene, /record\.labelShown = visible;/);
});

test('tapping a star inside a system stays inside that system frame', () => {
  assert.match(scene, /const reach = systemMode\n      \? Math\.min\(width < 700 \? 48 : 43, Math\.max\(18, framed \* 0\.72\)\)\n      : width < 700 \? 48 : 43;/);
});

test('the world map hands the transition a frame bearing the panel width', () => {
  assert.ok(app.includes('transition({dive:origin||null,swap,frame:{panel}}'));
  // A stored per-map view is no longer used: the frame is derived from the map.
  assert.doesNotMatch(app, /mapViews/);
});

test('the framing helpers exist and are exported', () => {
  assert.match(viewState, /export function frameSystem\(\{ extent = 0, fov = 43, aspect = 1\.6, fill = SYSTEM_FILL, bias = 0 \} = \{\}\)/);
  assert.match(viewState, /export function panelBias\(\{ width = 1440, panel = 0 \} = \{\}\)/);
});
