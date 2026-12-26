// Only an instruction at the start of the user's turn can select a private drive.
// Keep the question intact for the assistant. Search only the leading references.
function parseAskQuarkIntent(text, active = false) {
  const query = String(text || '').trim();
  const start = query.replace(/^(?:麻烦你?|请你?|能否|可以|你)?\s*(?:帮我|替我|给我|为我)?\s*/, '');
  const action = /^(?:再|先|直接|重新|继续|改为|改|换成|换)?(?:查阅|查看|查询|查找|查一查|查|搜索|搜|检索|找出|找|翻阅|阅读|读取|读|看看|看|打开|调取|调用|使用|用|根据|依据|基于|参考|分析|总结|概括|梳理|整理|对比|比较|换成|改为)(?:一下)?\s*/;
  const before = start.match(action)?.[0] || '';
  const rest = start.slice(before.length);
  const drive = rest.match(/^(?:在|去|到|从|通过|向)?\s*(?:我的|我在|我)?\s*([@＠]?)夸克(?:网盘|云盘)?(?:里面|里|中|上|内)?的?\s*[，,:：]?\s*/);
  const body = rest.slice(drive?.[0].length || 0).replace(/^请?\s*(?:帮我|替我|给我|为我)?\s*/, '');
  const after = body.match(action)?.[0] || '';
  if (drive) {
    if (/^(?:讨论|介绍|使用教程|出现故障|出现问题|出错|连接失败|如何设置|设置|配置|登录失败|授权失败|的?功能)/.test(body)) return null;
    const inDrive = /^(?:在|去|到|从)/.test(rest) && /查|找|搜|读|看|分析|总结|梳理|对比/.test(body);
    if (!before && !after && !drive[1] && !inDrive) return null;
    if (/^(?:和|与|浏览器|会员|使用方法|优缺点|怎么|如何|为什么|又?报错|打不开|不能用|无法|不要|别|禁止)/.test(body)
        || /^[^，。！？“「『《‘"']{0,15}(?:故障|出问题|结果不对|失灵|坏了|用不了)/.test(body)
        || /^(?:失败|不到|不了|出错|怎么|为什么|的方法|功能)/.test(body.slice(after.length))) return null;
  } else if (!active || !before || /^(?:本地|电脑|案件|邮箱)/.test(body)) {
    return null;
  }

  const targets = [];
  const reference = body.slice(after.length);
  let tail = reference.replace(/^(?:一个|一份)?(?:名为|名称为|叫做?|标题为)\s*/, '');
  const namedLookup = tail !== reference || /搜索|查找|找出/.test(before + after);
  const unclear = () => ({targets: [], query, needsTarget: true});
  const kindOf = type => !type ? 'any' : /文件夹|目录/.test(type) ? 'folder' : 'file';
  const extension = /\.(?:pdf|docx?|xlsx?|pptx?|txt|md|rtf|csv|wps|ofd|png|jpe?g|zip)\b/i;
  const type = /的?(?:这?[几一两二三四五六七八九十\d]{0,3}[个份])?(文件夹|目录|文件|文档)/;
  // An ordinary follow-up may quote the previous answer. Only retarget on a
  // new lookup or an explicit reference to a different document or folder.
  if (!drive && !/改|换/.test(before) && !type.test(tail) && !extension.test(tail)) return null;
  while (tail) {
    if (targets.length >= 100) return unclear();
    const prefix = tail.match(/^(文件夹|目录|文件|文档)(?:\s*(?:名为|叫做?|[：:])\s*|\s+|(?=[“「『《‘"']))/);
    const part = tail.slice(prefix?.[0].length || 0);
    const quoted = part.match(/^[“「『《‘"']([^”」』》’"']+)[”」』》’"']/);
    if (!quoted && /^[“「『《‘"']/.test(part)) break;
    const plain = part.split(/[，,。；;、？?！!\n]/, 1)[0];
    const ext = plain.match(extension);
    const typeIndex = plain.match(type)?.index ?? plain.length;
    const end = ext && (!typeIndex || ext.index < typeIndex) ? ext.index + ext[0].length : typeIndex;
    let name = (quoted?.[1] || part.slice(0, end)).trim();
    const next = part.slice(quoted?.[0].length || end).trimStart();
    const label = next.match(type);
    const suffix = label?.index === 0 ? label : null;
    let kind = kindOf(suffix?.[1] || prefix?.[1]);
    if (kind === 'any' && extension.test(name)) kind = 'file';
    if (!quoted && kind === 'any' && !next.startsWith('、')
        && (!namedLookup || /是否|哪些|怎么|如何|什么|有没有/.test(name))) break;
    if (!quoted) name = name.replace(/的$/, '').trim();
    if (!name || /^(?:这|那|该|上述|刚才|当前|已选|指定|另一个|另|所有|全部|中|里|下)$/.test(name)) break;
    if (!quoted && /[“「『《‘"']/.test(name)) return unclear();
    targets.push({name, kind});
    tail = next.slice(suffix?.[0].length || 0).trimStart();
    const join = tail.match(/^(?:、|和|及|与|以及|还有|[，,]?(?=\s*[“「『《‘"']))\s*/);
    if (!join) {
      if (suffix && targets.length > 1) {
        for (const item of targets) if (item.kind === 'any') item.kind = kind;
      }
      return {targets, query};
    }
    tail = tail.slice(join[0].length);
  }
  if (targets.length) return unclear();
  if (!drive) return null;
  return /文件夹|目录|文件名|名为|[“「『《‘"']/.test(body) ? unclear() : {targets, query};
}
