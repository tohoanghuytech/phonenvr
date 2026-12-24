"""Vietnamese texts in the Python files that can reach the screen, as JSON [[where, text, is_html]]. Used by i18n-extract.js.
Skips docstrings and log(...) calls. \\x01 marks a changing part."""
import ast, json, os, re

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
VN = re.compile("[ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ]", re.I)
out = []


def text(n):
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return n.value
    if isinstance(n, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "\x01" for v in n.values)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = text(n.left), text(n.right)
        if a is not None or b is not None:
            return (a if a is not None else "\x01") + (b if b is not None else "\x01")
    return None


def walk(n, where):
    if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "log":
        return
    if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
        return
    s = text(n)
    if s is not None:
        for js in re.findall(r"<script>(.*?)</script>", s, re.S):       # strings inside the login page's script
            out.extend([f"{where}:{n.lineno}", x, False] for x in re.findall(r"'([^'\n]*)'", js) if VN.search(x))
        s = re.sub(r"<(script|style)>.*?</\1>", "", s, flags=re.S)
        if VN.search(s):
            for line in ([s] if "<" in s else s.split("\n")):
                out.append([f"{where}:{n.lineno}", line, "<" in s and ">" in s])
        subs = [v.value for x in ast.walk(n) if isinstance(x, ast.JoinedStr) for v in x.values if isinstance(v, ast.FormattedValue)] if isinstance(n, (ast.JoinedStr, ast.BinOp)) else []
        subs += [x for x in (ast.walk(n) if isinstance(n, ast.BinOp) else []) if isinstance(x, (ast.IfExp, ast.Call))]
        for x in subs:
            walk(x, where)
        return
    for c in ast.iter_child_nodes(n):
        walk(c, where)


for f in ("cctv.py", "worker.py", "livedet.py"):
    walk(ast.parse(open(os.path.join(SRC, f), encoding="utf-8").read()), f)
print(json.dumps(out, ensure_ascii=False))
