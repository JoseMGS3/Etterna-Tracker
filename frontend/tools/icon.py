"""Create the original, dependency-free desktop development icon."""
from pathlib import Path
import struct
import zlib

def main():
    root=Path(__file__).resolve().parents[1]/"src-tauri"/"icons"
    root.mkdir(parents=True,exist_ok=True)
    n=32
    pixels=[]
    for y in range(n):
        for x in range(n):
            bar=3<=x<=7 or 10<=x<=14 or 17<=x<=21 or 24<=x<=28
            top=5 if x<8 or 17<=x<=21 else 12
            pixels.append((240,145,193,255) if bar and top<=y<=26 else (36,27,43,255))
    raw=b"".join(b"\0"+bytes(c for p in pixels[y*n:(y+1)*n] for c in p) for y in range(n))
    def chunk(kind,value):
        return struct.pack(">I",len(value))+kind+value+struct.pack(">I",zlib.crc32(kind+value)&0xffffffff)
    png=b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",n,n,8,6,0,0,0))+chunk(b"IDAT",zlib.compress(raw))+chunk(b"IEND",b"")
    (root/"icon.png").write_bytes(png)
    bitmap=b"".join(bytes((b,g,r,a)) for y in reversed(range(n)) for r,g,b,a in pixels[y*n:(y+1)*n])
    dib=struct.pack("<IiiHHIIiiII",40,n,n*2,1,32,0,len(bitmap),0,0,0,0)+bitmap+bytes(4*n)
    (root/"icon.ico").write_bytes(struct.pack("<HHHBBBBHHII",0,1,1,n,n,0,0,1,32,len(dib),22)+dib)
if __name__=="__main__":main()
