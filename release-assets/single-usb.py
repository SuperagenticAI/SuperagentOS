#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Create one removable UEFI .img file for a SuperagentOS 0.5.0 test.
Run in the v0.5.0 source tree. Requires Python 3.11+ and xorriso.
No root access, mounting, physical disk operations or private key needed.
"""
import argparse
import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import uuid
import zlib

AMD64 = 'ee6181e416eef3d0b7cdc6ab825ddc5b05e31a2c24cd38d7ec79e7b38f44999c'
efi_type = 'c12a7328-f81f-11d2-ba4b-00a0c93ec93b'
data_type = '0fc63daf-8483-4772-8e79-3d69d8477de4'

def build(image, files):
    # Each filesystem needs a sibling partition. A mounted whole-disk ISO
    # prevents Linux from also mounting its embedded partitions as a seed.
    entries = bytearray(128 * 128)
    disk = uuid.uuid4().bytes_le
    start = 2048
    for i, (name, kind, path) in enumerate(files):
        size = path.stat().st_size
        if not size or size % 512:
            raise ValueError("Invalid partition size")
        end = start + size // 512 - 1
        struct.pack_into('<16s16sQQQ72s', entries, i * 128, uuid.UUID(kind).bytes_le,
                         uuid.uuid4().bytes_le, start, end, 0, name.encode('utf-16le'))
        image.seek(start * 512)
        with path.open('rb') as source:
            shutil.copyfileobj(source, image)
        start = ((end + 2048) // 2048) * 2048
    last = start + 2048 - 1
    image.seek(446)
    image.write(struct.pack('<B3sB3sII', 0, b'\0\2\0', 0xee, b'\xff'*3, 1, last))
    image.seek(510)
    image.write(b'\x55\xaa')
    for at, backup, table in [(1,last,2),(last,1,last-32)]:
        header = bytearray(struct.pack('<8sIIIIQQQQ16sQIII', b'EFI PART', 65536, 92,
                          0, 0, at, backup, 34, last-33, disk, table, 128, 128, zlib.crc32(entries)))
        struct.pack_into('<I', header, 16, zlib.crc32(header))
        image.seek(table*512)
        image.write(entries)
        image.seek(at*512)
        image.write(header.ljust(512,b'\0'))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('iso', type=Path)
    parser.add_argument('public_key', type=Path)
    args = parser.parse_args()
    if not args.iso.is_file() or not args.public_key.is_file():
        parser.error('Expected regular input files')
    with args.iso.open('rb') as source:
        if hashlib.file_digest(source,'sha256').hexdigest() != AMD64:
            parser.error('Expected the official v0.5.0 AMD64 installer ISO from run 51947150970')
    out = Path('superagentos-0.5.0-amd64-personal.img')
    if out.exists() or out.is_symlink():
        parser.error('Output already exists')
    with tempfile.TemporaryDirectory() as work:
        seed,esp = Path(work)/'seed.iso',Path(work)/'esp.img'
        subprocess.run([sys.executable,'tools/seed.py',args.public_key,'--output',seed],check=True)
        subprocess.run(['xorriso','-osirrox','on','-indev',args.iso.resolve(),
                        '-extract','/boot/esp.img',esp],check=True)
        with out.open('xb') as image:
            build(image,[('EFI',efi_type,esp),('SuperagentOS',data_type,args.iso),
                         ('Seed',data_type,seed)])
    with out.open('rb') as f:
        print(hashlib.file_digest(f,'sha256').hexdigest(),out)
    print('Personal test image created. No device was written. Do not redistribute it.')

if __name__ == '__main__':
    main()
