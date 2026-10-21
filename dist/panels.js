// Panel visibility belongs to this page session, never to the user's saved spaces.
export function createPanelControls({detail, compact=matchMedia('(max-width:700px)')}) {
  let collapsed=compact.matches, chosen=false, sequence=0;
  const bindings=new Set();
  detail.hidden=compact.matches;
  function paint(binding) {
    const {panel,content,toggle,label}=binding;
    panel.classList.toggle('is-collapsed',collapsed);
    content.hidden=collapsed;
    toggle.textContent=collapsed?`✧ ${label} ›`:'‹ 收起';
    toggle.setAttribute('aria-expanded',String(!collapsed));
    toggle.setAttribute('aria-label',`${collapsed?'展开':'收起'}${label}`);
    toggle.title=`${collapsed?'展开':'收起'}${label}`;
  }
  function update(value) {collapsed=value;for(const binding of bindings)paint(binding);}
  function bindLeft(panel,label) {
    const content=document.createElement('div');content.className='panel-content';content.id=`panel-content-${++sequence}`;
    content.append(...panel.childNodes);
    const toggle=document.createElement('button');toggle.type='button';toggle.className='panel-toggle';toggle.setAttribute('aria-controls',content.id);
    const binding={panel,content,toggle,label};
    toggle.addEventListener('click',()=>{chosen=true;update(!collapsed);if(compact.matches&&!collapsed)detail.hidden=true;});
    panel.append(toggle,content);bindings.add(binding);paint(binding);
    return ()=>bindings.delete(binding);
  }
  function openDetail() {detail.hidden=false;if(compact.matches)update(true);}
  function addDetailClose() {
    const close=document.createElement('button');close.type='button';close.className='panel-close';close.textContent='×';
    close.setAttribute('aria-label','关闭星系详情');close.title='关闭，点击节点可重新打开';
    close.addEventListener('click',()=>{detail.hidden=true;});detail.prepend(close);
  }
  compact.addEventListener('change',()=>{if(!chosen)update(compact.matches);if(compact.matches)detail.hidden=true;});
  return {bindLeft,openDetail,addDetailClose};
}
