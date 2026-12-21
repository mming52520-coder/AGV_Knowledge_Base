"""Read tracked text blobs only. Endpoint analysis never imports the scanned code."""
import ast
import re
from pathlib import PurePosixPath as Path
from xml.etree import ElementTree as ET

from common import git, ros_name, sha

CODE = {".cpp", ".cc", ".cxx", ".h", ".hpp", ".py"}
FORMATS = CODE | {".yaml", ".yml", ".launch", ".msg", ".srv"}
TEST_DIRS = {"test", "tests", "testing", "rostest", "unittest"}
SKIP = {"build", "devel", "install", "log", "logs", ".ros", ".vscode", ".idea",
        "__pycache__", "bags", "raw", "trajectories", "build_isolated", "devel_isolated"}


def read_tree(repo, ref, prefix):
    commit = git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    tree = git(repo, "rev-parse", commit + "^{tree}").decode().strip()
    files, texts = {}, {}
    for item in git(repo, "ls-tree", "-rz", tree).split(b"\0"):
        if not item:
            continue
        info, raw = item.split(b"\t", 1)
        mode, kind, oid = info.decode().split()
        path = raw.decode()
        p = Path(path)
        test = bool(TEST_DIRS.intersection(p.parts)) or p.name.startswith("test_")
        third = p.is_relative_to(prefix) or p.is_relative_to("src/behaviortree_cpp_v3")
        entry = files[path] = dict(path=path, blob=oid, third_party=third, test=test)
        if kind != "blob" or mode == "120000" or SKIP.intersection(p.parts):
            reason = "non_source"
        elif third and p.name != "package.xml":
            reason = "third_party"
        elif test:
            reason = "tests"
        elif p.name in {"package.xml", "CMakeLists.txt"} or p.suffix in FORMATS:
            reason = "third_party_metadata" if third else "source"
        else:
            reason = "out_of_scope"
        entry["group"] = reason
        entry["included"] = reason in ("source", "third_party_metadata")
        if entry["included"]:
            data = git(repo, "cat-file", "blob", oid)
            entry["sha256"] = sha(data)
            texts[path] = data.decode("utf-8-sig")
    return commit, tree, files, texts


def package_info(text):
    xml = ET.fromstring(text)
    deps = {el.text.strip() for el in xml if el.tag in ("depend", "run_depend", "exec_depend")}
    return xml.findtext("name").strip(), sorted(deps)


def targets(cmake):
    for name, args in re.findall(r"add_executable\s*\(\s*(\S+)\s+([^)]+)\)",
                                 re.sub(r"(?m)#.*", "", cmake), re.I):
        for src in args.split():
            if src.endswith((".cpp", ".cc", ".cxx")):
                yield src, name


def fields(text):
    result = []
    for line in text.splitlines():
        line = " ".join(line.split("#", 1)[0].split())
        if line:
            result.append(re.sub(r"\s*=\s*", "=", line))
    return result


def launch(text):
    root = ET.fromstring(text)
    refs, nodes, defaults = set(), [], {}
    for arg in root.findall("arg"):
        if arg.get("default") in ("true", "false", "mock"):
            defaults[arg.get("name")] = arg.get("default")

    def walk(el, guards):
        guards = list(guards)
        for attr in ("if", "unless"):
            if el.get(attr):
                match = re.fullmatch(r"\$\(arg (\w+)\)", el.get(attr))
                guards.append((attr + " " + match[1]) if match else attr + " expression")
        for val in el.attrib.values():
            refs.update(re.findall(r"\$\(find\s+([\w-]+)\s*\)", val))
        if el.get("pkg"):
            refs.add(el.get("pkg"))
        if el.tag == "node":
            params = {e.get("name"): e.get("value") for e in el.findall("param")
                      if e.get("name", "").endswith("service") and ros_name(e.get("value"))}
            nodes.append((el.get("pkg"), el.get("type"), guards, params))
        for child in el:
            walk(child, guards)
    walk(root, [])
    return refs, nodes, defaults


def cpp_calls(text):
    # Preserve line offsets without treating sample calls in comments as evidence.
    code = re.sub(r'//[^\n]*|/\*.*?\*/', lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
    variables = {}
    for pattern in (r'\b(\w+)\s*=\s*\w+\.resolveName\("([\w/]+)"\)',r'\b(\w+)\s*=\s*(?:\w+\s*\?\s*"[^"]+"\s*:\s*)?(?:std::string\()?"([\w/]+)"',
                    r'\bparam(?:<std::string>)?\s*\(\s*"[^"]+"\s*,\s*(\w+)\s*,\s*(?:std::string\()?"([\w/]+)"',
                    r'\b(\w+)\s*=\s*\w+\.param(?:<std::string>)?\s*\(\s*"[^"]+"\s*,\s*"([\w/]+)"'):
        for match in re.finditer(pattern, code):
            variables.setdefault(match[1], []).append((match.start(), match[2]))
    callbacks = dict(re.findall(r"\b(\w+)\s*\(\s*(?:const\s+)?(\w+::\w+)(?=::(?:ConstPtr|Request)|ConstPtr\b)", code))
    predicates = {"advertise": "publishes", "subscribe": "subscribes",
                  "advertiseService": "provides_services", "serviceClient": "calls_services"}
    predicates["subscribeRecovery"] = "subscribes"
    call = r'(?:(?:\.|->)\s*|(?=subscribeRecovery))(advertiseService|serviceClient|advertise|subscribeRecovery|subscribe)\s*(?:<([\w:]+)>)?\s*\(\s*((?:\w+\.param<std::string>\(\s*"[^"]+",\s*"[\w/]+"\))|[^,;]+)'
    for m in re.finditer(call, code):
        op, typ, arg = m.groups()
        expr = arg.split(":")[-1].strip() if "?" in arg else arg.strip()
        literal = re.fullmatch(r'(?:std::string\()?"([\w/]+)"\)?', expr)
        inline = re.search(r'param<std::string>\(\s*"[^"]+",\s*"([\w/]+)"', expr)
        choices = sorted(variables.get(expr.rstrip(") "), []))
        prior = [val for pos, val in choices if pos < m.start()]
        name = literal[1] if literal else inline[1] if inline else None
        if not name and choices:
            name = prior[-1] if prior else choices[0][1]
        if not typ:
            cb = re.match(r",\s*(?:\d+\s*,\s*)?&?(?:\w+::)?(\w+)", code[m.end():])
            typ = callbacks.get(cb[1], "") if cb else ""
        yield predicates[op], ros_name(name), typ.replace("::", "/").removesuffix("ConstPtr"), code.count("\n", 0, m.start()) + 1


def python_calls(text):
    tree = ast.parse(text)
    predicates = {"Publisher": "publishes", "Subscriber": "subscribes", "Service": "provides_services",
                  "ServiceProxy": "calls_services", "_subscribe": "subscribes"}
    types, variables = {}, {}

    def resolve(arg):
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return ros_name(arg.value)
        if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name) and arg.func.id == "str" and arg.args:
            return resolve(arg.args[0])
        if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute):
            if arg.func.attr in ("get_param", "_param_topic", "get") and len(arg.args) > 1:
                return resolve(arg.args[1])
        return variables.get(ast.unparse(arg))

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.endswith((".msg", ".srv")):
            for alias in node.names:
                types[alias.asname or alias.name] = node.module.split(".")[0] + "/" + alias.name
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            name = resolve(node.value)
            if name:
                variables[ast.unparse(node.targets[0])] = name
    for node in ast.walk(tree):
        if isinstance(node, ast.For) and isinstance(node.iter, (ast.Tuple, ast.List)):
            if any(isinstance(n, ast.Attribute) and n.attr == "_subscribe" for n in ast.walk(node)):
                for row in node.iter.elts:
                    if isinstance(row, ast.Tuple) and len(row.elts) == 3:
                        yield "subscribes", resolve(row.elts[1]), types.get(ast.unparse(row.elts[2]), ""), row.lineno
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        op = predicates.get(node.func.attr)
        if op and len(node.args) >= 2:
            typ = types.get(ast.unparse(node.args[1]), "")
            yield op, resolve(node.args[0]), typ, node.lineno
