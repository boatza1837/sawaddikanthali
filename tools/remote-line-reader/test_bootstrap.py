import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import bootstrap

class BootstrapTests(unittest.TestCase):
    def test_python312_uses_offline_wheels_and_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "wheelhouse").mkdir()
            (root / "wheelhouse" / "requirements-offline.txt").write_text("fixture")
            with patch("bootstrap.subprocess.run", return_value=SimpleNamespace(stdout="3.12:64\n")):
                command = bootstrap.install_command("exact-venv-python", root)
            self.assertEqual(command[0], "exact-venv-python")
            self.assertIn("--no-index", command)
            self.assertIn("--require-hashes", command)

    def test_import_check_uses_reader_interpreter_not_global_pip(self):
        with patch("bootstrap.subprocess.run", return_value=SimpleNamespace(returncode=0)) as run:
            bootstrap.probe("reader-venv-python")
            self.assertEqual(run.call_args[0][0][0], "reader-venv-python")
            self.assertIn("winrt.windows.ui.notifications.management", run.call_args[0][0][2])

    def test_failed_install_never_launches_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            python = root / "SmartCanteenReader" / ".venv" / "Scripts" / "python.exe"
            python.parent.mkdir(parents=True)
            python.touch()
            with patch("bootstrap.ROOT", root), patch("bootstrap.sys.platform", "win32"), patch("bootstrap.sys.argv", ["bootstrap.py", "--run"]), patch.dict("os.environ", {"LOCALAPPDATA": tmp}), patch("bootstrap.probe", return_value=SimpleNamespace(returncode=1, stderr="No module named winrt")), patch("bootstrap.subprocess.run", return_value=SimpleNamespace(returncode=0)), patch("bootstrap.install_command", return_value=[str(python), "-m", "pip", "install"]), patch("bootstrap.stream", return_value=1), patch("bootstrap.subprocess.call") as launch, contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit):
                    bootstrap.main()
                launch.assert_not_called()

if __name__ == "__main__":
    unittest.main()
