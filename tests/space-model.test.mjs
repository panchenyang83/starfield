import test from 'node:test';
import assert from 'node:assert/strict';
import {documentHtml,spaceNodes} from '../dist/space-model.js';
test('writing preview keeps arbitrary HTML inert and formats supported text',()=>{
  const page=documentHtml('# 标题\n**重点**\n<script>alert(1)</script>');
  assert.match(page,/<h1>标题<\/h1>/);assert.match(page,/<strong>重点<\/strong>/);assert.ok(!page.includes('<script>'));
});
test('nested map positions are stable and preserve each independent space id',()=>{
  const children=[{id:'a',title:'书房',kind:'study',visibility:'private'},{id:'b',title:'星系',kind:'galaxy',visibility:'public'}];
  const nodes=spaceNodes(children);assert.deepEqual(nodes,spaceNodes(children));assert.notDeepEqual(nodes[0].position,nodes[1].position);assert.equal(nodes[0].id,'a');
});
