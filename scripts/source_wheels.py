"""Assemble verified local pip inputs for a locked, supported target."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import time
import zipfile
import zlib

if __package__:
    from . import source_captcha, source_download, source_jieba
else:
    import source_captcha, source_download, source_jieba

MANIFEST = Path(__file__).with_name('source-python-files.json')
MIRRORS = ('https://pypi.tuna.tsinghua.edu.cn/packages/',
           'https://mirrors.aliyun.com/pypi/packages/',
           'https://repo.huaweicloud.com/repository/pypi/packages/')
LOCKS = {'windows-x64.txt':'windows-x64','macos-arm64.txt':'macos-arm64','macos-x64.txt':'macos-x64',
         'source-pip-bootstrap.txt':'bootstrap','requirements-ocr.txt':'ocr'}
DESKTOP_LOCKS = {'windows-x64.txt','macos-arm64.txt','macos-x64.txt'}


def allows_compact(lock, contents, package):
    if lock.name not in DESKTOP_LOCKS or (package is source_jieba and 'paddlepaddle' in contents.lower()):
        return False
    # Old locks, including the original Mac locks, require the full artifact.
    pin = 'jieba==0.42.1' if package is source_jieba else 'ddddocr==1.5.6'
    hashes = {'--hash=sha256:'+digest for digest in (package.UPSTREAM, package.COMPACT)}
    return any(hashes.issubset(row.split()) for row in contents.replace('\\\n',' ').splitlines()
               if row.startswith(pin+' '))


def plan(lock):
    files = json.loads(MANIFEST.read_text(encoding='utf-8'))
    group = files[LOCKS[lock.name]]
    contents = lock.read_text(encoding='utf-8')
    pins = {row.split()[0]: row for row in contents.replace('\\\n',' ').splitlines()
            if row.strip() and not row.startswith('#')}
    if pins.keys()!=group.keys() or any(entry[2] not in pins[pin] for pin,entry in group.items()):
        raise ValueError('依赖文件目录与版本锁不一致。')
    if 'jieba==0.42.1' in group and not allows_compact(lock, contents, source_jieba):
        group.update(files['build'])
    return group.values()


@contextmanager
def local_links(lock, args=()):
    cache=source_download.cache_dir()
    started=time.monotonic()
    # One shared network budget, including retries and both model ranges.
    budget = {'bootstrap': 90, 'ocr': 300}.get(LOCKS[lock.name], 900)
    options = dict(deadline=started + budget, batch=source_download.MirrorBatch())
    contents = lock.read_text(encoding='utf-8')
    compact = allows_compact(lock, contents, source_captcha)
    use_jieba_wheel = allows_compact(lock, contents, source_jieba)
    with tempfile.TemporaryDirectory(prefix='wheels-',dir=cache) as tmp:
        destination = Path(tmp)
        def fetch(entry):
            name,size,digest=entry
            if not re.fullmatch(r'[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]{60}/[\w.+-]+\.(?:whl|tar\.gz)',name):
                raise ValueError('文件名称异常')
            urls = [base+name for base in MIRRORS]
            if compact and digest == source_captcha.UPSTREAM and not source_download.verified(cache/digest, size, digest):
                try:
                    source_captcha.prepare(source_download, urls, size, cache, destination, **options)
                    return
                except (ValueError, OSError, zipfile.BadZipFile, KeyError):
                    print('识别文件分段不可用，改用经过校验的完整包。', flush=True)
            if use_jieba_wheel and digest == source_jieba.UPSTREAM:
                try:
                    source_jieba.prepare(source_download, urls, size, cache, destination, **options)
                    return
                except (ValueError, OSError, tarfile.TarError, EOFError, zlib.error):
                    print('分词文件分段不可用，改用经过校验的完整包。', flush=True)
            path=source_download.download(urls,size,digest,cache,**options)
            target=destination/Path(name).name
            try:
                os.link(path,target)
            except OSError:
                shutil.copyfile(path,target)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(fetch,sorted(plan(lock),key=lambda entry: -entry[1])))
            if use_jieba_wheel and (destination/'jieba-0.42.1.tar.gz').is_file():
                list(pool.map(fetch, json.loads(MANIFEST.read_bytes())['build'].values()))
        if (destination/source_jieba.WHEEL).is_file():
            args = [arg for arg in args if arg != '--no-binary=jieba']
        print('依赖取件和校验完成',round(time.monotonic()-started,2),'s',flush=True)
        yield ['--no-index','--find-links',tmp,*args]
