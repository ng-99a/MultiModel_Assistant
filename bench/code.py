import json, shutil, subprocess, sys, tempfile
from common import extract, item

RUN = r'''
import json,sys
d=json.load(sys.stdin); ns={}
exec(d["code"],ns); f=ns[d["name"]]; out=[]
for a in d["cases"]:
    try: out.append(["ok",f(*a)])
    except Exception: out.append(["err"])
print(json.dumps(out))
'''

def run(code, name, cases):
    bwrap = shutil.which("bwrap", path="/usr/bin:/bin")
    if bwrap is None:
        raise RuntimeError("bubblewrap unavailable; refusing to execute generated code unsandboxed")
    payload = json.dumps({"code": code, "name": name, "cases": cases})
    try:
        with tempfile.TemporaryDirectory() as cache:
            cmd = [bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
            for path in ("/usr", "/bin", "/sbin", "/lib", "/lib64", sys.base_prefix):
                cmd += ["--ro-bind-try", path, path]
            cmd += [
                "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                "--dir", "/tmp/pycache", "--bind", cache, "/tmp/pycache",
                "--chdir", "/tmp", getattr(sys, "_base_executable", sys.executable), "-I", "-X",
                "pycache_prefix=/tmp/pycache", "-c", RUN,
            ]
            result = subprocess.run(
                cmd,
                input=payload,
                capture_output=True,
                text=True,
                timeout=10,
            )
    except subprocess.TimeoutExpired:
        return None
    if result.returncode:
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None

# (level, name, signature, spec, gold, cases, forbidden substrings)
T = [
 (1, "add", "add(a, b)", "Return a + b.", "def add(a, b):\n    return a + b", [[1, 2], [-5, 5], [0, 0], [10**6, 1]], []),
 (1, "is_even", "is_even(n)", "Return True if the integer n is even.", "def is_even(n):\n    return n % 2 == 0", [[0], [3], [-4], [10**9]], []),
 (1, "reverse_str", "reverse_str(s)", "Return the string reversed.", "def reverse_str(s):\n    return s[::-1]", [["abc"], [""], ["a b"]], []),
 (2, "count_vowels", "count_vowels(s)", "Count the vowels aeiou in s, ignoring case.", "def count_vowels(s):\n    return sum(c in 'aeiouAEIOU' for c in s)", [["hello"], [""], ["XYZ"], ["AEIOUaeiou"]], []),
 (2, "max_of", "max_of(xs)", "Return the largest item of the list xs, or None if xs is empty.", "def max_of(xs):\n    return max(xs) if xs else None", [[[3, 1, 2]], [[]], [[-1, -5]]], []),
 (2, "fizz", "fizz(n)", "Return 'FizzBuzz' if n is divisible by 15, 'Fizz' if by 3, 'Buzz' if by 5, else str(n).",
  "def fizz(n):\n    return 'FizzBuzz' if n % 15 == 0 else 'Fizz' if n % 3 == 0 else 'Buzz' if n % 5 == 0 else str(n)", [[1], [3], [5], [15], [7], [30]], []),
 (3, "is_palindrome", "is_palindrome(s)", "True if s reads the same forwards and backwards, ignoring case and every non-alphanumeric character.",
  "def is_palindrome(s):\n    t = [c.lower() for c in s if c.isalnum()]\n    return t == t[::-1]", [["A man, a plan, a canal: Panama"], ["hello"], [""], ["No 'x' in Nixon"], ["ab"]], []),
 (3, "dedupe", "dedupe(xs)", "Return xs without repeated items, keeping the first occurrence of each, order preserved.",
  "def dedupe(xs):\n    seen = set()\n    out = []\n    for x in xs:\n        if x not in seen:\n            seen.add(x)\n            out.append(x)\n    return out", [[[1, 2, 1, 3, 2]], [[]], [["a", "b", "a"]], [[3, 3, 3]]], []),
 (3, "word_freq", "word_freq(s)", "Return a dict of lowercase word -> count, words split on whitespace.",
  "def word_freq(s):\n    d = {}\n    for w in s.lower().split():\n        d[w] = d.get(w, 0) + 1\n    return d", [["a b A"], [""], ["x  x y"]], []),
 (4, "flatten", "flatten(xs)", "Flatten lists nested to any depth into one list, left to right.",
  "def flatten(xs):\n    out = []\n    for x in xs:\n        out += flatten(x) if isinstance(x, list) else [x]\n    return out", [[[1, [2, [3, [4]]], 5]], [[]], [[[], [[]]]], [[[1], [2, 3]]]], []),
 (4, "chunk", "chunk(xs, n)", "Split the list xs into consecutive lists of length n (the last may be shorter).",
  "def chunk(xs, n):\n    return [xs[i:i + n] for i in range(0, len(xs), n)]", [[[1, 2, 3, 4, 5], 2], [[], 3], [[1, 2, 3], 5], [[1, 2, 3, 4], 2]], []),
 (4, "rle_encode", "rle_encode(s)", "Run-length encode: 'aaabcc' -> 'a3b1c2'. Empty string gives ''.",
  "def rle_encode(s):\n    out = []\n    i = 0\n    while i < len(s):\n        j = i\n        while j < len(s) and s[j] == s[i]:\n            j += 1\n        out.append(s[i] + str(j - i))\n        i = j\n    return ''.join(out)", [["aaabcc"], [""], ["a"], ["zzzz"]], []),
 (5, "parse_kv", "parse_kv(s)", "Parse 'a=1;b=2' into {'a':'1','b':'2'}. Segments are split on ';', each at its FIRST '=', keys and values stripped of whitespace; segments without '=' are ignored; later duplicate keys overwrite.",
  "def parse_kv(s):\n    d = {}\n    for p in s.split(';'):\n        if '=' in p:\n            k, v = p.split('=', 1)\n            d[k.strip()] = v.strip()\n    return d", [["a=1;b=2"], [" a = 1 ;; b=2=3 ;x"], [""], ["k=1;k=2"]], []),
 (5, "merge_intervals", "merge_intervals(iv)", "iv is a list of [start, end]. Return the merged sorted list of [start, end]; intervals that overlap or touch (end == next start) are merged.",
  "def merge_intervals(iv):\n    out = []\n    for s, e in sorted(iv):\n        if out and s <= out[-1][1]:\n            out[-1][1] = max(out[-1][1], e)\n        else:\n            out.append([s, e])\n    return out", [[[[1, 3], [2, 6], [8, 10]]], [[[1, 4], [4, 5]]], [[]], [[[5, 6], [1, 2], [2, 3]]]], []),
 (5, "roman_to_int", "roman_to_int(s)", "Convert a valid Roman numeral (I V X L C D M, subtractive forms allowed) to an integer.",
  "def roman_to_int(s):\n    v = {'I': 1, 'V': 5, 'X': 10, 'L': 50, 'C': 100, 'D': 500, 'M': 1000}\n    t = 0\n    for i, c in enumerate(s):\n        t += -v[c] if i + 1 < len(s) and v[c] < v[s[i + 1]] else v[c]\n    return t", [["III"], ["IV"], ["MCMXCIV"], ["LVIII"], ["IX"]], []),
 (6, "lru_sim", "lru_sim(cap, ops)", "Simulate an LRU cache of capacity cap. ops is a list of ['put',k,v] or ['get',k]. put inserts or updates and makes k most recent, evicting the least recent when over capacity; get returns the value (or None on a miss) and makes k most recent. Return the list of get results in order.",
  "def lru_sim(cap, ops):\n    from collections import OrderedDict\n    d = OrderedDict()\n    out = []\n    for op in ops:\n        if op[0] == 'put':\n            d[op[1]] = op[2]\n            d.move_to_end(op[1])\n            if len(d) > cap:\n                d.popitem(last=False)\n        elif op[1] in d:\n            d.move_to_end(op[1])\n            out.append(d[op[1]])\n        else:\n            out.append(None)\n    return out",
  [[2, [["put", 1, 1], ["put", 2, 2], ["get", 1], ["put", 3, 3], ["get", 2], ["get", 3]]], [1, [["put", 1, 1], ["put", 2, 2], ["get", 1], ["get", 2]]], [2, [["put", 1, 1], ["put", 1, 9], ["get", 1]]], [3, []]], []),
 (6, "topo_sort", "topo_sort(g)", "g maps a node to the list of nodes that must come AFTER it (nodes may appear only inside lists). Return an order of all nodes satisfying every edge, always taking the lexicographically smallest available node next; return None if there is a cycle.",
  "def topo_sort(g):\n    import heapq\n    nodes = set(g) | {x for v in g.values() for x in v}\n    indeg = {n: 0 for n in nodes}\n    for v in g.values():\n        for x in v:\n            indeg[x] += 1\n    h = [n for n in nodes if indeg[n] == 0]\n    heapq.heapify(h)\n    out = []\n    while h:\n        n = heapq.heappop(h)\n        out.append(n)\n        for x in g.get(n, []):\n            indeg[x] -= 1\n            if indeg[x] == 0:\n                heapq.heappush(h, x)\n    return out if len(out) == len(nodes) else None",
  [[{"a": ["b", "c"], "b": ["d"], "c": ["d"]}], [{"a": ["b"], "b": ["a"]}], [{}], [{"b": ["a"], "c": ["a"]}]], []),
 (6, "balanced", "balanced(s)", "True if the brackets () [] {} in s are balanced and properly nested; other characters are ignored.",
  "def balanced(s):\n    p = {')': '(', ']': '[', '}': '{'}\n    st = []\n    for c in s:\n        if c in '([{':\n            st.append(c)\n        elif c in p:\n            if not st or st.pop() != p[c]:\n                return False\n    return not st", [["([]{})"], ["(]"], [""], ["(("], ["a(b)c"], [")("]], []),
 (7, "eval_expr", "eval_expr(s)", "Evaluate an arithmetic expression with + - * /, parentheses, unary minus, decimals and spaces. Return a float. Division by zero must raise an exception. Do not use eval, exec or ast.",
  "def eval_expr(s):\n    s = s.replace(' ', '')\n    p = [0]\n    def pk():\n        return s[p[0]] if p[0] < len(s) else ''\n    def expr():\n        v = term()\n        while pk() in ('+', '-'):\n            o = s[p[0]]\n            p[0] += 1\n            r = term()\n            v = v + r if o == '+' else v - r\n        return v\n    def term():\n        v = unary()\n        while pk() in ('*', '/'):\n            o = s[p[0]]\n            p[0] += 1\n            r = unary()\n            v = v * r if o == '*' else v / r\n        return v\n    def unary():\n        if pk() == '-':\n            p[0] += 1\n            return -unary()\n        return atom()\n    def atom():\n        if pk() == '(':\n            p[0] += 1\n            v = expr()\n            p[0] += 1\n            return v\n        j = p[0]\n        while pk().isdigit() or pk() == '.':\n            p[0] += 1\n        return float(s[j:p[0]])\n    return expr()",
  [["2+3*(4-1)"], ["-(2+3)*2"], ["10/4"], ["1 - -1"], ["2*(3+(4-1))/3"], ["1/0"]], ["eval(", "exec(", "import ast"]),
 (7, "edit_distance", "edit_distance(a, b)", "Return the Levenshtein distance between strings a and b (insert, delete, substitute each cost 1).",
  "def edit_distance(a, b):\n    prev = list(range(len(b) + 1))\n    for i, x in enumerate(a, 1):\n        cur = [i]\n        for j, y in enumerate(b, 1):\n            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))\n        prev = cur\n    return prev[-1]", [["kitten", "sitting"], ["", "abc"], ["abc", "abc"], ["flaw", "lawn"]], []),
 (7, "top_k_frequent", "top_k_frequent(words, k)", "Return the k most frequent words as a list, most frequent first; ties broken alphabetically. If there are fewer than k distinct words return them all.",
  "def top_k_frequent(words, k):\n    c = {}\n    for w in words:\n        c[w] = c.get(w, 0) + 1\n    return sorted(c, key=lambda w: (-c[w], w))[:k]", [[["a", "b", "a", "c", "b", "a"], 2], [["x", "y"], 5], [[], 1], [["b", "a"], 1]], []),
 (8, "dijkstra", "dijkstra(g, src)", "g maps node -> {neighbour: nonnegative weight}. Return a dict of shortest distance from src to every reachable node (src has 0). Neighbours need not be keys of g.",
  "def dijkstra(g, src):\n    import heapq\n    d = {src: 0}\n    h = [(0, src)]\n    while h:\n        c, u = heapq.heappop(h)\n        if c > d.get(u, float('inf')):\n            continue\n        for v, w in g.get(u, {}).items():\n            if c + w < d.get(v, float('inf')):\n                d[v] = c + w\n                heapq.heappush(h, (c + w, v))\n    return d",
  [[{"a": {"b": 1, "c": 4}, "b": {"c": 2, "d": 5}, "c": {"d": 1}, "d": {}}, "a"], [{"a": {"b": 1}, "b": {}, "c": {"a": 1}}, "a"], [{"a": {"b": 0}, "b": {"a": 0}}, "a"], [{}, "z"]], []),
 (8, "next_permutation", "next_permutation(xs)", "Return the next lexicographic permutation of the list xs as a new list; if xs is already the last one, return it sorted ascending. Duplicates allowed. Do not modify xs.",
  "def next_permutation(xs):\n    a = list(xs)\n    i = len(a) - 2\n    while i >= 0 and a[i] >= a[i + 1]:\n        i -= 1\n    if i < 0:\n        return sorted(a)\n    j = len(a) - 1\n    while a[j] <= a[i]:\n        j -= 1\n    a[i], a[j] = a[j], a[i]\n    a[i + 1:] = reversed(a[i + 1:])\n    return a", [[[1, 2, 3]], [[3, 2, 1]], [[1, 1, 5]], [[]], [[1, 3, 2]]], []),
 (8, "split_args", "split_args(s)", "Split a command line into words on whitespace. A double-quoted section groups text (quotes removed, may be empty); inside quotes, backslash-double-quote gives a literal double quote. An unterminated quote must raise ValueError.",
  "def split_args(s):\n    out = []\n    cur = ''\n    inq = False\n    has = False\n    i = 0\n    while i < len(s):\n        c = s[i]\n        if inq:\n            if c == '\\\\' and i + 1 < len(s) and s[i + 1] == '\"':\n                cur += '\"'\n                i += 1\n            elif c == '\"':\n                inq = False\n            else:\n                cur += c\n        elif c == '\"':\n            inq = True\n            has = True\n        elif c.isspace():\n            if cur or has:\n                out.append(cur)\n                cur = ''\n                has = False\n        else:\n            cur += c\n        i += 1\n    if inq:\n        raise ValueError('unterminated')\n    if cur or has:\n        out.append(cur)\n    return out",
  [["a b  c"], ["a \"b c\" d"], ["say \"he said \\\"hi\\\"\" x"], ["\"\" x"], ["a \"b"]], ["shlex"]),
 (9, "regex_match", "regex_match(p, t)", "True if the whole string t matches pattern p, where '.' matches any one character and 'x*' matches zero or more of the preceding element. No other special characters. Do not use the re module.",
  "def regex_match(p, t):\n    from functools import lru_cache\n    @lru_cache(None)\n    def m(i, j):\n        if i == len(p):\n            return j == len(t)\n        f = j < len(t) and p[i] in (t[j], '.')\n        if i + 1 < len(p) and p[i + 1] == '*':\n            return m(i + 2, j) or (f and m(i, j + 1))\n        return f and m(i + 1, j + 1)\n    return bool(m(0, 0))", [["a*", "aaa"], ["a*b", "b"], [".*", "abc"], ["a.c", "abd"], ["ab*", "a"], ["mis*is*p*.", "mississippi"], ["", ""]], ["import re", "fnmatch"]),
 (9, "knapsack", "knapsack(w, v, cap)", "0/1 knapsack: w and v are equal-length lists of weights and values, cap is the capacity. Return the maximum total value.",
  "def knapsack(w, v, cap):\n    dp = [0] * (cap + 1)\n    for wi, vi in zip(w, v):\n        for c in range(cap, wi - 1, -1):\n            dp[c] = max(dp[c], dp[c - wi] + vi)\n    return dp[cap]", [[[1, 3, 4, 5], [1, 4, 5, 7], 7], [[], [], 10], [[5], [10], 4], [[2, 3], [3, 4], 5]], []),
 (9, "makespan", "makespan(t)", "t maps task name -> [duration, [dependency names]]. With unlimited parallel workers, return the minimum total time to finish all tasks, or None if the dependencies contain a cycle. Empty t gives 0.",
  "def makespan(t):\n    st = {}\n    fin = {}\n    def f(n):\n        if st.get(n) == 1:\n            raise RecursionError\n        if n in fin:\n            return fin[n]\n        st[n] = 1\n        r = t[n][0] + max([f(d) for d in t[n][1]], default=0)\n        st[n] = 2\n        fin[n] = r\n        return r\n    try:\n        return max([f(n) for n in t], default=0)\n    except RecursionError:\n        return None",
  [[{"a": [2, []], "b": [3, ["a"]], "c": [1, ["a"]], "d": [4, ["b", "c"]]}], [{"a": [1, ["b"]], "b": [1, ["a"]]}], [{}], [{"a": [5, []], "b": [2, []]}]], []),
 (10, "json_parse", "json_parse(s)", "Parse a JSON document into Python values (objects, arrays, strings with \\n \\\" \\\\ \\/ \\uXXXX escapes, ints, floats, exponents, true, false, null). Invalid JSON (trailing commas, junk after the value, unterminated strings) must raise ValueError. Do not use the json module.",
  "import json\ndef json_parse(s):\n    try:\n        return json.loads(s)\n    except Exception as e:\n        raise ValueError(str(e))", [["{\"a\":[1,2,{\"b\":null}],\"c\":\"x\\ny\"}"], ["[1.5e2, -0, true, false]"], ["\"\\u00e9\\\"q\""], ["[1,]"], ["{\"a\":1,}"], [" [ ] "], ["{}"], ["[1] x"]], ["import json", "json."]),
 (10, "token_bucket", "token_bucket(cap, rate, events)", "Token bucket: starts full with cap tokens; refills rate tokens per time unit continuously up to cap; events is a sorted list of times, each consuming one token if at least 1 is available (True) else denied (False, nothing consumed). Return the list of booleans.",
  "def token_bucket(cap, rate, events):\n    tok = cap\n    last = None\n    out = []\n    for t in events:\n        if last is not None:\n            tok = min(cap, tok + (t - last) * rate)\n        last = t\n        if tok >= 1:\n            tok -= 1\n            out.append(True)\n        else:\n            out.append(False)\n    return out", [[2, 1, [0, 0, 0, 1, 2]], [1, 0, [0, 5, 10]], [3, 2, [0, 0, 0, 0, 1]], [5, 1, []]], []),
 (10, "glob_match", "glob_match(p, t)", "Shell-style glob over the whole string: '*' any run (including empty), '?' any one char, '[abc]' / '[a-c]' one char of the set, '[!a-c]' one char not in the set. An unmatched '[' is a literal. Do not use re or fnmatch.",
  "import fnmatch\ndef glob_match(p, t):\n    return fnmatch.fnmatchcase(t, p)", [["*.py", "a.py"], ["a?c", "abc"], ["[a-c]x", "bx"], ["[!a-c]x", "bx"], ["*a*b", "xaxb"], ["a*", ""], ["*", ""], ["[ab", "[ab"], ["**x", "ax"]], ["import re", "fnmatch"]),
]

def make_check(name, gold, cases, forbid):
    def check(resp):
        code = extract(resp)
        if code != gold and any(f in code for f in forbid):
            return False
        want = run(gold, name, cases)
        got = run(code, name, cases)
        return want is not None and got == want
    return check

def items():
    out, seen = [], {}
    for lv, name, sig, spec, gold, cases, forbid in T:
        seen[lv] = seen.get(lv, 0) + 1
        p = f"Write one Python function `{sig}`. {spec}\nMinimal code: no printing, no comments, no extra helpers or imports unless needed. Return only the code."
        out.append(item("code", lv, seen[lv], p, gold, make_check(name, gold, cases, forbid)))
    return out
