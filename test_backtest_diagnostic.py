import ast
import unittest
from pathlib import Path


class BacktestDiagnosticTests(unittest.TestCase):
    def test_backtest_does_not_truncate_coinbase_audit_exception(self):
        source = (Path(__file__).resolve().parents[1] / "app" / "bot.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        function = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "backtest")
        segment = ast.get_source_segment(source, function)
        self.assertNotIn("str(exc)[:500]", segment)
        self.assertIn("diagnostic =", segment)
        self.assertIn("send_report_chunks", segment)


if __name__ == "__main__":
    unittest.main()
