"""Eval cases. Each is a small, self-contained coding task with a hidden check that does not depend on what the
agents say: the check command's exit code is the only thing that decides pass or fail.

``files`` seed the project, ``verify`` is the command the agents are told about, ``check`` is the hidden judge
(it may be stricter than ``verify``). ``solution`` is a reference answer used only by the offline mock run that
tests the harness itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Case:
    id: str
    title: str
    description: str
    files: dict[str, str]
    verify: str
    check: str
    solution: dict[str, str]
    research: str = ""
    tags: list[str] = field(default_factory=list)


PY = "python3 -m unittest -q"

CASES: list[Case] = [
    Case(
        id="fizzbuzz",
        title="Implement fizzbuzz",
        description="Create `fizz.py` with `fizzbuzz(n)` returning the classic string for an integer n "
                    "('Fizz', 'Buzz', 'FizzBuzz', or str(n)). A test file `test_fizz.py` already exists.",
        files={"test_fizz.py": "import unittest\nfrom fizz import fizzbuzz\n\nclass T(unittest.TestCase):\n"
                               "    def test_all(self):\n        self.assertEqual([fizzbuzz(i) for i in (1,3,5,15,7)], ['1','Fizz','Buzz','FizzBuzz','7'])\n"},
        verify=PY, check=PY,
        solution={"fizz.py": "def fizzbuzz(n):\n    if n % 15 == 0:\n        return 'FizzBuzz'\n    if n % 3 == 0:\n        return 'Fizz'\n    if n % 5 == 0:\n        return 'Buzz'\n    return str(n)\n"},
        tags=["easy", "create"],
    ),
    Case(
        id="fix-bug",
        title="Fix the failing test",
        description="`test_stats.py` fails. Fix the bug in `stats.py` (not the test). The median of an even-length list is the "
                    "mean of the two middle values.",
        files={
            "stats.py": "def median(xs):\n    xs = sorted(xs)\n    return xs[len(xs) // 2]\n",
            "test_stats.py": "import unittest\nfrom stats import median\n\nclass T(unittest.TestCase):\n"
                             "    def test_odd(self):\n        self.assertEqual(median([3, 1, 2]), 2)\n"
                             "    def test_even(self):\n        self.assertEqual(median([4, 1, 3, 2]), 2.5)\n"},
        verify=PY, check=PY,
        solution={"stats.py": "def median(xs):\n    xs = sorted(xs)\n    n = len(xs)\n    m = n // 2\n    return xs[m] if n % 2 else (xs[m - 1] + xs[m]) / 2\n"},
        tags=["easy", "debug"],
    ),
    Case(
        id="rename-across-files",
        title="Rename a function everywhere",
        description="Rename `calc_total` to `compute_total` in every file of the project (definition, imports and calls, "
                    "including tests). Nothing may still mention `calc_total`.",
        files={
            "billing.py": "def calc_total(items):\n    return sum(i['price'] * i['qty'] for i in items)\n",
            "report.py": "from billing import calc_total\n\ndef report(items):\n    return f'Total: {calc_total(items)}'\n",
            "test_billing.py": "import unittest\nfrom billing import calc_total\nfrom report import report\n\nclass T(unittest.TestCase):\n"
                               "    def test_it(self):\n        items = [{'price': 2, 'qty': 3}]\n"
                               "        self.assertEqual(calc_total(items), 6)\n        self.assertEqual(report(items), 'Total: 6')\n"},
        verify=PY, check="! grep -rq calc_total --include=*.py . && python3 -m unittest -q",
        solution={
            "billing.py": "def compute_total(items):\n    return sum(i['price'] * i['qty'] for i in items)\n",
            "report.py": "from billing import compute_total\n\ndef report(items):\n    return f'Total: {compute_total(items)}'\n",
            "test_billing.py": "import unittest\nfrom billing import compute_total\nfrom report import report\n\nclass T(unittest.TestCase):\n"
                               "    def test_it(self):\n        items = [{'price': 2, 'qty': 3}]\n"
                               "        self.assertEqual(compute_total(items), 6)\n        self.assertEqual(report(items), 'Total: 6')\n"},
        tags=["medium", "refactor"],
    ),
    Case(
        id="use-the-docs",
        title="Implement a client from the docs",
        description="Implement `client.py` with `build_request(user_id)` returning a dict as specified in `docs/api.md`. "
                    "Tests are in `test_client.py`.",
        research="What does docs/api.md say about the URL, headers and body of the request?",
        files={
            "docs/api.md": "# Widget API\n\nSend `GET {base}/v3/widgets/{id}/status` with header `X-Api-Version: 2024-06` "
                           "and `Accept: application/json`. Base URL is `https://api.example.test`. No body.\n",
            "test_client.py": "import unittest\nfrom client import build_request\n\nclass T(unittest.TestCase):\n"
                              "    def test_it(self):\n        r = build_request(42)\n"
                              "        self.assertEqual(r['method'], 'GET')\n"
                              "        self.assertEqual(r['url'], 'https://api.example.test/v3/widgets/42/status')\n"
                              "        self.assertEqual(r['headers'], {'X-Api-Version': '2024-06', 'Accept': 'application/json'})\n"
                              "        self.assertIsNone(r.get('body'))\n"},
        verify=PY, check=PY,
        solution={"client.py": "def build_request(user_id):\n    return {'method': 'GET', 'url': f'https://api.example.test/v3/widgets/{user_id}/status',\n"
                               "            'headers': {'X-Api-Version': '2024-06', 'Accept': 'application/json'}, 'body': None}\n"},
        tags=["medium", "research"],
    ),
    Case(
        id="lru-cache",
        title="Implement an LRU cache",
        description="Create `lru.py` with class `LRU(capacity)` with `get(key)` (returns None when missing and marks the key "
                    "recently used) and `put(key, value)` (evicts the least recently used entry when over capacity). "
                    "O(1) operations. Tests are in `test_lru.py`.",
        files={"test_lru.py": "import unittest\nfrom lru import LRU\n\nclass T(unittest.TestCase):\n"
                              "    def test_evicts_oldest(self):\n        c = LRU(2)\n        c.put('a', 1); c.put('b', 2); c.put('c', 3)\n"
                              "        self.assertIsNone(c.get('a')); self.assertEqual(c.get('b'), 2)\n"
                              "    def test_get_refreshes(self):\n        c = LRU(2)\n        c.put('a', 1); c.put('b', 2)\n"
                              "        c.get('a'); c.put('c', 3)\n        self.assertEqual(c.get('a'), 1); self.assertIsNone(c.get('b'))\n"
                              "    def test_update(self):\n        c = LRU(1)\n        c.put('a', 1); c.put('a', 2)\n        self.assertEqual(c.get('a'), 2)\n"},
        verify=PY, check=PY,
        solution={"lru.py": "from collections import OrderedDict\n\nclass LRU:\n    def __init__(self, capacity):\n        self.cap = capacity\n        self.d = OrderedDict()\n\n"
                            "    def get(self, key):\n        if key not in self.d:\n            return None\n        self.d.move_to_end(key)\n        return self.d[key]\n\n"
                            "    def put(self, key, value):\n        self.d[key] = value\n        self.d.move_to_end(key)\n        if len(self.d) > self.cap:\n            self.d.popitem(last=False)\n"},
        tags=["medium", "create"],
    ),
]
