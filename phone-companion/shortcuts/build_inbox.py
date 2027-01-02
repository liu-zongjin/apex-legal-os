"""Build the generic iPhone inbox workflow. No address, keys, credentials or messages."""
import hashlib
import plistlib
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = 'Stella 法院短信'
INLINE = 'dk.simonbs.Scriptable.RunScriptInlineIntent'


def source():
    vendor = (ROOT / 'vendor/nacl-fast.min.js').read_bytes()
    if hashlib.sha256(vendor).hexdigest() != '3ec535c004aeeb225785d8e93fb33bf99f52e399bd7dfc01969b5629baea5131':
        raise ValueError('Unexpected TweetNaCl.js 1.0.3 bundle')
    return '\n'.join([
        '// Stella 法院短信。无需编辑。请回到手机上的「快捷指令」首页，点一下这张卡片。',
        '// TweetNaCl.js 1.0.3, public domain. All code ships inside this workflow.',
        'const lib = (() => {const module={exports:{}}, require=undefined, self={};',
        vendor.decode(), 'return module.exports;})();',
        (ROOT / 'iphone.js').read_text(encoding='utf-8'),
        (ROOT / 'scriptable.js').read_text(encoding='utf-8'),
        """try { return await runStella(args.shortcutParameter,lib); }
catch (_) { return '本次没有确认收件，请保留原短信并在电脑检查连接。'; }"""])


def attachment(value):
    return dict(WFSerializationType='WFTextTokenAttachment', Value=value)


def text(*segments):
    raw, refs = '', {}
    for x in segments:
        if isinstance(x, str):
            raw += x
        else:
            refs['{%d, 1}' % len(raw)] = x
            raw += '\ufffc'
    return dict(WFSerializationType='WFTextTokenString', Value=dict(string=raw, attachmentsByRange=refs))


def workflow():
    actions, script = [], source()
    original = dict(Type='ExtensionInput')

    def identifier():
        return str(uuid.uuid5(uuid.NAMESPACE_OID, 'stella-iphone-v1-' + str(len(actions)))).upper()

    def action(name, **params):
        key = identifier()
        kind = INLINE if name == INLINE else 'is.workflow.actions.' + name
        actions.append(dict(WFWorkflowActionIdentifier=kind, WFWorkflowActionParameters=dict(UUID=key, **params)))
        return dict(Type='ActionOutput', OutputUUID=key)

    def begin(value, predicate=100, **params):
        group = identifier()
        action('conditional', WFControlFlowMode=0, GroupingIdentifier=group,
               WFInput=dict(Type='Variable', Variable=attachment(value)), WFCondition=predicate, **params)
        return group

    def end(group):
        action('conditional', WFControlFlowMode=2, GroupingIdentifier=group)

    def run(*parts):
        param = action('gettext', WFTextActionText=text(*parts))
        return action(INLINE, script=script, parameter=attachment(param), runInApp=False, ShowWhenRun=False)

    def notify(result):
        group = begin(result)
        action('nothing')
        action('notification', WFNotificationActionTitle=NAME, WFNotificationActionSound=False,
               WFNotificationActionBody=text(result))
        end(group)
        action('exit')

    def encoded(value):
        return action('base64encode', WFInput=attachment(value), WFEncodeMode='Encode', WFBase64LineBreakMode='None')

    action('comment', WFCommentActionText='这里不用改。请返回「快捷指令」首页，点「Stella 法院短信」卡片，不要点右上角的三个点。')
    manual = begin(original, 101)
    result = run('retry')
    reconnect = begin(result, 4, WFConditionalActionString='reconnect')
    action('alert', WFAlertActionTitle='现在连不上电脑',
           WFAlertActionMessage='要重新扫码连接原电脑吗？如果电脑没开或你在外面，点「取消」即可。待发短信会保留。',
           WFAlertActionCancelButtonShown=True)
    end(reconnect)
    wanted = action('text.match', text=text(result), WFMatchTextPattern=r'\A(scan|reconnect)\z')
    scan = begin(wanted)
    code = action('scanbarcode')
    paired = run('pair|', code)
    action('showresult', Text=text(paired))
    action('exit')
    end(scan)
    notify(result)
    end(manual)
    # The system must supply sender metadata. Never parse a sender from the
    # message body, or assume one just because the user selected a trigger.
    def field(prop):
        return dict(original, Aggrandizements=[dict(Type='WFPropertyVariableAggrandizement',
                                                    PropertyName=prop, PropertyUserInfo=prop.lower())])

    sender = action('gettext', WFTextActionText=text(field('Sender')))
    match = action('text.match', text=text(sender), WFMatchTextPattern=r'\A(?:\+86)?12368\z')
    valid = begin(match)
    body = action('gettext', WFTextActionText=text(field('Content')))
    notify(run('sms|', encoded(sender), '|', encoded(body)))
    end(valid)
    action('nothing')
    action('notification', WFNotificationActionTitle=NAME, WFNotificationActionSound=False,
           WFNotificationActionBody='手机未能确认发件号码是 12368。这次没有发送，请核对原短信。')
    action('nothing')
    return dict(WFWorkflowName=NAME, WFWorkflowClientVersion='4018.0.4',
                WFWorkflowMinimumClientVersion=900, WFWorkflowMinimumClientVersionString='900',
                WFWorkflowIcon=dict(WFWorkflowIconStartColor=946986751, WFWorkflowIconGlyphNumber=61699),
                WFWorkflowHasShortcutInputVariables=True, WFWorkflowHasOutputFallback=False,
                WFWorkflowTypes=[], WFQuickActionSurfaces=[], WFWorkflowInputContentItemClasses=['WFMessageContentItem'],
                WFWorkflowOutputContentItemClasses=[], WFWorkflowActions=actions)


if __name__ == '__main__':
    with Path(sys.argv[1]).open('xb') as stream:
        plistlib.dump(workflow(), stream, fmt=plistlib.FMT_BINARY)
