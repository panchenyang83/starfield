// Render documents as pixels only; no PDF JavaScript, links or embedded actions run.
export function mountPDF(stage,{url,title}){
  stage.classList.add('sp-pdf');
  const make=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;};
  const wrap=make('section',undefined,'sp-pdf-reader'),tools=make('div',undefined,'sp-tools');
  const viewport=make('div',undefined,'sp-pdf-viewport'),status=make('p','正在读取 PDF…','sp-pdf-status');status.setAttribute('role','status');
  let alive=true,doc=null,task=null,objectURL=null,pageNumber=1,zoom=1,revision=0,painting=false,resizeTimer;
  const controller=new AbortController();
  const action=(label,fn)=>{const b=make('button',label,'sp-button');b.type='button';b.disabled=true;b.addEventListener('click',fn);return b;};
  const previous=action('← 上一页',()=>{pageNumber=Math.max(1,pageNumber-1);paint();});
  const next=action('下一页 →',()=>{pageNumber=Math.min(doc.numPages,pageNumber+1);paint();});
  const page=make('input');page.type='number';page.min='1';page.value='1';page.disabled=true;page.setAttribute('aria-label','跳转页码');
  const total=make('span','/ —','sp-pdf-total');
  page.addEventListener('change',()=>{pageNumber=Math.max(1,Math.min(doc.numPages,Math.trunc(Number(page.value))||1));paint();});
  const smaller=action('−',()=>{zoom=Math.max(.5,zoom-.25);paint();});smaller.setAttribute('aria-label','缩小 PDF');
  const larger=action('＋',()=>{zoom=Math.min(2.5,zoom+.25);paint();});larger.setAttribute('aria-label','放大 PDF');
  const fit=action('适合宽度',()=>{zoom=1;paint();});
  const download=action('下载 PDF',()=>{const link=make('a');link.href=objectURL;link.download=title+'.pdf';link.click();});
  tools.append(previous,page,total,next,smaller,larger,fit,download);viewport.append(status);wrap.append(tools,viewport);stage.append(wrap);
  function controls(){
    page.value=String(pageNumber);page.max=String(doc.numPages);page.disabled=false;
    total.textContent=`/ ${doc.numPages}`;previous.disabled=pageNumber===1;next.disabled=pageNumber===doc.numPages;
    smaller.disabled=zoom<=.5;larger.disabled=zoom>=2.5;fit.disabled=false;
  }
  async function paint(){
    revision++;if(painting||!alive||!doc)return;painting=true;
    try{
      let rendered=-1;
      while(alive&&rendered!==revision){
        rendered=revision;const wanted=pageNumber;controls();status.textContent=`正在绘制第 ${wanted} 页…`;
        const pdfPage=await doc.getPage(wanted);if(!alive)return;
        const base=pdfPage.getViewport({scale:1});
        const scale=Math.max(1,viewport.clientWidth-36)/base.width*zoom;
        const view=pdfPage.getViewport({scale});
        // Bound GPU memory for scans and unusually large page dimensions.
        const ratio=Math.min(window.devicePixelRatio||1,2,8192/view.width,8192/view.height,Math.sqrt(12000000/(view.width*view.height)));
        const canvas=make('canvas',undefined,'sp-pdf-page');canvas.setAttribute('aria-label',`${title}，第 ${wanted} 页`);
        canvas.width=Math.max(1,Math.floor(view.width*ratio));canvas.height=Math.max(1,Math.floor(view.height*ratio));
        canvas.style.width=view.width+'px';canvas.style.height=view.height+'px';
        await pdfPage.render({canvasContext:canvas.getContext('2d'),viewport:view,transform:[ratio,0,0,ratio,0,0]}).promise;
        pdfPage.cleanup();if(!alive)return;
        if(rendered===revision){viewport.replaceChildren(status,canvas);status.textContent=`第 ${wanted} / ${doc.numPages} 页 · ${Math.round(zoom*100)}%`;viewport.scrollTop=0;}
      }
    }catch(error){if(alive)status.textContent='本页无法显示，可尝试其他页或下载原文件。';}
    finally{painting=false;}
  }
  async function load(){
    const response=await fetch(url,{credentials:'same-origin',signal:controller.signal,cache:'no-store'});
    if(!response.ok)throw new Error(response.status===404?'文件不存在或没有访问权限。':'PDF 读取失败，请重新登录或稍后重试。');
    const data=new Uint8Array(await response.arrayBuffer());if(!alive)return;
    objectURL=URL.createObjectURL(new Blob([data],{type:'application/pdf'}));download.disabled=false;
    const pdfjs=await import('./vendor/pdfjs/pdf.js');if(!alive)return;
    pdfjs.GlobalWorkerOptions.workerSrc=new URL('./vendor/pdfjs/pdf.worker.js',import.meta.url).href;
    const assets=new URL('./vendor/pdfjs/',import.meta.url).href;
    task=pdfjs.getDocument({data,isEvalSupported:false,cMapUrl:assets+'cmaps/',cMapPacked:true,
      standardFontDataUrl:assets+'standard_fonts/',wasmUrl:assets+'wasm/'});
    task.onPassword=(update,reason)=>{
      if(!alive)return;
      const password=prompt(reason===2?'密码不正确，请重新输入 PDF 密码：':'此 PDF 已加密，请输入密码：');
      if(password===null){status.textContent='已取消解锁，可下载原文件阅读。';task.destroy().catch(()=>{});}else update(password);
    };
    doc=await task.promise;if(!alive)return;
    paint();
  }
  load().catch(error=>{if(alive)status.textContent=error.message||'无法打开 PDF，可下载后在本地阅读。';});
  const resize=()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>paint(),150);};
  window.addEventListener('resize',resize);
  return ()=>{alive=false;controller.abort();clearTimeout(resizeTimer);window.removeEventListener('resize',resize);
    if(task)task.destroy().catch(()=>{});if(objectURL)URL.revokeObjectURL(objectURL);};
}
