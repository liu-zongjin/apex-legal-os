#!/usr/bin/env python3
"""Repository guardrails for safe, continuous APEX development."""

from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Iterable, List, Sequence

if __package__:
    from .python_dependency_locks import check_python
else:
    from python_dependency_locks import check_python


ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "docs" / "architecture" / "shared-capabilities.json"
API_SNAPSHOT = ROOT / "docs" / "architecture" / "api-contract.json"

TEXT_SUFFIXES = {".py", ".js", ".css", ".html", ".md", ".json", ".yml", ".yaml", ".swift", ".sh"}
SECRET_PATTERNS = (
    ("飞书群机器人 Webhook", re.compile(
        r"open\.(?:feishu\.cn|larksuite\.com)/open-apis/bot/(?:v\d+/)?hook/[\w-]+", re.I)),
    ("个人主目录", re.compile(
        r"(?<![\w.])(?:/Users/|/home/|[a-z]:\\+Users\\+)(?!你的用户名[/\\])[\w.-]+[/\\]", re.I)),
    ("OpenAI-compatible key", re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}")),
    ("Ark key", re.compile(r"(?<![A-Za-z0-9])ark-[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"(?<![A-Za-z0-9])(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}")),
    ("Slack token", re.compile(r"(?<![A-Za-z0-9])xox[baprs]-[A-Za-z0-9-]{20,}")),
    ("AWS access key", re.compile(r"(?<![A-Z0-9])AKIA[A-Z0-9]{16}(?![A-Z0-9])")),
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
)
ROUTE_PATTERN = re.compile(
    r"@(?P<owner>app|router)\.(?P<method>get|post|put|patch|delete|options|head)"
    r"\(\s*[rubfRUBF]*(?P<quote>['\"])(?P<path>/[^'\"]*)(?P=quote)",
    re.MULTILINE,
)


class GuardFailure(RuntimeError):
    pass


def run(command: Sequence[str], *, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(command), cwd=str(ROOT), text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        check=False,
    )


def repo_files(root: Path = ROOT) -> List[str]:
    proc = run(
        ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        capture=True,
    )
    if proc.returncode:
        raise GuardFailure("无法读取 Git 文件清单。")
    return sorted(item for item in proc.stdout.split("\0") if item)



def private_research_check(files=None, allowed_public_docs=None) -> None:
    research_prefixes=("docs/verification/", "docs/reviews/", "docs/validation/")
    if allowed_public_docs is None:
        allowed_public_docs=set(json.loads((ROOT / ".public-source-docs.json").read_text())["research_notes"])
    files=repo_files() if files is None else files
    forbidden=[name for name in files if name.startswith((".private/","docs/private/")) or
               ((name.startswith(research_prefixes) or fnmatch.fnmatchcase(name,"CASE_*STUDY.md")) and name not in allowed_public_docs)]
    if forbidden:
        raise GuardFailure("内部研究与核验材料不可进入公开源码："+", ".join(forbidden[:10]))
    brand_pattern = '(?<![A-Za-z])(?i:ChatGPT|Claude(?:\\s+Code)?|Gemini|Copilot|Perplexity|OpenCode(?:\\s+Go)?|Codex|DeepSeek|Kimi|GLM|Grok|OpenAI|Manus)(?![A-Za-z])|Cursor|豆包|通义千问|文心一言|腾讯元宝|秘塔|智谱|讯飞星火'
    for name in set(files).intersection(allowed_public_docs):
        path=ROOT / name
        if path.is_file() and re.search(brand_pattern,path.read_text(encoding="utf-8")):
            raise GuardFailure("公开研究说明含有未匿名化产品名称："+name)
    print("公开源码材料边界：通过")


def changed_files(base: str | None = None) -> List[str]:
    commands = []
    if base:
        commands.append(["git", "diff", "--name-only", f"{base}...HEAD"])
    commands.extend([
        ["git", "diff", "--name-only"],
        ["git", "diff", "--cached", "--name-only"],
    ])
    found: set[str] = set()
    for command in commands:
        proc = run(command, capture=True)
        if proc.returncode == 0:
            found.update(line.strip() for line in proc.stdout.splitlines() if line.strip())
    return sorted(found)


def load_registry() -> dict:
    try:
        return json.loads(REGISTRY.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GuardFailure(f"共享能力登记表无法读取：{exc}") from exc


def _test_nodes(path: str) -> set[str]:
    """Check Python test references without importing applications or running tests."""
    module = ast.parse((ROOT / path).read_text(encoding="utf-8"), filename=path)
    nodes = set()
    for item in module.body:
        if isinstance(item, ast.ClassDef):
            prefix, members = item.name + "::", item.body
        else:
            prefix, members = "", [item]
        for member in members:
            if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and member.name.startswith("test_"):
                nodes.add(prefix + member.name)
    return nodes


def _source_symbols(path: str) -> set[str]:
    """Find implementation anchors without importing the app or running Node."""
    text = (ROOT / path).read_text(encoding="utf-8")
    if path.endswith(".js"):
        # A lexical check for identifiers and quoted keys in the frontend source.
        # A quote in a regex (for example an HTML escape pattern) must not
        # open a string spanning the next several hundred lines of source.
        token = re.compile(
            r'//[^\n\r]*|/\*.*?\*/|`(?:\\.|[^`\\])*`|'
            r'(?<=[(=:,])\s*/(?![/*])(?:\\.|[^/\\\r\n])+/[dgimsuy]*|'
            r"""["']([\w$]+)["'](?=\s*[:\]])|"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|([\w$]+)""", re.S)
        return {field or name for field, name in token.findall(text) if field or name}
    if not path.endswith(".py"):
        return set(re.findall(r"\w+", text))

    symbols = set()
    for node in ast.walk(ast.parse(text, filename=path)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbols.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            symbols.add(node.id)
        elif isinstance(node, ast.keyword) and node.arg:
            symbols.add(node.arg)
        else:
            # Only mapping keys count as literal field names.
            keys: Sequence[ast.expr | None]
            if isinstance(node, ast.Dict):
                keys = node.keys
            elif isinstance(node, ast.Subscript):
                keys = [node.slice]
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr in {"get", "pop", "setdefault"}):
                keys = node.args[:1]
            else:
                continue
            symbols.update(key.value for key in keys if isinstance(key, ast.Constant) and isinstance(key.value, str))
    return symbols


def _check_rules(item: dict, ids: set[str], test_nodes: dict, symbols: dict) -> None:
    rules = item.get("rules", [])
    if not isinstance(rules, list):
        raise GuardFailure(f"{item['id']}.rules 必须是数组。")
    for rule in rules:
        key = rule.get("id") if isinstance(rule, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key) or key in ids:
            raise GuardFailure(f"{item['id']} 规则 id 无效或重复：{key!r}")
        ids.add(key)
        for field in ("when", "requirement", "pitfall"):
            if not isinstance(rule.get(field), str) or not rule[field].strip():
                raise GuardFailure(f"{key}.{field} 须为非空说明。")
        for field in ("anchors", "tests"):
            links = rule.get(field)
            if (not isinstance(links, list) or not links or not all(isinstance(v, str) for v in links)
                    or len(set(links)) != len(links)):
                raise GuardFailure(f"{key}.{field} 需要不重复的引用。")
        for anchor in rule["anchors"]:
            path, _, symbol = anchor.partition("#")
            if (path not in item["source"] + item["consumers"] or not symbol.isidentifier()
                    or not (ROOT / path).is_file() or Path(path).suffix not in TEXT_SUFFIXES):
                raise GuardFailure(f"{key} 找不到登记的源码标识：{anchor}")
            if path not in symbols:
                try:
                    symbols[path] = _source_symbols(path)
                except (OSError, SyntaxError, UnicodeError) as exc:
                    raise GuardFailure(f"{key} 无法解析源码 {path}：{exc}") from exc
            if symbol not in symbols[path]:
                raise GuardFailure(f"{key} 找不到登记的源码标识：{anchor}")
        for test in rule["tests"]:
            path, _, node = test.partition("::")
            if path not in item["tests"] or not path.endswith(".py"):
                raise GuardFailure(f"{key} 测试未登记：{test}")
            if path not in test_nodes:
                try:
                    test_nodes[path] = _test_nodes(path)
                except (OSError, SyntaxError, UnicodeError) as exc:
                    raise GuardFailure(f"{key} 无法解析测试 {path}：{exc}") from exc
            if node not in test_nodes[path]:
                raise GuardFailure(f"{key} 找不到测试：{test}")


def registry_check() -> None:
    payload = load_registry()
    capabilities = payload.get("capabilities")
    if payload.get("schema_version") != 1 or not isinstance(capabilities, list):
        raise GuardFailure("共享能力登记表格式无效。")
    ids = set()
    missing = []
    for item in capabilities:
        capability_id = item.get("id")
        if not capability_id or capability_id in ids:
            raise GuardFailure(f"共享能力 id 缺失或重复：{capability_id!r}")
        ids.add(capability_id)
        for key in ("source", "consumers", "tests"):
            if not isinstance(item.get(key), list):
                raise GuardFailure(f"{capability_id}.{key} 必须是数组。")
        for pattern in item["source"] + item["consumers"] + item["tests"]:
            if "*" not in pattern and not (ROOT / pattern).exists():
                missing.append(f"{capability_id}: {pattern}")
    if missing:
        raise GuardFailure("登记表引用不存在：\n  " + "\n  ".join(missing))
    rule_ids: set[str] = set()
    test_nodes: dict[str, set[str]] = {}
    symbols: dict[str, set[str]] = {}
    for item in capabilities:
        _check_rules(item, rule_ids, test_nodes, symbols)
    print(f"共享能力登记表：{len(capabilities)} 项，{len(rule_ids)} 条规则，结构有效")


def _normalize_path(path: str) -> str:
    return Path(str(path).replace("\\", "/")).as_posix()


def matching_capabilities(paths: Iterable[str]) -> List[dict]:
    normalized = {_normalize_path(path) for path in paths}
    if normalized:
        manifest = "frontend/source-bundles.json"
        bundles = json.loads((ROOT / manifest).read_text(encoding="utf-8"))
        for target, sources in bundles.items():
            if manifest in normalized or any(f"frontend/{source}" in normalized for source in sources):
                normalized.add(f"frontend/{target}")
    matches = []
    for item in load_registry()["capabilities"]:
        patterns = item["source"] + item["consumers"] + item.get("tests", [])
        if (any(fnmatch.fnmatch(path, pattern) for path in normalized for pattern in patterns)
                or any(ref in normalized for rule in item.get("rules", [])
                       for ref in rule["anchors"] + rule["tests"])):
            matches.append(item)
    return matches


def _test_command(rules: Iterable[dict]) -> str:
    nodes = dict.fromkeys(test for rule in rules for test in rule["tests"])
    if not nodes:
        raise GuardFailure("没有匹配的规则测试，请核对选择范围。")
    return shlex.join(["python3", "-m", "pytest", "-q", "--", *nodes])


def _print_rule(rule: dict) -> None:
    print(f"    {rule['id']} · {rule['when']}")
    print("      要求：" + rule["requirement"])
    print("      易错点：" + rule["pitfall"])
    print("      代码：" + "、".join(rule["anchors"]))
    print("      回归：" + _test_command([rule]))


def rules_report(terms: Sequence[str], *, tests_only: bool = False) -> None:
    """Look up the small set of reviewed rules independently of the working tree."""
    queries = [_normalize_path(term).casefold() for term in terms]
    found = []
    for item in load_registry()["capabilities"]:
        for rule in item.get("rules", []):
            text = "\n".join([item["id"], rule["id"], rule["when"], rule["requirement"],
                              rule["pitfall"], *rule["anchors"], *rule["tests"]]).casefold()
            if all(query in text for query in queries):
                found.append(rule)
                if not tests_only:
                    print(f"[{item['id']}]")
                    _print_rule(rule)
    if tests_only:
        print(_test_command(found))
    elif not found:
        print("未匹配已登记的规则，请查阅相关实现和测试。")


def impact_report(paths: Sequence[str], *, details: bool = False, tests_only: bool = False) -> None:
    explicit_paths = bool(paths)
    paths = list(paths) or changed_files()
    selected = {_normalize_path(path) for path in paths}
    matches = matching_capabilities(selected)
    linked = {}
    for item in matches:
        linked[item["id"]] = [
            rule for rule in item.get("rules", [])
            if any(ref in selected or re.split(r"#|::", ref, maxsplit=1)[0] in selected
                   for ref in rule["anchors"] + rule["tests"])
        ]
    if tests_only:
        print(_test_command(rule for rules in linked.values() for rule in rules))
        return
    print("指定文件：" if explicit_paths else "已跟踪的变更文件（新文件可手动指定）：")
    if not paths:
        print("  （当前没有已跟踪的修改）")
    for path in paths:
        print(f"  - {path}")
    print("文件关联的共享能力（候选，需根据实际改动判断）：")
    if not matches:
        print("  （未匹配登记项；仍需搜索符号和接口引用）")
    for item in matches:
        print(f"  - {item['id']} [{item['kind']}]")
        rules = linked[item["id"]]
        if details:
            for rule in rules:
                _print_rule(rule)
            print("    消费方：" + ", ".join(item["consumers"]))
            print("    检查：" + ", ".join(item["tests"]))
        elif rules:
            print("    规则（用 rules <id> 查看）：" + "、".join(rule["id"] for rule in rules))
    if matches and not details:
        print("  使用 impact --details 查看候选消费方和检查；按实际改动和风险选择验证。")


def secret_check(root: Path = ROOT) -> None:
    failures = []
    banned_names = (
        "legal_kb.db", "pending_tasks.db", "local_ai_secrets.py",
        "local_ai_prefs.json", "feishu_config.py",
    )
    for relative in repo_files(root):
        path = Path(relative)
        private_env = path.name == ".env" or (path.name.startswith(".env.") and not path.name.endswith(".example"))
        if (private_env or path.name in banned_names or path.match("local_*_config.json")
                or any(part in {"uploads", "article_images", "browser-profile", "browser-profiles"} for part in path.parts)):
            failures.append(f"禁止跟踪的运行数据：{relative}")
            continue
        source = root / relative
        if source.is_symlink() or not source.is_file():
            continue
        try:
            if path.suffix.lower() == ".docx":
                with zipfile.ZipFile(source) as document:
                    for part in ("docProps/core.xml", "docProps/app.xml"):
                        if part not in document.namelist():
                            continue
                        for node in ET.fromstring(document.read(part)):
                            field = node.tag.rsplit("}", 1)[-1]
                            if field in {"creator", "lastModifiedBy", "Company", "Manager"} and (node.text or "").strip():
                                failures.append(f"Word 模板含身份属性：{relative} ({field})")
                continue
            text = source.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        except (OSError, zipfile.BadZipFile, ET.ParseError) as exc:
            raise GuardFailure(f"无法检查文件：{relative}") from exc
        for label, pattern in SECRET_PATTERNS:
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                failures.append(f"疑似 {label}：{relative}:{line}")
    if failures:
        raise GuardFailure("敏感信息检查失败（不会显示密钥内容）：\n  " + "\n  ".join(failures))
    print("敏感信息检查：通过")


def discover_routes() -> List[dict]:
    routes = []
    for path in sorted((ROOT / "backend").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        relative = path.relative_to(ROOT).as_posix()
        for match in ROUTE_PATTERN.finditer(text):
            routes.append({
                "method": match.group("method").upper(),
                "path": match.group("path"),
                "source": relative,
            })
    return sorted(routes, key=lambda item: (item["path"], item["method"], item["source"]))


def api_snapshot(write: bool = False) -> None:
    routes = discover_routes()
    payload = {"schema_version": 1, "routes": routes}
    rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if write:
        API_SNAPSHOT.write_text(rendered, encoding="utf-8")
        print(f"API 契约已更新：{len(routes)} 条路由")
        return
    if not API_SNAPSHOT.exists():
        raise GuardFailure("缺少 API 契约快照；运行 apex_guard.py api-update。")
    if API_SNAPSHOT.read_text(encoding="utf-8") != rendered:
        raise GuardFailure("API 路由契约发生变化；核对调用方后运行 apex_guard.py api-update。")
    print(f"API 契约：{len(routes)} 条路由，无意外变化")


def frontend_bundle_check() -> None:
    frontend = ROOT / "frontend"
    manifest = json.loads((frontend / "source-bundles.json").read_text(encoding="utf-8"))
    comment = "Generated by npm run build:frontend from frontend/source-bundles.json."
    for target, sources in manifest.items():
        body = "".join((frontend / source).read_text(encoding="utf-8") for source in sources)
        header = f"/* {comment} */\n" if target.endswith(".css") else f"// {comment}\n"
        if (frontend / target).read_text(encoding="utf-8") != header + body:
            raise GuardFailure(f"前端文件 {target} 与源文件不一致；运行 npm run build:frontend。")
    print(f"前端源码构建：{len(manifest)} 个入口文件与源文件一致")


def syntax_check() -> None:
    python_files = [str(ROOT / path) for path in repo_files() if path.endswith(".py")]
    proc = run([sys.executable, "-m", "py_compile", *python_files])
    if proc.returncode:
        raise GuardFailure("Python 语法检查失败。")
    js_files = [path for path in repo_files() if path.endswith(".js") and not path.startswith("node_modules/")]
    if js_files:
        node = run(["node", "--version"], capture=True)
        if node.returncode == 0:
            for path in js_files:
                checked = run(["node", "--check", path])
                if checked.returncode:
                    raise GuardFailure(f"JavaScript 语法检查失败：{path}")
        else:
            print("JavaScript 语法检查：跳过（未安装 Node.js）")
    print(f"语法检查：{len(python_files)} 个 Python 文件，{len(js_files)} 个 JavaScript 文件")


def unit_tests(extended: bool) -> None:
    if extended:
        command = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-p", "test_*.py"]
    else:
        command = [
            sys.executable, "-m", "unittest",
            # registry_check already validates unique IDs and referenced paths.
            "tests.test_shared_capabilities.SharedCapabilityRegistryTests.test_shared_capabilities_document_compatibility",
            "tests.test_shared_capabilities.RuleLookupTests",
            "tests.test_source_constraints.SourceInterpreterTests",
            "tests.test_public_source_boundary",
            "tests.test_client_picker_contract",
            "tests.test_database_migrations",
            "tests.test_performance_monitor",
            "tests.test_native_shell_contract",
        ]
    proc = run(command)
    if proc.returncode:
        raise GuardFailure("自动测试失败。")


def guard(level: str) -> None:
    registry_check()
    private_research_check()
    secret_check()
    frontend_bundle_check()
    syntax_check()
    api_snapshot()
    unit_tests(extended=level == "extended")
    impact_report([])
    print(f"APEX {level} 检查：通过")


def main() -> int:
    try:
        check_python()
    except ValueError as exc:
        python = r".venv\Scripts\python.exe" if os.name == "nt" else ".venv/bin/python"
        print(
            f"apex_guard 需要 Python 版本与发布环境一致。{exc}"
            f"请在项目根目录使用 {python} scripts/apex_guard.py 并附上原参数。",
            file=sys.stderr,
        )
        return 2
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("preflight")
    impact = sub.add_parser("impact")
    output = impact.add_mutually_exclusive_group()
    output.add_argument("--details", action="store_true", help="显示候选能力的消费方和检查")
    impact.add_argument("paths", nargs="*", help="文件、path#symbol 或完整 pytest 节点，可指定多项")
    rules = sub.add_parser("rules", help="按业务词、标识、路径或测试查询规则与历史反例")
    rules.add_argument("terms", nargs="*", help="多个关键词须同时命中同一条规则，省略则列出全部")
    for target in (output, rules):
        target.add_argument("--tests-only", action="store_true", help="只输出去重的 pytest 命令，不执行测试")
    secrets = sub.add_parser("secrets")
    secrets.add_argument("--root", type=Path, default=ROOT, help="使用当前规则检查指定的 Git 工作区")
    sub.add_parser("registry")
    sub.add_parser("api-check")
    sub.add_parser("api-update")
    sub.add_parser("fast")
    sub.add_parser("extended")
    args = parser.parse_args()
    try:
        if args.command == "preflight":
            registry_check(); private_research_check(); secret_check(); impact_report([])
        elif args.command == "impact":
            impact_report(args.paths, details=args.details, tests_only=args.tests_only)
        elif args.command == "rules":
            rules_report(args.terms, tests_only=args.tests_only)
        elif args.command == "secrets":
            secret_check(args.root.resolve())
        elif args.command == "registry":
            registry_check()
        elif args.command == "api-check":
            api_snapshot()
        elif args.command == "api-update":
            api_snapshot(write=True)
        else:
            guard(args.command)
    except GuardFailure as exc:
        print(f"失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
