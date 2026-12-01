"""Validate every ELF segment, load only SRAM through ST-LINK, and verify bytes."""
import argparse
import hashlib
import json
from pathlib import Path
from elftools.elf.elffile import ELFFile
from pyocd.core.helpers import ConnectHelper
from pyocd.core.target import Target

ROOT=Path(__file__).resolve().parents[1]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf",type=Path,default=ROOT/"build/station.elf")
    args=parser.parse_args()
    with args.elf.open("rb") as f:
        elf=ELFFile(f)
        if elf.elfclass!=32 or not elf.little_endian or elf['e_machine']!='EM_ARM':raise ValueError('Expected ARM ELF32')
        segments=[]
        for seg in elf.iter_segments():
            if seg['p_type']!='PT_LOAD':continue
            start=seg['p_paddr'];v=seg['p_vaddr'];mem=seg['p_memsz']
            if not(0x20000000<=start<=start+mem<=0x20050000 and start==v):raise ValueError('Non-SRAM segment rejected')
            segments.append((start,seg.data()))
        vector=next(data for start,data in segments if start==0x20000000)
        sp=int.from_bytes(vector[:4],'little');pc=int.from_bytes(vector[4:8],'little')
        if sp!=0x20050000 or not(0x20000000<pc<0x20050000 and pc&1):raise ValueError('Invalid vectors')
    session=ConnectHelper.session_with_chosen_probe(return_first=True,target_override='cortex_m',connect_mode='attach',auto_unlock=False)
    if session is None:raise RuntimeError('ST-LINK unavailable')
    with session:
        target=session.target
        if target.read32(0xE0042000)&0xfff!=0x463:raise RuntimeError('Expected STM32F413')
        target.reset_and_halt(Target.ResetType.HARDWARE)
        for address,data in segments:
            target.write_memory_block8(address,list(data))
            if bytes(target.read_memory_block8(address,len(data)))!=data:raise RuntimeError('SRAM readback mismatch')
        target.write32(0xE000ED08,0x20000000)
        target.write_core_register('msp',sp);target.write_core_register('psp',sp)
        target.write_core_register('control',0);target.write_core_register('xpsr',0x01000000)
        target.write_core_register('pc',pc);target.resume()
    print(json.dumps({'loaded':str(args.elf),'sha256':hashlib.sha256(args.elf.read_bytes()).hexdigest(),'readback_verified':True,'flash_written':False}))

if __name__=='__main__':main()
