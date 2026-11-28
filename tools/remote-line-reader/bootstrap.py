"""Install/check this reader's own Python environment before allowing capture."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
CHECK = "import winrt.runtime; import winrt.windows.foundation; import winrt.windows.foundation.collections; import winrt.windows.ui.notifications.management; import winrt.windows.ui.notifications; import winrt.windows.applicationmodel; import winrt.windows.data.xml.dom; import winrt.windows.system; print('WINRT_READY')"

def probe(python):
    return subprocess.run([str(python), "-c", CHECK], capture_output=True, text=True, encoding="utf-8", errors="replace")

def install_command(python, root=ROOT):
    info = subprocess.run([str(python), "-c", "import sys,struct; print(str(sys.version_info.major)+'.'+str(sys.version_info.minor)+':'+str(struct.calcsize('P')*8))"], capture_output=True, text=True, check=True).stdout.strip()
    wheels = root / "wheelhouse"
    lock = wheels / "requirements-offline.txt"
    if info == "3.12:64" and lock.is_file():
        return [str(python), "-m", "pip", "install", "--no-index", "--find-links", str(wheels), "--require-hashes", "-r", str(lock)]
    return [str(python), "-m", "pip", "install", "--only-binary=:all:", "-r", str(root / "requirements.txt")]

def stream(command, log):
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    for line in process.stdout:
        print(line, end="", flush=True)
        log.write(line)
        log.flush()
    return process.wait()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if sys.platform != "win32":
        raise SystemExit("This installer runs on the Windows LINE computer.")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    state = Path(os.environ["LOCALAPPDATA"]) / "SmartCanteenReader"
    python = state / ".venv" / "Scripts" / "python.exe"
    with (ROOT / "install.log").open("a", encoding="utf-8") as log:
        if not python.is_file():
            print("[SETUP] Creating a separate reader environment...")
            if stream([sys.executable, "-m", "venv", str(state / ".venv")], log):
                raise SystemExit("Cannot create reader environment. See install.log")
        result = probe(python)
        if result.returncode:
            log.write(result.stderr)
            print("[SETUP] WinRT is missing. Installing the matching packages...")
            pip = subprocess.run([str(python), "-m", "pip", "--version"], capture_output=True)
            if pip.returncode and stream([str(python), "-m", "ensurepip", "--upgrade"], log):
                raise SystemExit("Cannot initialize pip. See install.log")
            command = install_command(python)
            print("[SETUP] Using offline Python 3.12 x64 wheels." if "--no-index" in command else "[SETUP] Downloading from PyPI for this Python version.")
            if stream(command, log):
                raise SystemExit("Dependency installation failed. Reader was NOT started. See install.log")
            result = probe(python)
        if result.returncode:
            log.write(result.stderr)
            print(result.stderr)
            raise SystemExit("WinRT validation failed. Reader was NOT started. See install.log")
        print("[OK] WinRT imports verified for the exact reader interpreter.")
    if args.run:
        return subprocess.call([str(python), str(ROOT / "reader.py")])
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
