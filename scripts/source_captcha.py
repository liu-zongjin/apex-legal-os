"""Build a desktop pip input from the pinned upstream default OCR model.

Stella uses ddddocr.DdddOcr(show_ad=False). The beta and detection networks
are never loaded. The upstream code, default weights, license and metadata
remain byte-identical. Do not reuse these ranges for a different wheel.
"""
import hashlib
import tempfile
import zipfile

if __package__:
    from .source_wheel_archive import write_wheel
else:
    from source_wheel_archive import write_wheel

UPSTREAM = 'f13865b00e42de5c2507c1889ba73c2bacd218a49d15b928c2a5c82667062ac5'
COMPACT = '44e834da37fa205c81d9caa2bc70927b2f5fd110aafe0652ec14801edcbfe07c'
PARTS = (
    (0, 55251, '1e6da9c7def3289aeb0e0b8f8541f862be71366dccd1adddd4f7cf3e2688f25b'),
    (69032681, 6835329, '2eaf04d91e36250a5f078354a6635b2e32af71165a48fe38b25a026a8174cfd4'),
)
WHEEL = 'ddddocr-1.5.6-1stella-py3-none-any.whl'
INFO = 'ddddocr-1.5.6.dist-info/'
FILES = ('ddddocr/__init__.py', 'ddddocr/common_old.onnx', INFO+'LICENSE',
         INFO+'METADATA', INFO+'WHEEL', INFO+'top_level.txt')


def build(source, target):
    with zipfile.ZipFile(source) as original:
        write_wheel(target, INFO, ((name, original.read(name)) for name in FILES))


def prepare(downloads, urls, size, folder, destination, **options):
    target = destination / WHEEL
    staged = target.with_suffix('.tmp')
    with tempfile.TemporaryFile(dir=destination) as stream:
        for offset, length, digest in PARTS:
            chunk = downloads.download(urls, length, digest, folder, offset=offset, total=size, **options)
            data = chunk.read_bytes()
            if len(data) != length or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError('识别文件分段已变更')
            stream.seek(offset)
            stream.write(data)
        build(stream, staged)
    if not downloads.verified(staged, 13838940, COMPACT):
        raise ValueError('验证码识别文件校验失败')
    staged.replace(target)
