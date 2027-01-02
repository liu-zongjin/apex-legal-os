// This adapter only handles the specific inline action's parameter. No URL
// scheme, clipboard, synced documents, remote code, shared folder or logs.
async function runStella(value, sodium) {
  const name = 'stella.court.iphone.v1';
  const fm = FileManager.local();
  const root = fm.joinPath(fm.libraryDirectory(), name);
  const uuid = () => UUID.string().replace(/-/g, '').toLowerCase();
  const base64 = b => Data.fromBytes(Array.from(b)).toBase64String();
  const from = d => new Uint8Array(d.getBytes());
  const bytes = s => from(Data.fromBase64String(s));
  const filename = id => {
    if (!/^[a-f0-9]{32}$/.test(id)) throw Error();
    return fm.joinPath(root, id + '.box');
  };
  const binding = () => Keychain.contains(name) ? JSON.parse(Keychain.get(name)) : null;
  const io = {
    binding, base64, bytes, id:uuid,
    bind(data) {
      const text = JSON.stringify(data);
      Keychain.set(name, text);
      if (Keychain.get(name) !== text) throw Error();
    },
    encode:s => from(Data.fromString(s)),
    decode:b => Data.fromBytes(Array.from(b)).toRawString(),
    nonce() {
      // Unique per box, no secret material derived from UUIDs.
      const hex = uuid() + uuid().slice(0,16);
      if (!/^[0-9a-f]{48}$/.test(hex)) throw Error();
      return new Uint8Array(hex.match(/../g).map(pair => parseInt(pair,16)));
    },
    async newKeys(lib) {
      // Only during interactive pairing. No message data enters this view.
      const view = new WebView();
      await view.loadHTML("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'\">");
      view.shouldAllowRequest = () => false;
      const raw = await view.evaluateJavaScript('Array.from(crypto.getRandomValues(new Uint8Array(32)))');
      if (!Array.isArray(raw) || raw.length !== 32 || raw.some(n => !Number.isInteger(n) || n<0 || n>255)) throw Error();
      const keys = lib.box.keyPair.fromSecretKey(new Uint8Array(raw));
      return {key:base64(keys.secretKey),peer:base64(keys.publicKey)};
    },
    list() {
      if (!fm.fileExists(root)) return [];
      return fm.listContents(root).filter(s => /^[a-f0-9]{32}\.box$/.test(s)).map(s => s.slice(0,-4));
    },
    put(id, text) {
      if (!fm.fileExists(root)) fm.createDirectory(root, true);
      const dest = filename(id);
      if (fm.fileExists(dest)) throw Error();
      const temp = dest + '.part';
      fm.writeString(temp,text);
      if (fm.readString(temp) !== text) throw Error();
      fm.move(temp, dest);
      if (fm.readString(dest) !== text) throw Error();
    },
    read:id => fm.readString(filename(id)),
    removeIfSame(id,text) {
      const path = filename(id);
      if (fm.fileExists(path) && fm.readString(path) === text) fm.remove(path);
    },
    async post(ip,wire) {
      // The self-issued LAN TLS certificate is not the identity here. Only the
      // QR-pinned recipient can open the box or authenticate its exact reply.
      const url = 'https://' + ip + ':18867/phone-sms/iphone';
      const request = new Request(url);
      request.method = 'POST';
      request.timeoutInterval = 3;
      request.headers = {'Content-Type':'application/json','X-Stella-SMS':'send-v1'};
      request.onRedirect = () => null;
      request.allowInsecureRequest = true;
      request.body = JSON.stringify({peer:wire.peer,box:wire.box});
      const text = await request.loadString();
      if (request.response.statusCode !== 200 || text.length > 3072) throw Error();
      return JSON.parse(text);
    }
  };
  const param = String(value || '');
  let input;
  if (param === 'retry') {
    if (!binding()?.device) return 'scan';
    input = {kind:'retry'};
  } else if (param.startsWith('pair|')) {
    input = {kind:'pair',code:param.slice(5)};
  } else {
    const fields = param.split('|');
    if (fields.length !== 3 || fields[0] !== 'sms') return '';
    input = {kind:'message', sender:io.decode(bytes(fields[1])), body:io.decode(bytes(fields[2]))};
  }
  return await receiveStella(input, sodium, io);
}
