"""Extract a Garry's Mod .gma addon archive.  Usage: python gma_extract.py <in.gma> <out_dir>"""
import os
import struct
import sys


def _cstr(f):
    b = bytearray()
    while True:
        c = f.read(1)
        if not c or c == b"\0":
            return b.decode("utf-8", "replace")
        b += c


def extract(path, out):
    with open(path, "rb") as f:
        if f.read(4) != b"GMAD":
            raise ValueError("not a GMA file")
        ver = f.read(1)[0]
        f.read(8 + 8)  # steamid, timestamp
        if ver > 1:
            while _cstr(f):
                pass  # required content list
        name, desc, author = _cstr(f), _cstr(f), _cstr(f)
        f.read(4)  # addon version
        entries = []
        while struct.unpack("<I", f.read(4))[0] != 0:
            fname = _cstr(f)
            size, _crc = struct.unpack("<qI", f.read(12))
            entries.append((fname, size))
        for fname, size in entries:
            data = f.read(size)
            root = os.path.normcase(os.path.abspath(out))
            dst = os.path.abspath(os.path.join(out, fname))
            if os.path.isabs(fname) or os.path.commonpath([root, os.path.normcase(dst)]) != root:
                raise ValueError("unsafe path in archive: " + fname)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as o:
                o.write(data)
        print("addon:", name)
        for fname, size in entries:
            print(f"{size:>10}  {fname}")


if __name__ == "__main__":
    extract(sys.argv[1], sys.argv[2])
