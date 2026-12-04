from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from desktop_provision.app import AppRecipe


class AppRecipeTests(unittest.TestCase):
    def test_reads_recipe_and_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.toml").write_text(
                'id = "demo-desktop"\nname = "Demo"\nlicense = "AGPL-3.0"\n'
                'gpu_models = ["RTX A4000"]\ninstall = "install.sh"\n'
                'launch = "launch.sh"\nready = "ready.sh"\n',
                encoding="utf-8",
            )
            for name in ("install.sh", "launch.sh", "ready.sh"):
                (root / name).write_text("#!/bin/sh\n", encoding="utf-8")
            recipe = AppRecipe.from_directory(root)
            self.assertEqual(recipe.id, "demo-desktop")
            self.assertEqual(recipe.gpu_models, ("RTX A4000",))
            self.assertEqual(recipe.script_path("ready.sh"), "/opt/gpu-lease/app/ready.sh")
            merged = recipe.with_env({"A": "1", "B": None})
            self.assertEqual(merged.env, {"A": "1"})

    def test_missing_script_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.toml").write_text(
                'id = "demo"\nname = "Demo"\nlicense = "AGPL-3.0"\n'
                'install = "install.sh"\nlaunch = "missing.sh"\n',
                encoding="utf-8",
            )
            (root / "install.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                AppRecipe.from_directory(root)


if __name__ == "__main__":
    unittest.main()
