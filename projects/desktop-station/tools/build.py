"""Build a standalone STM32F413 SRAM image, without changing Flash."""
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build"
OUT.mkdir(exist_ok=True)
gcc = os.environ.get("ARM_GCC") or shutil.which("arm-none-eabi-gcc")
if not gcc:
    raise SystemExit("Install Arm GNU Toolchain or set ARM_GCC to arm-none-eabi-gcc")
device = Path(os.environ.get("STM32_DEVICE_DIR", OUT/"deps/cmsis-device-f4"))
core = Path(os.environ.get("CMSIS_CORE_DIR", OUT/"deps/CMSIS_5/CMSIS/Core"))
flags = ["-mcpu=cortex-m4", "-mthumb", "-mfpu=fpv4-sp-d16", "-mfloat-abi=hard", "-Os", "-g",
         "-std=c11", "-ffunction-sections", "-fdata-sections", "-DSTM32F413xx",
         "-Wall", "-Wextra", "-Werror"]
includes = ["-I" + str(p) for p in (device/"Include", core/"Include", ROOT/"firmware")]
# Extracted Ubuntu packages require an explicit newlib search prefix.
toolroot = Path(gcc).resolve().parents[1]
newlib = toolroot/"lib/arm-none-eabi/newlib/thumb/v7e-m+fp/hard"
if newlib.exists():
    flags += ["-B" + str(newlib) + "/", "-isystem", str(toolroot/"include/newlib")]
objects = []
for source in sorted((ROOT/"firmware").glob("*.c")):
    obj = OUT/(source.stem + ".o")
    subprocess.run([gcc, *flags, *includes, "-c", str(source), "-o", str(obj)], check=True)
    objects.append(str(obj))
subprocess.run([gcc, *flags, *objects, "-nostartfiles", "--specs=nano.specs", "--specs=nosys.specs",
                "-T", str(ROOT/"firmware/ram.ld"), "-Wl,--gc-sections", "-Wl,-Map="+str(OUT/"station.map"),
                "-lm", "-o", str(OUT/"station.elf")], check=True)
subprocess.run([str(Path(gcc).with_name("arm-none-eabi-size")), str(OUT/"station.elf")], check=True)
