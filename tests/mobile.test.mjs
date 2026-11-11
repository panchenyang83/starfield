import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
const spaceUi = read('../dist/space-ui.css');
const panels = read('../dist/panels.css');
const spaces = read('../dist/spaces.js');

test('the galaxy header is one row on a phone instead of three', () => {
  // It used to be the back button on one line, the title on another and the
  // breadcrumb forced onto a third (order:3 / flex-basis:100% in space-ui.css).
  assert.match(spaceUi, /#spaceStage\.sp-galaxy>\.sp-top\{[^}]*flex-wrap:nowrap/);
  assert.match(spaceUi, /#spaceStage\.sp-galaxy>\.sp-top\{[^}]*min-height:0/);
  assert.match(spaceUi, /#spaceStage\.sp-galaxy>\.sp-top>\.sp-breadcrumb\{[^}]*order:2/);
  assert.match(spaceUi, /#spaceStage\.sp-galaxy>\.sp-top>\.sp-breadcrumb>strong\{[^}]*text-overflow:ellipsis/);
  assert.match(spaceUi, /#spaceStage\.sp-galaxy>\.sp-top>\.sp-breadcrumb>\.sp-crumb,#spaceStage\.sp-galaxy>\.sp-top>\.sp-breadcrumb>span\{display:none\}/);
});

test('the galaxy panel docks to the bottom as a sheet', () => {
  assert.match(spaceUi, /#spaceStage \.sp-galaxy-info\{[^}]*top:auto;bottom:0;left:0;right:0;width:100%/);
  assert.match(spaceUi, /#spaceStage \.sp-galaxy-info\{[^}]*border-radius:14px 14px 0 0/);
  assert.match(spaceUi, /#spaceStage \.sp-galaxy-info\{[^}]*max-height:min\(62dvh/);
  assert.match(spaceUi, /#spaceStage \.sp-galaxy-info>\.panel-toggle\{[^}]*position:sticky;top:0/);
  assert.match(spaceUi, /#spaceStage \.sp-galaxy-info>\.panel-content\{padding:2px 14px 14px\}/);
  // The old floating card is gone: no fixed top offset and no left column.
  assert.doesNotMatch(spaceUi, /@media\(max-width:700px\)\{\.sp-galaxy-info\{top:112px/);
});

test('the collapsed sheet leaves the star map to the canvas', () => {
  assert.match(spaceUi, /#spaceStage \.sp-galaxy-info\.is-collapsed\{[^}]*bottom:max\(10px/);
  assert.match(spaceUi, /#spaceStage \.sp-galaxy-info\.is-collapsed\{[^}]*background:none/);
  assert.match(spaceUi, /#spaceStage \.sp-galaxy-info\.is-collapsed>\.panel-toggle\{[^}]*min-height:50px/);
  assert.match(spaceUi, /#spaceStage \.sp-galaxy-info\.is-collapsed:before\{display:none\}/);
});

test('every control on the galaxy header and sheet is a real touch target', () => {
  assert.match(spaceUi, /#spaceStage\.sp-galaxy>\.sp-top>\.sp-button\{[^}]*min-height:44px;min-width:44px/);
  assert.match(spaceUi, /#spaceStage\.sp-galaxy>\.sp-top>\.sp-breadcrumb>\.sp-button\{[^}]*min-height:44px/);
  assert.match(spaceUi, /#spaceStage \.sp-galaxy-info \.sp-space-chip\{min-height:54px\}/);
  assert.match(spaceUi, /#spaceStage \.sp-galaxy-info \.panel-content>\.sp-primary\{min-height:48px\}/);
});

test('the floating left card no longer competes with the sheet', () => {
  assert.doesNotMatch(panels, /\.sp-galaxy-info\{left:max\(12px/);
  assert.doesNotMatch(panels, /\.sp-galaxy>\.sp-top\{left:max\(12px/);
  assert.match(panels, /\.sp-galaxy-info\{max-height:min\(52dvh,calc\(100dvh - 66px\)\)\}/);
});

test('the gesture hint matches the device', () => {
  assert.ok(spaces.includes("const touch=matchMedia('(hover: none)').matches;"));
  assert.ok(spaces.includes("touch?'单指拖动旋转 · 双指缩放 · 点星进入':'拖动旋转 · 滚轮缩放 · 点击星星进入'"));
});
