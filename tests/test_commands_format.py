import ast
import unittest
from pathlib import Path


class CommandsFormattingTests(unittest.TestCase):
    def test_commands_source_uses_real_line_breaks_and_readable_spacing(self):
        source = (Path(__file__).resolve().parents[1] / "app" / "bot.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        function = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "comandos")
        segment = ast.get_source_segment(source, function)
        self.assertIn('"\\n".join(text)', segment)
        self.assertIn('f"{command}\\n{description}\\n"', segment)
        self.assertNotIn('"\\\\n".join(text)', segment)
        self.assertIn("━━━━━━━━━━━━━━━━━━━━", segment)


if __name__ == "__main__":
    unittest.main()
