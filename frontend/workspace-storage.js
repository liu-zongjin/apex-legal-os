// 启动偏好、快捷键、首页布局和标签共用同一台设备的存储。某个键写满后一直使用独立的
// IndexedDB 记录，避免空间恢复时旧 localStorage 值再次覆盖新选择。
const CASE_HOME_LAYOUT_KEY = 'cm_home_layout_v1';
const workspaceFallback = new Map();
const workspacePending = new Map();
let workspaceDB = null;
function loadWorkspaceFallback(keys) {
  let timeout, expired = false;
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('stella-local-workspace', 1);
    timeout = setTimeout(() => reject(new Error('工作区设置读取超时')), 1500);
    request.onupgradeneeded = () => request.result.createObjectStore('workspace');
    request.onerror = () => reject(request.error);
    request.onblocked = () => reject(new Error('工作区设置暂不可用'));
    request.onsuccess = () => {
      const db = request.result;
      if (expired) return db.close();
      db.onversionchange = () => db.close();
      const tx = db.transaction('workspace');
      const values = new Map();
      for (const key of keys) {
        const read = tx.objectStore('workspace').get(key);
        read.onsuccess = () => { if (typeof read.result === 'string') values.set(key, read.result); };
      }
      tx.onabort = () => { db.close(); reject(tx.error); };
      tx.oncomplete = () => {
        if (expired) return db.close();
        resolve({db, values});
      };
    };
  }).then(({db, values}) => {
    workspaceDB = db;
    values.forEach((value, key) => workspaceFallback.set(key, value));
  }, error => {
    expired = true;
    console.warn('工作区备用存储不可用，继续使用本机设置', error?.name);
  }).finally(() => clearTimeout(timeout));
}

function readWorkspaceValue(key) {
  if (workspacePending.has(key)) return workspacePending.get(key).value;
  if (workspaceFallback.has(key)) return workspaceFallback.get(key);
  try { return localStorage.getItem(key); } catch (_) { return null; }
}

async function writeWorkspaceValue(key, value) {
  if (readWorkspaceValue(key) === value) return;
  if (!workspaceFallback.has(key) && !workspacePending.has(key)) {
    try {
      localStorage.setItem(key, value);
      if (localStorage.getItem(key) === value) return;
    } catch (error) {
      if (!workspaceDB) throw error;
    }
  }
  // 同一个对象仓库的读写事务按创建顺序提交。界面只反映最后一次点击。
  const pending = { value };
  workspacePending.set(key, pending);
  try {
    await new Promise((resolve, reject) => {
      const tx = workspaceDB.transaction('workspace', 'readwrite');
      tx.objectStore('workspace').put(value, key);
      tx.oncomplete = resolve;
      tx.onabort = () => reject(tx.error);
      // Queue the commit now, before a reload can discard the pending success event.
      tx.commit?.();
    });
    workspaceFallback.set(key, value);
  } catch (error) {
    if (workspacePending.get(key) === pending) throw error;
  } finally {
    if (workspacePending.get(key) === pending) workspacePending.delete(key);
  }
}
