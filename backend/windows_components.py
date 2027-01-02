"""Read the tested Windows browser choice and local OCR engine without starting either."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sys
import tempfile

ENV = Path(sys.prefix)
STATUS = ENV / '.stella-components.json'
PROGRESS = ENV / '.stella-components-progress.json'
TESSDATA = ENV / 'stella-tessdata'


def system_browsers():
    for product, suffix in [('edge', 'Microsoft/Edge/Application/msedge.exe'),
                            ('chrome', 'Google/Chrome/Application/chrome.exe')]:
        for folder in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
            if base := os.environ.get(folder):
                path = Path(base) / suffix
                if path.is_file():
                    yield product + '-' + folder, path


def status():
    try:
        data = json.loads(STATUS.read_text(encoding='utf-8'))
        if isinstance(data, dict) and isinstance(data.get('checks'), dict):
            return data
    except (OSError, ValueError):
        pass
    return {'ready': False, 'checks': {}, 'message': '请检查一张网组件。'}


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(json.dumps(data, ensure_ascii=False).encode('utf-8'))
    temp = Path(f.name)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def queue_first_install():
    if not STATUS.exists():
        save(STATUS, {'ready': False, 'pending': True, 'checks': {},
                      'message': '工作台已可用，正在准备法院服务和扫描件识别。'})


def preparation_message():
    try:
        stage = json.loads(PROGRESS.read_bytes())
        if isinstance(stage, str) and stage:
            return stage
    except (OSError, ValueError):
        pass
    return '正在准备法院服务和扫描件识别。'


def browser_executable():
    if sys.platform != 'win32':
        return ''
    # Do not execute arbitrary paths supplied in persisted status.
    kind = status().get('browser')
    return next((str(path) for name, path in system_browsers() if name == kind), '')


def headless_options():
    if sys.platform != 'win32':
        return {}
    executable = browser_executable()
    if executable:
        return {'executable_path': executable}
    return {'channel': 'chromium'} if status().get('browser') == 'chromium' else {}


def local_text(data):
    if sys.platform != 'win32' or not TESSDATA.is_dir():
        return ''
    from PIL import Image, ImageOps
    import tesserocr
    with Image.open(io.BytesIO(data)) as image:
        if image.width * image.height > 30_000_000:
            raise ValueError('图片像素过多')
        # The native reader can reject a Chinese Windows prefix even when
        # Python can open the files. Install, repair and the server run in ROOT.
        cwd = Path.cwd()
        directory = TESSDATA.relative_to(cwd) if TESSDATA.is_relative_to(cwd) else TESSDATA
        with tesserocr.PyTessBaseAPI(path=directory.as_posix() + '/', lang='chi_sim+eng') as api:
            api.SetImage(ImageOps.exif_transpose(image).convert('RGB'))
            return api.GetUTF8Text().strip()
