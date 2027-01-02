"""Verified domestic-first downloads. Used at installation/repair time only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import errno
import hashlib
import http.client
import os
from pathlib import Path
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

SUFFIXES = ('npmmirror.com','tsinghua.edu.cn','aliyun.com','huaweicloud.com','tencent.com')
# Direct requests for pinned Playwright files only. These shared cloud hosts
# are never generic mirrors, allowed redirects, or targets for speed probes.
BROWSER_ORIGIN = re.compile(
    r'https://(?:storage\.googleapis\.com/chrome-for-testing-public/[0-9]+(?:\.[0-9]+){3}/'
    r'(mac-arm64|mac-x64|win64)/chrome(?:-headless-shell)?-\1'
    r'|playwright\.download\.prss\.microsoft\.com/dbazure/download/playwright/builds/'
    r'(?:ffmpeg/[0-9]+/ffmpeg-(?:mac|mac-arm64|win64)|winldd/[0-9]+/winldd-win64))\.zip'
)
NETWORK = (OSError, http.client.HTTPException, ValueError)
SAMPLE = 96 * 1024
SLOW_BYTES_PER_SECOND = 128 * 1024
LOCK_WAIT = 10
DEFAULT_SECONDS = 300


def cache_dir():
    root = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'Library/Caches') / 'StellaSourceDownloads'
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or (hasattr(root, 'is_junction') and root.is_junction()):
        raise ValueError('缓存目录不可使用链接')
    return root


def check_url(url):
    parsed = urllib.parse.urlparse(url)
    if (parsed.scheme != 'https' or parsed.port not in (443, None) or parsed.username is not None
            or not any((parsed.hostname or '').endswith('.'+s) or parsed.hostname == s for s in SUFFIXES)):
        raise ValueError('下载地址未经核验')


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(req.full_url)  # An official browser origin must serve the file directly.
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def stream(url, start, end, timeout, *, browser_origin=False):
    if browser_origin:
        if not BROWSER_ORIGIN.fullmatch(url):
            raise ValueError('浏览器备用地址未经核验')
    else:
        check_url(url)
    req = urllib.request.Request(url,headers={'Range':f'bytes={start}-{end}', 'Accept-Encoding':'identity'})
    return urllib.request.build_opener(Redirects).open(req, timeout=timeout)


def validate_range(response, start, end, size):
    if (response.status != 206 or response.headers.get('Content-Range') != f'bytes {start}-{end}/{size}'
            or response.headers.get('Content-Encoding','identity') != 'identity'):
        raise ValueError('分段范围与目标不符')


def rank(urls, size, offset=0):
    if len(urls)<2 or size-offset < 2*1024*1024:
        return list(urls), {}
    def measure(url):
        try:
            started=time.monotonic()
            with stream(url,offset,offset+SAMPLE-1,5) as response:
                validate_range(response,offset,offset+SAMPLE-1,size)
                received = 0
                while received < SAMPLE and time.monotonic() - started < 5:
                    chunk = response.read1(SAMPLE - received)
                    if not chunk:
                        break
                    received += len(chunk)
                if received == SAMPLE:
                    rate=SAMPLE/max(.001,time.monotonic()-started)
                    print('测速',urllib.parse.urlparse(url).hostname,SAMPLE,'bytes',int(rate),'B/s',flush=True)
                    return rate
        except NETWORK:
            pass
        return 0
    with ThreadPoolExecutor(max_workers=3) as pool:
        speeds=dict(zip(urls,pool.map(measure,urls)))
    return sorted(urls,key=speeds.get,reverse=True), speeds


class MirrorBatch:
    """Share one short-lived ranking across a dependency lock's mirror paths."""
    def __init__(self):
        self.lock = threading.Lock()
        self.speeds = {}
        self.refresh = 0
        self.failed_until = {}

    def order(self, urls, total, start, remaining):
        hosts = {url: urllib.parse.urlparse(url).hostname for url in urls}
        large = remaining >= 2 * 1024 * 1024
        with self.lock:
            if large and time.monotonic() >= self.refresh:
                _, rates = rank(urls, total, start)
                self.speeds = {hosts[url]: rate for url, rate in rates.items()}
                self.refresh = time.monotonic() + 60
            now = time.monotonic()
            scores = {url: self.speeds.get(host, 0) for url, host in hosts.items()}
            for url, host in hosts.items():
                if self.failed_until.get(host, 0) > now:
                    scores[url] = -1
            # Keep every URL as a fallback, even after a timeout or a bad file.
            return sorted(urls, key=scores.get, reverse=True), scores if large else {}

    def failed(self, url):
        with self.lock:
            self.failed_until[urllib.parse.urlparse(url).hostname] = time.monotonic() + 60


@contextmanager
def exclusive(path, deadline=None):
    if path.is_symlink():
        raise ValueError('缓存锁无效')
    with path.open('a+b') as lock:
        stop = None
        while True:
            try:
                if os.name == 'nt':
                    import msvcrt
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                    raise
                now = time.monotonic()
                if stop is None:
                    stop = now + LOCK_WAIT
                    if deadline is not None:
                        stop = min(stop, deadline)
                if now >= stop:
                    raise TimeoutError('另一项安装仍在下载，请稍后重试。') from exc
                time.sleep(min(.2, stop-now))
        yield


def verified(path, size, digest):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
        return False
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha512' if len(digest)==128 else 'sha256').hexdigest()==digest


def check_deadline(deadline):
    now = time.monotonic()
    if deadline is not None and now >= deadline:
        raise TimeoutError('本次下载等待时间过长，已保留进度。')
    return now


def transfer(url, partial, size, minimum_rate, *, offset=0, total=None, deadline=None, browser_origin=False):
    start=partial.stat().st_size if partial.is_file() else 0
    host=urllib.parse.urlparse(url).hostname
    print('下载',host,'起始位置',start,'目标',size,'bytes',flush=True)
    started=window=time.monotonic()
    last=start
    slow=0
    options = {'browser_origin': True} if browser_origin else {}
    with stream(url,offset+start,offset+size-1,15,**options) as response:
        # A fresh prefix can be read straight from a known-length original.
        # Never use a 200 body to continue a range or to seek into a file.
        prefix = (total is not None and size < total and offset == start == 0
                  and response.status == 200 and 'Content-Range' not in response.headers
                  and response.headers.get('Content-Encoding', 'identity') == 'identity'
                  and response.headers.get('Content-Length') == str(total))
        if total is None and response.status == 200 and int(response.headers.get('Content-Length','0')) == size:
            start=last=0  # Range ignored: discard the partial, never append a full response.
        elif not prefix:
            validate_range(response,offset+start,offset+size-1,total or size)
        with partial.open('ab' if start else 'wb') as output:
            while True:
                limit = min(128*1024, size-output.tell()) if prefix else 128*1024
                if not limit or not (block := response.read1(limit)):
                    break
                if output.tell()+len(block)>size:
                    raise ValueError('文件超出登记大小')
                output.write(block)
                now=check_deadline(deadline)
                if now-window >= 5:
                    rate=(output.tell()-last)/(now-window)
                    slow=slow+1 if rate<minimum_rate else 0
                    window,last=now,output.tell()
                    if slow>=2 and size-last>rate*5:
                        raise TimeoutError('持续低速')
            if output.tell()!=size:
                raise ConnectionError('文件传输中断')
    print('完成',host,size-start,'bytes',round(time.monotonic()-started,2),'s',flush=True)


def download(urls, size, digest, folder=None, *, offset=0, total=None, deadline=None, batch=None,
             browser_fallback=None):
    if not re.fullmatch('(?:[a-f0-9]{64}|[a-f0-9]{128})',digest) or size<=0:
        raise ValueError('文件身份无效')
    if offset < 0 or offset+size > (total if total is not None else size):
        raise ValueError('下载分段超出文件范围')
    folder=folder or cache_dir()
    target, partial=folder/digest,folder/(digest+'.part')
    with exclusive(folder/(digest+'.lock'), deadline):
        if verified(target,size,digest):
            print('命中已核验缓存',digest[:10],size,'bytes',flush=True)
            return target
        if target.is_symlink() or partial.is_symlink():
            raise ValueError('缓存文件不可使用链接')
        if target.exists():
            target.replace(folder/(digest+'.invalid'))
        if partial.exists() and partial.stat().st_size>=size:
            if verified(partial,size,digest):
                partial.replace(target)
                return target
            partial.unlink()
        received=partial.stat().st_size if partial.exists() else 0
        # Even standalone language downloads need a limit when a server keeps
        # trickling bytes faster than the socket timeout. Cache hits cost no budget.
        if deadline is None:
            deadline = time.monotonic() + DEFAULT_SECONDS
        check_deadline(deadline)
        if batch:
            ordered, speeds = batch.order(urls, total or size, offset+received, size-received)
        else:
            ordered,speeds=(rank(urls,total or size,offset+received)
                            if len(urls)>1 and size-received >= 2*1024*1024 else (list(urls),{}))
        if browser_fallback:
            ordered.append(browser_fallback)
        # Switch mirrors immediately. On a temporary outage allow two more rounds
        # with backoff, under the same deadline and partial-file lock.
        attempts=ordered*2
        interrupted=False
        for i,url in enumerate(attempts):
            if i and i % len(ordered) == 0:
                if interrupted:
                    delay=(2, 5, 10)[i // len(ordered)-1]
                    if check_deadline(deadline) + delay >= deadline:
                        raise TimeoutError('本次下载等待时间过长，已保留进度。')
                    print(f'连接中断，{delay} 秒后自动重试，已保留进度。',flush=True)
                    time.sleep(delay)
                interrupted=False
            check_deadline(deadline)
            try:
                # A slow handshake can depress every probe. Try other mirrors
                # once, then accept steady progress on a genuinely slow link.
                minimum_rate = 0
                if i < len(ordered) and len(ordered) > 1:
                    other = max((speeds.get(x, 0) for x in ordered if x != url), default=0)
                    minimum_rate = max(SLOW_BYTES_PER_SECOND, other / 2)
                if url == browser_fallback:
                    print('正在从浏览器官方来源继续下载。',flush=True)
                transfer(url,partial,size,minimum_rate,offset=offset,total=total,deadline=deadline,
                         browser_origin=url == browser_fallback)
                if not verified(partial,size,digest):
                    partial.unlink(missing_ok=True)
                    raise ValueError('摘要不符')
                partial.replace(target)
                return target
            except NETWORK as exc:
                if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EROFS, errno.EACCES, errno.EPERM):
                    raise
                if (isinstance(exc, (ConnectionError, TimeoutError, urllib.error.URLError, http.client.HTTPException))
                        and getattr(exc, 'code', None) in (None, 408, 429, 500, 502, 503, 504)):
                    interrupted=True
                if interrupted and i+1==len(attempts) and len(attempts)<4*len(ordered):
                    attempts.extend(ordered)
                check_deadline(deadline)
                if batch:
                    batch.failed(url)
                print('下载未完成',urllib.parse.urlparse(url).hostname,type(exc).__name__,
                      '尝试下一线路' if i+1<len(attempts) else '已保留可续传的分段',flush=True)
        raise ValueError('下载未通过完整性校验或连接中断，请稍后重试。')
