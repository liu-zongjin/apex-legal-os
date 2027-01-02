"""Build a generic iOS 27 workflow. Only Apple actions. No embedded addresses or secrets."""
from pathlib import Path
import plistlib
import re
import sys
import uuid

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.judicial_sms_parsing import (
    BANKRUPTCY_TERMS, CASE_NUMBER_PATTERN, EVENT_TERMS, INSTITUTION_TERMS, PHONE_CONTEXT_COLLISION,
    IPHONE_MESSAGE_WORDS as MESSAGE_WORDS,
)

NAME = 'Stella 司法收件'
OPEN_CAMERA = 'STELLA-OPEN-SCANNER'
REPAIR_NAME = 'Stella 重新连接'
MESSAGE = 'WFMessageTrigger'
PORT = '18869'
COMMAND = 'stella-notice-v1'
FOLDER = 'Stella-12368'
LEGACY_PROFILE = FOLDER + '/Stella-LAN.txt'
PROFILE = FOLDER + '/Stella-Judicial.txt'
PENDING = FOLDER + '/Pending'
# Resolve the on-device Files root on the receiving iPhone. Never use the
# default "Shortcuts" directory, a Mac bookmark or a user-selected provider.
LOCAL_ROOT = dict(fileLocation=dict(WFFileLocationType='LocalStorage', relativeSubpath='',
                                    fileProviderDomainID='com.apple.FileProvider.LocalStorage'),
                  filename='File Provider Storage', displayName='我的 iPhone')
OCTET = r'(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)'
IP = rf'(?:10\.{OCTET}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.{OCTET}\.{OCTET}'
INVITATION = rf'\AS27\|({IP})\|([A-Za-z0-9_-]{{32}})\z'
LINK = rf'\ALINK\|({IP})\|([a-f0-9]{{32}})\|([A-Za-z0-9_-]{{32}})\z'
CHECK_NAME = 'Stella 连接测试'
LOCAL_NAME = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.local'
CHECK_IP = IP.replace(r'\d', '[0-9]')
CHECK_URL = (rf'\Ahttps://(?:{CHECK_IP}|{LOCAL_NAME}):18867'
             r'/phone-sms/shortcut/test-([A-Za-z0-9_-]{24})\.shortcut\z')
CHECK_BODY = 'STELLA-CHECK-1'
NUMBER = r'(?:[0-9]{1,64}|\+[0-9]{1,63})'
SENDER = rf'\A{NUMBER}\z'
NUMBER_SEPARATORS = r'[ ()（）\u00a0\u202f\u3000‑-]'


def content_predicate():
    # Compile judicial_text_score >= 45 with phone_sms.normalize's bare
    # 12368 exception. No sender trust bonus. Apply it BEFORE any Files
    # action, and again to queued items, without including the sender.
    def has(pattern):
        return '(?=.*?(?:' + pattern + '))'

    def contains(words, compact=False):
        def word(value):
            return r'\s*'.join(map(re.escape, value)) if compact else re.escape(value)
        return has('|'.join(word(term) for term in words))

    institution = contains(term for term in INSTITUTION_TERMS if term != '12368')
    event, case = contains(EVENT_TERMS), has(CASE_NUMBER_PATTERN)
    meeting = contains(['债权人会议'], True) + contains(BANKRUPTCY_TERMS, True)
    return '(?:' + '|'.join((institution, meeting, event + case,
                              has('12368') + '(?:' + event + '|' + case + ')')) + ')'


def latin(word):
    # Non-ASCII compatibility characters must not let a full-width or
    # mixed-width OTP through the phone's screen before the desktop's NFKC.
    return ''.join(f'[{c}{chr(ord(c)+0xfee0)}]' for c in word)


DENY = (r'验证码|校验码|动态码|登录码|短信密码|一次性密码|口令|授权码|切勿泄露|请勿转发|'
        + latin('verificationcode') + '|' + latin('otp'))
JUDICIAL = '(?!' + PHONE_CONTEXT_COLLISION + ')' + content_predicate()
LEGACY = (r'(?=.*?(?:法院|法庭|仲裁委|12368|检察院|人民调解))'
          r'(?=.*?(?:开庭|送达|案件|立案|缴费|执行|调解|传票|举证|审理|裁决|应诉|庭审|诉讼|保全|受理|排期|退费|文书|阅卷|补正|裁判))')
PACKET = (r'\A(?=CONTENT\||NOTICE\|[0-9a-f]{32}\|(?:\+86)?12368\|)'
          r'(CONTENT|NOTICE)\|([0-9a-f]{32})\|(' + NUMBER + r')\|([0-9a-fA-F]{64})\|'
          r'(?=[A-Za-z0-9+/=]{4,44000}\z)((?:[A-Za-z0-9+/]{4})*+'
          r'(?:[A-Za-z0-9+/]{2}[AEIMQUYcgkosw048]=|[A-Za-z0-9+/][AQgw]==)?)\z')


def stable(name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'stella-apple-local-v1-' + name)).upper()


def message_trigger(word):
    # Literal wake-up hints only. screen() checks the full content before
    # any file or network access. The desktop shows this exact order.
    # No predicate fails export. An explicit empty string exports as a
    # literal, not a documented match-all condition. Repeated Message
    # rows lose the earlier terms. Use independent OR triggers.
    row = dict(Property='Message', Operator=1, Removable=False, Values=dict(Text=word))
    conditions = dict(WFSerializationType='WFContentPredicateTableTemplate', Value=dict(
        WFActionParameterFilterPrefix=1, WFContentPredicateBoundedDate=False,
        WFActionParameterFilterTemplates=[row]))
    return dict(WFTriggerIdentifier=MESSAGE, WFTriggerUUID=stable('message-' + word),
                WFTriggerSerializedParameters=dict(WFMessageConditions=conditions))


def triggers():
    # Keep all message switches together. The final timer only retries
    # queued deliveries and cannot recover a message that never triggered.
    retry = dict(WFTriggerIdentifier='WFTimeOfDayTrigger', WFTriggerUUID=stable('retry'),
                 WFTriggerMinimumClientVersion='5114',
                 WFTriggerSerializedParameters=dict(WFTimeComponents=dict(hour=10, minute=0)))
    return [*(message_trigger(w) for w in MESSAGE_WORDS), retry]


def ref(value):
    return dict(WFSerializationType='WFTextTokenAttachment', Value=value)


def text(*parts):
    s, links = '', {}
    for part in parts:
        if isinstance(part, str):
            s += part
        else:
            links['{%d, 1}' % (len(s.encode('utf-16-le'))//2)] = part
            s += '\ufffc'
    if not links:
        return s
    return dict(WFSerializationType='WFTextTokenString', Value=dict(string=s, attachmentsByRange=links))


def workflow(*, probe=False, repair=False):
    if probe and repair:
        raise ValueError('Choose a single workflow')
    actions = []
    empty_actions = {}

    def add(action, **params):
        # Keep the generic file small. Control flow is keyed by its group.
        # Only actions with referenced outputs need a magic-variable UUID.
        if not (repair or probe) and action in (
                'conditional', 'choosefrommenu', 'repeat.each', 'setvariable', 'comment',
                'file.delete', 'file.createfolder', 'notification', 'showresult', 'nothing', 'exit'):
            step = dict(WFWorkflowActionIdentifier='is.workflow.actions.' + action,
                        WFWorkflowActionParameters=params)
            actions.append(step if params else empty_actions.setdefault(action, step))
            return
        key = stable('action-' + str(len(actions)))
        actions.append(dict(WFWorkflowActionIdentifier='is.workflow.actions.' + action,
                            WFWorkflowActionParameters=dict(UUID=key, **params)))
        return dict(Type='ActionOutput', OutputUUID=key)

    def string(*parts):
        return add('gettext', WFTextActionText=text(*parts))

    def begin(value, condition=100, **params):
        token = stable('if-' + str(len(actions)))
        add('conditional', WFControlFlowMode=0, GroupingIdentifier=token, WFCondition=condition,
            WFInput=dict(Type='Variable', Variable=ref(value)), **params)
        return token

    def end(token):
        add('conditional', WFControlFlowMode=2, GroupingIdentifier=token)

    def otherwise(token):
        add('conditional', WFControlFlowMode=1, GroupingIdentifier=token)

    def assign(name, value):
        add('setvariable', WFVariableName=name, WFInput=ref(value))
        return dict(Type='Variable', VariableName=name)

    def stop(message=None):
        add('nothing')
        if message:
            add('showresult', Text=message)
        add('nothing')
        add('exit')

    def match(value, *pattern, sensitive=True):
        return add('text.match', text=text(value), WFMatchTextPattern=text(*pattern),
                   WFMatchTextCaseSensitive=sensitive)

    def group(result, n):
        return add('text.match.getgroup', matches=text(result), WFGetGroupType='Group At Index', WFGroupIndex=n)

    def require(value, message=None, *, absent=False):
        wrong = begin(value, 100 if absent else 101)
        stop(message)
        end(wrong)

    if probe:
        # Keep this path completely separate from reading messages, the outbox
        # and the user's device grant. The camera reads the same temporary QR
        # that Safari used to download the generic file.
        add('comment', WFCommentActionText='点右下角 ▶，扫电脑上的测试码。只测试连接，不读取短信。')
        target = match(add('scanbarcode'), CHECK_URL)
        require(target, '请在 Stella 点「测试连接」，再用这条指令扫电脑上的测试码。')
        nonce = group(target, 1)
        payload = string(CHECK_BODY)
        reply = add('downloadurl', WFURL=text(target), WFHTTPMethod='POST',
                    WFHTTPBodyType='File', WFRequestVariable=ref(payload))
        require(match(add('detect.text', WFInput=ref(reply)), r'\ASTELLA-OK-', nonce, r'\z'),
                '没有收到电脑的确认。请在电脑上刷新测试码，再点 ▶ 扫一次。')
        add('showresult', Text='连接测试通过。没有读取短信，也没有开启自动收件。')
        return template(CHECK_NAME, actions, [])

    def post(host, secret, *parts):
        # This is a literal protocol label. Untrusted values only go to stdin.
        data = string(*parts, '\n')
        response = add('runsshscript', WFSSHHost=text(host), WFSSHPort=PORT, WFSSHUser='stella',
                       WFSSHAuthenticationType='Password', WFSSHPassword=text(secret),
                       WFInput=ref(data), WFSSHScript=COMMAND)
        return string(response)

    def save_local(source, filename, *, replace=False):
        return add('documentpicker.save', WFAskWhereToSave=False, WFSaveFileOverwrite=replace,
                   WFFolder=LOCAL_ROOT, WFFileDestinationPath=filename, WFInput=ref(source))

    def open_local(relative):
        return add('documentpicker.open', WFFile=LOCAL_ROOT, WFGetFilePath=relative,
                   WFFileErrorIfNotFound=False, WFGetFolderContents=False, WFShowFilePicker=False)

    if repair:
        # Reinstalling Shortcuts doesn't necessarily remove the on-device profile.
        # Never send the old credential, read the outbox, or use the old host here.
        def read_profile(message):
            saved = open_local(LEGACY_PROFILE)
            require(saved, message)
            value = add('detect.text', WFInput=ref(saved))
            require(match(value, LINK), message)
            return add('hash', WFHashType='SHA256', WFInput=ref(value))

        add('comment', WFCommentActionText='点右下角 ▶，只扫自己电脑上 Stella 的连接码。将换掉旧连接，不读取短信。')
        old = read_profile('找不到可用的旧连接。请点「Stella 自动收件」的 ▶，看能否扫码。')
        add('nothing')
        ticket = match(add('scanbarcode'), INVITATION)
        require(ticket, '请在电脑上点「已添加，显示连接码」，再点 ▶ 扫新码。')
        ip, secret = group(ticket, 1), group(ticket, 2)
        response = post(ip, secret, 'PAIR')
        failed = '没有换掉旧连接。请在电脑上刷新连接码，再试一次。'
        require(match(response, LINK), failed)
        require(match(string(ip, '|', response), r'\A([0-9.]+)\|LINK\|\1\|[a-f0-9]{32}\|[A-Za-z0-9_-]{32}\z'), failed)
        expected = add('hash', WFHashType='SHA256', WFInput=ref(response))
        changed = '手机上的连接刚刚变了。这次已停止，请回到电脑查看连接状态。'
        require(match(read_profile(changed), r'\A', old, r'\z'), changed)
        unsaved = '未能确认新连接已保存。请回到电脑的「手机同步」，重新连接。'
        require(save_local(response, LEGACY_PROFILE, replace=True), unsaved)
        require(match(read_profile(unsaved), r'\A', expected, r'\z'), unsaved)
        add('nothing')
        add('showresult', Text='新连接已保存。回到「所有快捷指令」，点原来「Stella 自动收件」右上角的 ▶。')
        add('nothing')
        return template(REPAIR_NAME, actions, [])

    def local_folder(relative):
        # A display path in Shortcuts is not a filesystem or provider ID.
        # Reopen independently under LocalStorage instead of trusting the
        # create action's output. Never fall back to another storage provider.
        add('file.createfolder', WFFolder=LOCAL_ROOT, WFFilePath=relative)
        folder = open_local(relative)
        unavailable = begin(folder, 101)
        add('nothing')
        add('notification', WFNotificationActionTitle='手机暂时无法保存',
            WFNotificationActionBody='没有发送短信。请保留原短信，暂时不要开启自动化。')
        stop()
        end(unavailable)
        return folder

    def screen(body, *, packet_type=None):
        # A bad queued file stays on the phone. Do not use Exit inside a
        # repeat, as this would also suppress every later valid notice.
        guards = []

        def check(result, absent=False):
            if packet_type is not None:
                guards.append(begin(result, 101 if absent else 100))
            else:
                require(result, absent=absent)

        check(match(body, r'(?s)\A[^\x00]{5,8192}\z'))
        flat = add('text.replace', WFInput=text(body), WFReplaceTextFind=r'[\s\p{Cf}]',
                   WFReplaceTextReplace='', WFReplaceTextRegularExpression=True)
        check(match(flat, DENY, sensitive=False), absent=True)
        if packet_type is None:
            check(match(body, r'(?s)\A' + JUDICIAL + r'.+\z'))
        else:
            # Keep old NOTICE files byte-for-byte, using their old filters.
            # Never fall back to those filters for a new CONTENT item.
            check(match(string(packet_type, '|', body),
                        r'(?s)\A(?:CONTENT\|' + JUDICIAL + r'|NOTICE\|' + LEGACY + r').+\z'))
        return guards

    def field(name):
        return string(dict(event, Aggrandizements=[
            dict(Type='WFPropertyVariableAggrandizement', PropertyName=name)]))

    add('comment', WFCommentActionText='连接电脑时，回到刚才的下载页，点「打开扫码」。也可以点右下角 ▶，如有选项就点「扫码连接电脑」。按内容收件，只把疑似司法短信和号码发给配对电脑。')
    event = dict(Type='TriggerOutput', TriggerIdentifier=MESSAGE)
    incoming = begin(event)
    body = field('Content')
    no_text = begin(body, 101)
    add('nothing')
    add('notification', WFNotificationActionTitle='Stella 没有读到正文',
        WFNotificationActionBody='手机已启动收件，但没有拿到文字。这次没有发送。')
    stop()
    end(no_text)
    screen(body)
    sender = add('text.replace', WFInput=text(field('Sender')), WFReplaceTextFind=NUMBER_SEPARATORS,
                 WFReplaceTextReplace='', WFReplaceTextRegularExpression=True)
    require(match(sender, SENDER))
    end(incoming)

    # The download page can only ask to open the scanner. The URL carries
    # neither the invitation nor a destination. Messages never enter here.
    mode = assign('本次操作', string('deliver'))
    not_message = begin(event, 101)
    source = dict(Type='ExtensionInput')
    explicit = begin(source)
    require(match(source, r'\A' + OPEN_CAMERA + r'\z'))
    assign('本次操作', string('scan'))
    otherwise(explicit)
    # A time automation has no Message output. Only offer interactive
    # choices inside Shortcuts itself, never while processing a message.
    assign('本次操作', string('check'))
    app = dict(Type='CurrentApp', Aggrandizements=[
        dict(Type='WFPropertyVariableAggrandizement', PropertyName='Bundle Identifier')])
    foreground = begin(match(app, r'\Acom\.apple\.shortcuts\z', sensitive=False))
    present = assign('已有连接', open_local(PROFILE))
    missing = begin(present, 101)
    assign('已有连接', open_local(LEGACY_PROFILE))
    end(missing)
    installed = begin(present)
    menu = stable('join-menu')
    choices = ['扫码连接电脑', '检查连接并补发']
    add('choosefrommenu', WFControlFlowMode=0, GroupingIdentifier=menu,
        WFMenuPrompt='Stella 司法收件', WFMenuItems=choices)
    for title, selection in zip(choices, ('scan', 'resume')):
        add('choosefrommenu', WFControlFlowMode=1, GroupingIdentifier=menu, WFMenuItemTitle=title)
        assign('本次操作', string(selection))
    add('choosefrommenu', WFControlFlowMode=2, GroupingIdentifier=menu)
    otherwise(installed)
    assign('本次操作', string('scan'))
    end(installed)
    end(foreground)
    end(explicit)
    end(not_message)

    def snapshot():
        # Materialize the old value before PAIR. A file reference may point
        # to a different version by the time the network operation finishes.
        existing = open_local(PROFILE)
        found = begin(existing)
        value = add('detect.text', WFInput=ref(existing))
        fingerprint = assign('连接快照', string('present|', value))
        otherwise(found)
        assign('连接快照', string('absent'))
        end(found)
        return add('hash', WFHashType='SHA256', WFInput=ref(fingerprint))

    pairing = begin(match(mode, r'\Ascan\z'))
    require(event, absent=True)
    add('nothing')
    scan = add('scanbarcode')
    ticket = match(scan, INVITATION)
    require(ticket, '请扫电脑上的「连接码」。如果看到的是下载页，请先在电脑点「显示连接码」。')
    for path in (FOLDER, PENDING):
        missing = begin(open_local(path), 101)
        local_folder(path)
        end(missing)
    before = snapshot()
    ip, secret = group(ticket, 1), group(ticket, 2)
    response = post(ip, secret, 'PAIR')
    failed = '连接未完成。请在电脑刷新连接码后重新扫码。'
    require(match(response, LINK), failed)
    require(match(string(ip, '|', response), r'\A([0-9.]+)\|LINK\|\1\|[a-f0-9]{32}\|[A-Za-z0-9_-]{32}\z'), failed)
    expected = add('hash', WFHashType='SHA256', WFInput=ref(response))
    require(match(snapshot(), r'\A', before, r'\z'), '另一条指令刚更新了连接。请看电脑显示的连接状态。')
    require(save_local(response, PROFILE, replace=True), failed)
    end(pairing)
    saved = open_local(PROFILE)
    missing = begin(saved, 101)
    # Only a deliberate foreground "check" may reuse an existing grant
    # during an upgrade. Never fall back to it after a scan or in the background.
    require(match(mode, r'\Aresume\z'))
    legacy = open_local(LEGACY_PROFILE)
    require(legacy)
    current = assign('本机连接', add('detect.text', WFInput=ref(legacy)))
    assign('本次操作', string('upgrade'))
    otherwise(missing)
    assign('本机连接', add('detect.text', WFInput=ref(saved)))
    end(missing)
    checking = begin(match(mode, r'\Ascan\z'))
    require(match(add('hash', WFHashType='SHA256', WFInput=ref(current)), r'\A', expected, r'\z'), failed)
    end(checking)
    link = match(current, LINK)
    invalid = begin(link, 101)
    add('nothing')
    add('notification', WFNotificationActionTitle='请检查 Stella 连接',
        WFNotificationActionBody='手机没有发送短信。请保留原短信，在电脑的「手机同步」中检查连接。')
    stop()
    end(invalid)
    host, device, key = (group(link, n) for n in (1, 2, 3))

    def remove_confirmed(path, packet):
        # The outbox can change while waiting for the desktop. Never delete a
        # stale directory handle or a different packet now occupying its name.
        sent = open_local(path)
        exists = begin(sent)
        content = add('detect.text', WFInput=ref(sent))
        actual = add('hash', WFHashType='SHA256', WFInput=ref(content))
        digest = add('hash', WFHashType='SHA256', WFInput=ref(packet))
        same = begin(match(actual, r'\A', digest, r'\z'))
        add('file.delete', WFInput=ref(sent), WFDeleteImmediatelyDelete=True)
        end(same)
        end(exists)

    def acknowledged(reply, event_id):
        return match(reply, r'\ASAVED\|', device, r'\|', event_id, r'\|[a-f0-9]{32}\z', sensitive=False)

    # Reuse the exact SSH action first exercised by the user in the foreground.
    # A manual/scheduled check never waits for the outbox to open. Incoming
    # notices still have to be durably queued before going on the network.
    prepare = begin(event)
    available = open_local(PENDING)
    missing = begin(available, 101)
    pending = assign('本机待发', local_folder(PENDING))
    otherwise(missing)
    assign('本机待发', available)
    end(missing)
    prefix = string('CONTENT|', device, '|', sender)
    payload = add('base64encode', WFInput=ref(body), WFEncodeMode='Encode', WFBase64LineBreakMode='None')
    date = add('date', WFDateActionMode='Current Date')
    salt = add('number.random', WFRandomNumberMinimum=100000000, WFRandomNumberMaximum=999999999)
    seed = string(prefix, '|', date, '|', salt, '|', payload)
    ident = add('hash', WFHashType='SHA256', WFInput=ref(seed))
    require(match(ident, r'\A[0-9a-fA-F]{64}\z'))
    packet = string(prefix, '|', ident, '|', payload)
    destination = text(PENDING, '/', ident, '.txt')
    require(save_local(packet, destination))
    outgoing = assign('本次发送', string('LIVE|', packet))
    otherwise(prepare)
    assign('本次发送', string('CHECK-CONTENT-3|', device))
    end(prepare)

    # Keep the on-disk packet identical across versions. Only the wire
    # envelope differentiates a live delivery from a pending file.
    reply = post(host, key, outgoing)
    automatic = begin(event)
    require(acknowledged(reply, ident))
    remove_confirmed(destination, packet)
    otherwise(automatic)
    require(match(reply, r'\AREADY\|', device, r'\z'))
    # A setup run confirms the new phone, never opens the previous outbox.
    require(match(mode, r'\Ascan\z'), absent=True)
    upgrading = begin(match(mode, r'\Aupgrade\z'))
    require(open_local(PROFILE), absent=True)
    require(save_local(current, PROFILE))
    stop()
    end(upgrading)
    backlog = open_local(PENDING)
    require(backlog)
    assign('本机待发', backlog)
    end(automatic)
    # Keep a failed packet. A signed-in device can only acknowledge its own exact event.
    files = add('file.getfoldercontents', WFFolder=ref(pending), Recursive=False)
    loop = stable('queue')
    add('repeat.each', WFControlFlowMode=0, GroupingIdentifier=loop, WFInput=ref(files))
    item = dict(Type='Variable', VariableName='Repeat Item')
    filename = add('properties.files', WFContentItemPropertyName='Name', WFInput=ref(item))
    allowed = begin(match(filename, r'\A[0-9a-fA-F]{64}(?:\.txt)?\z'))
    file_data = add('detect.text', WFInput=ref(item))
    fields = match(file_data, PACKET)
    well_formed = begin(fields)
    kind, original_device, original_id = group(fields, 1), group(fields, 2), group(fields, 4)
    belongs = begin(match(original_device, r'\A', device, r'\z'))
    expected = begin(match(filename, r'\A', original_id, r'(?:\.txt)?\z'))
    decoded = add('base64encode', WFInput=ref(group(fields, 5)), WFEncodeMode='Decode')
    guards = screen(add('detect.text', WFInput=ref(decoded)), packet_type=kind)
    reply = post(host, key, 'BACKLOG|', file_data)
    ack = begin(acknowledged(reply, original_id))
    remove_confirmed(text(PENDING, '/', original_id, '.txt'), file_data)
    for token in (ack, *reversed(guards), expected, belongs, well_formed, allowed):
        end(token)
    add('nothing')
    add('repeat.each', WFControlFlowMode=2, GroupingIdentifier=loop)
    add('nothing')
    return template(NAME, actions, triggers())


def template(name, actions, events):
    return dict(WFWorkflowName=name, WFWorkflowClientVersion='5206.0.6.501',
                WFWorkflowMinimumClientVersion=5114, WFWorkflowMinimumClientVersionString='5114',
                WFWorkflowIcon=dict(WFWorkflowIconStartColor=946986751, WFWorkflowIconGlyphNumber=61699),
                WFWorkflowHasShortcutInputVariables=bool(events), WFWorkflowHasOutputFallback=False,
                WFWorkflowTypes=[], WFQuickActionSurfaces=[],
                WFWorkflowInputContentItemClasses=['WFStringContentItem'] if events else [],
                WFWorkflowOutputContentItemClasses=[], WFWorkflowTriggers=events,
                WFWorkflowImportQuestions=[],
                WFWorkflowActions=actions)


if __name__ == '__main__':
    with Path(sys.argv[1]).open('xb') as fh:
        plistlib.dump(workflow(probe='--probe' in sys.argv[2:], repair='--repair' in sys.argv[2:]),
                      fh, fmt=plistlib.FMT_BINARY)
