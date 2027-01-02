// Embedded in the generic shortcut. Inputs are data, never interpolated into JS.
// All scripts installed in Scriptable share its sandbox. Install trusted scripts only.
async function receiveStella(input, sodium, io) {
  'use strict';
  const saved = io.binding();
  const encode = io.base64, decode = io.bytes;
  const validIp = ip => {
    if (typeof ip !== 'string' || !/^(?:0|[1-9]\d{0,2})(?:\.(?:0|[1-9]\d{0,2})){3}$/.test(ip)) return false;
    const [a,b,c,d] = ip.split('.').map(Number);
    return b <= 255 && c <= 255 && d <= 255 &&
      (a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168));
  };
  const id = x => typeof x === 'string' && /^[0-9a-f]{32}$/.test(x);
  function envelope(binding, message) {
    const nonce = io.nonce();
    const sealed = sodium.box(io.encode(JSON.stringify({v:1, ...message})), nonce,
                              decode(binding.server), decode(binding.key));
    const combined = new Uint8Array(nonce.length + sealed.length);
    combined.set(nonce);
    combined.set(sealed,nonce.length);
    return {peer:binding.peer, box:encode(combined)};
  }
  async function exchange(binding, wire) {
    if (!validIp(binding.ip) || wire.peer !== binding.peer) throw Error();
    const reply = await io.post(binding.ip, wire);
    if (typeof reply?.box !== 'string' || reply.box.length > 2048) throw Error();
    const raw = decode(reply.box);
    const clear = sodium.box.open(raw.slice(24),raw.slice(0,24),decode(binding.server),decode(binding.key));
    if (!clear) throw Error();
    const result = JSON.parse(io.decode(clear));
    if (result.v !== 1 || result.reply !== wire.box.slice(0,32)) throw Error();
    return result;
  }
  const badCode = '请在电脑点「刷新连接码」，然后用这个指令重新扫码。';
  const pending = '短信已留在手机上。连回原来的 Wi-Fi 后会再试，电脑要开着 Stella。';
  const missed = '这条短信未能暂存。请保留原短信，打开 Stella 检查连接。';
  const wrong = '请连接原来的电脑。已暂存的短信不会转给别的电脑。';
  const check = '请在电脑点「连接 iPhone」，再打开这条快捷指令。';
  let binding = saved;
  if (input.kind === 'pair') {
    const parts = String(input.code).split('|');
    const [tag,ip,server,token] = parts;
    if (parts.length !== 4 || tag !== 'SIP1' || !validIp(ip) || !/^[\w-]{32}$/.test(token)
        || !/^[a-zA-Z0-9+/]{43}=$/.test(server) || decode(server).length !== 32) return badCode;
    if (saved && saved.server !== server && io.list().length) return wrong;
    // Generate a key only on the handset, during the interactive first scan.
    const keys = saved?.server === server ? saved : await io.newKeys(sodium);
    const candidate = {key:keys.key, peer:keys.peer, server, ip};
    if (!saved) io.bind(candidate);
    try {
      const result = await exchange(candidate, envelope(candidate, {action:'pair', token}));
      if (!id(result.workspace) || !id(result.device)) throw Error();
      if (saved?.device && io.list().length &&
          (saved.device !== result.device || saved.workspace !== result.workspace)) return wrong;
      binding = {...candidate, device:result.device, workspace:result.workspace};
      io.bind(binding);
    } catch (_) { return badCode; }
  }
  if (!binding || !id(binding.workspace) || !id(binding.device)) return check;
  const identity = {workspace:binding.workspace, device:binding.device};
  const belongs = reply => reply.workspace === identity.workspace && reply.device === identity.device;
  if (input.kind === 'message') {
    if (typeof input.sender !== 'string' || !/^(?:\+86)?12368$/.test(input.sender.trim())) return '';
    if (!input.body || typeof input.body !== 'string' || input.body.length > 8192)
      return '手机没有提供可用的完整正文。请保留原短信。';
    const body = input.body.trim();
    const flat = body.normalize('NFKC').replace(/[\s\p{Cf}]/gu,'');
    if (body.length < 5 || body.includes('\0') || /验证码|校验码|动态码|登录码|短信密码|一次性密码|口令|授权码|verificationcode|otp|切勿泄露|请勿转发/i.test(flat)
        || !/法院|法庭|仲裁委|12368|检察院|人民调解/.test(body)
        || !/开庭|送达|案件|立案|缴费|执行|调解|传票|举证|审理|裁决|应诉|庭审|诉讼|保全|受理|排期|退费|文书|阅卷|补正|裁判/.test(body)) return '';
    try {
      if (io.list().length >= 500) return missed;
      const event = io.id();
      const notice = {id:event,sender:'12368',body,received_at:'',mode:'auto'};
      const wire = envelope(binding, {action:'send', ...identity, notice});
      // The exact ciphertext, including event identifier, survives retries.
      io.put(event, JSON.stringify(wire));
    } catch (_) { return missed; }
  } else if (!['pair','retry'].includes(input.kind)) return '';
  const queue = io.list();
  let failed = false;
  const start = Date.now();
  try {
    if (input.kind !== 'message') {
      const reply = await exchange(binding, envelope(binding, {action:'check', ...identity}));
      if (!belongs(reply) || reply.test !== true) return wrong;
    }
    for (const event of queue.slice(0,25)) {
      if (Date.now()-start > 9000) break;
      let raw, wire;
      try {
        raw = io.read(event);
        if (raw.length > 65536) throw Error();
        wire = JSON.parse(raw);
        if (wire.peer !== binding.peer || typeof wire.box !== 'string' ||
            Object.keys(wire).length !== 2 || !/^[A-Za-z0-9+/]+={0,2}$/.test(wire.box)) throw Error();
        const packet = decode(wire.box);
        const clear = sodium.box.open(packet.slice(24),packet.slice(0,24),decode(binding.server),decode(binding.key));
        if (!clear) throw Error();
        const item = JSON.parse(io.decode(clear));
        if (!belongs(item) || item.action !== 'send' || item.notice?.id !== event) throw Error();
      } catch (_) { failed = true; continue; }
      const receipt = await exchange(binding,wire);
      if (!belongs(receipt) || receipt.id !== event || !id(receipt.receipt)) return wrong;
      io.removeIfSame(event,raw);
    }
  } catch (_) {
    if (input.kind === 'retry') {
      // A scheduled attempt must never open the camera or block on a prompt.
      // Two deliberate runs close together allow an address change.
      const last = Number(binding.failedRetry || 0);
      if (start > last && start-last < 60000) {
        io.bind({...binding,failedRetry:0});
        return 'reconnect';
      }
      io.bind({...binding,failedRetry:start});
      return '暂时连不上电脑，下次会自动再试。要重新扫码，请在一分钟内再点一次本指令。';
    }
    if (input.kind === 'pair') return '连接确认未完成，请在同一 Wi-Fi 下重新打开「Stella 法院短信」。';
    return pending;
  }
  if (failed) return '有短信尚未确认，已经保留。请核对原短信。';
  if (io.list().length) return '还有待发短信。下次运行会继续补发。';
  if (input.kind === 'pair') return '电脑已确认连接。请回到 Stella，按提示设置自动收件。';
  if (input.kind === 'retry' && queue.length) return '电脑已收到补发的短信。';
  return '';
}
