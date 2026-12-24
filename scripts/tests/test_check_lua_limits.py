import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from scripts.check_lua_limits import analyze_source, main


def locals_source(count):
    return "\n".join(f"local value_{index}" for index in range(count))


def free_names_source(count):
    names = ", ".join(f"free_{index}" for index in range(count))
    return f"local function sample() return {names} end"


class LuaLimitTests(unittest.TestCase):
    def run_checker(self, source):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.lua"
            path.write_text(source, encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                status = main([str(path), "--no-compile"])
            return status, output.getvalue()

    def test_exact_top_level_local_count_and_nested_block_exclusion(self):
        count, _ = analyze_source(locals_source(200) + "\ndo local nested end")
        self.assertEqual(count, 200)
        count, _ = analyze_source(locals_source(201))
        self.assertEqual(count, 201)

    def test_multiple_names_in_one_local_declaration(self):
        count, _ = analyze_source("local alpha, beta, gamma = 1, 2, 3")
        self.assertEqual(count, 3)

    def test_free_name_count_boundary(self):
        _, maximum = analyze_source(free_names_source(59))
        self.assertEqual(maximum.upvalues, 59)
        _, maximum = analyze_source(free_names_source(60))
        self.assertEqual(maximum.upvalues, 60)

    def test_cli_local_limit_passes_at_200_and_fails_at_201(self):
        status, _ = self.run_checker(locals_source(200))
        self.assertEqual(status, 0)
        status, output = self.run_checker(locals_source(201))
        self.assertEqual(status, 1)
        self.assertIn("top-level locals 201 exceed limit 200", output)

    def test_cli_upvalue_limit_passes_at_59_and_fails_at_60(self):
        status, output = self.run_checker(free_names_source(59))
        self.assertEqual(status, 0)
        self.assertIn("warning:", output)
        status, output = self.run_checker(free_names_source(60))
        self.assertEqual(status, 1)
        self.assertIn("limit is 60", output)

    def test_nested_function_uses_its_own_locals(self):
        source = """
        local outer = 1
        local function parent()
            local inner = 2
            local function child(arg)
                local own = arg
                return outer, inner, own
            end
            return child()
        end
        """
        _, maximum = analyze_source(source)
        self.assertEqual(maximum.name, "child")
        self.assertEqual(maximum.upvalues, 2)

    def test_method_has_implicit_self(self):
        _, maximum = analyze_source("function object:method() return self.value end")
        self.assertEqual(maximum.name, "object:method")
        self.assertEqual(maximum.upvalues, 0)  # self is implicit, and is not an upvalue

    def test_field_and_method_names_are_not_free_variables(self):
        _, maximum = analyze_source(
            "local function sample() return obj.field, obj:method() end"
        )
        self.assertEqual(maximum.upvalues, 1)

    def test_real_mod_lua_budgets(self):
        root = Path(__file__).resolve().parents[2]
        paths = (
            root / "plugins" / "server" / "KunetskaEvents" / "main.lua",
            root / "plugins" / "client" / "KunetskaEvents" / "lua" / "ge"
            / "extensions" / "kunetskaEvents.lua",
            root / "plugins" / "client" / "KunetskaEvents" / "scripts"
            / "KunetskaEvents" / "modScript.lua",
        )
        for path in paths:
            count, maximum = analyze_source(path.read_text(encoding="utf-8"))
            self.assertLessEqual(count, 100, f"{path.name}: top-level locals {count} > 100")
            self.assertLessEqual(
                maximum.upvalues, 30,
                f"{path.name}: {maximum.name} has {maximum.upvalues} upvalues > 30",
            )


if __name__ == "__main__":
    unittest.main()
