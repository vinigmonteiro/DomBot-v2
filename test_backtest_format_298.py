import ast
import unittest
from pathlib import Path


class BacktestFormat298Tests(unittest.TestCase):
    def test_backtest_uses_real_line_breaks_and_structured_sections(self):
        source = (Path(__file__).resolve().parents[1] / "app" / "bot.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        function = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "backtest")
        segment = ast.get_source_segment(source, function)
        self.assertIn('"\\n".join(lines)', segment)
        self.assertIn("INTEGRIDADE HISTÓRICA", segment)
        self.assertIn("DIAGNÓSTICO DAS ENTRADAS", segment)
        self.assertIn("send_report_chunks", segment)
        self.assertNotIn('"\\\\n".join(lines)', segment)


if __name__ == "__main__":
    unittest.main()
