"""Use the verified dictionary, HMM, POS and keyword files of jieba 0.42.1.

The desktop locks do not contain PaddlePaddle. All non-Paddle package files
precede lac_small in this exact sdist. Never extract the archive to disk or
run setup.py on this path.
"""
import tarfile

if __package__:
    from .source_wheel_archive import write_wheel
else:
    from source_wheel_archive import write_wheel


UPSTREAM = '055ca12f62674fafed09427f176506079bc135638a14e23e25be909131928db2'
LENGTH = 7208960
PREFIX = '200a5fefa8fb62c5dba9b3c4108fcdc021f53ebd565783ef2feb0ee6725392e1'
WHEEL = 'jieba-0.42.1-1stella-py3-none-any.whl'
INFO = 'jieba-0.42.1.dist-info/'
COMPACT = '2bbba2603c08f590b86fe861fc4f38d97b5876ccdecd7af46fa182c8989e250f'


def members(archive):
    for item in archive:
        name = item.name.removeprefix('jieba-0.42.1/')
        if name == 'jieba/lac_small' and item.isdir():
            break
        if item.isdir():
            continue
        if name == 'PKG-INFO':
            name = INFO + 'METADATA'
        elif not name.startswith('jieba/'):
            continue
        if not item.isfile() or '..' in name.split('/') or '\\' in name:
            raise ValueError('分词文件目录无效')
        yield name, archive.extractfile(item).read()
    else:
        raise ValueError('分词字典未完整下载')
    yield INFO+'WHEEL', b'Wheel-Version: 1.0\nGenerator: Stella\nRoot-Is-Purelib: true\nTag: py3-none-any\n\n'
    yield INFO+'top_level.txt', b'jieba\n'


def build(path, target):
    with tarfile.open(path, mode='r|gz') as archive:
        write_wheel(target, INFO, members(archive))


def prepare(downloads, urls, size, folder, destination, **options):
    path = folder / UPSTREAM
    if not downloads.verified(path, size, UPSTREAM):
        path = downloads.download(urls, LENGTH, PREFIX, folder, total=size, **options)
    target = destination / WHEEL
    staged = target.with_suffix('.tmp')
    build(path, staged)
    if not downloads.verified(staged, 25283044, COMPACT):
        raise ValueError('分词组件校验失败')
    staged.replace(target)
