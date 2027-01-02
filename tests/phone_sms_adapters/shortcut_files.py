"""Offline iPhone Files experiment. No server, OS sharing, real grant or user database."""
import hashlib
import re
import stat
from pathlib import Path

from starlette.exceptions import HTTPException

from backend import phone_sms


def _sample(file: Path):
    # Only the synthetic fixture folder is ever passed to this adapter.
    info = file.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 4096
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError
    with file.open('rb') as src:
        raw = src.read(4097)
    after = file.lstat()
    if (len(raw) != info.st_size or info.st_mtime_ns != after.st_mtime_ns
            or info.st_ino != after.st_ino):
        raise ValueError
    # Shortcuts creates this once, before any copy. Keep the ID when retrying or renaming.
    parts = raw.decode('utf-8-sig').replace('\r\n', '\n').split('\n')
    if not parts[-1]:
        parts.pop()
    if len(parts) != 5 or parts[0] != 'STELLA-TEST-1' or parts[-1] != 'END':
        raise ValueError
    _, event, sender, text, _ = parts
    if not re.fullmatch(r'[0-9]{17}-[0-9]{6}', event) or sender != '12368':
        raise ValueError
    if not re.fullmatch(r'【模拟法院】开庭通知 [0-9]{1,4}', text):
        raise ValueError
    return dict(id=event, sender=sender, body=text, received_at='', mode='auto')


class ShortcutTrial:
    """Only the test harness supplies the temporary database and private local folder."""
    def __init__(self, root, db):
        self.db = db
        self.drop = root / 'inbox'
        self.acks = root / 'receipts'
        self.drop.mkdir(exist_ok=True)
        self.acks.mkdir(exist_ok=True)

    def poll(self):
        result = {}
        for file in self.drop.glob('*.txt'):
            try:
                event = _sample(file)
                reply = phone_sms.save(self.db, 'a'*32, 'b'*32, event)
                # The phone must check content as well as ID. An old ACK must never
                # clear a conflicting new file. The receipt never includes the body.
                packed = (event['id'] + '\n' + event['sender'] + '\n' + event['body']).encode()
                tag = hashlib.sha256(packed).hexdigest()
                ack = self.acks / (tag + '.ok')
                pending = ack.with_suffix('.part')
                pending.write_text(reply['receipt'], encoding='ascii')
                pending.replace(ack)
                result[file.name] = tag
            except (HTTPException, ValueError, OSError):
                # Missing / partial input, retry after a failed write, or conflicting ID.
                # No source file is removed. Do not log message contents.
                result[file.name] = None
        return result
