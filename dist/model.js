// All profiles below are fictional sample content. Positions stay stable across visits.
import {demoRoomLabels} from './demo-spaces.js';
export const clusters = [
  { id: 'math', name: '数学与秩序', en: 'MATHEMATICS', color: '#99caff', position: [-23, 8, -9], description: '从一个漂亮的问题，走向更辽阔的秩序。' },
  { id: 'art', name: '视觉与创作', en: 'ART & IMAGE', color: '#d4adff', position: [-10, -14, 13], description: '让想象留下形状，让日常重新被看见。' },
  { id: 'music', name: '声音与共振', en: 'SOUND & MUSIC', color: '#f0b69b', position: [15, 13, 5], description: '收集声音，也收集声音之后的安静。' },
  { id: 'tech', name: '技术与未来', en: 'CODE & FUTURE', color: '#91d8c4', position: [25, -9, -17], description: '把好奇心写成可以触摸的小东西。' },
  { id: 'literature', name: '文字与漫游', en: 'WORDS & WANDER', color: '#e6c58a', position: [0, 23, -22], description: '以文字为坐标，缓慢接近另一种生活。' },
];

const profiles = {
  math: [
    ['lin-xu', '林间的几何', '林序', '在树影、折纸与建筑里寻找几何。这里存放一些还没有写完的证明，和把抽象变得可见的小实验。', ['几何', '可视化', '创作'], ['会呼吸的圆', '折纸里的公理', '一页证明']],
    ['zhe-zhi', '折纸公理', '陈折', '一张纸就是一座实验室。研究折痕、对称和手指能理解的数学。', ['几何', '手作', '教育'], ['一张纸的七次折叠', '折痕观察簿']],
    ['wu-qiong', '无穷旅店', '许无穷', '给陌生的数学概念留一间房。用故事解释集合、无穷和那些反直觉的事。', ['集合', '阅读', '教育'], ['旅店仍有空房', '无穷的明信片', '故事之后的问题']],
    ['man-man', '慢慢证明', '周慢', '不赶进度的证明练习。喜欢把卡住的地方也留下来，等下次路过的朋友。', ['代数', '笔记', '阅读'], ['今天只证一件事', '错误也有用', '书页边缘', '待解的问题']],
    ['tuo-pu', '拓扑散步', '孟舟', '咖啡杯、毛线与地铁环线。用散步的速度，摸到连续与连接的形状。', ['拓扑', '城市', '日常'], ['一条不会断的线', '城市的洞']],
    ['gai-lv', '概率晴天', '唐晴', '在不确定里练习诚实。记录天气、骰子，以及对直觉的一点点修正。', ['概率', '数据', '可视化'], ['一百次抛硬币', '雨天的先验', '直觉校准室']],
    ['shu-yu-shi', '数与诗', '白弦', '把斐波那契写进诗行，把节奏听成数列。偶尔也认真做题。', ['数学', '诗歌', '声音'], ['数列的韵脚', '三拍与五拍', '一首素数诗', '纸上练习']],
    ['mo-xing', '模型之间', '顾原', '关心数学怎样走进真实世界。做些小模型，再诚实地记录它们在哪里失效。', ['建模', '编程', '数据'], ['一座城市的慢交通', '模型的盲点']],
    ['fen-xing', '分形海岸', '陆岸', '缩小，再缩小。用代码寻找海岸、树枝和云边缘的重复。', ['分形', '生成艺术', '编程'], ['海岸有多长', '一棵递归的树', '云的参数']],
    ['ou-ji-li-de', '夜读欧几里得', '苏页', '夜里读旧书，白天画辅助线。把古老的论证慢慢译成今天的话。', ['几何', '阅读', '历史'], ['原本第一页', '辅助线图册', '旧书新注', '夜读书单']],
    ['tu-lun', '图论小径', '方径', '从朋友关系到街巷网络，喜欢那些用点和线就能问出来的大问题。', ['图论', '城市', '可视化'], ['一笔走过小城', '朋友之间的距离']],
  ],
  art: [
    ['wu-zhong', '雾中相纸', '江雾', '拍下阴天、窗边和没发生什么的下午。相机只是让我多停留一会儿。', ['摄影', '日常', '光影'], ['窗边的第三小时', '阴天色卡', '没有人的房间']],
    ['qing-you', '青釉工房', '陶青', '手指记得泥土的温度。做杯子，也记录一场窑火带来的意外。', ['陶艺', '手作', '日常'], ['一只不圆的杯', '窑火记录']],
    ['liu-bai', '留白之后', '沈白', '画面里没有放进去的部分，也值得被看见。水墨、纸张和缓慢的线。', ['绘画', '留白', '诗歌'], ['纸上的一场雪', '墨色试验', '线条练习']],
    ['cheng-shi-qie-pian', '城市切片', '许渡', '用速写收集街角的招牌、长椅和等车的人。每一页都保留当时的风。', ['插画', '城市', '日常'], ['巷口十二景', '等车的人', '小店字体', '走路地图']],
    ['guang-de-bian-jie', '光的边界', '何棱', '让玻璃、镜面和几何相遇。制作一些只有在特定光线里才出现的装置。', ['几何', '装置', '光影'], ['折射小室', '一天的影子']],
    ['xiang-su-hua-yuan', '像素花园', '罗芽', '用几行代码种花。关心生成图像里那些不完全可控的生长。', ['生成艺术', '编程', '自然'], ['一千种叶脉', '噪声花圃', '种子的代码']],
    ['zhi-shang-xing-xing', '纸上行星', '叶星', '剪纸、拼贴与旧杂志。把微不足道的碎片装订成新的世界。', ['拼贴', '手作', '创作'], ['口袋里的宇宙', '旧杂志第二生', '拼贴材料簿', '蓝色行星']],
    ['se-wen', '色温实验', '温橘', '研究颜色怎样改变一个房间的情绪。这里是一份未完成的配色日记。', ['设计', '光影', '可视化'], ['黄昏的六种橘', '房间的色温']],
    ['shan-ye', '山野图鉴', '青禾', '给一路遇见的野草画肖像。不急着叫出名字，先认真看一会儿。', ['插画', '自然', '笔记'], ['四月的路边', '一片叶子的背面', '山行手册']],
    ['ke-jian-feng', '可见的风', '宋轻', '把看不见的风变成纸的运动。做些轻巧的动态装置，也和声音一起玩。', ['装置', '声音', '创作'], ['风经过的时候', '纸片与低频', '运动草图', '窗前试验']],
    ['fu-wen', '浮纹档案', '莫纹', '拓印井盖、树皮与墙面。收集城市和自然留在表面的笔迹。', ['纹理', '城市', '自然'], ['路面的星图', '树皮档案']],
  ],
  music: [
    ['ye-hang', '夜航频率', '周眠', '把城市深夜的嗡鸣剪进电子乐。耳机里的小小夜航，每周多一段声音。', ['电子音乐', '城市', '创作'], ['凌晨两点的频率', '末班车采样', '夜航草稿']],
    ['shan-gu-hui-sheng', '山谷回声', '陆遥', '带着录音机走路。风、溪水与远处的狗叫，都是值得完整听完的声音。', ['田野录音', '自然', '声音'], ['溪流的两个声道', '一小时山风']],
    ['qin-jian-ri-ji', '琴键日记', '余音', '每天弹一点，不追求总是弹对。这里有练习里的停顿，也有偶然喜欢的旋律。', ['钢琴', '日常', '笔记'], ['十七个和弦', '周日即兴', '慢练清单']],
    ['bu-gui-ze-jie-pai', '不规则节拍', '阿律', '听懂一个节拍，再故意把它打乱。喜欢数学、鼓机与身体里的摇摆。', ['节奏', '数学', '电子音乐'], ['五拍的走路方法', '七的循环', '鼓机小抄', '节奏问答']],
    ['jiao-pian-pei-yue', '胶片配乐室', '林映', '为短片写音乐，也为偶然拍下的十秒钟找一段合适的沉默。', ['配乐', '摄影', '创作'], ['雨中的空镜', '十秒钟的主题']],
    ['lao-chang-pian', '旧唱片来信', '陈旧', '唱片背面常常藏着另一段生活。记录爵士、旧录音和听歌时读到的文字。', ['爵士', '阅读', '历史'], ['一张唱片的背面', '蓝调旁注', '本周慢听']],
    ['ren-sheng-xing-tu', '人声星图', '许合', '录下朋友的哼唱，再把它们叠成一片很轻的合声。欢迎带来自己的声部。', ['人声', '声音', '共创'], ['四个人的晚安', '一口气的长度', '和声便笺', '声部邀请']],
    ['he-cheng-qi', '合成器小岛', '沈波', '把波形当作积木。喜欢温暖的模拟音色，也写一些能在浏览器里响起来的小工具。', ['合成器', '编程', '电子音乐'], ['从一条正弦波开始', '音色配方']],
    ['yu-zhong', '雨中电台', '夏雨', '一份没有固定播出时间的歌单。给雨天、洗碗和等人分别留一个频道。', ['歌单', '日常', '声音'], ['洗碗时的二十分钟', '雨天频道', '等人的歌']],
    ['sheng-yin-biao-ben', '声音标本室', '方声', '收集电梯、钟摆和铅笔落在桌上的声音。平凡物件也有自己的音色。', ['田野录音', '装置', '日常'], ['铅笔的十二次落地', '楼道共鸣', '声音卡片', '物件合奏']],
    ['shi-de-sheng-bu', '诗的声部', '江吟', '朗读是一种重新写作。让诗句在呼吸和停顿里找到另一种形状。', ['诗歌', '人声', '阅读'], ['把逗号读成风', '一首诗的两种距离']],
  ],
  tech: [
    ['yun-dun', '云端手作', '程一', '把奇怪的想法做成可以打开的小网页。喜欢轻巧的工具，也喜欢工具背后的具体生活。', ['编程', '创作', '开源'], ['一间浏览器小屋', '小工具抽屉', '未完成清单']],
    ['kai-yuan-wen-shi', '开源温室', '顾芽', '像养植物一样维护开源项目。写文档、修小问题，也欢迎第一次贡献的人。', ['开源', '教育', '编程'], ['给新朋友的第一题', '维护者周记']],
    ['shu-ju-man-you', '数据漫游', '闻数', '用小数据看见生活的纹理。记录步行、阅读和城市里那些被忽略的变化。', ['数据', '城市', '可视化'], ['我走过的三百公里', '借阅记录的四季', '数据采集簿']],
    ['ji-qi-ye-xu', '机器也许', '徐也', '研究人怎样和机器一起想事情。先做小实验，再讨论宏大的未来。', ['人工智能', '设计', '笔记'], ['一位不太可靠的助手', '界面里的信任', '人机对话札记', '实验失败集']],
    ['liu-lan-qi-wan-ju', '浏览器玩具箱', '阿零', '做一些打开就能玩的交互小物。输入、声音和鼠标轨迹都可以变成材料。', ['交互', '编程', '声音'], ['跟着光标游泳', '会回应的按钮']],
    ['dian-lu-hua-yuan', '电路花园', '吴焊', '用传感器照看植物，用焊锡连接想法。做得慢一点，才能看懂电流经过的路。', ['硬件', '自然', '手作'], ['植物的湿度日记', '一盏会呼吸的灯', '焊台笔记']],
    ['shu-zi-di-qiu', '数字地球仪', '沈洲', '用地图和三维图形讲述地理。喜欢可旋转的地球，也喜欢真实走过的路。', ['三维', '可视化', '城市'], ['河流的骨架', '可旋转的故乡', '地形小样', '路上的坐标']],
    ['wu-zhang-ai', '每个人的界面', '许同', '让网页对更多人好用一点。从键盘顺序、文字大小和一次耐心的观察开始。', ['无障碍', '设计', '教育'], ['只用键盘的一天', '可读性的边界']],
    ['su-ye-bian-yi', '夙夜编译', '时序', '研究程序语言里那些优雅的约束。偶尔用类型系统解释生活，通常解释失败。', ['编程', '数学', '阅读'], ['类型的形状', '一门小语言', '编译器旁注']],
    ['sheng-cheng-tian-qi', '生成天气', '温噪', '让粒子、噪声和颜色长成天气。代码是画笔，参数是今天的气压。', ['生成艺术', '编程', '光影'], ['一片算法的云', '风速三到五级', '参数气象台', '渲染日志']],
    ['man-ke-ji', '慢科技笔记', '简宁', '为日常节省一点注意力。偏爱能离线工作、安静可靠、用完就关的小工具。', ['工具', '日常', '开源'], ['离线的口袋书签', '通知清理日']],
  ],
  literature: [
    ['zhi-jian-shan-hai', '纸间山海', '沈砚', '读游记，也写窗外的山。把走过的路与没有去过的地方放在同一本册子里。', ['阅读', '自然', '笔记'], ['向山而行', '未抵达的书单', '窗外一页']],
    ['wan-feng-shi-she', '晚风诗社', '晚棠', '给那些不好好说话的时刻留一首短诗。写风、路灯和回家前的最后一段路。', ['诗歌', '城市', '日常'], ['路灯亮起之前', '晚风的七行']],
    ['mei-zhou-du-yi-ben', '每周读一本', '许页', '不做速度竞赛，只试着把读到的东西记住一点。书评里也保留没读懂的部分。', ['阅读', '笔记', '共创'], ['本周书桌', '没有读懂的三页', '一起读的邀请']],
    ['cheng-shi-jiao-zhu', '城市脚注', '顾巷', '从旧地图和小店招牌里找故事。给变化太快的城市写一些迟到的脚注。', ['城市', '历史', '摄影'], ['消失的巷名', '一张旧地图', '小店口述', '街角照片']],
    ['xu-gou-zhi-wu', '虚构植物园', '梁枝', '种一些现实里不存在的植物。用短篇小说给它们安排气候、邻居和漫长的生长。', ['小说', '自然', '创作'], ['在夜里开花的树', '植物园值班簿']],
    ['xin-jian', '信件慢递', '温书', '写给一个人的文字，常常能走得更远。这里保存书信、邮戳和一些郑重的小事。', ['书信', '日常', '手作'], ['给明年的自己', '没有寄出的第三封', '邮戳收藏']],
    ['ci-yu-ke-kao', '词语考古', '许言', '追踪一个词怎样穿过时间。喜欢方言、旧字典和偶然听见的漂亮说法。', ['语言', '历史', '阅读'], ['故乡的十个词', '字典边缘', '词的旅行', '方言采集']],
    ['ying-pian-zhi-hou', '影片之后', '江映', '散场以后，把还留在心里的画面写下来。也试着听见镜头之外的声音。', ['电影', '摄影', '声音'], ['片尾字幕亮起时', '没有配乐的场景']],
    ['ri-chang-wei-guang', '日常微光', '林夕', '写菜市场、通勤和一顿认真吃完的早餐。平常日子里，也有需要保存的光。', ['随笔', '日常', '光影'], ['早市六点半', '一碗面的距离', '通勤速记']],
    ['ke-huan-cao-gao', '科幻草稿箱', '唐远', '写一些还不够遥远的未来。技术改变世界之前，先改变了谁的早餐？', ['科幻', '人工智能', '创作'], ['星期三的月球早餐', '故障中的城市', '未来的日常', '设定便笺']],
    ['shan-bu-zhe', '散步者手册', '苏行', '沿着一条没走过的路回家。把步行看到的细节写成可以被别人重新走一遍的文字。', ['城市', '自然', '笔记'], ['绕路回家的理由', '桥下的二十分钟']],
  ],
};

const templates = { math: 'math', art: 'gallery', music: 'music', tech: 'journal', literature: 'journal' };

export const demoNodes = clusters.flatMap((cluster, clusterIndex) => profiles[cluster.id].map((profile, index) => {
  const [id, name, owner, bio, tags, titles] = profile;
  const angle = index * 2.3999632297 + clusterIndex * 0.47;
  const radius = index === 0 ? 2.5 : 6.5 + (index % 4) * 1.6;
  const position = [
    cluster.position[0] + Math.cos(angle) * radius,
    cluster.position[1] + Math.sin(angle) * radius * 0.7,
    cluster.position[2] + Math.sin(index * 1.73 + clusterIndex) * 7.8,
  ];
  return {
    id, name, owner, bio, cluster: cluster.id, tags, position, color: cluster.color,
    ...(index === 0 ? { featured: true } : {}),
    children: demoRoomLabels({cluster:cluster.id,owner}).map((title, childIndex) => ({
      id: `${id}-space-${childIndex + 1}`,
      title,
      description: ['三本可读的主题笔记','一份完整的创作手记','一张可以打开的示例画稿','另一层可以进入的星系'][childIndex],
      template: ['journal','journal','gallery','math'][childIndex],
      kind: ['study','writing','drawing','galaxy'][childIndex],
      spaceId: `d-${id}--${['library','journal','drawing','inner'][childIndex]}`,
    })),
  };
}));

const fold = (value) => String(value ?? '').normalize('NFKC').toLocaleLowerCase();
const tagSet = (node) => new Set((node.tags ?? []).map((tag) => fold(tag).trim()).filter(Boolean));

/** Affinity is transparent: each shared tag outweighs community proximity. */
export function relatedNodes(node, nodes, limit = 3) {
  const sourceTags = tagSet(node);
  const count = Number.isFinite(Number(limit)) ? Math.max(0, Math.floor(Number(limit))) : 3;
  return nodes
    .filter((candidate) => candidate !== node && candidate.id !== node.id)
    .map((candidate, index) => {
      const candidateTags = tagSet(candidate);
      const shared = [...sourceTags].filter((tag) => candidateTags.has(tag));
      const sameCluster = Boolean(node.cluster) && node.cluster === candidate.cluster;
      const score = shared.length * 12 + (sameCluster ? 4 : 0);
      const clusterName = clusters.find(({ id }) => id === candidate.cluster)?.name ?? '同一个社群';
      const reason = shared.length
        ? `共同关注${shared.map((tag) => `「${tag}」`).join('、')}${sameCluster ? ` · 同在${clusterName}` : ''}`
        : `同在${clusterName}，探索相邻的兴趣`;
      return { node: candidate, score, reason, index };
    })
    .filter(({ score }) => score > 0)
    .sort((a, b) => b.score - a.score || a.index - b.index)
    .slice(0, count)
    .map(({ node: candidate, score, reason }) => ({ node: candidate, score, reason }));
}

/** A space-separated query matches all words across the visible profile fields. */
export function filterNodes(nodes, { query = '', cluster = 'all' } = {}) {
  const terms = fold(query).trim().split(/\s+/u).filter(Boolean);
  return nodes.filter((node) => {
    if (cluster !== 'all' && node.cluster !== cluster) return false;
    const text = fold([node.name, node.owner, node.bio, ...(node.tags ?? [])].join(' '));
    return terms.every((term) => text.includes(term));
  });
}

const clusterInterests = {
  math: ['数学', '几何', '代数', '拓扑', '概率', '图论', '集合', '分形', '建模', 'math', 'mathematics'],
  art: ['艺术', '绘画', '插画', '摄影', '设计', '拼贴', '装置', '陶艺', '视觉', '光影', 'art'],
  music: ['音乐', '电子音乐', '声音', '田野录音', '钢琴', '合成器', '节奏', '人声', '配乐', '爵士', 'music'],
  tech: ['技术', '编程', '开源', '硬件', '人工智能', '代码', '交互', '数据', '三维', '工具', 'tech', 'code'],
  literature: ['文学', '诗歌', '阅读', '小说', '随笔', '书信', '语言', '科幻', '写作', 'literature'],
};

function normalizeTags(value) {
  if (typeof value !== 'string' && !Array.isArray(value)) throw new Error('标签应为文字或标签列表。');
  const raw = typeof value === 'string' ? value.split(/[\s,，、;；#]+/u) : value;
  if (raw.some((tag) => typeof tag !== 'string')) throw new Error('每个标签都应为文字。');
  const tags = [...new Set(raw.map((tag) => tag.normalize('NFKC').trim()).filter(Boolean))];
  if (tags.length > 6) throw new Error('最多填写 6 个标签。');
  if (tags.some((tag) => [...tag].length > 12)) throw new Error('每个标签请控制在 1–12 个字。');
  return tags;
}

function inferCluster(tags) {
  let selected = 'tech';
  let best = 0;
  for (const [id, interests] of Object.entries(clusterInterests)) {
    const score = tags.reduce((sum, tag) => sum + Number(interests.includes(fold(tag))), 0);
    if (score > best) {
      selected = id;
      best = score;
    }
  }
  return clusters.find(({ id }) => id === selected);
}

export function createPersonalNode({ name, tags = [], bio = '', template = 'journal', html = '' } = {}) {
  if (typeof name !== 'string' || !name.trim() || [...name.trim()].length > 30) {
    throw new Error('星屿名称请填写 1–30 个字。');
  }
  if (typeof bio !== 'string' || [...bio.trim()].length > 160) throw new Error('简介最多填写 160 个字。');
  if (!['math', 'gallery', 'music', 'journal'].includes(template)) throw new Error('请选择有效的空间模板。');
  if (typeof html !== 'string') throw new Error('HTML 内容应为文字。');
  const cleanTags = normalizeTags(tags);
  const cluster = inferCluster(cleanTags);
  const cleanName = name.trim();
  const titles = {
    math: ['我的思考实验室', '证明与草稿', '灵感收集册'],
    gallery: ['我的作品展厅', '创作过程', '灵感收集册'],
    music: ['我的声音小室', '试听与手记', '灵感收集册'],
    journal: ['我的第一篇手记', '正在做的事', '灵感收集册'],
  };
  return {
    id: 'personal',
    name: cleanName,
    owner: '我',
    bio: bio.trim(),
    cluster: cluster.id,
    tags: cleanTags,
    position: cluster.position.map((value, index) => value + [3.2, 2.6, 1.8][index]),
    color: cluster.color,
    ...(html ? { html } : {}),
    children: titles[template].map((title, index) => ({
      id: `personal-space-${index + 1}`,
      title,
      description: index === 0 ? `${cleanName}的第一处空间，从这里开始表达自己。` : '留给新的作品、日常与尚未成形的想法。',
      template: index === 0 ? template : index === 2 ? 'gallery' : 'journal',
      ...(index === 0 && html ? { html } : {}),
    })),
  };
}

/** Validate persisted JSON before any profile or scene code touches its fields. */
export function validateStoredPersonal(value) {
  const record = (entry) => entry !== null && typeof entry === 'object' && !Array.isArray(entry);
  const shortText = (entry, maximum) => typeof entry === 'string' && Boolean(entry.trim()) && [...entry].length <= maximum;
  const htmlLimit = 2 * 1024 * 1024;
  const safeHtml = (entry) => entry === undefined || (
    typeof entry === 'string' && entry.length <= htmlLimit && new TextEncoder().encode(entry).byteLength <= htmlLimit
  );
  if (!record(value) || value.id !== 'personal') return false;
  if (!shortText(value.name, 30) || !shortText(value.owner, 30)) return false;
  // The creation form deliberately permits an empty biography.
  if (typeof value.bio !== 'string' || [...value.bio].length > 160) return false;
  if (!clusters.some(({ id }) => id === value.cluster)) return false;
  if (typeof value.color !== 'string' || !/^#(?:[\da-f]{3}|[\da-f]{6})$/iu.test(value.color)) return false;
  if (!Array.isArray(value.position) || value.position.length !== 3 || !Array.from(value.position).every(Number.isFinite)) return false;
  if (!Array.isArray(value.tags) || value.tags.length > 6) return false;
  for (const tag of value.tags) if (!shortText(tag, 12)) return false;
  if (!safeHtml(value.html)) return false;
  if (!Array.isArray(value.children) || value.children.length < 1 || value.children.length > 12) return false;
  const childIds = new Set([value.id]);
  for (const child of value.children) {
    if (!record(child) || typeof child.id !== 'string' || !child.id.trim() || childIds.has(child.id)) return false;
    if (!shortText(child.title, 30) || !['math', 'gallery', 'music', 'journal'].includes(child.template)) return false;
    if (child.description !== undefined && typeof child.description !== 'string') return false;
    if (!safeHtml(child.html)) return false;
    childIds.add(child.id);
  }
  return true;
}
