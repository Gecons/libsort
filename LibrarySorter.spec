# -*- mode: python ; coding: utf-8 -*-
# PyInstaller recipe for the Windows .exe:  python -m PyInstaller LibrarySorter.spec --noconfirm
# Result: dist/LibrarySorter/LibrarySorter.exe (a folder build: starts faster and trips antivirus less than a single-file exe).
import re
from pathlib import Path

ROOT = Path(SPECPATH)
VERSION = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', (ROOT / "sorter.py").read_text(encoding="utf-8"), re.M).group(1)
nums = tuple((int(p) if p.isdigit() else 0) for p in (VERSION.split(".") + ["0", "0", "0"])[:4])

# Windows "Details" tab of the exe (file description, version, product name)
(ROOT / "build").mkdir(exist_ok=True)
version_file = ROOT / "build" / "version_info.txt"
version_file.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', 'Library Sorter for Steam'),
      StringStruct('FileVersion', '{VERSION}'),
      StringStruct('InternalName', 'LibrarySorter'),
      StringStruct('LegalCopyright', 'MIT License'),
      StringStruct('OriginalFilename', 'LibrarySorter.exe'),
      StringStruct('ProductName', 'Library Sorter for Steam'),
      StringStruct('ProductVersion', '{VERSION}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""", encoding="utf-8")

a = Analysis(["sorter.py"], pathex=[], binaries=[], datas=[("icon.ico", ".")], hiddenimports=[], hookspath=[], runtime_hooks=[])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="LibrarySorter", console=False, upx=False,
          icon="icon.ico", version=str(version_file))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="LibrarySorter")
