// Input contracts for simulated device events. Does not read any inbox or send data.
import assert from 'node:assert/strict';
import test from 'node:test';

function classify(text) {
  if (typeof text !== 'string' || text.length > 8192 || text.length < 5 || text.includes('\0')) return 'exclude';
  const flat = text.normalize('NFKC').replace(/[\s\p{Cf}]/gu, '');
  if (/验证码|校验码|动态码|登录码|短信密码|一次性密码|口令|授权码|verificationcode|otp|切勿泄露|请勿转发/i.test(flat))
    return 'exclude';
  if (!/法院|法庭|仲裁委|12368/.test(text) ||
      !/开庭|送达|案件|立案|传票|排期|补正|执行|诉讼/.test(text)) return 'exclude';
  return 'notice';
}

// The Android extraction layer must prove completeness for the whole SMS_RECEIVED event.
// Never assemble texts across broadcasts or infer the order of missing PDUs.
function android(event) {
  if (event?.enabled !== true || event.installerAllowsPermission !== true || event.granted !== true ||
      event.protectedSmsBroadcast !== true) return 'unavailable';
  const parts = event.parts;
  if (!Array.isArray(parts) || !parts.length || parts.length > 32 ||
      parts.some(p => typeof p?.sender !== 'string' || !p.sender.trim() || p.sender !== parts[0].sender ||
          p.sender.length > 64 || /[\x00-\x1f]/.test(p.sender) || typeof p.text !== 'string' || !p.text)) return 'exclude';
  if (event.complete !== true || event.ordered !== true || parts.length !== event.count ||
      !Number.isSafeInteger(event.subscription) || event.subscription < 0 ||
      parts.some(p => p.subscription !== event.subscription)) return 'localReview';
  const body = parts.map(p => p.text).join('');
  if (classify(body) !== 'notice') return 'exclude';
  return {sender: parts[0].sender, body, received_at: '', mode: 'auto_content'};
}

// A Share Kit handoff is an explicit user action. Text does not attest to its sender or time.
function harmony(event) {
  if (event?.userSelected !== true || event.action !== 'ohos.want.action.sendData') return 'unavailable';
  if (event.truncated === true || event.items?.length > 1) return 'localReview';
  if (event.type === 'general.image') return 'cropAndReview';
  if (event.type !== 'general.plain-text' || classify(event.text) !== 'notice') return 'exclude';
  return {review: true, body: event.text, sender: '', received_at: ''};
}

// Contract fixtures only. The Harmony fixture has a separate simulated confirmation.
function fixtureBatch(platform) {
  const notices = [];
  for (let i = 0; i < 40; i++) {
    const kind = i < 20 ? '开庭通知' : (i < 30 ? '个人购物' : '开庭通知验\u200b证码');
    const text = i < 20 || i >= 30 ? '【模拟法院】' + kind + ' ' + platform + ' ' + i : kind;
    if (platform === 'android') {
      const subscription = i % 2 + 1;
      const sender = ['1060000', '13800000000', '12368', 'Office'][i % 4];
      const parts = [text.slice(0,11),text.slice(11)].map(value=>({sender,subscription,text:value}));
      const notice = android({enabled:true, installerAllowsPermission:true, granted:true,
        protectedSmsBroadcast:true, subscription, count:2, complete:true, ordered:true, parts});
      if (i < 20) {
        assert.equal(notice.mode,'auto_content');
        assert.equal(notice.sender,sender);
        notices.push(notice);
      } else assert.equal(notice,'exclude');
    } else {
      const item = harmony({userSelected:true, os:5+i%2, action:'ohos.want.action.sendData',
                            type:'general.plain-text', text});
      if (i < 20) {
        assert.deepEqual(item, {review:true,body:text,sender:'',received_at:''});
        notices.push({sender:'人工核对的模拟发件人',body:item.body,received_at:'',mode:'reviewed'});
      } else assert.equal(item,'exclude');
    }
  }
  return notices;
}

if (process.argv[2] === '--synthetic') {
  process.stdout.write(JSON.stringify({android:fixtureBatch('android'), harmony:fixtureBatch('harmony')}));
} else {
test('Android contracts: two SIMs, interrupted multipart events and restricted permissions', () => {
  const text = '【模拟法院】开庭通知';
  const part = (text, subscription = 1) => ({sender:'12368', text, subscription});
  const eligible = {enabled:true, installerAllowsPermission:true, granted:true, protectedSmsBroadcast:true,
    subscription:1, complete:true, ordered:true, count:2, parts:[part('【模拟法院】'),part('开庭通知')]};
  assert.deepEqual(android(eligible), {sender:'12368', body:text, received_at:'', mode:'auto_content'});
  const other = eligible.parts.map(p=>({...p,sender:'1060000'}));
  assert.equal(android({...eligible,parts:other}).sender,'1060000');
  for (const key of ['enabled', 'installerAllowsPermission', 'granted', 'protectedSmsBroadcast'])
    assert.equal(android({...eligible, [key]:false}), 'unavailable');
  for (const incomplete of [{complete:'false'},{subscription:undefined,parts:[{sender:'12368',text},{sender:'12368',text}]},{complete:false},{ordered:false},{count:3},{parts:[part(text),part('测试',2)]}])
    assert.equal(android({...eligible,...incomplete}), 'localReview');
  for (const sensitive of [[part(text+'验'),part('证\u200b码')],[part(text+'Ｏ'),part('Ｔ Ｐ')],[part('个人'),part('消息')],
      [part(text),{sender:'other',text:'答复',subscription:1}]])
    assert.equal(android({...eligible,parts:sensitive}), 'exclude');
});

test('HarmonyOS 5/6 lab: only explicit sharing, no assumption of SMS permission or notification completeness', () => {
  for (const os of [5,6]) {
    const shared = {os,userSelected:true, action:'ohos.want.action.sendData',type:'general.plain-text',
                    text:'【模拟法院】开庭通知'};
    assert.equal(harmony({...shared,userSelected:false}), 'unavailable');
    assert.equal(harmony({...shared,userSelected:'false'}), 'unavailable');
    assert.equal(harmony({...shared,truncated:true}), 'localReview');
    assert.equal(harmony({...shared,items:['first','second']}), 'localReview');
    assert.equal(harmony({...shared,action:'notification'}), 'unavailable');
    assert.equal(harmony({...shared,type:'general.image'}), 'cropAndReview');
    assert.equal(harmony({...shared,text:shared.text+'验证码'}), 'exclude');
    assert.deepEqual(harmony(shared), {review:true, body:shared.text, sender:'', received_at:''});
  }
});
}
