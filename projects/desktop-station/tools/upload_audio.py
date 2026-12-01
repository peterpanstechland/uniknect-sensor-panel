"""Copy only content-addressed ds_ status clips to UFS and verify every byte."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import time
import serial

ROOT=Path(__file__).resolve().parents[1]

class Files:
    def __init__(self,port):self.port=port
    def send(self,cmd):self.port.write((cmd+'\r').encode())
    def expect(self,prefix,timeout=8):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            line=self.port.readline().strip()
            if line.startswith(prefix):return line
            if line==b'ERROR' or line.startswith((b'+CME ERROR:',b'+CMS ERROR:')):raise RuntimeError(line.decode())
        raise TimeoutError(prefix)
    def command(self,cmd,prefix=None):
        self.send(cmd)
        line=self.expect(prefix) if prefix else None
        self.expect(b'OK')
        return line
    def listed(self,name):
        self.send('AT+QFLST="UFS:%s"'%name);lines=[];end=time.monotonic()+5
        while time.monotonic()<end:
            line=self.port.readline().strip()
            if line==b'OK':return lines
            if line==b'+CME ERROR: 405':return []  # File not found, EC200U FILE note.
            if line.startswith(b'+QFLST:'):lines.append(line)
            elif b'ERROR' in line:raise RuntimeError(line.decode())
        raise TimeoutError('file list')
    def exact(self,n):
        out=bytearray();end=time.monotonic()+8
        while len(out)<n and time.monotonic()<end:out.extend(self.port.read(n-len(out)))
        if len(out)!=n:raise IOError('Short binary read')
        return bytes(out)
    def copy(self,name,data,exists):
        mode=2 if exists else 1
        result=self.command('AT+QFOPEN="UFS:%s",%d'%(name,mode),b'+QFOPEN:')
        handle=int(result.split(b':')[1])
        try:
            if not exists:
                for offset in range(0,len(data),4096):
                    block=data[offset:offset+4096]
                    self.send('AT+QFWRITE=%d,%d,5'%(handle,len(block)));self.expect(b'CONNECT')
                    self.port.write(block);result=self.expect(b'+QFWRITE:');self.expect(b'OK')
                    if int(result.split(b':')[1].split(b',')[0])!=len(block):raise IOError('Short UFS write')
            self.command('AT+QFSEEK=%d,0,0'%handle)
            digest=hashlib.sha256()
            for offset in range(0,len(data),4096):
                block=data[offset:offset+4096]
                self.send('AT+QFREAD=%d,%d'%(handle,len(block)))
                count=int(self.expect(b'CONNECT ').split()[1]);readback=self.exact(count);self.expect(b'OK')
                if readback!=block:raise IOError('UFS readback mismatch: '+name)
                digest.update(readback)
            return digest.hexdigest()
        finally:self.command('AT+QFCLOSE=%d'%handle)

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True);a=ap.parse_args()
    entries=json.loads((ROOT/'assets/manifest.json').read_text())
    with serial.Serial(a.port,115200,timeout=.2,write_timeout=5,exclusive=True) as port:
        f=Files(port);f.command('AT');free=int(f.command('AT+QFLDS="UFS"',b'+QFLDS:').split(b':')[1].split(b',')[0])
        work=[]
        for e in entries:
            name=e['file']
            if not re.fullmatch(r'ds_[0-9a-f]{12}\.mp3',name):raise ValueError('Unexpected filename')
            data=(ROOT/'assets'/name).read_bytes()
            if len(data)!=e['bytes'] or hashlib.sha256(data).hexdigest()!=e['sha256']:raise ValueError('Local hash mismatch')
            listing=f.listed(name)
            if listing and int(listing[0].rsplit(b',',1)[1])!=len(data):raise ValueError('Existing file has unexpected size; not overwritten')
            work.append((e,data,bool(listing)))
        needed=sum(len(data) for _,data,exists in work if not exists)
        if needed+32768>free:raise RuntimeError('Not enough UFS space; no existing files will be deleted')
        for e,data,exists in work:
            sha=f.copy(e['file'],data,exists)
            print(json.dumps(dict(event='verified',key=e['key'],file=e['file'],bytes=len(data),sha256=sha,already_present=exists)),flush=True)
        print('UFS remaining',f.command('AT+QFLDS="UFS"',b'+QFLDS:').decode(),flush=True)

if __name__=='__main__':main()
