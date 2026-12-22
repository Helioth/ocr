"""Checks of the source code itself (no engine, no dictionary).

- No name is assigned twice at the top of a module: in 1.1.2 a second
  ``_ABBREVIATIONS`` replaced the first one and « etc. » lost its dot.
- The thresholds of the layout are named constants, at the top of
  ``ocr_layout.py``, with the measure behind them: no decimal literal in
  the body of a function.
"""
import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULES = sorted(ROOT.glob("ocr_*.py"))


def top_level_names(tree):
    """Names bound by the statements at the top of a module, in order (the
    branches of a top-level ``if`` or ``try`` included: they are
    alternatives, a name may be bound once in each)."""
    names = []

    def assigned(target):  # « A = … », « A, B = … »; not « os.environ[…] = … »
        if isinstance(target, ast.Name):
            return [target.id]
        if isinstance(target, (ast.Tuple, ast.List)):
            return [name for element in target.elts for name in assigned(element)]
        if isinstance(target, ast.Starred):
            return assigned(target.value)
        return []

    def bound(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return [node.name]
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            return [name for target in targets for name in assigned(target)]
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            # « import urllib.error » and « import urllib.request » bind the same package: one name
            return [alias.asname or alias.name for alias in node.names]
        return []

    for node in tree.body:
        if isinstance(node, (ast.If, ast.Try)):
            branches = [node.body, node.orelse] + ([h.body for h in node.handlers] if isinstance(node, ast.Try) else [])
            seen = set()
            for branch in branches:
                seen.update(n for statement in branch for n in bound(statement))
            names.extend(seen)
        else:
            names.extend(bound(node))
    return names


class SourceTest(unittest.TestCase):
    def test_modules_are_found(self):
        self.assertIn("ocr_layout.py", [m.name for m in MODULES])

    def test_no_name_is_bound_twice_at_the_top_of_a_module(self):
        for module in MODULES:
            names = top_level_names(ast.parse(module.read_text(encoding="utf-8")))
            twice = sorted({n for n in names if names.count(n) > 1})
            self.assertEqual(twice, [], module.name)

    def test_the_test_finds_a_name_bound_twice(self):
        tree = ast.parse("A = {1}\ndef f():\n    return A\nA = {2}\nimport os.path\nimport os.sep\n")
        names = top_level_names(tree)
        self.assertEqual(names.count("A"), 2)

    def test_layout_thresholds_are_named(self):
        tree = ast.parse((ROOT / "ocr_layout.py").read_text(encoding="utf-8"))
        floats = [(node.lineno, node.value) for function in ast.walk(tree)
                  if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
                  for node in ast.walk(function) if isinstance(node, ast.Constant) and type(node.value) is float]
        self.assertEqual(floats, [])


if __name__ == "__main__":
    sys.exit(unittest.main())
