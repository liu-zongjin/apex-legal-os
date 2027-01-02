"""Receive explicitly selected judicial notices. No model, links or case writes."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import unicodedata
from datetime import datetime, timezone, timedelta

from starlette.exceptions import HTTPException

from .judicial_inbox import _now
from .judicial_sms_parsing import judicial_text_score

COOKIE = '__Host-stella-sms'
ID = re.compile('[a-zA-Z0-9_-]{16,80}')
BLOCK = re.compile(r'验证码|校验码|动态码|登录码|短信密码|一次性密码|口令|授权码|verification\s*code|otp|切勿泄露|请勿转发', re.I)
NOTICE = re.compile(r'法院|法庭|仲裁委|12368|检察院|人民调解')
SUBJECT = re.compile(r'开庭|送达|案件|立案|缴费|执行|调解|传票|举证|审理|裁决|应诉|庭审|诉讼|保全|受理|排期|退费|文书|阅卷|补正|裁判')


def contains_secret(text):
    # Screen a normalized copy only. Keep the original notice intact for review.
    compact = ''.join(ch for ch in unicodedata.normalize('NFKC', text)
                      if not ch.isspace() and unicodedata.category(ch) != 'Cf')
    return BLOCK.search(compact) is not None


def normalize(data):
    """Never infer the original timestamp from the upload time."""
    if not isinstance(data, dict):
        raise HTTPException(400, '无效的通知')
    keys = ('id', 'sender', 'body', 'received_at', 'mode')
    if set(data) != set(keys) or any(not isinstance(data[k], str) for k in keys):
        raise HTTPException(400, '通知格式不正确')
    item = {k: data[k].strip() for k in keys}
    body, sender = item['body'], item['sender']
    if (not ID.fullmatch(item['id']) or not 5 <= len(body) <= 8192
            or not 1 <= len(sender) <= 64 or re.search(r'[\x00-\x1f]', sender)
            or '\0' in body or item['mode'] not in ('reviewed', 'auto', 'auto_content')
            or (item['mode'] == 'auto' and sender != '12368')
            or contains_secret(body + sender)):
        raise HTTPException(422, '仅可发送司法通知，请排除验证码和无关信息。')
    if item['mode'] == 'auto_content':
        # Use the judicial inbox's text score without any sender trust bonus.
        # A bare string of digits may be an amount or a parcel number.
        score = judicial_text_score(body)
        accepted = score >= 45
        if score == 45 and '12368' in body:
            accepted = judicial_text_score(body.replace('12368', ' ')) >= 45
    else:
        accepted = NOTICE.search(body) and SUBJECT.search(body)
    if not accepted:
        raise HTTPException(422, '仅可发送司法通知，请排除验证码和无关信息。')
    if item['received_at']:
        try:
            received = datetime.fromisoformat(item['received_at'].replace('Z', '+00:00'))
            if received.tzinfo is None:
                raise ValueError
            item['received_at'] = received.astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')
        except (OverflowError, ValueError):
            raise HTTPException(422, '原收件时间须带时区，不确定时请留空。')
    return item


def save(get_db, workspace, device, data, delivery=None):
    item = normalize(data)
    # Chosen only by the authenticated desktop adapter, never from the
    # message body or the public send API. Preserve the first route on replay.
    # manual- suppresses automatic case writes and inferred years for undated messages.
    service = {'LIVE': 'manual-iphone-shortcut', 'BACKLOG': 'manual-iphone-shortcut-retry'}.get(delivery, 'manual-phone')
    key = (workspace, device, item['id'])
    digest = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
    guid = 'phone-sms:' + ':'.join(key)
    stamp = _now()
    with get_db() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('''CREATE TABLE IF NOT EXISTS phone_sms_receipts (
            workspace TEXT NOT NULL, device TEXT NOT NULL, event TEXT NOT NULL,
            digest TEXT NOT NULL, receipt TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(workspace, device, event))''')
        row = db.execute('SELECT digest,receipt FROM phone_sms_receipts WHERE workspace=? AND device=? AND event=?', key).fetchone()
        if row:
            if not secrets.compare_digest(row[0], digest):
                raise HTTPException(409, '编号重复且内容不同，已保留原件，请核对。')
            receipt = row[1]
        else:
            receipt = secrets.token_hex(16)
            maybe = db.execute('''SELECT 1 FROM case_manager_judicial_messages
                                  WHERE raw_body=? AND is_deleted=0 LIMIT 1''', (item['body'],)).fetchone()
            extracted = {'summary': '可能重复，请核对原件' if maybe else '手机收件，待核对',
                         'received_time_unknown': not bool(item['received_at'])}
            db.execute('''INSERT INTO case_manager_judicial_messages
                (source_guid,fingerprint,sender,service,received_at,raw_body,extracted_json,is_new,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,1,?,?)''',
                (guid, hashlib.sha256(guid.encode()).hexdigest(), item['sender'], service, item['received_at'],
                 item['body'], json.dumps(extracted, ensure_ascii=False), stamp, stamp))
            db.execute('INSERT INTO phone_sms_receipts VALUES(?,?,?,?,?,?)', (*key, digest, receipt, stamp))
        db.commit()
    result = dict(workspace=workspace, device=device, id=item['id'], receipt=receipt)
    if delivery is not None:
        result['_inserted'] = row is None
    return result


def recognize(raw):
    """Discard the picture after a local preview. The user confirms the text separately."""
    from io import BytesIO
    from PIL import Image
    from .court_directory import ocr_image_bytes
    try:
        with Image.open(BytesIO(raw), formats=('JPEG', 'PNG', 'WEBP')) as image:
            if image.width * image.height > 16_000_000:
                raise ValueError
            image.verify()
        result = ocr_image_bytes(raw).strip()
    except Exception:
        raise HTTPException(422, '请使用清晰的 PNG 或 JPG 单条司法通知截图。')
    if not result or len(result) > 8192 or contains_secret(result):
        raise HTTPException(422, '无法提取完整通知或画面含验证码，请重新裁剪。')
    return result
