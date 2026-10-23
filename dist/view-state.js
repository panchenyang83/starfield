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

// Everything setView() needs to keep the toggle button and both surfaces in sync.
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
