import {escapeText} from './space-model.js';

const themes={
 math:{shelf:'推演书房',desk:'未完成的证明',canvas:'几何草图',inner:'问题的背面',color:'#a4cbd9',paper:'#eef1e8',ink:'#243c42',en:'NOTES ON MATHEMATICAL THINKING'},
 art:{shelf:'灵感与材料',desk:'创作过程簿',canvas:'光与形的练习',inner:'工作室的暗房',color:'#c8b3d9',paper:'#eee9e3',ink:'#4d424c',en:'A STUDIO FOR LOOKING CLOSER'},
 music:{shelf:'声音手记',desk:'聆听与停顿',canvas:'一段声音的形状',inner:'频率之间',color:'#d7ae91',paper:'#eee9df',ink:'#483d3a',en:'COLLECTING THE SHAPE OF SOUND'},
 tech:{shelf:'实验档案架',desk:'小工具设计札记',canvas:'系统草图',inner:'原型实验舱',color:'#9fc7ba',paper:'#e7eee9',ink:'#304742',en:'SMALL TOOLS, SPECIFIC LIVES'},
 literature:{shelf:'私人阅读架',desk:'写给路过的人',canvas:'一页文字的风景',inner:'句子之外',color:'#c8b386',paper:'#f0ebdf',ink:'#484337',en:'WORDS FOR UNHURRIED WANDERING'},
};
export function demoRoomLabels(node){const t=themes[node.cluster];return [`${node.owner}的${t.shelf}`,t.desk,t.canvas,t.inner];}

// Authored starter notes, not AI-generated claims or records of real users.
const mathNotes=[
 ['距离的另一种写法','在平面上，与两个固定点距离相等的点落在哪里？先画出几组点，再把猜测写成一句能被检查的话。','设 A=(-1,0)，B=(1,0)，P=(x,y)。PA²=PB² 化简得到 (x+1)²+y²=(x-1)²+y²，因此 x=0。等距离的条件变成了一条直线。','垂直平分线让一个关于距离的问题变成了位置关系。反过来也要检查：线上的每一点是否真的满足原条件？','PA² − PB² = 4x'],
 ['折痕为什么平分一条线段','把纸上的点 A 折到点 B 上，留下的折痕为什么是线段 AB 的垂直平分线？关键不是观察得多像，而是折叠保持距离。','折痕上的点 P 在翻折后不动，而 A 的像是 B。于是 PA=PB。所有这样的点共同组成 AB 的垂直平分线。','先做一次折叠，再画出连接线，标注哪些点不动、哪些距离相等。让操作成为推理的一部分。','PA = PB'],
 ['无穷旅店怎样腾出房间','把房间依次编号为正整数。即使每个房间都住了人，只要让原来第 n 间的客人搬到第 n+1 间，就能空出第一间。','如果新来的人也能按正整数编号，可以把原来第 n 间的客人搬到第 2n 间。全部奇数号房间便留给新客人。','这描述的是可数无穷的对应关系，不能由此推断所有无穷集合都能用同样方式编号。','n ↦ 2n'],
 ['把差距写成一个平方','固定长方形的周长，可以怎样比较不同长宽组合的面积？设半周长为 s，面积就是 x(s-x)。','配方得到 x(s-x)=s²/4-(x-s/2)²。平方项总是非负，因此面积在 x=s/2 时最大，也就是长和宽相等。','这里使用了长度为正且周长固定的条件。保留下平方项，就能看出偏离正方形会损失多少面积。','A = s²/4 − (x − s/2)²'],
 ['先看连接，再看形状','在一根完整的橡皮筋上画出几个点，缓慢拉伸它。具体的长度、角度变了，但点沿橡皮筋的连接关系仍然可以保持。','把线段与圆比较：删掉线段的一个内部点会让它分成两段；删掉圆上的一个点，剩下的部分仍然连在一起。','用能够清楚定义、能够在变形中追踪的性质来区分对象。拓扑的直觉从这里起步，不必急着把所有形状都叫作相同。','形状可以变，连接值得追踪'],
 ['下雨之后怎样更新判断','先验概率描述看到新证据之前的判断，条件概率描述把证据算进去之后的判断。两者回答的问题不同。','假设 100 天中有 20 天下雨，其中 15 天早晨有乌云；其余 80 天中有 20 天早晨有乌云。在有乌云的 35 天中，15 天下雨，比例为 15/35。','这是一个给定样本中的频数例子。P(乌云|下雨)=15/20，与 P(下雨|乌云)=15/35 不相等。','P(雨|云) = 15 / 35'],
 ['从递推中听见节奏','从 1、1 开始，让后一项等于前两项之和，得到 1、1、2、3、5、8……每个新数字都带着前两步的痕迹。','可以把这些数作为段落长度或色块尺寸，观察规则如何改变作品。创作里的数列是一种约束，不是审美的证明。','当项数增加时，后一项与前一项的比值逐渐接近黄金比例；有限的几项并不已经等于它。','Fₙ₊₂ = Fₙ₊₁ + Fₙ'],
 ['一个模型先写清楚什么','建立一个简单模型，第一步通常是说明对象、变量、单位与假设。省掉这些说明，漂亮的公式也可能回答错问题。','假设速度保持不变，距离 d=vt。若速度随时间明显变化，用同一个固定 v 描述整个过程就需要解释它代表平均速度还是某一时刻的速度。','把测量和预测放在一起比较，记录误差出现的位置。模型的边界本身也是结果。','d = v · t（速度恒定时）'],
 ['每次放大，规则仍在','从一条线段开始，把它三等分，再用一个等边三角形的两条边替代中间一段，得到四条各为原长度三分之一的线段。','重复这个操作，边界的总长度每轮乘以 4/3。第 n 轮长度是 L₀(4/3)ⁿ。注意我们讨论的是这个构造，不是所有真实海岸。','有限次迭代的图像是理解规则的入口。画面能显示多少细节，还受到分辨率和迭代次数限制。','Lₙ = L₀ · (4/3)ⁿ'],
 ['辅助线是一种重新组织','在欧氏平面中，过三角形的一个顶点作对边的平行线，可以把另外两个内角通过平行线的角关系搬到同一条直线上。','三个角拼成一个平角，得到内角和为 180°。推理中真正起作用的是平行线的角关系，而不是图画看起来有多规整。','留意“欧氏平面”的前提。在球面等其他几何背景里，结论需要重新讨论。','α + β + γ = 180°'],
 ['一笔走完之前先数次数','把路口看成顶点，道路看成边。一笔走过每条边且不重复，就是在图中寻找一条欧拉通路。','对有边的连通无向图，若所有顶点度数均为偶数，可以找到闭合的欧拉回路；若恰好有两个奇度顶点，则通路的起终点是这两个点。','连接性同样重要。两组彼此分开的道路，不能仅靠度数条件就被一笔走完。','奇度顶点：0 个或 2 个'],
];
const notes={
 art:[['先画没有名字的形状','把熟悉的物件当成明暗、边缘与负空间来观察，暂时不急着叫出名字。','选一只杯子，分别只画外轮廓、阴影与杯柄中间的空白。三张图使用同一个观察角度。','比较哪一张最能让你重新看见它。记录观察方法，而不只保存最后一张成品。','轮廓 / 阴影 / 空白'],['给颜色一个邻居','同一种颜色放在不同背景上，会显得轻重、冷暖不同。配色需要连同相邻区域一起观察。','取一个灰色方块，分别放进浅色、深色和互补色倾向的背景。保持方块本身的数值不变。','把你的第一反应写下来，再对照实际选色数值。区分视觉感受和数值变化。','同一色块，三种背景'],['把过程也放进作品','材料选择、失败的构图和最后保留的一笔，都能帮助你理解作品怎样形成。','先列出本次创作的一个约束：只用三种颜色，或只用直线。在同一约束下做三份小稿。','挑一份继续发展，同时保留另外两份。未采用的方向也属于你的创作档案。','观察 → 小稿 → 选择']],
 music:[['给一个房间画声音地图','闭上眼睛，留意近处、远处、持续与偶发的声音。先把它们的位置写下来。','用一分钟记下听见的事件：时钟、窗外车流、脚步、自己的呼吸。这里记录的是聆听练习，没有预置音频。','换一个位置再听。比较你注意到的东西与真实声源之间的差异。','近 / 远 / 持续 / 偶发'],['节拍之外还有重音','把同样数量的拍子分成不同组合，可以得到不同的行进感。数字分组是练习工具，听感仍需要实际尝试。','连续数七拍，分别按 2+2+3 和 3+2+2 的重音分组拍手。保持基本拍速不变。','记录哪一种更像走路，哪一种更像转弯。文字先描述体验，不代替声音本身。','2 + 2 + 3 / 3 + 2 + 2'],['留下一点没有填满的时间','声音之间的空白也会影响一句音乐的方向。停顿可以让已经出现的材料被重新听见。','写下四个简单的节奏片段，先连续拍出，再在第三个片段前留一小段空白。','比较停顿前后的期待感。只改变一个条件，才容易说明变化来自哪里。','声音，也包括等待']],
 tech:[['先定义一个具体的使用时刻','一个小工具可以先服务于一个明确场景。使用者是谁，在什么时刻打开，要完成哪一件事？','写一句场景说明：我读到一个需要回看的段落，想在十秒内保存它的地址和一句备注。','以这句话检查每个按钮。暂时用不上的功能可以留在下一轮，而不是挤进当前页面。','场景 → 动作 → 结果'],['让状态能够被看见','保存、上传、网络中断与重试，都是功能的一部分。界面应说明正在发生什么。','为一份上传任务列出状态：尚未开始、正在上传、已上传待确认、完成、可恢复的失败。','每种状态写一个可执行的下一步。不要在没有收到成功确认时显示已保存。','等待 / 进行 / 确认 / 完成'],['把实验的边界写下来','原型可以很小，但需要说明已经验证什么、依赖什么、哪些地方仍是演示。','给项目写一页运行说明，包含启动方式、数据位置和一次最短的使用路径。','请另一个人只按说明操作。记录他们卡住的地方，再修改文档或界面。','能运行，也能解释']],
 literature:[['把一件小事写具体','先记录能被观察到的细节，再决定是否需要抽象的感受。物件、动作和时间可以帮助文字落地。','把“今天很安静”改写为三个可见或可听的片段，例如水烧开的声音、没有翻动的报纸、窗台上的光。','删去一个解释性的形容词，看看细节是否仍能传达你的意思。','先看见，再命名'],['给一句话换一个距离','同一件事可以用远景、近景和一个人的视角分别写出。距离改变了读者能知道的东西。','写一个人走过桥的片段。第一遍只写动作，第二遍加入桥下的声音，第三遍加入他不愿说出的一个念头。','比较三版，选择你希望读者靠近的位置。保留没有采用的版本。','远景 / 近景 / 内心'],['在书页旁边留下问题','阅读笔记不必变成对全书的结论。一个没理解的段落、一个想反驳的观点，就能成为入口。','记下原文所在位置，再用自己的话重述它。将引用、转述与个人判断分开记录。','过几天回来读自己的重述，检查它有没有遗漏重要的前提。','位置 / 重述 / 问题']],
};

function artSvg(node,index){
 const theme=themes[node.cluster],color=theme.color;let forms='';
 if(node.cluster==='math'){
  forms=`<g fill="none" stroke="${color}" stroke-width="2"><path d="M180 760H1430M280 890V130" opacity=".3"/><circle cx="800" cy="510" r="270"/><path d="M530 510L980 285L980 735Z"/><path d="M800 240V780M530 510H1070" stroke-dasharray="9 12" opacity=".5"/></g>`;
 }else if(node.cluster==='music'){
  forms=Array.from({length:65},(_,i)=>{const height=35+Math.abs(Math.sin(i*.21+index)*Math.cos(i*.12))*460;return `<path d="M${150+i*20} ${510-height/2}v${height}" stroke="${color}" stroke-width="5" opacity="${.25+i/95}"/>`;}).join('');
 }else if(node.cluster==='tech'){
  forms=Array.from({length:9},(_,i)=>{const x=240+(i%3)*410,y=250+Math.floor(i/3)*210;return `<rect x="${x}" y="${y}" width="280" height="110" rx="9" fill="none" stroke="${color}" opacity=".65"/><path d="M${x+280} ${y+55}h130" stroke="${color}" opacity=".25"/><circle cx="${x+30}" cy="${y+55}" r="5" fill="${color}"/>`;}).join('');
 }else if(node.cluster==='art'){
  forms=`<circle cx="${670+index*3}" cy="420" r="240" fill="${color}" opacity=".8"/><rect x="730" y="410" width="420" height="300" rx="6" fill="#66858d" transform="rotate(-12 900 550)"/><path d="M250 760Q680 160 1320 740" fill="none" stroke="#d0bb96" stroke-width="3"/>`;
 }else{
  forms=Array.from({length:8},(_,i)=>`<path d="M280 ${290+i*58}Q${620+index*4} ${230+i*62} ${1280-i*52} ${285+i*58}" fill="none" stroke="${color}" stroke-width="${i===2?4:2}" opacity="${.25+i*.08}"/>`).join('');
 }
 return `<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="1000" viewBox="0 0 1600 1000"><rect width="1600" height="1000" fill="#14202a"/><g fill="${color}" opacity=".17">${Array.from({length:42},(_,i)=>`<circle cx="${50+(i*137+index*23)%1500}" cy="${70+(i*83)%840}" r="1.5"/>`).join('')}</g><text x="100" y="110" fill="${color}" font-size="16" letter-spacing="5">STARFIELD / STUDY ${String(index+1).padStart(2,'0')}</text>${forms}<text x="100" y="940" fill="${color}" font-size="20">${escapeText(node.owner)} · ${escapeText(theme.canvas)} / 示例画稿</text></svg>`;
}
function article(node,note,svg,index){
 const t=themes[node.cluster];
 return `<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escapeText(note[0])}</title><style>*{box-sizing:border-box}body{margin:0;background:${t.paper};color:${t.ink};font:15px/2 Georgia,'Microsoft YaHei',serif}main{max-width:850px;margin:auto;padding:45px 38px 70px}small{font:9px/1.8 Arial,sans-serif;letter-spacing:2.6px;color:#7d8886}h1{font-size:clamp(25px,5vw,38px);line-height:1.6;font-weight:400;margin:22px 0}h2{font-size:13px;letter-spacing:2px;font-weight:400;margin:26px 0 10px}p{opacity:.85;margin:0 0 14px}.figure{margin:25px 0}.figure svg{width:100%;height:auto;max-height:340px}.idea{border-left:2px solid #748d8d80;padding:18px 24px;font-size:22px;line-height:1.6;background:#ffffff45;margin:30px 0}.foot{margin-top:40px;border-top:1px solid #0002;padding-top:18px;font-size:11px;opacity:.55}@media(max-width:550px){main{padding:30px 22px}.idea{font-size:18px}}</style><main><small>${t.en} / ${String(index+1).padStart(2,'0')}</small><h1>${escapeText(note[0])}</h1><p>${escapeText(node.owner)} · ${escapeText(node.name)} · 公开示例笔记</p><div class="figure">${svg}</div><h2>从一个具体的问题开始</h2><p>${escapeText(note[1])}</p><div class="idea">${escapeText(note[4])}</div><h2>留下一次尝试</h2><p>${escapeText(note[2])}</p><h2>下一页还可以追问</h2><p>${escapeText(note[3])}</p><div class="foot">这是为星屿体验编写的示例内容，人物为虚构。你可以返回书房，继续阅读其他笔记，或沿顶部路径进入更深一层星系。</div></main></html>`;
}

export function createDemoSpaces(nodes){
 const byNode=new Map(nodes.map((n,i)=>[n.id,{node:n,index:i}])),records=new Map(),roots=new Map();
 const brief=s=>({id:s.id,owner_id:s.owner_id,parent_id:s.parent_id,kind:s.kind,title:s.title,visibility:'public',revision:1,demo:true,description:s.description});
 function build(id){
  if(roots.has(id))return;
  const data=byNode.get(id);if(!data)return;const {node,index}=data,t=themes[node.cluster];
  const sid=key=>`d-${node.id}--${key}`;
  function add(key,parent,kind,title,payload={},description=''){
   const s={id:sid(key),owner_id:`demo-${node.id}`,parent_id:parent?sid(parent):null,kind,title,visibility:'public',revision:1,own:false,demo:true,owner:node.owner,description,payload,children:[],ancestors:[]};records.set(s.id,s);return s;
  }
  const root=add('root',null,'galaxy',node.name,{},node.bio);roots.set(id,root.id);
  add('library','root','study',`${node.owner}的${t.shelf}`,{},'三份写给路过者的主题笔记');
  const journal=`# ${t.desk}\n\n${node.bio}\n\n## 最近留意的事情\n\n${node.cluster==='math'?'把直觉画成图，再把图里使用的条件逐一写清楚。我想保留中途的错误，因为它们往往比最后的结论更能解释一段思路。':node.cluster==='literature'?'我开始记下那些很小的场景。并不急着写成故事，只先确认自己看到了什么，听到了什么，又把什么误认为理所当然。':'这次先限制材料和步骤。每次只调整一个条件，把变化前后的结果并排放着，慢慢辨认自己究竟喜欢哪一部分。'}\n\n## 给下一次尝试的约束\n\n- 从「${node.tags[0]}」里选一个具体对象。\n- 用「${node.tags[1]}」的方法重新观察它。\n- 留下一份过程记录，以及一个尚未解决的问题。\n\n**这一页保留过程，也给下一次回来留一个起点。**\n\n—— ${node.owner} / 星屿虚构示例`;
  add('journal','root','writing',t.desk,{text:journal},'观察、尝试与未完成的想法');
  const svg=artSvg(node,index);add('drawing','root','drawing',t.canvas,{svg},'一份可以打开与导出的示例画稿');
  add('inner','root','galaxy',t.inner,{},`沿着${node.tags[0]}，再向里走一层`);
  add('inner-library','inner','study','下一层的参考架',{},'在嵌套星系中继续阅读');
  add('inner-journal','inner','writing','留给下一次的一个问题',{text:`# ${node.children[0].title}\n\n${journal.split('\n\n').slice(2).join('\n\n')}\n\n## 继续向里走\n\n这一页位于另一层星系中。路径保留了你从哪里来；回到上一级，就能重新看见其他方向。`},'带着问题回来，而不是急着结束');
  const clusterIndex=nodes.filter(n=>n.cluster===node.cluster).findIndex(n=>n.id===node.id);
  const kit=node.cluster==='math'?[mathNotes[clusterIndex%11],mathNotes[(clusterIndex+3)%11],mathNotes[(clusterIndex+7)%11]]:notes[node.cluster];
  kit.forEach((note,i)=>add(`book-${i+1}`,'library','book',note[0],{html:article(node,note,svg,i)},'一页可阅读的主题笔记'));
  add('inner-book','inner-library','book',`从${node.tags[0]}继续出发`,{html:article(node,kit[0],svg,3)},'在下一层换一种速度重新阅读');
  for(const s of records.values()){
   if(s.owner_id!==`demo-${node.id}`)continue;
   s.children=Array.from(records.values()).filter(c=>c.parent_id===s.id).map(brief);
   const ancestors=[];let parent=s.parent_id;
   while(parent){const p=records.get(parent);ancestors.unshift(brief(p));parent=p.parent_id;}
   s.ancestors=ancestors;
  }
 }
 function get(id){
  if(!/^d-[a-z0-9-]+--[a-z0-9-]+$/.test(id))return null;
  const marker=id.lastIndexOf('--');build(id.slice(2,marker));
  return records.has(id)?structuredClone(records.get(id)):null;
 }
 return {get,root(id){build(id);return roots.has(id)?get(roots.get(id)):null;},preview(id){return this.root(id)?.children||[];}};
}
