"""Host-side build of bare-metal C + FreeRTOS for the NUCLEO-F413ZH."""
import argparse
import concurrent.futures
import os
from pathlib import Path
import re
import shutil
import ssl
import json
import subprocess

root = Path(__file__).resolve().parent
p = argparse.ArgumentParser()
p.add_argument("--target", choices=["ram", "flash"], default="ram")
p.add_argument("--platform", choices=["glm", "xiaozhi"], default="glm")
a = p.parse_args()
xz = a.platform == "xiaozhi"
out = root / "build" / (f"xiaozhi-{a.target}" if xz else a.target)
out.mkdir(parents=True, exist_ok=True)
packages = Path(os.environ.get("PLATFORMIO_PACKAGES_DIR", Path.home()/".platformio/packages"))
pico = packages / "framework-arduinopico"
cmsis = Path(os.environ.get("STM32_CMSIS_DIR", pico/"pico-sdk/lib/btstack/port/stm32-f4discovery-usb/Drivers/CMSIS"))
rtos = Path(os.environ.get("FREERTOS_DIR", pico/"FreeRTOS-Kernel"))
fat = Path(os.environ.get("FATFS_DIR", pico/"pico-sdk/lib/tinyusb/lib/fatfs/source"))
jsmn = Path(os.environ.get("JSMN_DIR", packages/"framework-arduinoespressif32/tools/sdk/esp32/include/json_parser/upstream/jsmn"))
arm = str(Path(os.environ.get("ARM_GCC_BIN", packages/"toolchain-gccarmnoneeabi/bin"))/"arm-none-eabi-")
dev = cmsis/"Device/ST/STM32F4xx"
port = rtos/"portable/GCC/ARM_CM4F"
mbed = Path(os.environ.get("MBEDTLS_DIR", pico/"pico-sdk/lib/mbedtls"))
ca = ssl.DER_cert_to_PEM_cert((root.parent/"micropython/sectigo-r46.der").read_bytes())
if xz:
    ca = (root/"xiaozhi/tenclass-root.pem").read_text()
(out/"root_ca.h").write_text("static const char root_ca[] = "+json.dumps(ca)+";\n")
ff = out/"fatfs"
ff.mkdir(exist_ok=True)
for name in ("ff.c","ff.h","diskio.h","ffunicode.c"):
    shutil.copyfile(fat/name, ff/name)
cfg = (fat/"ffconf.h").read_text()
for k,v in {"FF_FS_READONLY":1, "FF_FS_MINIMIZE":3, "FF_USE_LFN":1, "FF_CODE_PAGE":437}.items():
    cfg = re.sub(r"(#define\s+"+k+r"\s+)\d+",lambda m:m[1]+str(v),cfg)
(ff/"ffconf.h").write_text(cfg)
inc = [root,out,dev/"Include",cmsis/"Core/Include",rtos/"include",port,ff,jsmn,mbed/"include"]
flags = ["-mcpu=cortex-m4","-mthumb","-mfpu=fpv4-sp-d16","-mfloat-abi=hard",
         "-Os","-g","-ffunction-sections","-fdata-sections","-DSTM32F413xx","-std=gnu11",
         '-DMBEDTLS_CONFIG_FILE="crypto_config.h"']
sources = [*root.glob("*.c"), dev/"Source/Templates/gcc/startup_stm32f413xx.s",
           rtos/"tasks.c",rtos/"list.c",rtos/"queue.c",port/"port.c",
           rtos/"portable/MemMang/heap_4.c",ff/"ff.c",ff/"ffunicode.c",
           *[mbed/"library"/name for name in ("sha1.c","base64.c","constant_time.c","platform_util.c")]]
if xz:
    opus = Path(os.environ.get("OPUS_DIR", root/"build/opus-1.3.1"))
    if not (opus/"opus_sources.mk").exists():
        raise SystemExit("Set OPUS_DIR to the Xiph Opus v1.3.1 source checkout (see xiaozhi/README.md)")
    sources.remove(root/"session.c")
    sources.extend((root/"xiaozhi").glob("*.c"))
    sources.append(mbed/"library/sha256.c")
    for name, blocks in [("opus", ["OPUS_SOURCES"]), ("celt", ["CELT_SOURCES"]),
                         ("silk", ["SILK_SOURCES", "SILK_SOURCES_FIXED"])]:
        manifest = (opus/(name+"_sources.mk")).read_text().replace("\\\n", " ")
        for block in blocks:
            files = re.search(r"^"+block+r"\s*=([^\n]+)",manifest,re.M)[1].split()
            sources.extend(opus/f for f in files)
    inc += [opus,opus/"include",opus/"celt",opus/"silk",opus/"silk/fixed"]
    flags += ["-DVOICE_XIAOZHI","-DFIXED_POINT","-DDISABLE_FLOAT_API","-DOPUS_BUILD",
              "-DVAR_ARRAYS","-DHAVE_LRINT","-DHAVE_LRINTF","-DOPUS_ARM_INLINE_EDSP",
              "-DOPUS_ARM_INLINE_MEDIA","-flto"]
def compile_one(src):
    obj = out/(src.stem+".o")
    warnings=["-Wall","-Wextra","-Werror"] if src.parent in (root,root/"xiaozhi") else []
    # IRQ symbols override weak aliases in the vendor startup assembly.
    local_flags = ["-fno-lto"] if xz and src.name in ("board.c","port.c") else []
    subprocess.run([arm+"gcc",*flags,*local_flags,*warnings,*["-I"+str(i) for i in inc],"-c",src,"-o",obj],check=True)
    return obj
with concurrent.futures.ThreadPoolExecutor(6) as pool:
    objects=list(pool.map(compile_one,sources))
layout = (0x20000000,0x20004000,0x18000,0x2001c000,0x34000) if a.target=="ram" else (0x08000000,0x08060000,0x120000,0x20000000,0x50000)
symbols = ["-Wl,--defsym,"+k+"="+hex(v) for k,v in zip(("APP_VECT","APP_CODE","APP_CODE_SIZE","APP_DATA","APP_DATA_SIZE"),layout)]
elf=out/"voice.elf"
linker = root/"xiaozhi/ram.ld" if xz and a.target=="ram" else root/"voice.ld"
subprocess.run([arm+"gcc",*flags,*objects,*symbols,"-T",linker,"-nostartfiles",
                "--specs=nano.specs","--specs=nosys.specs","-Wl,--gc-sections",
                "-Wl,-Map="+str(out/"voice.map"),"-o",elf],check=True)
subprocess.run([arm+"size",elf],check=True)
print(elf)

