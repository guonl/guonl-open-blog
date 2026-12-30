"""Literal, structural and sparse vector search. Python 3.10+ and grep."""
import ast
from collections import Counter
from math import log, sqrt
import re
import subprocess

# One top-level function per file. Each question has a single target file.
DOCS = {
    "archive.py": 'def shipping(cents):\n    """历史版本"""\n    return 800',
    "banner.py": 'def banner():\n    return "满99元减10元"',
    "cart.py": 'def cart(items):\n    return sum(items)  # shipping calculated later',
    "checkout.py": '''from delivery import shipping as fee
def checkout(cents):
    """订单结算"""
    return cents + fee(cents)''',
    "delivery.py": '''def shipping(cents):
    """普通配送运费，满99元包邮"""
    return 0 if cents > 9900 else 800''',
    "refund.py": 'def refund():\n    """退货运费由谁承担"""\n    return 0',
}
CASES = [
    ("shipping", "definition", "delivery.py"),
    ("shipping", "caller", "checkout.py"),
    ("满99元还收运费", "text", "delivery.py"),
    ("邮资怎么算", "text", "delivery.py"),
]


def literal(q):
    hits = []
    for path, text in DOCS.items():
        r = subprocess.run(["grep", "-F", "-q", "-e", q], input=text+"\n", text=True)
        if r.returncode == 0:
            hits.append(path)
        elif r.returncode != 1:
            raise RuntimeError(f"grep exited with {r.returncode}")
    return hits


def structural(q, kind):
    hits = []
    for path, text in DOCS.items():
        tree = ast.parse(text)
        names = {a.asname or a.name: a.name for n in tree.body
                 if isinstance(n, ast.ImportFrom) for a in n.names}
        for n in ast.walk(tree):
            if kind == "definition" and isinstance(n, ast.FunctionDef) and n.name == q:
                hits.append(path)
            if kind == "caller" and isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                if names.get(n.func.id, n.func.id) == q:
                    hits.append(path)
    return sorted(set(hits))


def terms(text):
    for word in re.findall(r"[a-zA-Z_]+|[0-9]+|[一-鿿]+", text.lower()):
        if "一" <= word[0] <= "鿿":
            yield from (word[i:i+2] for i in range(len(word)-1))
        else:
            yield word


def vector(q, docs):
    df = Counter(t for text in docs.values() for t in set(terms(text)))

    def unit(text):
        weights = {t: n * (1 + log((len(docs)+1)/(df[t]+1)))
                   for t, n in Counter(terms(text)).items() if t in df}
        norm = sqrt(sum(w*w for w in weights.values()))
        return {t: w/norm for t, w in weights.items()}

    query = unit(q)
    scores = []
    for path, text in docs.items():
        d = unit(text)
        score = sum(v*d.get(t, 0) for t, v in query.items())
        if score > 0:
            scores.append((-score, path))
    return [(p, round(-s, 3)) for s, p in sorted(scores)]


if __name__ == "__main__":
    for q, kind, target in CASES:
        print(kind, q)
        ranked = vector(q, DOCS)
        for label, paths in [("grep", literal(q)), ("ast", structural(q, kind)),
                             ("tfidf", [p for p, _ in ranked])]:
            top = paths[:3]
            rank = top.index(target)+1 if target in top else "-"
            print(f"  {label:6} {rank}", ranked[:3] if label == "tfidf" else top)
    stripped = {p: re.sub('""".*?"""', '', s) for p, s in DOCS.items()}
    print("no docstrings:", vector(CASES[2][0], stripped))
    print("rewrite:", vector("运费", DOCS))
    print("scoped:", vector("普通配送运费", DOCS))
    print("narrow grep:", literal("def shipping("))
