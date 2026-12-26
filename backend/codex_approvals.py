"""Human-readable decision summaries. Never infer permission from a model's explanation."""
from __future__ import annotations

import re


def _quoted(value):
    # Keep untrusted labels on one line. Full request remains available in the disclosure.
    text = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", " ", value if isinstance(value, str) else "")
    return " ".join(text.split())


def _path(value):
    if isinstance(value, str) and value.strip():
        return value
    if isinstance(value, dict):
        if value.get("type") == "path" and isinstance(value.get("path"), str):
            return _path(value["path"])
        if value.get("type") == "glob_pattern" and isinstance(value.get("pattern"), str):
            return "匹配 " + _path(value.get("pattern")) + " 的文件"
        if value.get("type") == "special" and isinstance(value.get("value"), dict):
            special = value["value"]
            label = {"root": "整个文件系统", "minimal": "系统基础目录", "tmpdir": "系统临时目录",
                     "slash_tmp": "公共临时目录 /tmp", "project_roots": "任务工作目录"}.get(str(special.get("kind")))
            if label and isinstance(special.get("subpath") or "", str):
                return label + (" / " + _path(special["subpath"]) if special.get("subpath") else "")
    raise ValueError("unknown permission target")


def _permission_scope(perms):
    """Reject a profile if the decision would grant more than we can explain."""
    if not isinstance(perms, dict) or set(perms) - {"network", "fileSystem"}:
        raise ValueError("unknown permission")
    network, files = perms.get("network"), perms.get("fileSystem")
    if network is not None and (not isinstance(network, dict) or set(network) - {"enabled"}
                                or network.get("enabled") is not None and type(network["enabled"]) is not bool):
        raise ValueError("unknown network access")
    network = bool(network and network.get("enabled"))
    if files is None:
        files = {}
    if not isinstance(files, dict) or set(files) - {"read", "write", "entries", "globScanMaxDepth"}:
        raise ValueError("unknown file access")
    targets = []
    for key in ("read", "write", "entries"):
        rows = files.get(key)
        if rows is None:
            continue
        if not isinstance(rows, list):
            raise ValueError("unknown file list")
        for row in rows:
            if key == "entries":
                if not isinstance(row, dict) or set(row) != {"path", "access"}:
                    raise ValueError("unknown file entry")
                mode, target = row["access"], row["path"]
            else:
                mode, target = key, row
            label = {"read": "读取", "write": "读写", "deny": "禁止访问"}.get(str(mode))
            if not label:
                raise ValueError("unknown access mode")
            targets.append(label + " " + _path(target))
    if not network and not targets:
        raise ValueError("no applicable permissions")
    return network, list(dict.fromkeys(targets))


def _changes(changes):
    for change in changes:
        kind = change.get("kind")
        info = kind if isinstance(kind, dict) else {}
        target = info.get("movePath") or info.get("move_path")
        verb = {"add": "新增", "update": "修改", "delete": "删除"}.get(str(info.get("type", kind)), "更改")
        path = change["path"]
        yield f"移动 {path} 到 {target}" if target else f"{verb} {path}"


def describe(method, request):
    reason = _quoted(request.get("reason"))
    result = dict(scope="仅限这一次")
    if method == "item/permissions/requestApproval":
        perms = request["permissions"]
        network, paths = _permission_scope(perms)
        files = bool(paths)
        access = "访问文件并联网" if files and network else "访问更多文件" if files else "联网"
        risks = []
        if files:
            risks.append("可能读取文件中的隐私信息。" + ("写入时还可能覆盖或删除文件。" if any(
                p.startswith("读写 ") for p in paths) else ""))
        if network:
            risks.append("联网时可能把材料或个人信息发给外部服务。")
        result.update(title="允许本轮" + access + "？", scope="到本轮回答结束，同一范围内可多次使用",
                      action="Codex 希望在本轮回答中" + access + "。", targets=paths,
                      risk="".join(risks), refusal="保留原有权限，依赖新权限的步骤可能无法完成。", button="允许本轮使用")
    elif method == "item/fileChange/requestApproval":
        changes = list(_changes(request["changes"]))
        result.update(title="允许更改文件？", action=f"Codex 要更改以下 {len(changes)} 个文件。", targets=changes,
                      risk="修改或删除可能无法撤销。请核对文件位置和改动内容。",
                      refusal="不会应用这批改动，依赖它们的结果可能不完整。", button="允许本次更改")
    elif method == "mcpServer/elicitation/request":
        server = _quoted(request.get("serverName")) or "当前插件"
        result.update(title="允许插件继续操作？", action="向“" + server + "”回复同意。", plugin=_quoted(request["message"]),
                      risk="插件可能向外发送信息或改动关联账号中的数据。无法判断用途时请拒绝。",
                      refusal="会向插件回复拒绝，依赖该插件的步骤可能无法完成。", button="同意这一次")
    else:
        context = request.get("networkApprovalContext")
        host = _quoted(context.get("host")) if isinstance(context, dict) else ""
        command = request.get("command")
        if not isinstance(command, str):
            command = ""
        extra = request.get("additionalPermissions")
        kind = request.get("kind") or "command"
        if kind == "writeStdin":
            result.update(title="允许向运行中的程序输入内容？", action="Codex 要把下面的内容交给正在运行的程序。",
                          risk="输入可能确认程序中的操作、修改文件或发送数据。请核对输入内容。",
                          refusal="这次不会输入内容，程序可能仍在等待。", button="允许本次输入")
        elif kind == "humanCommand":
            result.update(title="这一步需要你本人确认", action="系统要求你亲自决定是否允许下方命令。",
                          risk="命令可能读写文件或把数据发到外部，请先核实具体用途。",
                          refusal="这一步不会获准，相关任务可能无法继续。", button="允许这一步")
        elif kind != "command":
            raise ValueError("unknown command approval")
        elif context:
            if not host:
                raise ValueError("missing network destination")
            result.update(title="允许这次联网？", action="Codex 要连接“" + host + "”。",
                          risk="对方可能收到查询内容、文件或个人信息。请核对接收方和发送目的。",
                          refusal="这次连接会被阻止，相关资料可能无法获取或提交。", button="允许本次连接")
        else:
            action = "Codex 要运行下方命令，Stella 无法核实它的全部作用。" if reason else "Codex 没有说明运行这条命令的目的，建议拒绝。"
            if re.fullmatch(r"python[0-9.]* (-V|--version)", command):
                action = "Codex 要运行 Python，查看本机安装的版本。"
            result.update(title="允许运行这条命令？", action=action,
                          risk="命令可能读取、修改或删除其他文件，也可能向外发送数据。无法判断用途时请拒绝。",
                          refusal="这条命令不会运行，相关步骤可能跳过或需要换用其他方法。", button="仅运行这一次")
        if command:
            result["command"] = command
            if context and kind == "command":
                result["risk"] += "同时请求运行命令，可能改动本机文件。"
        if extra:
            network, paths = _permission_scope(extra)
            result["targets"] = paths + (["允许联网"] if network else [])
            result["action"] += "还要求以下额外权限。"
        if kind != "command" and context:
            raise ValueError("ambiguous network request")
        if request.get("environmentId") not in (None, "local"):
            result["action"] += "运行环境未标明为本机，请先核对。"
    if reason:
        result["reason"] = reason
    return result
