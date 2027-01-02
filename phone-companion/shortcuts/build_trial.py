"""Build the inert, test-only Shortcuts source. Never contact Apple from this tool."""
import plistlib
import sys
import uuid
from pathlib import Path

NAME = 'Stella 试收短信'


def _variable(value):
    return dict(WFSerializationType='WFTextTokenAttachment', Value=value)


def _text(value):
    return dict(WFSerializationType='WFTextTokenString',
                Value={'string': '\ufffc', 'attachmentsByRange': {'{0, 1}': value}})


def workflow():
    actions = []
    source = dict(Type='ExtensionInput')

    def identifier():
        return str(uuid.uuid5(uuid.NAMESPACE_OID, 'stella-shortcut-trial-v2-' + str(len(actions)))).upper()

    def add(action, **params):
        actions.append(dict(WFWorkflowActionIdentifier='is.workflow.actions.' + action,
                            WFWorkflowActionParameters=params))

    def output(action, **params):
        key = identifier()
        add(action, UUID=key, **params)
        return dict(Type='ActionOutput', OutputUUID=key)

    def begin(value, predicate=100):
        group = identifier()
        add('conditional', GroupingIdentifier=group, WFControlFlowMode=0, WFCondition=predicate,
            WFInput=dict(Type='Variable', Variable=_variable(value)))
        return group

    def end(group):
        add('conditional', GroupingIdentifier=group, WFControlFlowMode=2)

    add('comment', WFCommentActionText='下面的内容不用改。点「完成」，回到电脑上的 Stella 继续。')
    no_input = begin(source, 101)
    add('showresult', Text='先点下方的「完成」。\n再回到电脑上的 Stella，点「我已添加」。\n下面的内容不用改。')
    add('exit')
    end(no_input)
    body = output('detect.text', WFInput=_variable(source))
    matched = output('text.match', WFMatchTextPattern=r'\A开庭测试\z',
                     WFMatchTextCaseSensitive=True, text=_text(body))
    valid = begin(matched)
    # Do not pass the message to the notification or return it to the caller.
    add('nothing')
    add('notification', WFNotificationActionTitle='收到测试短信了', WFNotificationActionSound=False,
        WFNotificationActionBody='手机测试成功。短信没有发给电脑。')
    end(valid)
    add('nothing')
    return dict(WFWorkflowName=NAME, WFWorkflowClientVersion='4018.0.4',
                WFWorkflowMinimumClientVersion=900, WFWorkflowMinimumClientVersionString='900',
                WFWorkflowIcon=dict(WFWorkflowIconStartColor=946986751, WFWorkflowIconGlyphNumber=61699),
                WFWorkflowHasShortcutInputVariables=True, WFWorkflowHasOutputFallback=False,
                WFWorkflowTypes=[], WFQuickActionSurfaces=[], WFWorkflowInputContentItemClasses=['WFStringContentItem'],
                WFWorkflowOutputContentItemClasses=[], WFWorkflowActions=actions)


if __name__ == '__main__':
    with Path(sys.argv[1]).open('xb') as stream:
        plistlib.dump(workflow(), stream, fmt=plistlib.FMT_BINARY)
