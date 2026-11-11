// Pure helpers behind the map/list switch and the editor draft store.
// No DOM access here: tests/view-state.test.mjs exercises every branch directly.
export const VIEW_KEY = 'xingyu.view.v1';
export const DRAFT_KEY = 'xingyu.draft.v1';
// localStorage quotas are small (often 5 MB) and every write is synchronous, so a
// large imported HTML page is not worth a frozen tab. Larger files are dropped
// from the draft and the editor asks for the file again.
export const DRAFT_HTML_LIMIT = 300000;

export function normalizeView(value) {
  return value === 'list' ? 'list' : 'map';
}

// Same parse, but "nothing was ever chosen" stays distinguishable from an
// explicit "map": that is what lets a first visit open on the list while a
// returning reader keeps the view they picked.
export function parseStoredView(raw) {
  return raw === 'list' || raw === 'map' ? raw : null;
}

// ?view=list wins over storage and is what a shared link uses.
export function urlView(search) {
  const match = /[?&]view=([a-z]+)/i.exec(String(search ?? ''));
  return match && /^(list|map)$/i.test(match[1]) ? match[1].toLowerCase() : null;
}

// Guests land on the list (nothing to fly to without an account), signed-in
// readers keep the map unless they explicitly saved the list.
export function preferredView({ stored, signedIn, search } = {}) {
  const fromUrl = urlView(search);
  if (fromUrl) return { view: fromUrl, explicit: true };
  const kept = parseStoredView(stored);
  if (kept) return { view: kept, explicit: true };
  return { view: signedIn ? 'map' : 'list', explicit: false };
}

// The list header shows "全部 / 我的"; the label follows the scope, not the view.
export function scopeSummary({ scope, count, clusterName = '', query = '' } = {}) {
  const base = scope === 'mine' ? `${count} 个我的星系` : `${count} 个星系`;
  const parts = [base];
  if (clusterName) parts.push(`${clusterName}星团`);
  if (query) parts.push(`搜索「${query}」`);
  return parts.join(' · ');
}

// "作品" is the content scope:最新公开的文案、画稿、互动页面与笔记。
export function worksSummary({ count = 0, kindLabel = '' } = {}) {
  const base = `${count} 个作品`;
  return kindLabel ? `${base} · 只看${kindLabel}` : base;
}

// The works feed can be narrowed to one kind; '' means everything.
export const WORK_KINDS = [
  { kind: '', label: '全部' },
  { kind: 'book', label: '笔记' },
  { kind: 'writing', label: '文案' },
  { kind: 'drawing', label: '画稿' },
  { kind: 'html', label: '互动页面' },
];
export function normalizeWorkKind(value) {
  return WORK_KINDS.some(item => item.kind === value) ? value : '';
}
export function workKindLabel(kind) {
  const hit = WORK_KINDS.find(item => item.kind === kind);
  return hit ? hit.label : '全部';
}

// One work card: what it is, whose it is, how it starts.
export function workCardLabel(space = {}) {
  const parts = [String(space.kindLabel ?? '空间'), String(space.title ?? '')];
  if (space.owner) parts.push(`@ ${space.owner}`);
  return parts.join('，');
}

// A card preview stays one short line, even when the writing is long.
export function workPreview(space = {}) {
  const text = String(space.preview ?? '').replace(/\s+/g, ' ').trim();
  return text.length > 96 ? `${text.slice(0, 96)}…` : text;
}
// Everything setView() needs to keep the toggle button and both surfaces in sync.
// "我的坐标" is the signed-in reader's own constellation, kept next to the list
// so it is reachable without hunting for one star among hundreds.
export function mySeat(user, node) {
  if (!user || !node) return null;
  const spaces = Array.isArray(node.children) ? node.children.length : 0;
  const tags = Array.isArray(node.tags) ? node.tags.length : 0;
  const parts = [`${spaces} 个空间`];
  if (tags) parts.push(`${tags} 个标签`);
  return { label: `@ ${user.username ?? ''}`, meta: parts.join(' · '), spaces, tags };
}

export function viewControls(view) {
  const list = view === 'list';
  return {
    label: list ? '星图' : '列表',
    title: list ? '切换到星图视图' : '切换到列表视图',
    pressed: list,
    listHidden: !list,
    mapHidden: list,
  };
}

export function listSummary({ count = 0, clusterName = '', query = '' } = {}) {
  const parts = [`${count} 个星系`];
  if (clusterName) parts.push(`${clusterName}星团`);
  if (query) parts.push(`搜索「${query}」`);
  return parts.join(' · ');
}

export function cardLabel(node = {}) {
  const tags = Array.isArray(node.tags) ? node.tags.length : 0;
  const children = Array.isArray(node.children) ? node.children.length : 0;
  const parts = [String(node.name ?? ''), `@ ${node.owner ?? ''}`];
  if (tags) parts.push(`${tags} 个标签`);
  parts.push(`${children} 个空间`);
  return parts.join('，');
}

export function draftPayload({ mode, name, bio, tags, template, html } = {}) {
  const str = value => String(value ?? '');
  const page = str(html);
  const kept = page.length <= DRAFT_HTML_LIMIT;
  return {
    version: 1,
    mode: mode === 'child' ? 'child' : mode === 'edit' ? 'edit' : 'create',
    name: str(name),
    bio: str(bio),
    tags: str(tags),
    template: str(template) || 'journal',
    html: kept ? page : '',
    htmlDropped: !kept,
  };
}

// A draft with nothing typed into it must not resurrect an empty dialog later.
export function draftIsEmpty(draft) {
  if (!draft || typeof draft !== 'object') return true;
  return ![draft.name, draft.bio, draft.tags, draft.html].some(value => String(value ?? '').trim());
}

export function readDraft(raw) {
  let draft;
  try {
    draft = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!draft || typeof draft !== 'object' || draft.version !== 1 || draftIsEmpty(draft)) return null;
  return {
    version: 1,
    mode: draft.mode === 'child' ? 'child' : draft.mode === 'edit' ? 'edit' : 'create',
    name: String(draft.name ?? ''),
    bio: String(draft.bio ?? ''),
    tags: String(draft.tags ?? ''),
    template: String(draft.template ?? '') || 'journal',
    html: String(draft.html ?? ''),
    htmlDropped: Boolean(draft.htmlDropped),
  };
}

export function draftNotice(draft = {}) {
  return draft.htmlDropped
    ? '已恢复上次未保存的草稿；HTML 文件较大，未随草稿保存，请重新选择文件。'
    : '已恢复上次未保存的草稿。';
}

// --- the dive between the world map and one constellation -----------------
// Entering a space used to swap the scene in a single frame, so the camera
// merely drifted back out of a constellation that had already been replaced.
// The transition is two segments: accelerate into the star, swap the scene at
// the closest frame behind a light veil, then ease out of the new one.
// The fall stops well short of the star on purpose. A star's halo sprite is a
// few units wide and drawn with additive blending, so at 6.5 units the glow
// covered the whole viewport and the last frames read as a white flash. Stopping
// further out keeps the star a large disc instead of the entire screen, and the
// wash below is weaker for the same reason.
export const DIVE_MS = 760;
export const EMERGE_MS = 900;
export const DIVE_DISTANCE = 15;
export const DIVE_FOV = 40;
export const DIVE_VEIL = 0.42;
export const BLINK_MS = 260;

const unit = value => Math.min(1, Math.max(0, Number.isFinite(value) ? value : 0));

export function easeInCubic(t) {
  const value = unit(t);
  return value * value * value;
}
export function easeOutCubic(t) {
  const value = unit(t);
  return 1 - (1 - value) * (1 - value) * (1 - value);
}
// The dive used to accelerate the whole way in, so the camera hit the star at
// full speed and the frame before the swap looked like a flash. Easing both ends
// makes it land instead of slam. easeInCubic stays exported for the tests that
// document the old curve and for anyone reusing it elsewhere.
export function easeInOutCubic(t) {
  const value = unit(t);
  return value < 0.5 ? 4 * value * value * value : 1 - Math.pow(-2 * value + 2, 3) / 2;
}

// No origin means the space was opened by a route (a shared link or a page
// reload): there is no star to fall into, so the scene is swapped behind a
// short blink and the new map unfolds from wherever the camera was.
export function divePlan({ hasOrigin = true, reducedMotion = false } = {}) {
  if (reducedMotion) return { instant: true, diveMs: 0, emergeMs: 0, veil: 0, fov: 43 };
  if (!hasOrigin) return { instant: false, diveMs: BLINK_MS, emergeMs: 620, veil: DIVE_VEIL * 0.8, fov: 43 };
  return { instant: false, diveMs: DIVE_MS, emergeMs: EMERGE_MS, veil: DIVE_VEIL, fov: DIVE_FOV };
}

// What the render loop needs for one frame of the transition: which segment,
// how far along it is, and the eased values for the camera, the lens and the
// veil. Pure so tests can walk the timeline without a WebGL context.
export function diveFrame({ elapsed = 0, plan = {} } = {}) {
  const { instant = false, diveMs = DIVE_MS, emergeMs = EMERGE_MS, veil = DIVE_VEIL, fov = DIVE_FOV } = plan;
  if (instant) return { phase: 'done', t: 1, eased: 1, veil: 0, fov: 43 };
  const time = Math.max(0, elapsed);
  if (time < diveMs) {
    const t = diveMs > 0 ? time / diveMs : 1;
    const eased = easeInOutCubic(t);
    return { phase: 'dive', t, eased, veil: veil * eased, fov: 43 + (fov - 43) * eased };
  }
  const span = Math.max(emergeMs, 1);
  const t = Math.min(1, (time - diveMs) / span);
  const eased = easeOutCubic(t);
  return { phase: 'emerge', t, eased, veil: veil * (1 - t), fov: fov + (43 - fov) * eased };
}

// --- entering a constellation in place ------------------------------------
// Every constellation is built around the origin of its own map, so swapping
// the scene used to drop the reader at the world overview and the new galaxy
// then appeared wherever the camera came to rest: it looked as if the galaxy
// popped up in the middle of the world instead of opening where the star was.
// The transition now pins the new group onto the clicked star, blooms it there
// and slides the group back to the origin while the camera pulls out.
export const SYSTEM_FILL = 0.92;        // share of the short screen axis the system covers when framed
export const SYSTEM_REVEAL = 0.8;       // the bloom starts closer than a legible frame, then pulls out
export const SYSTEM_MIN_DISTANCE = 22;
export const SYSTEM_MAX_DISTANCE = 170;

export function constellationExtent(points = []) {
  let extent = 0;
  for (const point of points) {
    if (!Array.isArray(point) || point.length < 3) continue;
    const distance = Math.hypot(Number(point[0]) || 0, Number(point[1]) || 0, Number(point[2]) || 0);
    if (Number.isFinite(distance)) extent = Math.max(extent, distance);
  }
  return extent;
}

// How far the camera must sit from the centre of a system for the whole system
// to fit the screen. The fov is vertical, so a portrait viewport is limited by
// its width instead; `fill` is the share of that short half-axis the system may
// cover, which is why the distance divides by it. (It used to multiply, which
// put the outer stars 8% outside the frame.)
export function systemFraming({ extent = 0, fov = 43, aspect = 1.6, fill = SYSTEM_FILL } = {}) {
  const radius = Math.max(Number(extent) || 0, 4);
  const degrees = Math.min(100, Math.max(10, Number(fov) || 43));
  const lens = Math.tan(degrees * Math.PI / 360);
  const span = lens * Math.min(1, Math.max(0.35, Number(aspect) || 1));
  const share = Math.min(1.4, Math.max(0.4, Number(fill) || SYSTEM_FILL));
  const distance = radius / Math.max(share * span, 0.05);
  return Math.min(SYSTEM_MAX_DISTANCE, Math.max(SYSTEM_MIN_DISTANCE, Math.round(distance * 10) / 10));
}

// The reveal starts a little inside the legible frame so the system reads as
// something the reader flew into; it never starts inside the cloud itself,
// where the nearest stars would be behind the camera.
export function revealDistance({ extent = 0, fov = 43, aspect = 1.6 } = {}) {
  const radius = Math.max(Number(extent) || 0, 4);
  const framed = systemFraming({ extent, fov, aspect }) * SYSTEM_REVEAL;
  return Math.round(Math.min(SYSTEM_MAX_DISTANCE, Math.max(radius * 1.2, framed)) * 10) / 10;
}

// --- keeping a framed system clear of the side panel ----------------------
// On a wide screen the galaxy panel covers the left edge of the canvas, so a
// system framed on the screen centre reads as if it sat under the panel. The
// camera is slid along its own right axis by the share of the viewport the
// panel takes, which moves the stars into the area the reader can actually see.
export const PANEL_MAX_BIAS = 0.16;      // never push the system further than this share of half the width

export function panelBias({ width = 1440, panel = 0 } = {}) {
  const span = Math.max(Number(width) || 0, 1);
  const hidden = Math.min(Math.max(Number(panel) || 0, 0), span * 0.42);
  return Math.min(PANEL_MAX_BIAS, hidden / 2 / span);
}

// The resting camera for one constellation: far enough back for all of it to
// fit, and slid sideways to clear the panel. A positive offset moves the
// system towards the right edge of the screen, so apply it on the camera's
// right axis (cross of world-up and the view direction).
export function frameSystem({ extent = 0, fov = 43, aspect = 1.6, fill = SYSTEM_FILL, bias = 0 } = {}) {
  const radius = Math.max(Number(extent) || 0, 4);
  const degrees = Math.min(100, Math.max(10, Number(fov) || 43));
  const lens = Math.tan(degrees * Math.PI / 360);
  const wide = Math.max(0.35, Number(aspect) || 1);
  const share = Math.min(PANEL_MAX_BIAS, Math.max(0, Number(bias) || 0));
  let distance = systemFraming({ extent, fov, aspect, fill });
  if (share) {
    // The camera is slid sideways by `share` of the full width, so the free half
    // of the frame has to hold the system plus that shift, with a small margin.
    const across = Math.max(0.4, 1 - 2 * share - 0.03);
    const room = radius / Math.max(wide * across * lens, 0.05);
    distance = Math.round(Math.min(SYSTEM_MAX_DISTANCE, Math.max(distance, room)) * 10) / 10;
  }
  const visible = 2 * distance * lens * wide;
  return { distance, offset: share ? -share * visible : 0 };
}

