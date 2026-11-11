import { clusters, demoNodes, relatedNodes, filterNodes, createPersonalNode, validateStoredPersonal } from './model.js';
import { createUniverse } from './scene.js';
import { AccountClient, mergeNodes, legacyImportCandidate, validateCredentials } from './account.js';
import { createSpaceUI } from './spaces.js';
import { createDemoSpaces } from './demo-spaces.js';
import { createPanelControls } from './panels.js';
import { VIEW_KEY, DRAFT_KEY, normalizeView, preferredView, viewControls, scopeSummary, cardLabel, mySeat, draftPayload, draftIsEmpty, readDraft, draftNotice, WORK_KINDS, normalizeWorkKind, workKindLabel } from './view-state.js';

const $ = id => document.getElementById(id);
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const STORE = 'xingyu.personal.v1';
let personal = null, legacyPersonal = null, publicNodes = [], universe = null, selected = null, cluster = 'all', autoRotate = !reduced;
let editorMode = 'create', template = 'journal', importedHtml = '', importedName = '', toastTimer, fileGeneration = 0;
const account = new AccountClient();
const panels=createPanelControls({detail:$('detailPanel')});
panels.bindLeft(document.querySelector('.left-rail'),'星海导航');
const demoSpaces=createDemoSpaces(demoNodes);
let spacesUI=null,worldView=null;
const mapViews=new Map();
let accountReady=false, accountBusy=false, authMode='login', afterAuthAction=null, publicGeneration=0, spaceGeneration=0;
let editorRevision=null, editorOwner=null, saving=false, conflict=false, fileReading=false, editorGeneration=0, accountProblem='';
let viewMode='map', lastFiltered=[], editorDirty=false, draftTimer;
let listScope='all', viewExplicit=false, searchToken=0, searchTimer, searchSpacesBox=null;
let works=null, worksLoading=false, worksToken=0, worksKind='';
const text = (tag, content, className) => { const el = document.createElement(tag); el.textContent = content; if (className) el.className = className; return el; };
const button = (content, className, action) => { const el = text('button', content, className); el.type = 'button'; el.addEventListener('click', action); return el; };
const escapeHtml = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function notify(message) { $('toast').textContent = message; $('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('toast').hidden = true, 4000); }
try { const saved = JSON.parse(localStorage.getItem(STORE) || 'null'); if (validateStoredPersonal(saved)) legacyPersonal = saved; else if(saved) notify('旧星系格式不完整，原始内容仍保留在浏览器中。'); } catch { notify('此浏览器暂时无法读取旧星系。'); }
let nodes = [...demoNodes];
const isOwn = node => Boolean(account.user && personal && node?.id === personal.id);
function rebuildNodes() {
  const selectedId=selected?.id;
  nodes=mergeNodes(demoNodes,publicNodes,personal);if(!spacesUI?.active)universe?.setNodes(nodes);renderClusters();if(!spacesUI?.active)applyFilters();
  selected=nodes.find(node=>node.id===selectedId)||demoNodes[0];renderDetail();
  $('myNav').classList.toggle('active',isOwn(selected));$('exploreNav').classList.toggle('active',!isOwn(selected));
}

function applyFilters() {
  const list = filterNodes(nodes, { query: $('search').value.trim(), cluster });
  universe?.setFilter(list.map(n => n.id));
  renderSearch(list);
  document.querySelectorAll('.cluster-item').forEach(el => el.classList.toggle('active', el.dataset.cluster === cluster));
  $('nodeCount').textContent = list.length;
  lastFiltered = list;
  if (viewMode === 'list') renderList(list);
  else if (!universe) setView('list');
}
function renderSearch(list) {
  const query = $('search').value.trim();
  const box = $('searchResults'); box.replaceChildren(); box.hidden = !query;
  box.setAttribute('aria-label', query ? `搜索结果，${list.length} 条` : '搜索结果');
  if (!query) { searchToken++; searchSpacesBox = null; return; }
  if (!list.length) box.append(text('div', '还没有找到这颗星。试试“数学”“音乐”，或切换到全部星团。', 'empty-search'));
  list.slice(0, 8).forEach(n => { const el = button('', 'search-result', () => { selectNode(n); box.hidden = true; $('search').blur(); }); el.append(text('span', n.name), text('small', `${n.owner} · ${n.tags.join(' / ')}`)); box.append(el); });
  if (list.length > 8) box.append(text('div', `找到 ${list.length} 个星系，显示前 8 个`, 'empty-search'));
  const spaces = text('div', '', 'search-spaces'); spaces.id = 'searchSpaces'; spaces.hidden = true; box.append(spaces);
  // Held directly: the dropdown is rebuilt on every keystroke, so an id lookup
  // would race the next render.
  searchSpacesBox = spaces;
  scheduleSpaceSearch(query);
}
// Galaxies come from the nodes already in memory, so they answer instantly;
// rooms and notes need one bounded request. A late answer is dropped by token.
function scheduleSpaceSearch(query) {
  const token = ++searchToken;
  clearTimeout(searchTimer);
  if (!query) return;
  searchTimer = setTimeout(async () => {
    let body;
    try {
      const response = await fetch('/api/search?q=' + encodeURIComponent(query), {headers:{Accept:'application/json'}});
      if (token !== searchToken || !response.ok) return;
      body = await response.json();
    } catch { return; }
    if (token !== searchToken) return;
    paintSpaces(body && body.spaces);
  }, 250);
}
function paintSpaces(rows) {
  const box = searchSpacesBox; if (!box) return;
  const found = Array.isArray(rows) ? rows : [];
  box.replaceChildren(); box.hidden = !found.length;
  if (!found.length) return;
  box.append(text('div', '书房与空间', 'search-group-label'));
  found.forEach(space => {
    const el = button('', 'search-result', () => {
      $('searchResults').hidden = true; $('search').blur();
      if (spacesUI) spacesUI.go(space.id); else notify('这个空间暂时打不开。');
    });
    el.append(text('span', space.title), text('small', `@ ${space.owner} · ${space.kindLabel}${space.match === 'text' ? ' · 正文命中' : ''}`));
    box.append(el);
  });
}
function setCluster(id) {
  cluster = id; applyFilters();
  const item = clusters.find(c => c.id === id);
  $('viewLabel').textContent = item ? `${item.name}星团` : '全域星图';
  $('viewEnglish').textContent = item ? item.en.toUpperCase() : 'THE OBSERVABLE UNIVERSE';
  if (item) { universe?.focusCluster(id); const first = filterNodes(nodes,{cluster:id})[0]; if(first) selectNode(first,false); }
  else universe?.reset();
}
function renderClusters() {
  const box = $('clusterList'); box.replaceChildren();
  const all = [{id:'all',name:'全部',en:'All stars',color:'#bad2ff'}, ...clusters];
  all.forEach(c => { const count = c.id === 'all' ? nodes.length : nodes.filter(n=>n.cluster === c.id).length;
    const el = button('', `cluster-item${cluster === c.id ? ' active' : ''}`, () => setCluster(c.id));
    el.dataset.cluster = c.id; el.style.setProperty('--cluster-color', c.color);
    el.append(text('span', c.id === 'all' ? '✧' : '✦','cluster-spark'), text('span',c.name,'cluster-name'), text('small',c.en), text('span',String(count).padStart(2,'0'),'cluster-number')); box.append(el);
  });
}
// The map is the default view; the list is the same data in a form that works
// without WebGL, without a mouse, and for anyone who would rather read than fly.
// A first visit opens on the list (a guest has nothing to fly to yet); an
// explicit choice, a ?view= link or an existing account keeps the map.
function storedView(){
  let stored=null; try { stored=localStorage.getItem(VIEW_KEY); } catch {}
  const choice=preferredView({stored,signedIn:Boolean(account.user),search:location.search});
  viewExplicit=choice.explicit;
  return choice.view;
}
function setView(view,{focus=false}={}) {
  viewMode = universe ? normalizeView(view) : 'list';
  const controls = viewControls(viewMode);
  document.body.classList.toggle('list-view', viewMode === 'list');
  $('fallback').hidden = controls.listHidden;
  $('universe').setAttribute('aria-hidden', String(controls.mapHidden));
  $('viewToggle').disabled = !universe;
  $('viewToggle').setAttribute('aria-pressed', String(controls.pressed));
  $('viewToggle').setAttribute('aria-label', universe ? controls.title : '此设备暂时无法显示三维星图');
  $('viewToggle').title = universe ? controls.title : '此设备暂时无法显示三维星图';
  $('viewToggleLabel').textContent = universe ? controls.label : '列表';
  if (viewMode === 'list') { renderList(filterNodes(nodes,{query:$('search').value.trim(),cluster})); if (focus) focusFirstCard(); }
  else if (focus) $('viewToggle').focus();
  // Only a real choice is remembered; an automatic landing stays automatic so
  // signing in later can still open the map.
  if (viewExplicit) try { localStorage.setItem(VIEW_KEY, viewMode); } catch {}
}
function makeCard(n, className = 'star-card') {
  const card = button('', className, () => selectNode(n, false));
  card.dataset.nodeId = n.id;
  card.setAttribute('aria-label', cardLabel(n));
  if (selected?.id === n.id) card.setAttribute('aria-current', 'true');
  const head = text('span', '', 'star-card-head');
  head.append(text('span', n.name, 'star-card-name'), text('span', `@ ${n.owner}`, 'star-card-owner'));
  const meta = text('span', '', 'star-card-meta');
  (n.tags || []).forEach(t => meta.append(text('span', `#${t}`, 'star-card-tag')));
  meta.append(text('span', isOwn(n) ? '我的星系' : demoNodes.some(d => d.id === n.id) ? '示例' : '用户星系', 'star-card-kind'),
              text('span', `${n.children.length} 个空间`, 'star-card-count'));
  card.append(head, text('span', n.bio || '这颗星还没有写下介绍。', 'star-card-bio'), meta);
  return card;
}
function renderRecent(list) {
  const strip = $('recentStrip'), cards = $('recentCards');
  // Demo profiles are always present, so "recently lit" only means real
  // accounts, kept in the newest-first order /api/nodes returned.
  const recent = listScope === 'mine' || listScope === 'works' ? [] : list.filter(n => !demoNodes.some(d => d.id === n.id)).slice(0, 5);
  strip.hidden = !recent.length;
  cards.replaceChildren();
  recent.forEach(n => { const row = text('div', '', 'recent-row'); row.setAttribute('role', 'listitem'); row.append(makeCard(n, 'star-card recent-card')); cards.append(row); });
}
function renderMySeat() {
  const seat = $('mySeat'), info = mySeat(account.user, personal);
  if (!info) { seat.hidden = true; return; }
  seat.hidden = false;
  $('mySeatName').textContent = info.label;
  $('mySeatMeta').textContent = info.meta;
}
function setScope(scope) {
  listScope = ['mine','works'].includes(scope) ? scope : 'all';
  for (const name of ['scopeAll','scopeMine','scopeWorks']) {
    const on = (name === 'scopeAll' && listScope === 'all') || (name === 'scopeMine' && listScope === 'mine') || (name === 'scopeWorks' && listScope === 'works');
    $(name).classList.toggle('active', on);
    $(name).setAttribute('aria-pressed', String(on));
  }
  if (listScope === 'mine' && !account.user) notify('登录后可以在这里整理自己的星系。');
  $('workKinds').hidden = listScope !== 'works';
  renderList(lastFiltered);
}

// The works scope can be narrowed to one kind; the server does the filtering,
// the chips only remember the choice.
function setWorksKind(kind) {
  const next = normalizeWorkKind(kind);
  if (next === worksKind) return;
  worksKind = next;
  works = null;
  for (const chip of document.querySelectorAll('#workKinds .work-kind')) {
    const on = normalizeWorkKind(chip.dataset.kind) === worksKind;
    chip.classList.toggle('active', on);
    chip.setAttribute('aria-pressed', String(on));
  }
  if (listScope === 'works') { paintWorks(); loadWorks(); }
}

// One work card: a button, so it is reachable by keyboard like the galaxy cards.
function makeWorkCard(space) {
  const card = button('', 'star-card work-card', () => spacesUI.go(space.id));
  card.dataset.spaceId = space.id;
  card.setAttribute('aria-label', workCardLabel(space));
  const head = text('span', '', 'work-card-head');
  head.append(text('span', space.kindLabel || '空间', 'work-card-kind'), text('span', `@ ${space.owner}`, 'work-card-owner'));
  card.append(head, text('span', space.title || '无题', 'star-card-name'));
  const preview = workPreview(space);
  card.append(text('span', preview || '这个作品没有文字摘要。', 'star-card-bio'));
  return card;
}

// The works feed is fetched once per visit and reused; a late answer from an
// older activation is dropped by comparing the token.
function paintWorks(error) {
  const box = $('fallbackNodes'); box.replaceChildren();
  if (error) { box.append(text('p', error, 'star-list-empty')); return; }
  if (!works) { box.append(text('p', '正在读取最近作品…', 'star-list-empty')); return; }
  if (!works.length) {
    const label = workKindLabel(worksKind);
    box.append(text('p', worksKind ? `还没有公开的${label}。换个类型看看，或者自己写一个。` : '还没有公开的作品。打开一本书房，写下第一段。', 'star-list-empty'));
    $('listSummary').textContent = worksSummary({ count: 0, kindLabel: worksKind ? label : '' });
    return;
  }
  works.forEach(space => { const row = text('div', '', 'star-card-row'); row.setAttribute('role', 'listitem'); row.append(makeWorkCard(space)); box.append(row); });
  $('listSummary').textContent = worksSummary({ count: works.length, kindLabel: worksKind ? workKindLabel(worksKind) : '' });
}

async function loadWorks() {
  if (worksLoading) return;
  worksLoading = true;
  const token = ++worksToken;
  try {
    const query = worksKind ? `&kind=${encodeURIComponent(worksKind)}` : '';
    const response = await fetch(`/api/gallery?limit=20${query}`, { headers: { Accept: 'application/json' } });
    if (!response.ok) throw new Error('作品暂时读取不到。');
    const body = await response.json();
    if (token !== worksToken) return;
    works = body.spaces || [];
    if (listScope === 'works') paintWorks();
  } catch (error) {
    if (token === worksToken && listScope === 'works') paintWorks('作品暂时读取不到，请稍后再试。');
  } finally {
    worksLoading = false;
  }
}

function renderList(list) {
  lastFiltered = list;
  const item = clusters.find(c => c.id === cluster);
  const visible = listScope === 'mine' ? list.filter(isOwn) : list;
  $('listTitle').textContent = listScope === 'mine' ? '我的星系' : listScope === 'works' ? '最近作品' : item ? `${item.name}星团` : '全部星海';
  $('listSummary').textContent = listScope === 'works'
    ? (works ? worksSummary({ count: works.length, kindLabel: worksKind ? workKindLabel(worksKind) : '' }) : '正在读取最近作品…')
    : universe
      ? scopeSummary({scope:listScope, count:visible.length, clusterName:item ? item.name : '', query:$('search').value.trim()})
      : `${visible.length} 个星系 · 此设备暂时无法显示三维星图，已停在列表视图`;
  renderRecent(list);
  renderMySeat();
  const box = $('fallbackNodes'); box.replaceChildren();
  if (listScope === 'works') { paintWorks(); if (!works) loadWorks(); return; }
  if (listScope === 'mine' && !account.user) { box.append(text('p','登录后可以在这里整理自己的星系。','star-list-empty')); return; }
  if (!visible.length) { box.append(text('p','没有找到符合条件的星系。试试清空搜索，或切回“全部”。','star-list-empty')); return; }
  visible.forEach(n => { const row = text('div','','star-card-row'); row.setAttribute('role','listitem'); row.append(makeCard(n)); box.append(row); });
}
function focusFirstCard(){ requestAnimationFrame(()=>{ const first = $('fallbackNodes').querySelector('.star-card'); if (first) first.focus(); }); }
function syncListSelection(){ $('fallbackNodes').querySelectorAll('.star-card').forEach(card => { if (card.dataset.nodeId === selected?.id) card.setAttribute('aria-current','true'); else card.removeAttribute('aria-current'); }); }
function selectNode(node, fly = true) {
  if (fly && !filterNodes(nodes, {query:$('search').value.trim(),cluster}).some(n=>n.id===node.id)) {
    $('search').value=''; if(cluster!=='all'&&cluster!==node.cluster) cluster='all'; applyFilters();
  }
  selected = node;
  panels.openDetail();
  if (fly) universe?.focusNode(node.id);
  renderDetail();
  if (viewMode === 'list') syncListSelection();
  $('myNav').classList.toggle('active', isOwn(node));
  $('exploreNav').classList.toggle('active', !isOwn(node));
}
function renderDetail() {
  if (!selected) return;
  const n = selected, own = isOwn(n), example=demoNodes.some(node=>node.id===n.id), box = $('detailPanel'); box.replaceChildren();
  panels.addDetailClose();
  const eye = text('div','', 'panel-eyebrow'); eye.append(text('span',own ? 'YOUR CONSTELLATION' : 'A NEARBY SOUL'),text('span',own?'我的星系':example?'示例节点':'用户星系','sample-label')); box.append(eye);
  const head = text('div','','person-head'), title = text('div','','person-title'); title.append(text('h2',n.name),text('small',`@ ${n.owner}`)); head.append(text('div',n.owner.slice(0,1),'person-avatar'),title); box.append(head,text('p',n.bio,'node-bio'));
  const tags = text('div','','tags'); n.tags.forEach(t=>tags.append(button(`# ${t}`,'tag',()=>{$('search').value=t;cluster='all';applyFilters();$('search').focus();}))); box.append(tags);
  box.append(text('div','','detail-divider'));
  const spaces=text('section','','spaces-section'), heading=text('div',example?'这片星系的入口':'星系里的空间','minor-heading'); heading.append(text('small',`${String(n.children.length).padStart(2,'0')} SPACES`)); spaces.append(heading);
  const enter=button('','visit-button enter-universe',()=>spacesUI.openRoot(n));enter.append(text('span','✧ 全局进入星系'),text('span','↗'));spaces.append(enter);
  if(example)spaces.append(text('p','可进入书房、手记、画稿与下一层星系。虚构示例，只读体验。','universe-entry-note'));
  n.children.forEach(c=>{ const el=button('','space-item',()=>visitSpace(n,c)); el.append(text('span',({study:'▤',writing:'✎',drawing:'◈',galaxy:'✧'})[c.kind]||({math:'∑',gallery:'◇',music:'♪',journal:'✧'})[c.template]||'✧','space-symbol'),text('span',c.title),text('small','↗')); spaces.append(el); });
  box.append(spaces);
  if(own){const actions=text('div','','own-actions');actions.append(button('编辑星系','',()=>openEditor('edit')),button('＋ 添加子节点','',()=>openEditor('child')),button('删除星系','sp-danger',()=>spacesUI.deleteRoot(n).catch(error=>notify(error.message))));box.append(actions);}
  box.append(text('div','','detail-divider'));
  const relatedSection=text('section','','related-section'), rh=text('div','顺着引力，遇见','minor-heading');rh.append(text('small','RESONANCE'));relatedSection.append(rh);
  relatedNodes(n,nodes,3).forEach(({node,reason})=>{const el=button('','related-item',()=>{if(cluster!=='all'&&node.cluster!==cluster){cluster='all';applyFilters();}selectNode(node);});const dot=text('span','','related-dot');dot.style.setProperty('--dot-color',node.color);const content=text('span','');content.append(text('strong',node.name),text('small',reason));el.append(dot,content,text('span','↗','related-arrow'));relatedSection.append(el);});box.append(relatedSection);
  const coordinates=text('div','','coordinate'); coordinates.append(text('span',`X ${n.position[0].toFixed(1)}   Y ${n.position[1].toFixed(1)}   Z ${n.position[2].toFixed(1)}`),text('span','✧'));box.append(coordinates);
}

function setAccountBusy(value) {
  accountBusy=value;
  $('accountDialog').setAttribute('aria-busy',String(value));
  $('accountDialog').querySelectorAll('button,input').forEach(el=>{if(el.id!=='closeAccount')el.disabled=value;});
  $('accountBtn').disabled=value||saving;
  $('importLegacyBtn').disabled=value||!$('confirmPublicImport').checked;
  $('authSubmit').textContent=value?'正在连接星海…':authMode==='register'?'注册，获得我的坐标 ↗':'登录，回到我的星系 ↗';
  $('passwordSubmit').textContent=value?'正在保存…':'保存新密码';
}
function renderAccount() {
  const signed=Boolean(account.user);
  $('accountSignedOut').hidden=signed;$('accountSignedIn').hidden=!signed;
  $('accountLabel').textContent=signed?account.user.username:'登录 / 注册';
  $('accountBtn').setAttribute('aria-label',signed?`账号：${account.user.username}`:'注册或登录账号');
  $('accountTitle').textContent=signed?'属于你的星海':'在星海，留下坐标';
  $('accountIntro').textContent=signed?'你的星系保存在服务器，登录后可继续整理。':'注册一个账号，让你的星系在不同设备之间相遇。';
  $('retryAccount').hidden=accountReady;
  if(signed){
    $('signedInUsername').textContent=`@ ${account.user.username}`;
    $('accountNodeStatus').textContent=personal?`「${personal.name}」已公开，拥有 ${personal.children.length} 个空间。保存的内容对所有访客可见。`:'你的坐标已经就绪。创建一个公开星系，让同频的人找到你。';
    $('accountMyNode').textContent=personal?'前往我的星系 ↗':'点亮我的第一片星系 ↗';
  }
  const canImport=signed && legacyPersonal && !personal;
  $('legacyImport').hidden=!canImport;
  if(canImport)$('legacyDescription').textContent=`「${legacyPersonal.name}」 · ${legacyPersonal.children.length} 个空间。你可以先选择导入，再继续编辑。`;
  $('cloudStatus').textContent=!accountReady?'账号服务暂未连接 · 可继续探索示例星海':`${publicNodes.length} 个用户星系 · 示例与真实节点已标明`;
  setAccountBusy(accountBusy);
}
function setAuthMode(mode) {
  authMode=mode;$('accountError').textContent='';
  $('confirmPasswordField').hidden=mode!=='register';$('accountConfirm').required=mode==='register';
  $('registrationNote').hidden=mode!=='register';
  $('accountPassword').autocomplete=mode==='register'?'new-password':'current-password';
  $('accountPassword').placeholder=mode==='register'?'10–128 个字符':'请输入密码';
  $('accountPassword').value='';$('accountConfirm').value='';
  for(const [id,value] of [['loginTab','login'],['registerTab','register']]){$(id).classList.toggle('selected',mode===value);$(id).setAttribute('aria-pressed',String(mode===value));}
  setAccountBusy(accountBusy);
}
function openAccount(action=null) {
  afterAuthAction=action;$('accountError').textContent=accountProblem;
  renderAccount();if(!$('accountDialog').open)$('accountDialog').showModal();
}
function syncSession() {personal=account.node;accountReady=true;accountProblem='';rebuildNodes();renderAccount();spacesUI?.ready();spacesUI?.accountChanged();if(!viewExplicit&&account.user&&viewMode!=='map')setView('map');}
function expireSession() {
  account.epoch++;account.user=null;account.csrfToken=null;account.node=null;personal=null;
  rebuildNodes();renderAccount();
  spacesUI?.accountChanged();
}
async function connectAccounts() {
  if(accountBusy||saving)return;
  setAccountBusy(true);$('accountError').textContent='';
  try{await account.refreshSession();syncSession();}
  catch(err){if(err.code!=='stale'){accountReady=false;accountProblem=err.message;$('accountError').textContent=err.message;renderAccount();}}
  finally{setAccountBusy(false);spacesUI?.ready();}
}
function asSummary(node){const {html,...summary}=node;return {...summary,children:node.children.map(child=>{const {html,...rest}=child;return {...rest,hasHtml:Boolean(html)};})};}
function adoptSavedNode(node) {
  publicGeneration++;personal=node;
  publicNodes=[...publicNodes.filter(item=>item.id!==node.id),asSummary(node)];
  rebuildNodes();renderAccount();
}
async function loadPublicNodes() {
  const generation=++publicGeneration;
  try{
    const result=await account.listNodes();if(generation!==publicGeneration)return;
    publicNodes=result.nodes;rebuildNodes();renderAccount();
    if(result.truncated)notify('当前显示最近的 500 个用户星系。');
  }catch(err){if(generation===publicGeneration){$('cloudStatus').textContent='公共星海暂未连接 · 示例节点仍可探索';notify(err.message);}}
}
$('accountBtn').addEventListener('click',()=>openAccount());
$('closeAccount').addEventListener('click',()=>$('accountDialog').close());
$('loginTab').addEventListener('click',()=>setAuthMode('login'));
$('registerTab').addEventListener('click',()=>setAuthMode('register'));
$('retryAccount').addEventListener('click',()=>{connectAccounts();loadPublicNodes();});
$('accountDialog').addEventListener('close',()=>{afterAuthAction=null;$('accountForm').reset();$('passwordForm').reset();$('passwordForm').hidden=true;$('confirmPublicImport').checked=false;});
$('accountForm').addEventListener('submit',async e=>{
  e.preventDefault();if(accountBusy||saving)return;
  const username=$('accountUsername').value.trim(),password=$('accountPassword').value;
  const error=validateCredentials(username,password,authMode==='register'?$('accountConfirm').value:undefined);
  if(error){$('accountError').textContent=error;return;}
  setAccountBusy(true);$('accountError').textContent='';
  try{
    await account[authMode](username,password);syncSession();$('accountPassword').value='';$('accountConfirm').value='';
    const action=afterAuthAction;afterAuthAction=null;
    notify(authMode==='register'?'注册成功，你的星海坐标已就绪。':'已登录，欢迎回到星海。');
    if(action){$('accountDialog').close();if(action==='resume'){if(editorOwner!==account.user.id)$('formError').textContent='登录账号已改变。当前草稿仍保留，请复制需要的内容后重新打开编辑。';else{$('reauthEditor').hidden=true;$('formError').textContent='已重新登录。草稿仍在，请再次保存。';}}else openEditor(personal?'edit':'create');}
    loadPublicNodes();
  }catch(err){$('accountError').textContent=err.message;}
  finally{setAccountBusy(false);}
});
$('logoutBtn').addEventListener('click',async()=>{
  if(accountBusy||saving)return;setAccountBusy(true);$('accountError').textContent='';
  try{await account.logout();personal=null;rebuildNodes();renderAccount();spacesUI?.accountChanged();$('passwordForm').reset();$('passwordForm').hidden=true;notify('已退出账号，公开星系仍可被浏览。');}
  catch(err){if(err.status===401){expireSession();notify('登录已过期，请重新登录。');}else $('accountError').textContent=err.message;}
  finally{setAccountBusy(false);}
});
$('showPassword').addEventListener('click',()=>{$('passwordForm').hidden=!$('passwordForm').hidden;if(!$('passwordForm').hidden)$('currentPassword').focus();});
$('passwordForm').addEventListener('submit',async e=>{
  e.preventDefault();if(accountBusy||saving)return;
  const current=$('currentPassword').value,next=$('newPassword').value;
  const error=validateCredentials(account.user?.username||'',next,$('confirmNewPassword').value);
  if(error){$('accountError').textContent=error;return;}setAccountBusy(true);$('accountError').textContent='';
  try{await account.changePassword(current,next);syncSession();$('passwordForm').reset();$('passwordForm').hidden=true;notify('密码已更新，其他设备的旧登录已失效。');}
  catch(err){$('accountError').textContent=err.message;if(err.status===401&&err.code==='session')expireSession();}
  finally{setAccountBusy(false);}
});
$('accountMyNode').addEventListener('click',()=>{$('accountDialog').close();if(personal){$('search').value='';cluster='all';applyFilters();selectNode(personal);}else openEditor();});
$('confirmPublicImport').addEventListener('change',()=>{$('importLegacyBtn').disabled=accountBusy||!$('confirmPublicImport').checked;});
$('importLegacyBtn').addEventListener('click',async()=>{
  if(accountBusy||saving||!account.user||!$('confirmPublicImport').checked)return;
  const candidate=legacyImportCandidate(legacyPersonal,personal);if(!candidate)return;
  setAccountBusy(true);$('accountError').textContent='';
  try{const saved=await account.saveNode(candidate,null);adoptSavedNode(saved);$('accountDialog').close();$('search').value='';cluster='all';applyFilters();selectNode(personal);notify('旧星系已导入并公开，浏览器原始内容仍然保留。');}
  catch(err){$('accountError').textContent=err.status===409?'该账号已有星系，旧内容没有上传。请重新连接账号服务查看服务器内容。':err.message;if(err.status===409)$('retryAccount').hidden=false;if(err.status===401)expireSession();}
  finally{setAccountBusy(false);}
});
function visitSpace(node,child){spaceGeneration++;if(spacesUI){spacesUI.openLegacy(node,child);return;}openSpace(node,child);}
async function loadRemoteSpace(node,child) {
  const generation=spaceGeneration;
  try{
    const result=await account.getNode(node.id);
    if(generation!==spaceGeneration||!$('spaceDialog').open)return;
    const fullChild=result.node.children.find(item=>item.id===child.id);
    if(!fullChild)throw new Error('这个空间已更新，请关闭后重新选择。');
    openSpace(result.node,fullChild);
  }catch(err){if(generation===spaceGeneration&&$('spaceDialog').open){$('spaceMode').textContent='加载未完成 · 关闭后重新打开可重试';$('spaceFrame').srcdoc=`<!doctype html><meta charset="utf-8"><style>body{background:#0c1220;color:#bdcce3;font:15px/2 system-ui;padding:40px}</style><p>${escapeHtml(err.message)}</p><p>请关闭空间后重新打开。</p>`;}}
}
function templateHtml(node,child) {
  const name=escapeHtml(child.title), bio=escapeHtml(child.description||node.bio), owner=escapeHtml(node.owner);
  const type=child.template||'journal';
  const common=`<style>*{box-sizing:border-box}body{margin:0;font-family:Georgia,"Noto Serif SC","Microsoft YaHei",serif}main{max-width:840px;margin:auto;padding:55px 55px 45px}small{font-family:Arial,sans-serif;font-size:9px;letter-spacing:3px}h1{font-size:clamp(26px,5vw,44px);font-weight:400;line-height:1.5;margin:25px 0 18px}p{font-size:13px;line-height:2;color:inherit;opacity:.7}.byline{font-size:10px;opacity:.45;letter-spacing:2px;margin-top:32px}.rule{height:1px;background:currentColor;opacity:.15;margin:30px 0}@media(max-width:600px){main{padding:35px 25px}h1{font-size:27px}}</style>`;
  let content='';
  if(type==='math') content=`<style>body{background:#101b24;color:#dce7df}.formula{font-size:clamp(28px,6vw,56px);text-align:center;margin:40px 0;color:#c4dfd0;letter-spacing:4px;font-style:italic}.notes{display:grid;grid-template-columns:1fr 1fr;gap:24px}.notes h3{font-weight:400;font-size:15px}.notes p{font-size:11px}.grid{position:fixed;inset:0;pointer-events:none;background-image:linear-gradient(#c6e8da05 1px,transparent 1px),linear-gradient(90deg,#c6e8da05 1px,transparent 1px);background-size:28px 28px}</style><div class="grid"></div><main><small>NOTES ON THE BEAUTY OF MATHEMATICS</small><h1>${name}</h1><p>${bio}</p><div class="formula">e<sup>iπ</sup> + 1 = 0</div><div class="rule"></div><div class="notes"><section><h3>在秩序里，看见自由</h3><p>五个常数，一次相遇。数学的美，也许在于它用最少的语言，连接最遥远的事物。</p></section><section><h3>留下一个问题</h3><p>如果把思想也看作星星，它们之间的距离，应该用什么来衡量？</p></section></div><div class="byline">${owner} 的数学书房 · STARFIELD</div></main>`;
  else if(type==='gallery') content=`<style>body{background:#e9e5df;color:#383b3e}.art-grid{display:grid;grid-template-columns:1.15fr .85fr;gap:20px;margin-top:35px}.art{height:190px;position:relative;overflow:hidden;background:#b9c5ca}.art:before{content:"";position:absolute;width:150px;height:150px;left:20%;top:18%;border-radius:50%;background:#e8d7af;box-shadow:40px 60px 0 15px #6d8792}.art.second{background:#b7ada4}.art.second:before{border-radius:0;background:#667775;transform:rotate(35deg);left:35%;top:30%;box-shadow:-40px 35px 0 5px #d7c7aa}.caption{font:9px Arial,sans-serif;letter-spacing:1px;margin-top:11px;color:#7a7e7c}@media(max-width:500px){.art{height:140px}}</style><main><small>A SMALL COLLECTION OF SEEING</small><h1>${name}</h1><p>${bio}</p><div class="art-grid"><section><div class="art"></div><div class="caption">01 / 形状与晨光</div></section><section><div class="art second"></div><div class="caption">02 / 静止的片刻</div></section></div><div class="byline">CURATED BY ${owner} · 私人展厅</div></main>`;
  else if(type==='music') content=`<style>body{background:#181522;color:#e3dbef}.record{width:155px;height:155px;border-radius:50%;margin:35px auto;background:repeating-radial-gradient(circle,#16141d 0 2px,#302a3a 3px 4px);box-shadow:0 10px 50px #0004;display:grid;place-items:center}.record:after{content:"♪";display:grid;place-items:center;width:54px;height:54px;border-radius:50%;background:#b7a3be;color:#393040;font-size:26px}.track{border-top:1px solid #ffffff15;padding:14px 0;display:flex;justify-content:space-between;font:12px Arial,sans-serif;color:#b9b0c9}.track span{font-size:10px;color:#6f657e}</style><main><small>COLLECTING MOMENTS IN SOUND</small><h1>${name}</h1><p>${bio}</p><div class="record"></div><div class="track">凌晨的雨，窗边的位置<span>环境声音手记</span></div><div class="track">一些还没有名字的旋律<span>创作中的片段</span></div><div class="byline">${owner} 的声音收藏 · 文字展览</div></main>`;
  else content=`<style>body{background:#e9e6df;color:#414944}main{max-width:710px}.opening{font-size:18px;line-height:2.1;margin:35px 0 25px;color:#636c62}.date{font:9px Arial,sans-serif;letter-spacing:2px;color:#8b9289}.line{height:1px;background:#929d8f33;margin:20px 0}.leaf{font-size:38px;color:#8f9f8a;float:right}</style><main><small>A PLACE FOR UNHURRIED THOUGHTS</small><h1>${name}</h1><p>${bio}</p><div class="rule"></div><span class="leaf">❧</span><div class="date">一页写给偶然路过的人</div><div class="opening">世界很大，<br>而我们在这里，交换一点微小的光。</div><p>把最近读到的句子、没想明白的问题，和生活里值得留下的片刻，慢慢放在这里。也欢迎你带着自己的问题，顺着星光走来。</p><div class="byline">${owner} · 窗边手记</div></main>`;
  return `<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${name}</title>${common}${content}</html>`;
}
function openSpace(node, child) {
  if(!child) return;
  universe?.focusNode(node.id);
  $('spaceBreadcrumb').textContent=`${node.name} / ${child.title}`;
  if(child.hasHtml&&!child.html){
    $('spaceMode').textContent='正在加载公开空间…';
    if(!$('spaceDialog').open)$('spaceDialog').showModal();
    const loading=$('spaceFrame').cloneNode(false);
    loading.srcdoc='<!doctype html><meta charset="utf-8"><style>body{background:#0c1220;color:#94abc9;font:14px system-ui;padding:40px}</style><p>正在沿着星光，抵达这片空间…</p>';
    $('spaceFrame').replaceWith(loading);loadRemoteSpace(node,child);return;
  }
  $('spaceMode').textContent=child.html ? '自定义 HTML 空间' : '星屿空间模板';
  if(!$('spaceDialog').open) $('spaceDialog').showModal();
  // A hidden, reused sandbox frame can keep a stale compositor surface in WebView.
  // Mount a new browsing context only after the dialog is visible.
  const frame = $('spaceFrame').cloneNode(false);
  frame.srcdoc = child.html || templateHtml(node,child);
  $('spaceFrame').replaceWith(frame);
}
function updateTemplates() { document.querySelectorAll('.template').forEach(el=>el.classList.toggle('selected',el.dataset.template===template)); }
// Closing the editor (× or Esc) used to throw away everything typed in it.
// A dirty draft is kept in localStorage and restored the next time the same
// mode is opened; a successful save clears it.
function draftSnapshot(){ return draftPayload({mode:editorMode,name:$('constellationName').value,bio:$('nodeBio').value,tags:$('nodeTags').value,template,html:importedHtml}); }
function saveDraft(){
  if(!editorDirty||!$('editorDialog').open)return false;
  const draft=draftSnapshot();
  if(draftIsEmpty(draft)){clearDraft();return false;}
  try{localStorage.setItem(DRAFT_KEY,JSON.stringify(draft));}catch{return false;}
  return true;
}
function clearDraft(){clearTimeout(draftTimer);try{localStorage.removeItem(DRAFT_KEY);}catch{}}
function restoreDraft(){
  let draft=null;
  try{draft=readDraft(localStorage.getItem(DRAFT_KEY));}catch{}
  if(!draft||draft.mode!==editorMode)return false;
  $('constellationName').value=draft.name;
  $('nodeBio').value=draft.bio;
  if(editorMode!=='child')$('nodeTags').value=draft.tags;
  if(editorMode!=='edit'){template=draft.template;updateTemplates();}
  importedHtml=draft.html; importedName=draft.html?'已恢复的 HTML 草稿':'';
  updateFileStatus();
  $('formError').textContent=draftNotice(draft);
  editorDirty=true;
  return true;
}
function openEditor(mode='create') {
  if(mode==='child'&&personal&&spacesUI){spacesUI.openRoot(personal,true);return;}
  if(saving){notify('正在保存星系，请稍候。');return;}
  if(!account.user){openAccount('create');return;}
  if((mode==='edit'||mode==='child')&&!personal)mode='create';
  editorGeneration++;editorRevision=personal?.revision??null;editorOwner=account.user.id;conflict=false;
  $('reloadEditor').hidden=true;$('reauthEditor').hidden=true;
  fileGeneration++;fileReading=false;$('saveNode').disabled=false;
  editorMode=mode; editorDirty=false; clearTimeout(draftTimer); $('editorForm').reset(); $('formError').textContent='';
  template=mode==='edit'?(personal?.children[0]?.template||'journal'):'journal';
  importedHtml=mode==='edit'?(personal?.children[0]?.html||''):''; importedName=importedHtml?'已保存的 HTML 空间':'';
  const emptyEdit=mode==='edit'&&!personal.children.length;
  $('templateGrid').parentElement.hidden=emptyEdit;$('htmlFile').closest('.upload-area').hidden=emptyEdit;
  $('editorTitle').textContent=mode==='child'?'添加一颗子星':mode==='edit'?'整理你的星系':'点亮你的星系';
  $('editorIntro').textContent=mode==='child'?'添加一份笔记或作品。保存后，这处空间将向所有访客公开。':'给想法一个坐标。星系、子节点及 HTML 内容保存后均公开展示。';
  $('tagsField').hidden=mode==='child'; $('nodeTags').required=mode!=='child';
  $('constellationName').value=mode==='edit'?personal.name:'';
  $('nodeBio').value=mode==='edit'?personal.bio:'';
  $('nodeTags').value=mode==='edit'?personal.tags.join('，'):'';
  $('saveNode').textContent=mode==='edit'?'保存星系':mode==='child'?'点亮子星':'点亮星系 ✧';
  updateTemplates(); updateFileStatus(); $('editorDialog').showModal(); restoreDraft();
}
function updateFileStatus(){ $('fileStatus').textContent=importedName; $('clearFile').hidden=!importedHtml; }
function setEditorSaving(value) {
  saving=value;$('editorForm').setAttribute('aria-busy',String(value));
  $('editorForm').querySelectorAll('input,textarea,button').forEach(el=>{if(!el.classList.contains('close-editor'))el.disabled=value;});
  $('saveNode').disabled=value||conflict||fileReading;$('accountBtn').disabled=value||accountBusy;
  $('saveNode').textContent=value?'正在保存到星海…':editorMode==='edit'?'保存星系':editorMode==='child'?'点亮子星':'点亮星系 ✧';
}
$('editorForm').addEventListener('submit',async e=>{
  e.preventDefault();if(saving||accountBusy||conflict||fileReading)return;$('formError').textContent='';
  if(!account.user||editorOwner!==account.user.id){$('formError').textContent='登录状态已改变，当前草稿仍保留。请使用原账号重新登录后保存。';$('reauthEditor').hidden=false;return;}
  const name=$('constellationName').value.trim(), bio=$('nodeBio').value.trim();
  const generation=editorGeneration;
  try{
    let candidate;
    if(editorMode==='child'){
      if(!name) throw new Error('请给子节点起一个名字。');
      candidate=structuredClone(personal);
      if(candidate.children.length>=12)throw new Error('首版每个星系最多拥有 12 个子节点。');
      candidate.children.push({id:`child-${Date.now()}`,title:name,description:bio,template,html:importedHtml});
    }else{
      candidate=createPersonalNode({name,tags:$('nodeTags').value,bio,template,html:importedHtml});
      if(editorMode==='edit'&&personal){candidate.children=structuredClone(personal.children);if(candidate.children.length)candidate.children[0]={...candidate.children[0],template,html:importedHtml};}
    }
    delete candidate.html;
    setEditorSaving(true);
    const saved=await account.saveNode(candidate,editorRevision);adoptSavedNode(saved);clearDraft();editorDirty=false;
    if(generation===editorGeneration){$('search').value='';cluster='all';applyFilters();selectNode(personal);$('editorDialog').close();}
    notify('星系已保存到服务器，所有访客都能发现你的空间。');
  }catch(err){
    if(err.status===401){expireSession();$('reauthEditor').hidden=false;}
    if(err.status===409){conflict=true;$('reloadEditor').hidden=false;}
    $('formError').textContent=err.status===409?'星系已在其他页面更新。当前草稿仍保留，尚未上传。请先复制需要的内容，再选择加载服务器最新内容。':err.message;
  }finally{setEditorSaving(false);}
});
$('reauthEditor').addEventListener('click',()=>{setAuthMode('login');openAccount('resume');});
$('reloadEditor').addEventListener('click',async()=>{
  if(saving||accountBusy||!confirm('这将放弃当前未保存的草稿，并加载服务器最新星系。继续吗？'))return;
  setEditorSaving(true);
  try{await account.refreshSession();syncSession();if(!account.user)throw new Error('登录已过期，草稿仍保留，请重新登录。');$('editorDialog').close();setEditorSaving(false);openEditor(personal?'edit':'create');}
  catch(err){$('formError').textContent=err.message;if(err.status===401||!account.user)$('reauthEditor').hidden=false;}
  finally{setEditorSaving(false);}
});
$('htmlFile').addEventListener('change',async e=>{
  const generation=++fileGeneration;
  fileReading=false;$('saveNode').disabled=saving||conflict;
  const file=e.target.files?.[0];if(!file)return;
  if(!/\.html?$/i.test(file.name)){notify('请选择 .html 或 .htm 文件。');e.target.value='';return;}
  if(file.size>2*1024*1024){notify('HTML 文件超过 2 MB，请缩小后重试。');e.target.value='';return;}
  fileReading=true;$('saveNode').disabled=true;
  try{const html=await file.text();if(generation!==fileGeneration||!$('editorDialog').open)return;if(!html.trim())throw new Error('文件为空，请选择包含内容的 HTML 文件。');importedHtml=html;importedName=`${file.name} · ${(file.size/1024).toFixed(1)} KB`;editorDirty=true;updateFileStatus();}catch(err){if(generation===fileGeneration)notify(err.message||'文件读取失败，请重新选择。');}finally{if(generation===fileGeneration){fileReading=false;$('saveNode').disabled=saving||conflict;}}
});
$('clearFile').addEventListener('click',()=>{fileGeneration++;fileReading=false;$('saveNode').disabled=saving||conflict;importedHtml='';importedName='';$('htmlFile').value='';editorDirty=true;updateFileStatus();});
$('editorDialog').addEventListener('close',()=>{fileGeneration++;fileReading=false;editorGeneration++;clearTimeout(draftTimer);editorDirty=false;$('saveNode').disabled=saving;});
$('editorDialog').addEventListener('cancel',()=>{saveDraft();});
$('editorForm').addEventListener('input',()=>{editorDirty=true;clearTimeout(draftTimer);draftTimer=setTimeout(saveDraft,400);});
document.querySelectorAll('.template').forEach(el=>el.addEventListener('click',()=>{template=el.dataset.template;editorDirty=true;updateTemplates();}));
document.querySelectorAll('.close-editor').forEach(el=>el.addEventListener('click',()=>{saveDraft();$('editorDialog').close();}));
$('createBtn').addEventListener('click',()=>openEditor(personal?'edit':'create'));
$('myNav').addEventListener('click',()=>{if(personal){$('search').value='';cluster='all';applyFilters();selectNode(personal);}else openEditor();});
$('exploreNav').addEventListener('click',()=>{$('search').value='';setCluster('all');$('exploreNav').classList.add('active');$('myNav').classList.remove('active');});
$('search').addEventListener('input',applyFilters);
$('search').addEventListener('focus',()=>{if($('search').value.trim())applyFilters();});
$('search').addEventListener('keydown',e=>{const results=[...$('searchResults').querySelectorAll('.search-result')];if(e.key==='ArrowDown'&&results.length){e.preventDefault();results[0].focus();return;}if(e.key==='Enter'){const first=filterNodes(nodes,{query:$('search').value,cluster})[0];if(first){selectNode(first);$('searchResults').hidden=true;$('search').blur();}}if(e.key==='Escape'){$('searchResults').hidden=true;$('search').blur();}});
$('searchResults').addEventListener('keydown',e=>{const results=[...$('searchResults').querySelectorAll('.search-result')];if(!results.length)return;const index=results.indexOf(document.activeElement);if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();const step=e.key==='ArrowDown'?1:-1;results[(index+step+results.length)%results.length].focus();}else if(e.key==='Escape'){e.preventDefault();$('searchResults').hidden=true;$('search').focus();}});
document.addEventListener('pointerdown',e=>{if(!e.target.closest('.search-wrap'))$('searchResults').hidden=true;});
document.addEventListener('keydown',e=>{if(e.ctrlKey||e.metaKey||spacesUI?.active||$('editorDialog').open||$('spaceDialog').open||$('accountDialog').open||/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName))return;if(e.key==='/'){e.preventDefault();$('search').focus();}else if(e.key==='v'||e.key==='V'){e.preventDefault();viewExplicit=true;setView(viewMode==='map'?'list':'map',{focus:true});}});
$('wanderBtn').addEventListener('click',()=>{const candidates=filterNodes(nodes,{cluster}).filter(n=>n.id!==selected?.id);if(candidates.length)selectNode(candidates[Math.floor(Math.random()*candidates.length)]);});
$('rotateBtn').classList.toggle('active',autoRotate);
function updateRotation(){const label=autoRotate?'暂停自动旋转':'开启自动旋转';$('rotateBtn').classList.toggle('active',autoRotate);$('rotateBtn').setAttribute('aria-label',label);$('rotateBtn').title=label;universe?.setAutoRotate(autoRotate);}
$('rotateBtn').addEventListener('click',()=>{autoRotate=!autoRotate;updateRotation();});
$('zoomIn').addEventListener('click',()=>universe?.zoom(1));
$('zoomOut').addEventListener('click',()=>universe?.zoom(-1));
$('resetBtn').addEventListener('click',()=>{$('search').value='';setCluster('all');});
$('viewToggle').addEventListener('click',()=>{if(!universe){notify('此设备暂时无法显示三维星图，可以先在列表里浏览。');return;}viewExplicit=true;setView(viewMode==='map'?'list':'map',{focus:true});});
$('mySeatOpen').addEventListener('click', () => { if (personal) selectNode(personal, false); });
$('mySeatEdit').addEventListener('click', () => openEditor('edit'));
$('listBackToMap').addEventListener('click',()=>{if(!universe){notify('此设备暂时无法显示三维星图，可以先在列表里浏览。');return;}viewExplicit=true;setView('map',{focus:true});});
for (const chip of document.querySelectorAll('#workKinds .work-kind')) {
  chip.addEventListener('click',()=>{setWorksKind(chip.dataset.kind||'');chip.focus();});
}
$('scopeAll').addEventListener('click',()=>setScope('all'));
$('scopeMine').addEventListener('click',()=>setScope('mine'));
document.querySelector('.skip-link').addEventListener('click',e=>{e.preventDefault();viewExplicit=true;setView('list',{focus:true});});
$('closeSpace').addEventListener('click',()=>$('spaceDialog').close());
$('spaceDialog').addEventListener('close',()=>{if(!$('spaceDialog').open){spaceGeneration++;$('spaceFrame').srcdoc='';}});
for(const dialog of [$('editorDialog'),$('spaceDialog'),$('accountDialog')])dialog.addEventListener('click',e=>{if(e.target===dialog){const r=dialog.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();}});
try{universe=createUniverse($('universe'),{nodes,clusters,veil:$('diveVeil'),onSelect:n=>spacesUI?.galaxy?spacesUI.go(n.id,n.position):selectNode(n),onHover:(n,p)=>{const box=$('hoverCard');box.hidden=!n||Boolean(spacesUI?.active);if(n){box.replaceChildren(text('span',n.name),text('small',`${n.owner} · 点击进入星系`));box.style.left=`${Math.min(p.x+18,innerWidth-210)}px`;box.style.top=`${Math.min(p.y+18,innerHeight-100)}px`;}}});updateRotation();}
catch(err){console.error('Starfield scene unavailable',err);setView('list');}
renderClusters();selected=demoNodes.find(n=>n.featured)||demoNodes[0];renderDetail();applyFilters();setView(universe?storedView():'list');
spacesUI=createSpaceUI({account,notify,demoSpaces,panels,onDeleted:result=>{publicGeneration++;spaceGeneration++;const previous=personal?.id;account.node=result.node;personal=result.node;publicNodes=publicNodes.filter(n=>n.id!==previous);if(personal)publicNodes.push(asSummary(personal));rebuildNodes();renderAccount();},legacyHtml:templateHtml,login:()=>openAccount(),enterMap:(list,id,origin)=>{if(!worldView)worldView=universe?.getView();if(mapViews.current&&universe)mapViews.set(mapViews.current,universe.getView());mapViews.current=id;const swap=()=>{universe?.setNodes(list);universe?.setFilter(null);};if(universe)universe.transition({dive:origin||null,swap,destination:mapViews.get(id)||null});else swap();},leaveMap:()=>{if(mapViews.current&&universe)mapViews.set(mapViews.current,universe.getView());mapViews.current=null;const swap=()=>{universe?.setNodes(nodes);applyFilters();};if(universe)universe.transition({swap,destination:worldView||null});else swap();worldView=null;}});
if(location.hash.startsWith('#space/d-'))spacesUI.ready();
renderAccount();connectAccounts();loadPublicNodes();
window.addEventListener('pagehide',e=>{if(!e.persisted)universe?.dispose();});
