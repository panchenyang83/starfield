import assert from 'node:assert/strict';
import test from 'node:test';
import {
  VIEW_KEY, DRAFT_KEY, DRAFT_HTML_LIMIT,
  normalizeView, parseStoredView, urlView, preferredView, viewControls, listSummary, scopeSummary, cardLabel, mySeat,
  draftPayload, draftIsEmpty, readDraft, draftNotice,
  DIVE_MS, EMERGE_MS, DIVE_FOV, DIVE_VEIL, BLINK_MS,
  easeInCubic, easeOutCubic, easeInOutCubic, divePlan, diveFrame, DIVE_DISTANCE,
  SYSTEM_MIN_DISTANCE, SYSTEM_MAX_DISTANCE, constellationExtent, systemFraming, revealDistance,
  PANEL_MAX_BIAS, panelBias, frameSystem,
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

test('a first visit opens the list, a chosen view and a ?view= link win', () => {
  assert.deepEqual(preferredView({stored:null, signedIn:false, search:''}), {view:'list', explicit:false});
  assert.deepEqual(preferredView({stored:null, signedIn:true, search:''}), {view:'map', explicit:false});
  assert.deepEqual(preferredView({stored:'list', signedIn:true, search:''}), {view:'list', explicit:true});
  assert.deepEqual(preferredView({stored:null, signedIn:false, search:'?view=map'}), {view:'map', explicit:true});
  assert.deepEqual(preferredView({stored:'map', signedIn:false, search:'?view=list'}), {view:'list', explicit:true});
  assert.equal(parseStoredView(null), null);
  assert.equal(parseStoredView('grid'), null);
  assert.equal(parseStoredView('map'), 'map');
  assert.equal(urlView('?view=list'), 'list');
  assert.equal(urlView('?a=1&view=MAP'), 'map');
  assert.equal(urlView('?view=grid'), null);
  assert.equal(urlView(''), null);
});

test('the scope summary names whose galaxies are on screen', () => {
  assert.equal(scopeSummary({scope:'all', count:4}), '4 个星系');
  assert.equal(scopeSummary({scope:'mine', count:1, clusterName:'数学', query:'几何'}), '1 个我的星系 · 数学星团 · 搜索「几何」');
});

test('“我的坐标” is only shown once there is a signed-in constellation', () => {
  assert.equal(mySeat(null, {id: 'user-1', children: [], tags: []}), null);
  assert.equal(mySeat({username: 'tester_1'}, null), null);
  assert.deepEqual(mySeat({username: 'tester_1'}, {id: 'user-1', children: [{}, {}], tags: ['数学']}),
    {label: '@ tester_1', meta: '2 个空间 · 1 个标签', spaces: 2, tags: 1});
  assert.deepEqual(mySeat({username: 'tester_1'}, {id: 'user-1', children: []}),
    {label: '@ tester_1', meta: '0 个空间', spaces: 0, tags: 0});
});

test('the dive eases stop where they should', () => {
  assert.equal(easeInCubic(0), 0);
  assert.equal(easeInCubic(1), 1);
  assert.equal(easeOutCubic(0), 0);
  assert.equal(easeOutCubic(1), 1);
  assert.ok(easeInCubic(0.5) < 0.5, 'accelerating: still slow at the midpoint');
  assert.ok(easeOutCubic(0.5) > 0.5, 'decelerating: already most of the way');
  assert.equal(easeInCubic(-1), 0, 'values are clamped, never extrapolated');
  assert.equal(easeOutCubic(2), 1);
  assert.equal(easeInCubic(undefined), 0);
});

test('the plan shortens when there is no star to fall into', () => {
  const dive = divePlan({ hasOrigin: true });
  assert.equal(dive.instant, false);
  assert.equal(dive.diveMs, DIVE_MS);
  assert.equal(dive.emergeMs, EMERGE_MS);
  assert.equal(dive.fov, DIVE_FOV);
  const route = divePlan({ hasOrigin: false });
  assert.equal(route.diveMs, BLINK_MS);
  assert.ok(route.diveMs < DIVE_MS);
  assert.equal(route.fov, 43, 'a route-led entry does not narrow the lens');
  assert.deepEqual(divePlan({ reducedMotion: true }), { instant: true, diveMs: 0, emergeMs: 0, veil: 0, fov: 43 });
});

test('the dive timeline swaps the scene at the darkest frame', () => {
  const plan = divePlan({ hasOrigin: true });
  const start = diveFrame({ elapsed: 0, plan });
  assert.equal(start.phase, 'dive');
  assert.equal(start.veil, 0);
  assert.equal(start.fov, 43);
  const swapped = diveFrame({ elapsed: DIVE_MS, plan });
  assert.equal(swapped.phase, 'emerge', 'the swap happens exactly at the end of the fall');
  assert.equal(swapped.veil, DIVE_VEIL, 'the veil peaks where the scene is rebuilt');
  assert.equal(swapped.fov, DIVE_FOV, 'the lens is narrowest at the same frame');
  const settled = diveFrame({ elapsed: DIVE_MS + EMERGE_MS, plan });
  assert.equal(settled.phase, 'emerge');
  assert.equal(settled.t, 1);
  assert.equal(settled.veil, 0);
  assert.equal(settled.fov, 43);
  assert.equal(diveFrame({ elapsed: DIVE_MS + EMERGE_MS + 5000, plan }).veil, 0, 'time never runs past the end');
  assert.equal(diveFrame({ elapsed: -10, plan }).veil, 0, 'negative time stays at the start');
});

test('the veil only brightens on the way in and only clears on the way out', () => {
  const plan = divePlan({ hasOrigin: true });
  let previous = -1;
  for (let step = 0; step <= 10; step++) {
    const frame = diveFrame({ elapsed: DIVE_MS * step / 10, plan });
    assert.ok(frame.veil >= previous, 'the fall brightens monotonically');
    previous = frame.veil;
  }
  previous = Infinity;
  for (let step = 0; step <= 10; step++) {
    const frame = diveFrame({ elapsed: DIVE_MS + EMERGE_MS * step / 10, plan });
    assert.ok(frame.veil <= previous, 'the reveal clears monotonically');
    previous = frame.veil;
  }
});

test('the fall decelerates into the star instead of slamming into it', () => {
  const plan = divePlan({ hasOrigin: true });
  const late = diveFrame({ elapsed: DIVE_MS * 0.9, plan });
  // easeInCubic was at 0.73 here: the camera was still at full speed one frame
  // before the swap, which is what made the arrival flash.
  assert.ok(late.eased > 0.95, 'almost the whole approach is spent before the last tenth');
  assert.equal(diveFrame({ elapsed: DIVE_MS * 0.5, plan }).eased, 0.5, 'the curve is symmetric');
  assert.equal(easeInOutCubic(0), 0);
  assert.equal(easeInOutCubic(1), 1);
  assert.equal(easeInOutCubic(-1), 0);
  assert.equal(easeInOutCubic(undefined), 0);
});

test('the arrival stays a wash, not a flash', () => {
  // At 6.5 units, with a 34 degree lens and a 0.55 wash, the additive halo of
  // the star covered the whole viewport for the last few frames.
  assert.ok(DIVE_DISTANCE >= 12, 'the fall stops far enough out that the halo is not the screen');
  assert.ok(DIVE_FOV >= 38, 'the lens narrows gently');
  assert.ok(DIVE_VEIL <= 0.45, 'the wash stays a wash');
  const plan = divePlan({ hasOrigin: true });
  assert.equal(diveFrame({ elapsed: DIVE_MS, plan }).veil, DIVE_VEIL, 'and still peaks at the swap');
});

test('reduced motion swaps the scene without any of it', () => {
  const frame = diveFrame({ elapsed: 0, plan: divePlan({ hasOrigin: true, reducedMotion: true }) });
  assert.deepEqual(frame, { phase: 'done', t: 1, eased: 1, veil: 0, fov: 43 });
});

test('the extent of a constellation is the farthest star from its middle', () => {
  assert.equal(constellationExtent([]), 0);
  assert.equal(constellationExtent([[3, 4, 0]]), 5);
  assert.equal(constellationExtent([[0, 0, 0], [6, 8, 0], [-30, 0, 0]]), 30);
  assert.equal(constellationExtent([null, ['a', 'b', 'c'], [1, 2]]), 0, 'junk rows are ignored');
});

test('the reveal frames the system for the lens and the viewport', () => {
  const wide = systemFraming({ extent: 30, fov: 43, aspect: 1.6 });
  assert.ok(wide > 60 && wide < 90, 'a 30-unit system needs a wide frame, got ' + wide);
  assert.ok(systemFraming({ extent: 30, fov: 43, aspect: 0.6 }) > wide, 'a portrait viewport has to back off further');
  assert.ok(systemFraming({ extent: 60, fov: 43, aspect: 1.6 }) > wide, 'a bigger system needs more room');
  assert.equal(systemFraming({ extent: 0, fov: 43, aspect: 1.6 }), SYSTEM_MIN_DISTANCE, 'a lone star never pulls the camera inside it');
  assert.equal(systemFraming({ extent: 10000, fov: 43, aspect: 1.6 }), SYSTEM_MAX_DISTANCE, 'the frame never runs away');
});

test('the bloom opens closer than the resting frame but outside the cloud', () => {
  const framed = systemFraming({ extent: 30, fov: 34, aspect: 1.6 });
  const reveal = revealDistance({ extent: 30, fov: 34, aspect: 1.6 });
  assert.ok(reveal < framed, 'the system starts larger than its resting frame');
  assert.ok(reveal >= 30 * 1.2, 'no star ends up behind the camera');
  assert.ok(revealDistance({ extent: 4, fov: 43, aspect: 1.6 }) >= 4 * 1.2);
  assert.equal(revealDistance({ extent: 10000, fov: 43, aspect: 1.6 }), SYSTEM_MAX_DISTANCE);
});
test('a framed system is slid clear of the panel that covers the left edge', () => {
  assert.equal(panelBias({ width: 1440, panel: 0 }), 0);
  assert.equal(panelBias(), 0, 'no panel, no bias');
  const desktop = panelBias({ width: 1440, panel: 338 });
  assert.ok(desktop > 0.1 && desktop < PANEL_MAX_BIAS, 'a 338px panel asks for a visible shift, got ' + desktop);
  assert.equal(panelBias({ width: 700, panel: 338 }), PANEL_MAX_BIAS, 'a narrow screen cannot push the system off the other side');
  assert.equal(panelBias({ width: 1440, panel: 100000 }), PANEL_MAX_BIAS, 'the bias is capped');
  assert.equal(panelBias({ width: 1440, panel: -5 }), 0, 'junk never leans the camera');
  assert.ok(panelBias({ width: 0, panel: 10 }) >= 0);
});

test('the settled frame keeps the whole system in view and off the panel', () => {
  const aspect = 1.6;
  const plain = frameSystem({ extent: 30, fov: 43, aspect });
  assert.equal(plain.distance, systemFraming({ extent: 30, fov: 43, aspect }));
  assert.equal(plain.offset, 0, 'no bias means no shift');
  const biased = frameSystem({ extent: 30, fov: 43, aspect, bias: panelBias({ width: 1440, panel: 338 }) });
  assert.equal(biased.distance, plain.distance, 'the bias moves the camera sideways, not back');
  assert.ok(biased.offset < 0, 'a positive bias moves the system to the right of the screen');
  const visible = 2 * plain.distance * Math.tan(43 * Math.PI / 360) * aspect;
  assert.ok(Math.abs(biased.offset) < visible / 2, 'the system never leaves the screen');
  const capped = frameSystem({ extent: 30, fov: 43, aspect, bias: 1 });
  assert.ok(Math.abs(capped.offset) <= visible * PANEL_MAX_BIAS + 1e-6, 'the shift is capped');
  const portrait = frameSystem({ extent: 30, fov: 43, aspect: 0.6, bias: 0.12 });
  assert.ok(Math.abs(portrait.offset) < Math.abs(biased.offset), 'a portrait viewport shows less width to share');
});

test('no star is cropped at rest, with or without the panel shift', () => {
  const tanY = Math.tan(43 * Math.PI / 360);
  // Twelve children put the farthest star about 24 units out, so that is the
  // widest system the framing has to hold on a phone as well as a desktop.
  for (const extent of [4, 12, 20, 24]) {
    for (const aspect of [0.46, 0.75, 1, 1.3, 1.6, 2.4]) {
      const bias = aspect > 1 ? panelBias({ width: 1440, panel: 338 }) : 0;
      const { distance, offset } = frameSystem({ extent, fov: 43, aspect, bias });
      assert.ok(extent <= distance * tanY + 1e-6, 'extent ' + extent + ' aspect ' + aspect + ' is cropped vertically');
      assert.ok(extent + Math.abs(offset) <= distance * tanY * aspect + 1e-6, 'extent ' + extent + ' aspect ' + aspect + ' is cropped horizontally');
    }
  }
});

test('the resting system sits in the middle of the area the panel leaves free', () => {
  const width = 1440, height = 900, panel = 338;
  const aspect = width / height;
  const { distance, offset } = frameSystem({ extent: 24, fov: 43, aspect, bias: panelBias({ width, panel }) });
  const tanX = Math.tan(43 * Math.PI / 360) * aspect;
  const ndc = -offset / (distance * tanX);
  const screenX = (0.5 + ndc / 2) * width;
  const free = panel + (width - panel) / 2;
  assert.ok(Math.abs(screenX - free) < 12, 'system centre lands at ' + screenX + 'px, the free area centre is ' + free + 'px');
  assert.ok(screenX > panel + 40, 'the system is clear of the panel');
});

test('the framing gives up before the camera runs away', () => {
  const huge = frameSystem({ extent: 400, fov: 43, aspect: 1.6 });
  assert.equal(huge.distance, SYSTEM_MAX_DISTANCE);
  assert.equal(frameSystem({ extent: 0, fov: 43, aspect: 1.6 }).distance, SYSTEM_MIN_DISTANCE);
});


