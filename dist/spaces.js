import {SPACE_TYPES,escapeText,documentHtml,spaceNodes} from './space-model.js';

export function createSpaceUI({account,notify,demoSpaces,enterMap,leaveMap,legacyHtml,login,onDeleted,panels}){
  const stage=document.createElement('section');stage.id='spaceStage';stage.hidden=true;stage.setAttribute('aria-label','当前空间');document.body.append(stage);
  let current=null,epoch=0,dirty=false,busy=false,previousHash='',disposed=()=>{},sessionOwner=null,pendingOrigin=null;
  let initialHash=location.hash;
  const views=new Map();
  let headerObserver=null;
  const node=(tag,content,cls)=>{const e=document.createElement(tag);if(content!==undefined)e.textContent=content;if(cls)e.className=cls;return e;};
  const button=(label,fn,cls='sp-button')=>{const e=node('button',label,cls);e.type='button';e.addEventListener('click',()=>Promise.resolve(fn()).catch(error=>notify(error.message)));return e;};
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  async function api(path,options={}){
    if(path.startsWith('/spaces/')&&(!options.method||options.method==='GET')){
      const space=path.startsWith('/spaces/root/')?demoSpaces?.root(decodeURIComponent(path.slice(13))):demoSpaces?.get(path.slice(8));
      if(space)return {space};
      if(path.startsWith('/spaces/d-'))throw new Error('这个示例空间不存在，请返回星海重新选择。');
    }
    // 只重试幂等方法：GET/HEAD 最安全，PUT 的分片上传靠 X-Upload-Offset
    // 对账（重发同一片是幂等的），DELETE 重复删除只会拿到 404。POST 会创建
    // 对象（注册、建空间、建子空间），重发可能在服务端落两份，交给人重试。
    const RETRYABLE=/^(GET|HEAD|PUT|DELETE)$/;
    const method=(options.method||'GET').toUpperCase();
    const limit=RETRYABLE.test(method)?2:1;
    for(let i=0;i<limit;i++){
      try{return await account.request(path,options);}
      // 503 是后端过载、429 是边缘限流（nginx 或应用配额），两者都值得退避重试；
      // 服务端给了 Retry-After 就照它等，但最多 5 秒，别让界面卡住。
      // 抖动是必须的：整批客户端同时收到 429 时，固定等待会让下一波请求
      // 再次同时到达；最多两次，因为过载时重试本身也是负载。
      catch(error){
        if((error.status!==503&&error.status!==429)||i===limit-1)throw error;
        const hint=Number(error.retryAfter)>0?Math.min(Number(error.retryAfter),5)*1000:0;
        const backoff=hint||600*(i+1);
        await wait(backoff+Math.floor(Math.random()*backoff/2));
      }
    }
  }
  const canLeave=()=>!busy&&(!dirty||confirm('还有未保存的内容，确定离开吗？建议先保存或导出。'));
  // origin is the star the reader clicked in the current map; the map uses it
  // as the point to dive into before the next scene is built.
  function go(sid,origin=null){if(!canLeave()){if(busy)notify('正在保存或上传，请稍候。');return;}dirty=false;pendingOrigin=origin||null;location.hash=`space/${sid}`;}
  function world(){if(!canLeave())return;dirty=false;location.hash='';}
  function frame(){const f=document.createElement('iframe');f.setAttribute('sandbox','');f.referrerPolicy='no-referrer';f.title='空间内容';f.className='sp-reader';return f;}
  async function openRoot(n,create=false){
    try{
      const {space}=await api(`/spaces/root/${encodeURIComponent(n.id)}`);
      if(!canLeave())return;
      pendingOrigin=Array.isArray(n.position)?n.position:null;
      if(location.hash===`#space/${space.id}`){await route();}else{location.hash=`space/${space.id}`;await route();}
      if(create&&current?.own)showCreate();
    }catch(error){notify(error.message);}
  }
  async function openLegacy(n,c){
    if(c?.spaceId){go(c.spaceId);return;}
    if(n.id.startsWith('user-')){
      try{const {space}=await api(`/spaces/root/${encodeURIComponent(n.id)}`);const match=space.children.find(s=>s.legacyId===c.id&&s.kind==='legacy');
        if(match){go(match.id);return;}go(space.id);return;
      }catch(error){notify(error.message);return;}
    }
    if(!canLeave())return;
    disposed();disposed=()=>{};epoch++;current={id:'example',title:c.title,own:false,kind:'legacy'};dirty=false;
    document.body.classList.add('in-space');stage.hidden=false;stage.className='';stage.replaceChildren();
    const bar=node('header',undefined,'sp-top');bar.append(button('← 返回星图',()=>closeExample()),node('span',`${n.name} / ${c.title}`));stage.append(bar);
    const f=frame();f.srcdoc=legacyHtml(n,c);stage.append(f);
  }
  function closeExample(){disposed();headerObserver?.disconnect();headerObserver=null;current=null;stage.hidden=true;document.body.classList.remove('in-space');leaveMap();}
  function header(space){
    const top=node('header',undefined,'sp-top');
    top.append(button('⌂ 星海',world));
    const crumb=node('nav',undefined,'sp-breadcrumb');crumb.setAttribute('aria-label','空间路径');
    const up=space.ancestors.at(-1);if(up)crumb.append(button('↑ 上一级',()=>go(up.id)));
    for(const ancestor of space.ancestors){crumb.append(button(ancestor.title,()=>go(ancestor.id),'sp-crumb'),node('span','/'));}
    crumb.append(node('strong',space.title));top.append(crumb);
    top.append(node('span',space.demo?'示例星系 · 只读':space.visibility==='private'?'◌ 私有':'◉ 公开','sp-access'));
    if(space.ancestors.some(a=>a.visibility==='private')&&space.visibility==='public')top.append(node('span','上级私有，仅自己可见','sp-access'));
    if(space.own)top.append(button('空间设置',()=>settings(space)));
    stage.append(top);
    const measure=()=>stage.style.setProperty('--sp-top-height',`${top.getBoundingClientRect().height}px`);
    measure();headerObserver=new ResizeObserver(measure);headerObserver.observe(top);
  }
  // References: an edge is a statement, unlike the map's guessed proximity.
  async function renderReferences(space){
    if(space.demo||!String(space.id).startsWith('s-'))return;
    const section=node('section','','sp-refs');section.id='spReferences';
    section.setAttribute('aria-labelledby','spRefsTitle');
    const head=node('header','','sp-refs-head');
    head.append(node('h2','引用','sp-refs-title'));head.firstChild.id='spRefsTitle';
    const count=node('span','','sp-refs-count');head.append(count);
    if(space.own)head.append(button('＋ 引用',()=>pickReference(space,load),'sp-refs-add'));
    const body=node('div','','sp-refs-body');
    section.append(head,body);stage.append(section);
    function group(title,items,side){
      const box=node('div','','sp-refs-group');box.append(node('h3',title,'sp-refs-label'));
      if(!items.length){box.append(node('p','暂无','sp-refs-none'));return box;}
      const list=node('ul','','sp-refs-list');
      for(const item of items){
        const li=node('li','','sp-refs-item');
        const open=button('',()=>go(item.space.id),'sp-refs-link');
        const kind=SPACE_TYPES[item.space.kind]?.name||'空间';
        open.append(node('strong',item.space.title),node('small',`${item.space.owner?'@ '+item.space.owner+' · ':''}${kind}`));
        li.append(open);
        if(item.label)li.append(node('p',item.label,'sp-refs-note'));
        if(side==='outgoing'&&space.own)li.append(button('移除',()=>remove(item.id),'sp-refs-remove'));
        list.append(li);
      }
      box.append(list);return box;
    }
    async function remove(id){
      if(!confirm('移除这条引用？'))return;
      try{await api(`/spaces/${space.id}/edges/${id}`,{method:'DELETE',body:{},csrf:true});await load();}
      catch(error){notify(error.message);}
    }
    async function load(){
      let result;
      try{result=await api(`/spaces/${space.id}/edges`);}
      catch(error){body.replaceChildren(node('p',error.message,'sp-refs-empty'));return;}
      count.textContent=`${result.outgoing.length+result.incoming.length} 条`;
      body.replaceChildren(group('此空间引用',result.outgoing,'outgoing'),group('被引用',result.incoming,'incoming'));
      if(!result.outgoing.length&&!result.incoming.length)body.append(node('p',space.own?'还没有引用。引用一个公开空间，把它放进这条线索里。':'还没有引用。','sp-refs-empty'));
    }
    await load();
  }

  // Pick a public space by searching it, so citing never needs an id.
  function pickReference(space,done){
    const d=modal('引用一个空间');
    const box=node('div','','sp-refs-picker');
    const input=document.createElement('input');
    input.type='search';input.className='sp-refs-input';input.placeholder='搜索公开星系、书房与文案';
    input.setAttribute('aria-label','搜索要引用的空间');
    const results=node('div','','sp-refs-results');results.setAttribute('aria-live','polite');
    box.append(input,results);d.append(box);
    let token=0,timer;
    async function search(query){
      const epoch=++token;
      try{
        const data=await api(`/search?q=${encodeURIComponent(query)}`);
        if(epoch!==token)return;
        results.replaceChildren();
        const items=data.spaces.filter(item=>item.id!==space.id);
        if(!items.length){results.append(node('p','没有找到可以引用的公开空间。','sp-refs-empty'));return;}
        for(const item of items){
          const pick=button('',()=>choose(item.id),'sp-refs-pick');
          pick.append(node('strong',item.title),node('small',`@ ${item.owner} · ${item.kindLabel}`));
          results.append(pick);
        }
      }catch(error){if(epoch===token)results.replaceChildren(node('p',error.message,'sp-refs-empty'));}
    }
    async function choose(id){
      try{await api(`/spaces/${space.id}/edges`,{method:'POST',body:{to:id},csrf:true});d.close();await done();}
      catch(error){notify(error.message);}
    }
    input.addEventListener('input',()=>{
      const query=input.value.trim();clearTimeout(timer);++token;
      if(!query){results.replaceChildren(node('p','输入关键词，从公开内容里挑选。','sp-refs-empty'));return;}
      timer=setTimeout(()=>search(query),250);
    });
    results.append(node('p','输入关键词，从公开内容里挑选。','sp-refs-empty'));
    input.focus();
  }

  function modal(title){const d=document.createElement('dialog');d.className='sp-dialog';const h=node('header');h.append(node('h2',title),button('×',()=>d.close(),'sp-close'));d.append(h);document.body.append(d);d.addEventListener('close',()=>d.remove(),{once:true});d.showModal();return d;}
  function field(label,control){const e=node('label',undefined,'sp-field');e.append(node('span',label),control);return e;}
  function accessSelect(value='private'){const e=document.createElement('select');for(const [v,label]of[['private','仅自己可见'],['public','公开，任何访客可见']]){const o=node('option',label);o.value=v;e.append(o);}e.value=value;return e;}
  async function deleteRoot(n){
    if(!account.user||account.node?.id!==n.id)return;
    const {space}=await api(`/spaces/root/${encodeURIComponent(n.id)}`);await deleteSpace(space);
  }
  async function deleteSpace(space){
    if(!space.own||space.owner_id!==account.user?.id)return;
    if(dirty||busy){notify('请先保存或导出当前内容，并等待上传完成。');return;}
    const ownerEpoch=account.epoch,generation=epoch;
    const preview=await api(`/spaces/${space.id}/delete-preview`);
    if(account.epoch!==ownerEpoch||generation!==epoch)return;
    const d=modal(preview.root?'删除整个星系':'删除节点'),form=node('form'),name=node('input'),error=node('p','','sp-error');
    form.append(node('p',`将删除「${preview.title}」及其 ${preview.spaces-1} 个下级空间，包含 ${preview.files} 个文件（${(preview.bytes/1024/1024).toFixed(2)} MiB）和 ${preview.uploads} 个未完成上传。此操作不能撤销。`,'sp-hint'));
    if(preview.root)form.append(node('p','主星会从大宇宙中移除。账号保留，之后可以重新创建星系。','sp-hint'));
    name.autocomplete='off';name.required=true;name.placeholder=preview.title;name.setAttribute('aria-label','输入节点名称确认删除');
    form.append(field('输入完整节点名称以确认',name),error);
    const remove=node('button','确认删除','sp-button sp-danger');remove.type='submit';remove.disabled=true;form.append(remove);d.append(form);
    name.addEventListener('input',()=>{remove.disabled=name.value!==preview.title;});
    form.addEventListener('submit',async event=>{
      event.preventDefault();if(name.value!==preview.title||busy)return;
      if(account.epoch!==ownerEpoch){d.close();notify('登录状态已改变，请重新操作。');return;}
      busy=true;remove.disabled=true;name.disabled=true;const close=d.querySelector('.sp-close');close.disabled=true;
      const preventClose=e=>e.preventDefault();d.addEventListener('cancel',preventClose);
      try{
        const result=await api(`/spaces/${space.id}`,{method:'DELETE',body:{deleteToken:preview.token},csrf:true});
        busy=false;d.close();if(account.epoch!==ownerEpoch)return;
        dirty=false;onDeleted?.(result);
        if(result.root){world();await route();}
        else if(current?.id===space.id){go(result.parentId);await route();}
        else if(current)await route();
        notify('节点及其下级内容已删除。');
      }catch(err){error.textContent=err.message;name.disabled=err.status===409;remove.disabled=err.status===409;if(err.status===409)error.textContent+=' 请关闭窗口，重新打开删除范围。';}
      finally{busy=false;close.disabled=false;d.removeEventListener('cancel',preventClose);}
    });
    name.focus();
  }
  function settings(space){
    if(dirty){notify('请先保存或导出当前内容，再调整设置。');return;}
    const d=modal('空间设置'),form=node('form'),input=node('input'),access=accessSelect(space.visibility),error=node('p','','sp-error');input.value=space.title;input.maxLength=80;input.required=true;
    form.append(field('空间名称',input),field('访问权限',access),node('p','私有上级会保护下面的所有空间。公开前请确认内容适合展示。','sp-hint'),error);
    const save=node('button','保存设置','sp-primary');save.type='submit';form.append(save);d.append(form);
    d.append(button(space.ancestors.length?'删除此节点及下级内容':'删除整个星系',()=>{d.close();return deleteSpace(space);},'sp-button sp-danger'));
    form.addEventListener('submit',async e=>{e.preventDefault();save.disabled=true;
      try{await api(`/spaces/${space.id}`,{method:'PUT',body:{title:input.value,visibility:access.value,revision:space.revision},csrf:true});d.close();await route();notify('空间设置已保存。');}
      catch(err){error.textContent=err.message;save.disabled=false;}});
  }
  function showCreate(){
    if(!current?.own||current.kind!=='galaxy')return;
    const parent=current.id,d=modal('创建一个子空间'),form=node('form'),name=node('input'),kind=document.createElement('select'),access=accessSelect(),error=node('p','','sp-error');
    name.maxLength=80;name.required=true;name.placeholder='给这片空间起个名字';
    for(const [id,value]of Object.entries(SPACE_TYPES)){const o=node('option',`${value.icon} ${value.name} — ${value.description}`);o.value=id;kind.append(o);}
    const customFile=document.createElement('input');customFile.type='file';customFile.accept='.html,.htm,text/html';
    const customField=field('选择自定义 HTML 文件 · 最大 50 MiB',customFile);customField.hidden=true;
    kind.addEventListener('change',()=>{customField.hidden=kind.value!=='html';customFile.required=kind.value==='html';});
    customFile.addEventListener('change',()=>{if(!name.value&&customFile.files[0])name.value=customFile.files[0].name.replace(/\.html?$/i,'').slice(0,80);});
    form.append(field('空间模板',kind),field('名称',name),field('访问权限',access),customField,node('p','默认私有。星系空间里可以继续创建子空间。','sp-hint'),error);
    const save=node('button','创建并进入','sp-primary');save.type='submit';form.append(save);d.append(form);
    let created=null;
    form.addEventListener('submit',async e=>{e.preventDefault();if(busy)return;
      const file=customFile.files[0];if(kind.value==='html'&&(!file||!file.size||file.size>50*1024*1024||!/\.html?$/i.test(file.name))){error.textContent='请选择不超过 50 MiB 的非空 HTML 文件。';return;}
      save.disabled=true;form.querySelectorAll('input,select').forEach(el=>el.disabled=true);
      const close=d.querySelector('.sp-close');close.disabled=true;
      const preventClose=e=>e.preventDefault();d.addEventListener('cancel',preventClose);
      try{if(!created)created=(await api(`/spaces/${parent}/children`,{method:'POST',body:{kind:kind.value,title:name.value,visibility:access.value},csrf:true})).space;
        if(created.kind==='html')await upload(file,created,created.visibility,error);d.close();go(created.id);
      }catch(err){error.textContent=err.message+(created?' 空间已创建；可重试上传，或关闭后从星系重新进入。':'');save.disabled=false;form.querySelectorAll('input,select').forEach(el=>el.disabled=false);if(created){kind.disabled=true;name.disabled=true;access.disabled=true;}}
      finally{close.disabled=false;d.removeEventListener('cancel',preventClose);}
    });
  }
  async function route(){
    const match=location.hash.match(/^#space\/(s-[a-f0-9]{32}|d-[a-z0-9-]+--[a-z0-9-]+)$/);
    if(location.hash!==previousHash&&!canLeave()){history.replaceState(null,'',previousHash||location.pathname+location.search);return;}
    previousHash=location.hash;dirty=false;
    headerObserver?.disconnect();headerObserver=null;
    disposed();disposed=()=>{};const generation=++epoch;
    if(!match){const was=Boolean(current);current=null;stage.hidden=true;document.body.classList.remove('in-space');if(was)leaveMap();return;}
    document.body.classList.add('in-space');stage.hidden=false;stage.className='';stage.replaceChildren(node('div','正在进入空间…','sp-loading'));
    try{
      const {space}=await api(`/spaces/${match[1]}`);if(generation!==epoch)return;
      current=space;sessionOwner=account.user?.id;stage.replaceChildren();header(space);
      if(space.kind==='galaxy')renderGalaxy(space);
      else if(space.kind==='study')renderStudy(space);
      else if(space.kind==='writing')renderWriting(space);
      else if(space.kind==='drawing')await renderDrawing(space,generation);
      else if(space.kind==='html')renderHTML(space);
      else if(space.kind==='book'){
        if(space.payload.format==='pdf'){
          const {mountPDF}=await import('./pdf-reader.js');if(generation!==epoch)return;
          disposed=mountPDF(stage,{url:`/api/files/${space.payload.fileId}`,title:space.title});
        }else{const f=frame();if(space.payload.html)f.srcdoc=space.payload.html;else f.src=`/api/files/${space.payload.fileId}`;stage.append(f);}
      }
      else {const f=frame();f.srcdoc=legacyHtml({name:space.title,owner:'星屿用户',bio:''},space.payload);stage.append(f);}
      renderReferences(space);
    }catch(error){if(generation!==epoch)return;current=null;stage.replaceChildren();const box=node('div',undefined,'sp-loading');box.append(node('h2','暂时无法进入'),node('p',error.message),button('重试',route),button('返回星海',world),button('账号登录',()=>login()));stage.append(box);}
  }
  function renderGalaxy(space){
    const stars=spaceNodes(space.children),origin=pendingOrigin;pendingOrigin=null;
    stage.className='sp-galaxy';enterMap(stars,space.id,origin);
    const info=node('aside',undefined,'sp-galaxy-info');info.setAttribute('aria-labelledby','spGalaxyTitle');
    info.append(node('div','当前星系','panel-eyebrow'));
    const heading=node('div',undefined,'sp-galaxy-heading'),orb=node('span','✧','person-avatar'),title=node('h1',space.title);orb.setAttribute('aria-hidden','true');title.id='spGalaxyTitle';heading.append(orb,title);info.append(heading);
    if(space.description)info.append(node('p',space.description,'sp-world-description'));
    const touch=matchMedia('(hover: none)').matches;
    info.append(node('p',touch?'单指拖动旋转 · 双指缩放 · 点星进入':'拖动旋转 · 滚轮缩放 · 点击星星进入','sp-galaxy-guide'));
    if(space.own)info.append(button('＋ 创建子空间',showCreate,'sp-primary'));
    info.append(node('div',undefined,'detail-divider'));
    const section=node('div','当前层空间','minor-heading');section.append(node('small',`${space.children.length} 处`));info.append(section);
    const list=node('nav',undefined,'sp-space-list');list.setAttribute('aria-label','当前层子空间');
    for(const child of space.children){
      const t=SPACE_TYPES[child.kind],chip=button('',()=>go(child.id,stars.find(s=>s.id===child.id)?.position),'sp-space-chip'),copy=node('span',undefined,'sp-chip-copy'),arrow=node('span','↗','sp-chip-arrow');
      chip.title=child.title;arrow.setAttribute('aria-hidden','true');copy.append(node('strong',child.title),node('small',child.description||`${t?.name||'空间'} · ${child.visibility==='private'?'私有':'公开'}`));
      chip.append(node('span',t?.icon||'▧','sp-chip-icon'),copy,arrow);list.append(chip);
    }
    if(!space.children.length)list.append(node('p',space.own?'这片星海还是空的。先放下一间书房、一张画布，或另一层宇宙。':'这里暂时没有公开的子空间。','sp-empty'));
    info.append(list);stage.append(info);
    disposed=panels?.bindLeft(info,'当前星系')||(()=>{});
  }
  function renderStudy(space){
    stage.className='sp-study';const main=node('main',undefined,'sp-library');
    const intro=node('div',undefined,'sp-library-heading');intro.append(node('div','THE QUIET LIBRARY','sp-eyebrow'),node('h1',space.title),node('p','把想法收在书里，把时间留给阅读。'));
    main.append(intro);const uploadState=node('p','','sp-upload-state');uploadState.setAttribute('aria-live','polite');
    if(space.own){const tools=node('div',undefined,'sp-library-tools'),file=document.createElement('input');file.type='file';file.accept='.html,.htm,.pdf,text/html,application/pdf';file.hidden=true;
      const access=accessSelect();tools.append(button('↥ 上传 HTML / PDF 笔记',()=>file.click(),'sp-primary'),access,file);main.append(tools);
      file.addEventListener('change',async()=>{if(!file.files[0]||busy)return;const selected=file.files[0];try{await upload(selected,space,access.value,uploadState);notify('笔记已放上书架。');await route();}catch(error){uploadState.textContent=error.message+' 重新选择同一文件可恢复上传。';}});
    }
    main.append(uploadState);const shelf=node('div',undefined,'sp-shelves');
    for(let start=0;start<Math.max(12,Math.ceil(space.children.length/12)*12);start+=12){
      const row=node('div',undefined,'sp-shelf-row');
      for(const [i,book]of space.children.slice(start,start+12).entries()){
        const b=button('',()=>go(book.id),'sp-book');b.style.setProperty('--book-color',['#617973','#8a6f62','#6c7d91','#8c8296','#a28e6d'][i%5]);b.style.setProperty('--book-height',`${150+(i*19)%55}px`);
        b.append(node('small',String(start+i+1).padStart(2,'0')),node('strong',book.title),node('span',book.visibility==='private'?'◌':'◉'));b.title=`${book.title} · ${book.visibility==='private'?'私有':'公开'}`;row.append(b);
      }
      if(!space.children.length&&start===0)row.append(node('div',space.own?'书架还是空的，上传第一本笔记吧。':'这间书房还没有公开的书。','sp-shelf-empty'));
      shelf.append(row);
    }
    main.append(shelf);
    if(space.own&&space.children.length){const manage=node('details',undefined,'sp-manage');manage.append(node('summary','管理书目'));
      for(const book of space.children){const row=node('div');row.append(button(book.title,()=>go(book.id)),button('删除',()=>deleteSpace({...book,own:true})));manage.append(row);}main.append(manage);}
    stage.append(main);
  }
  function renderHTML(space){
    stage.className='sp-html';const status=node('p','','sp-upload-state');status.setAttribute('aria-live','polite');
    if(space.own){const tools=node('div',undefined,'sp-tools'),file=document.createElement('input');file.type='file';file.accept='.html,.htm,text/html';file.hidden=true;
      const choose=button(space.payload.fileId?'↥ 替换 HTML 文件':'↥ 上传 HTML 文件',()=>file.click(),'sp-primary');
      tools.append(choose,node('span','最大 50 MiB · 支持断点续传','sp-save-state'),file,status);stage.append(tools);
      file.addEventListener('change',async()=>{if(!file.files[0]||busy)return;choose.disabled=true;
        try{await upload(file.files[0],space,space.visibility,status);notify('HTML 页面已保存。');await route();}
        catch(error){status.textContent=error.message+' 重新选择同一文件可恢复上传。';}
        finally{choose.disabled=false;file.value='';}
      });
    }
    if(space.payload.fileId){const f=frame();f.title=space.title;f.src=`/api/files/${space.payload.fileId}`;if(space.own)f.classList.add('sp-html-reader');stage.append(f);}
    else{const empty=node('div',undefined,'sp-loading');empty.append(node('h2','自定义 HTML 空间'),node('p',space.own?'上传一个自带样式的 HTML 文件，它将在这里整页展示。':'这个空间还没有上传页面。'));stage.append(empty);}
  }
  function download(blob,name){const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
  function renderWriting(space){
    stage.className='sp-writing';const wrap=node('div',undefined,'sp-writing-wrap'),tools=node('div',undefined,'sp-tools'),status=node('span',space.own?'已保存':'只读','sp-save-state');status.setAttribute('aria-live','polite');
    let text=space.payload.text||'';
    const preview=frame();preview.title='文案预览';preview.srcdoc=documentHtml(text,space.title);
    const area=document.createElement('textarea');area.className='sp-writing-input';area.value=text;area.placeholder='# 标题\n\n从一句话开始……';area.setAttribute('aria-label','文案正文');
    const refresh=()=>{text=area.value;dirty=true;status.textContent='尚未保存';preview.srcdoc=documentHtml(text,space.title);};area.addEventListener('input',refresh);
    const save=async()=>{if(busy)return;busy=true;const draft=area.value;saveButton.disabled=true;status.textContent='正在保存…';try{const {space:next}=await api(`/spaces/${space.id}`,{method:'PUT',body:{revision:space.revision,payload:{text:draft}},csrf:true});space.revision=next.revision;dirty=area.value!==draft;status.textContent=dirty?'已保存前一版 · 当前修改尚未保存':'已保存到账号';}catch(error){status.textContent=error.message+' 草稿仍保留，可先导出。';}finally{busy=false;saveButton.disabled=false;}};
    const saveButton=button('保存',save,'sp-primary');
    if(space.own){
      for(const [label,before,after]of[['标题','# ',''],['加粗','**','**'],['斜体','*','*'],['列表','- ','']])tools.append(button(label,()=>{const s=area.selectionStart,e=area.selectionEnd;area.setRangeText(before+area.value.slice(s,e)+after,s,e,'select');refresh();area.focus();}));
      tools.append(saveButton);area.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key==='s'){e.preventDefault();save();}});
    }
    tools.append(button('导出 HTML',()=>download(new Blob([documentHtml(space.own?area.value:text,space.title)],{type:'text/html;charset=utf-8'}),space.title+'.html')),status);wrap.append(tools);
    const content=node('div',undefined,space.own?'sp-writing-columns':'sp-writing-readonly');if(space.own)content.append(area);content.append(preview);wrap.append(content);stage.append(wrap);
  }
  async function renderDrawing(space,generation){
    stage.className='sp-drawing';const wrap=node('div',undefined,'sp-drawing-wrap'),tools=node('div',undefined,'sp-tools'),status=node('span','画布就绪','sp-save-state'),canvas=document.createElement('canvas');canvas.width=1600;canvas.height=1000;canvas.className='sp-canvas';canvas.setAttribute('aria-label','绘画画布');
    const ctx=canvas.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);
    let loaded=!space.payload.fileId&&!space.payload.svg,down=false,erasing=false,history=[],redo=[],last=null;
    const color=document.createElement('input');color.type='color';color.value='#304854';color.setAttribute('aria-label','画笔颜色');const width=document.createElement('input');width.type='range';width.min='1';width.max='70';width.value='5';width.setAttribute('aria-label','画笔粗细');
    function snapshot(){history.push(canvas.toDataURL('image/png'));if(history.length>16)history.shift();redo=[];}
    async function restore(value){const image=new Image();await new Promise((resolve,reject)=>{image.onload=resolve;image.onerror=reject;image.src=value;});ctx.clearRect(0,0,1600,1000);ctx.drawImage(image,0,0,1600,1000);}
    const exportPNG=()=>canvas.toBlob(blob=>{if(blob)download(blob,space.title+'.png');},'image/png');
    if(space.own){
      const eraser=button('橡皮',()=>{erasing=!erasing;eraser.classList.toggle('selected',erasing);});
      tools.append(color,width,eraser,button('撤销',async()=>{if(!history.length||busy)return;busy=true;try{redo.push(canvas.toDataURL());await restore(history.pop());dirty=true;}finally{busy=false;}}),button('重做',async()=>{if(!redo.length||busy)return;busy=true;try{history.push(canvas.toDataURL());await restore(redo.pop());dirty=true;}finally{busy=false;}}));
      const save=button('保存画稿',async()=>{if(!loaded||busy)return;const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));if(!blob)throw new Error('画稿生成失败。');const file=new File([blob],space.title.slice(0,70)+'.png',{type:'image/png'});save.disabled=true;try{const result=await upload(file,space,space.visibility,status);space.revision=result.space.revision;dirty=false;status.textContent='画稿已保存到账号';}finally{save.disabled=false;}},'sp-primary');tools.append(save);
      canvas.style.touchAction='none';const point=e=>{const r=canvas.getBoundingClientRect();return[(e.clientX-r.left)*1600/r.width,(e.clientY-r.top)*1000/r.height];};
      const stroke=(p,q)=>{ctx.strokeStyle=erasing?'#fff':color.value;ctx.lineWidth=Number(width.value)*(erasing?4:1);ctx.lineCap='round';ctx.lineJoin='round';ctx.beginPath();ctx.moveTo(...p);ctx.lineTo(...q);ctx.stroke();};
      canvas.addEventListener('pointerdown',e=>{if(!loaded||busy)return;e.preventDefault();snapshot();down=true;last=point(e);canvas.setPointerCapture(e.pointerId);stroke(last,[last[0]+.01,last[1]+.01]);dirty=true;status.textContent='尚未保存';});
      canvas.addEventListener('pointermove',e=>{if(!down)return;const next=point(e);stroke(last,next);last=next;});
      for(const event of ['pointerup','pointercancel','lostpointercapture'])canvas.addEventListener(event,()=>down=false);
    }
    tools.append(button('导出 PNG',exportPNG),status);wrap.append(tools,canvas);stage.append(wrap);
    if(space.payload.fileId||space.payload.svg){status.textContent='正在读取画稿…';try{await restore(space.payload.svg?`data:image/svg+xml;charset=utf-8,${encodeURIComponent(space.payload.svg)}`:`/api/files/${space.payload.fileId}`);if(epoch===generation){loaded=true;status.textContent=space.demo?'虚构示例画稿 · 可导出':space.own?'已保存':'只读画稿';}}catch{status.textContent='画稿加载失败，请重新进入，避免覆盖原画稿。';}}
  }
  async function upload(file,space,access,status){
    if(!account.user||account.user.id!==space.owner_id)throw new Error('请使用空间所属账号登录后上传。');
    if(!file.size||file.size>50*1024*1024)throw new Error('单个文件最大 50 MiB，请缩小或拆分。');
    busy=true;const accountEpoch=account.epoch;
    try{
    const fingerprint=await crypto.subtle.digest('SHA-256',await file.slice(0,65536).arrayBuffer());
    const mark=Array.from(new Uint8Array(fingerprint),b=>b.toString(16).padStart(2,'0')).join('');
    const key=`xingyu.upload.${space.owner_id}.${space.id}.${file.name}.${file.size}.${file.lastModified}.${mark}`;
    let task;
      let saved=null;try{saved=localStorage.getItem(key);}catch{}
      if(saved){try{task=(await api(`/uploads/${saved}`)).upload;}catch{try{const result=await api(`/uploads/${saved}/complete`,{method:'POST',body:{},csrf:true});try{localStorage.removeItem(key);}catch{}return result;}catch{}}}
      if(!task){task=(await api(`/spaces/${space.id}/uploads`,{method:'POST',body:{filename:file.name,size:file.size,visibility:access,revision:space.revision},csrf:true})).upload;try{localStorage.setItem(key,task.id);}catch{}}
      while(task.offset<file.size){
        if(account.epoch!==accountEpoch)throw new Error('登录状态已变化，请重新登录。');
        status.textContent=`正在上传 ${Math.floor(task.offset/file.size*100)}% · ${(file.size/1024/1024).toFixed(1)} MiB`;
        const end=Math.min(task.offset+task.chunkSize,file.size),chunk=file.slice(task.offset,end),offset=task.offset;
        let response;
        try{response=await fetch(`/api/uploads/${task.id}`,{method:'PUT',credentials:'same-origin',headers:{'Content-Type':'application/octet-stream','X-CSRF-Token':account.csrfToken,'X-Upload-Offset':String(offset)},body:chunk,signal:AbortSignal.timeout(60000)});}catch{task=(await api(`/uploads/${task.id}`)).upload;throw new Error('网络中断，已上传的分片仍保留。');}
        const result=await response.json();if(!response.ok){if(response.status===409){task=(await api(`/uploads/${task.id}`)).upload;continue;}throw new Error(result.error||'分片上传失败。');}task=result.upload;
      }
      status.textContent='上传完成，正在入库…';const result=await api(`/uploads/${task.id}/complete`,{method:'POST',body:{},csrf:true});try{localStorage.removeItem(key);}catch{}return result;
    }finally{busy=false;}
  }
  window.addEventListener('hashchange',route);
  window.addEventListener('beforeunload',e=>{if(dirty||busy){e.preventDefault();e.returnValue='';}});
  return {
    openRoot,openLegacy,showCreate,go,deleteRoot,
    get active(){return !stage.hidden;},
    get galaxy(){return current?.kind==='galaxy'&&!stage.hidden;},
    get current(){return current;},
    route,
    ready(){if(initialHash.startsWith('#space/')){initialHash='';route();}},
    accountChanged(){if(stage.hidden)return;if(sessionOwner!==account.user?.id){dirty=false;epoch++;route();}},
  };
}
