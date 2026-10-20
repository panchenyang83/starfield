import test from 'node:test';
import assert from 'node:assert/strict';
import {demoNodes} from '../dist/model.js';
import {createDemoSpaces} from '../dist/demo-spaces.js';

test('every visible sample star has an independent root and complete browsable spaces',()=>{
 const demos=createDemoSpaces(demoNodes);const ids=new Set();
 for(const node of demoNodes){
  const root=demos.root(node.id);assert.equal(root.kind,'galaxy');assert.equal(root.own,false);assert.equal(root.title,node.name);
  assert.equal(root.children.length,4);assert.ok(root.demo);
  for(const child of root.children){
   const space=demos.get(child.id);assert.equal(space.ancestors.at(-1).id,root.id);assert.equal(space.visibility,'public');
   assert.ok(!ids.has(space.id));ids.add(space.id);
   if(space.kind==='study'){assert.equal(space.children.length,3);for(const book of space.children){const opened=demos.get(book.id);assert.ok(opened.payload.html.includes(node.owner));assert.ok(opened.payload.html.length>1200);}}
   if(space.kind==='writing')assert.ok(space.payload.text.length>150);
   if(space.kind==='drawing')assert.match(space.payload.svg,/<svg/);
   if(space.kind==='galaxy'){assert.equal(space.children.length,2);assert.equal(demos.get(space.children[0].id).ancestors.length,2);}
  }
 }
});
test('deep links resolve without prior root visit and returned trees cannot mutate the source',()=>{
 const demos=createDemoSpaces(demoNodes);const id='d-lin-xu--book-1';
 const book=demos.get(id);assert.equal(book.kind,'book');assert.equal(book.ancestors.length,2);
 book.payload.html='corrupt';assert.notEqual(demos.get(id).payload.html,'corrupt');
 assert.equal(demos.get('s-01234567890123456789012345678901'),null);assert.equal(demos.root('user-unknown'),null);
});
