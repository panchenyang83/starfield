import test from 'node:test';
import assert from 'node:assert/strict';
import * as model from '../dist/model.js';

test('related people rank a shared interest above an unrelated cluster neighbor', () => {
  assert.equal(typeof model.relatedNodes, 'function', 'relatedNodes must be available');
  const source = { id: 'me', cluster: 'math', tags: ['几何', '摄影'] };
  const neighbor = { id: 'neighbor', cluster: 'math', tags: ['代数'] };
  const bridge = { id: 'bridge', cluster: 'art', tags: ['摄影'] };
  const best = { id: 'best', cluster: 'math', tags: ['几何', '摄影'] };
  const unrelated = { id: 'unrelated', cluster: 'music', tags: ['钢琴'] };
  const input = [source, neighbor, bridge, best, unrelated];
  const result = model.relatedNodes(source, input);
  assert.deepEqual(result.map(({ node }) => node.id), ['best', 'bridge', 'neighbor']);
  assert.ok(result[0].score > result[1].score);
  assert.ok(result[1].score > result[2].score);
  assert.match(result[0].reason, /几何/);
  assert.match(result[1].reason, /摄影/);
  assert.doesNotMatch(result[2].reason, /共同关注/);
  assert.deepEqual(input.map(({ id }) => id), ['me', 'neighbor', 'bridge', 'best', 'unrelated']);
});

test('related people exclude self by id and preserve order for equal affinity', () => {
  const source = { id: 'me', cluster: 'tech', tags: ['创作'] };
  const input = [
    { ...source },
    { id: 'b', cluster: 'art', tags: ['创作'] },
    { id: 'a', cluster: 'math', tags: ['创作'] },
    { id: 'c', cluster: 'music', tags: ['创作'] },
  ];
  assert.deepEqual(model.relatedNodes(source, input, 2).map(({ node }) => node.id), ['b', 'a']);
  assert.deepEqual(model.relatedNodes(source, input, 0), []);
});

test('duplicate tags do not inflate affinity and unrelated people do not get invented reasons', () => {
  const source = { id: 'me', cluster: 'math', tags: ['几何', '几何'] };
  const result = model.relatedNodes(source, [
    { id: 'repeat', cluster: 'art', tags: ['几何', '几何'] },
    { id: 'single', cluster: 'art', tags: ['几何'] },
    { id: 'other', cluster: 'music', tags: ['人声'] },
  ]);
  assert.deepEqual(result.map(({ node }) => node.id), ['repeat', 'single']);
  assert.equal(result[0].score, result[1].score);
});

test('search finds owners, biographies and tags while respecting the community filter', () => {
  const input = [
    { id: '1', name: '窗边', owner: '青禾', bio: '用代码记录日常', tags: ['Creative Coding'], cluster: 'tech' },
    { id: '2', name: '日常练习', owner: '小陈', bio: '窗边的速写', tags: ['绘画'], cluster: 'art' },
  ];
  assert.deepEqual(model.filterNodes(input, { query: '青禾' }).map(({ id }) => id), ['1']);
  assert.deepEqual(model.filterNodes(input, { query: '代码' }).map(({ id }) => id), ['1']);
  assert.deepEqual(model.filterNodes(input, { query: ' CREATIVE ' }).map(({ id }) => id), ['1']);
  assert.deepEqual(model.filterNodes(input, { query: '窗边', cluster: 'art' }).map(({ id }) => id), ['2']);
  assert.deepEqual(model.filterNodes(input, { query: '代码', cluster: 'art' }), []);
  assert.deepEqual(model.filterNodes(input, { cluster: 'missing' }), []);
  assert.deepEqual(model.filterNodes(input), input);
});

test('multiword search requires every term but allows them in different profile fields', () => {
  const input = [
    { id: '1', name: '远山', owner: '何七', bio: '代码与自然', tags: ['摄影'], cluster: 'art' },
    { id: '2', name: '远山', owner: '阿零', bio: '散步', tags: ['摄影'], cluster: 'art' },
  ];
  assert.deepEqual(model.filterNodes(input, { query: '摄影 代码' }).map(({ id }) => id), ['1']);
});

test('personal constellation trims metadata and keeps imported HTML for its first space', () => {
  const node = model.createPersonalNode({
    name: '  折光  ', tags: '几何， 摄影、几何 #创作', bio: '  在光里寻找结构。  ',
    template: 'gallery', html: '<h1>我的折光</h1>',
  });
  assert.equal(node.id, 'personal');
  assert.equal(node.name, '折光');
  assert.equal(node.owner, '我');
  assert.equal(node.bio, '在光里寻找结构。');
  assert.deepEqual(node.tags, ['几何', '摄影', '创作']);
  assert.equal(node.html, '<h1>我的折光</h1>');
  assert.equal(node.children[0].template, 'gallery');
  assert.equal(node.children[0].html, '<h1>我的折光</h1>');
  assert.ok(node.children.length >= 2 && node.children.length <= 4);
  assert.equal(new Set(node.children.map(({ id }) => id)).size, node.children.length);
});

test('personal constellation infers its community from interests and falls back to technology', () => {
  for (const [tags, expected] of [
    [['几何', '代数'], 'math'], [['绘画', '插画'], 'art'], [['电子音乐', '声音'], 'music'],
    [['编程', '开源'], 'tech'], [['诗歌', '阅读'], 'literature'], [[], 'tech'],
  ]) {
    const node = model.createPersonalNode({ name: '我的星屿', tags });
    assert.equal(node.cluster, expected);
    const center = model.clusters.find(({ id }) => id === expected);
    assert.ok(Math.hypot(...node.position.map((value, index) => value - center.position[index])) < 12);
    assert.equal(node.color, center.color);
  }
});

test('personal constellation defaults to a journal and accepts Unicode boundary lengths', () => {
  const node = model.createPersonalNode({ name: '星'.repeat(30), tags: ['天'.repeat(12)], bio: '文'.repeat(160) });
  assert.equal(node.children[0].template, 'journal');
  assert.equal(node.name.length, 30);
  assert.equal(node.bio.length, 160);
  assert.equal(model.createPersonalNode({ name: '🌟'.repeat(30) }).name, '🌟'.repeat(30));
});

test('personal constellation rejects invalid names before creating data', () => {
  for (const name of ['', '   ', '星'.repeat(31), 42, null]) {
    assert.throws(() => model.createPersonalNode({ name }), /名称/);
  }
});

test('personal constellation rejects oversized or malformed tags and biography', () => {
  const invalid = [
    { tags: ['一', '二', '三', '四', '五', '六', '七'] },
    { tags: ['星'.repeat(13)] },
    { tags: ['星', 42] },
    { tags: {} },
  ];
  for (const fields of invalid) {
    assert.throws(() => model.createPersonalNode({ name: '我的星', ...fields }), /标签/);
  }
  assert.throws(() => model.createPersonalNode({ name: '我的星', bio: '字'.repeat(161) }), /简介/);
  assert.throws(() => model.createPersonalNode({ name: '我的星', template: 'unsupported' }), /模板/);
});

test('personal constellation de-duplicates array tags without modifying caller metadata', () => {
  const tags = [' 摄影 ', '创作', '摄影'];
  const node = model.createPersonalNode({ name: '光', tags });
  assert.deepEqual(node.tags, ['摄影', '创作']);
  assert.deepEqual(tags, [' 摄影 ', '创作', '摄影']);
});

test('demo people and their spaces can all be addressed in the five community scene', () => {
  assert.equal(model.clusters.length, 5);
  assert.equal(model.demoNodes.length, 55);
  const ids = new Set();
  for (const node of model.demoNodes) {
    assert.ok(model.clusters.some(({ id }) => id === node.cluster));
    assert.ok(node.name && node.owner && node.bio && node.tags.length);
    assert.equal(node.position.length, 3);
    assert.ok(node.position.every(Number.isFinite));
    assert.ok(node.children.length >= 2 && node.children.length <= 4);
    assert.ok(!ids.has(node.id));
    ids.add(node.id);
    for (const child of node.children) {
      assert.ok(!ids.has(child.id));
      ids.add(child.id);
      assert.ok(child.title && child.description);
      assert.ok(['math', 'gallery', 'music', 'journal'].includes(child.template));
    }
  }
  const featured = model.demoNodes.find(({ name }) => name === '林间的几何');
  assert.equal(featured.owner, '林序');
  assert.ok(featured.featured);
  assert.equal(featured.cluster, 'math');
});

test('stored personal nodes accept created constellations and newly added spaces unchanged', () => {
  const node = model.createPersonalNode({ name: '我的星系', tags: ['编程'], html: '<h1>欢迎</h1>' });
  node.children.push({ id: 'child-123', title: '后来的手记', description: '', template: 'journal', html: '' });
  const persisted = JSON.parse(JSON.stringify(node));
  assert.equal(typeof model.validateStoredPersonal, 'function');
  assert.equal(model.validateStoredPersonal(persisted), true);
  assert.deepEqual(persisted, node);
  delete persisted.children[1].description;
  assert.equal(model.validateStoredPersonal(persisted), true);
});

test('stored personal nodes reject missing owners, invalid positions and corrupt metadata', () => {
  const node = model.createPersonalNode({ name: '星系', bio: '简介' });
  const corruptions = [
    { id: 'not-personal' }, { name: '' }, { name: '字'.repeat(31) }, { owner: undefined }, { owner: '' },
    { owner: 42 }, { bio: null }, { bio: '字'.repeat(161) }, { cluster: 'unknown' }, { color: 'red' },
    { color: '#abcdefg' }, { position: ['1', 2, 3] }, { position: [1, 2] },
    { position: [1, 2, Infinity] }, { position: [1, NaN, 2] }, { position: [1, 2, 3, 4] },
    { tags: null }, { tags: [42] }, { tags: [''] }, { tags: ['字'.repeat(13)] },
    { tags: ['一', '二', '三', '四', '五', '六', '七'] }, { html: 42 },
  ];
  for (const corruption of corruptions) {
    assert.equal(model.validateStoredPersonal({ ...node, ...corruption }), false, JSON.stringify(corruption));
  }
  for (const value of [null, undefined, 42, [], 'personal']) assert.equal(model.validateStoredPersonal(value), false);
});

test('stored personal nodes reject malformed or ambiguous child spaces', () => {
  const node = model.createPersonalNode({ name: '星系' });
  const validChild = node.children[0];
  for (const children of [
    null, [], [null], [42], [{ ...validChild, id: '' }], [{ ...validChild, title: '' }],
    [{ ...validChild, title: '字'.repeat(31) }], [{ ...validChild, description: {} }],
    [{ ...validChild, template: 'script' }], [{ ...validChild, html: {} }],
    [validChild, { ...validChild }], [{ ...validChild, id: 'personal' }],
    Array.from({ length: 13 }, (_, index) => ({ ...validChild, id: `child-${index}` })),
  ]) {
    assert.equal(model.validateStoredPersonal({ ...node, children }), false);
  }
  const twelve = Array.from({ length: 12 }, (_, index) => ({ ...validChild, id: `child-${index}` }));
  assert.equal(model.validateStoredPersonal({ ...node, children: twelve }), true);
});

test('stored HTML size is bounded in UTF-8 bytes for both main and child spaces', () => {
  const node = model.createPersonalNode({ name: '星系' });
  assert.equal(model.validateStoredPersonal({ ...node, html: 'a'.repeat(2 * 1024 * 1024) }), true);
  assert.equal(model.validateStoredPersonal({ ...node, html: 'a'.repeat(2 * 1024 * 1024 + 1) }), false);
  assert.equal(model.validateStoredPersonal({ ...node, html: '星'.repeat(750000) }), false);
  node.children[0].html = '星'.repeat(750000);
  assert.equal(model.validateStoredPersonal(node), false);
});
