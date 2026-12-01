"""Run protocol tests and native-host tests for the firmware's pure logic."""
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
for directory in (REPO/"tests", ROOT/"tests"):
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(directory), "-v"], check=True)
compiler = shutil.which("cc") or shutil.which("gcc")
if not compiler:
    raise SystemExit("Install a host C compiler to run firmware logic tests")
(ROOT/"build").mkdir(exist_ok=True)
for name, sources in (("host_test", ["core.c", "ui.c", "context.c"]),
                      ("host_modem_test", ["core.c", "modem.c", "context.c"])):
    output = ROOT/"build"/name
    subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I"+str(ROOT/"firmware"),
                    str(ROOT/"tests"/(name+".c")), *[str(ROOT/"firmware"/s) for s in sources],
                    "-lm", "-o", str(output)], check=True)
    subprocess.run([str(output)], check=True)
