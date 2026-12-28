"""Build Tweakatoo.exe and its installer, so that the target PC does not need Python.

dist\\Tweakatoo-<version>-setup.exe: the installer.
dist\\Tweakatoo-<version>-no-install.zip: the same program in a folder, to run without installing it.

Usage:  python -m pip install --user -r requirements-build.txt
        python build_app.py [--nsis PATH_OF_MAKENSIS]
Without NSIS (https://nsis.sourceforge.io) only the zip is created. dist\\SHA256SUMS.txt holds their fingerprints.
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from importlib import metadata

HERE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(HERE, "dist")
WORK = os.path.join(DIST, "build")
LIBRARIES = ("psutil", "pillow", "pystray", "six")

VERSION_INFO = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({numbers}, 0), prodvers=({numbers}, 0)),
  kids=[
    StringFileInfo([StringTable("040904B0", [
      StringStruct("CompanyName", "Tweakatoo"),
      StringStruct("FileDescription", "Tweakatoo"),
      StringStruct("FileVersion", "{version}"),
      StringStruct("LegalCopyright", "MIT license"),
      StringStruct("OriginalFilename", "Tweakatoo.exe"),
      StringStruct("ProductName", "Tweakatoo"),
      StringStruct("ProductVersion", "{version}")])]),
    VarFileInfo([VarStruct("Translation", [0x0409, 0x04B0])])])
"""


def drawings():
    """Icon of the program and picture at the side of the installer's pages."""
    import tray
    from PIL import Image
    tray._icon_image(side=256).save(os.path.join(WORK, "tweakatoo.ico"), sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    bird = tray._icon_image(side=328)
    side = Image.new("RGB", (328, 628), "#5B2F25")  # twice the size of the page, for high-resolution screens
    side.paste(bird, (0, 628 - 328), bird)
    side.save(os.path.join(WORK, "side.bmp"))


def program_version():
    with open(os.path.join(HERE, "monitor.py"), encoding="utf-8") as f:
        return re.search(r'^__version__ = "(\d+\.\d+\.\d+)"', f.read(), re.M).group(1)


def notices():
    """Licenses of everything that ends up in the package: they all ask to travel with it."""
    with open(os.path.join(sys.base_prefix, "LICENSE.txt"), encoding="utf-8", errors="replace") as f:
        parts = [(f"Python {sys.version.split()[0]} - https://www.python.org", f.read())]
    for name in LIBRARIES:
        d = metadata.distribution(name)
        files = [f for f in d.files if re.search(r"(^|/)(LICEN[CS]E|COPYING)[^/]*$", str(f), re.I)]
        if not files:
            raise SystemExit(f"License of {name} not found")
        parts.append((f"{name} {d.version}", "\n\n".join(d.locate_file(f).read_text(encoding="utf-8", errors="replace") for f in files)))
    intro = ("Tweakatoo includes the software listed here, each under its own license.\n"
             "pystray is under the LGPL: its files are in _internal\\pystray and can be replaced with a modified version.\n"
             "The program was packaged with PyInstaller, whose license allows it for any program.\n")
    return intro + "".join(f"\n{'=' * 100}\n{title}\n{'=' * 100}\n\n{text.strip()}\n" for title, text in parts)


def find_makensis(given=None):
    places = [given] if given else [shutil.which("makensis"), *(os.path.join(os.environ.get(v, ""), "NSIS", "makensis.exe") for v in ("ProgramFiles(x86)", "ProgramFiles"))]
    return next((p for p in places if p and os.path.isfile(p)), None)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description="Build Tweakatoo.exe and its installer.")
    parser.add_argument("--nsis", help="path of makensis.exe, if it is not in PATH or in Program Files")
    args = parser.parse_args()
    makensis = find_makensis(args.nsis)
    if args.nsis and not makensis:
        raise SystemExit(f"Not found: {args.nsis}")

    version = program_version()
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK)
    drawings()
    with open(os.path.join(WORK, "version.txt"), "w", encoding="utf-8") as f:
        f.write(VERSION_INFO.format(version=version, numbers=version.replace(".", ", ")))
    subprocess.run([sys.executable, "-m", "PyInstaller", os.path.join(HERE, "installer", "tweakatoo.spec"), "--noconfirm", "--log-level", "WARN",
                    "--distpath", WORK, "--workpath", os.path.join(WORK, "tmp")], check=True, cwd=HERE, env={**os.environ, "TWEAKATOO_WORK": WORK})
    folder = os.path.join(WORK, "Tweakatoo")
    shutil.copy(os.path.join(HERE, "LICENSE"), os.path.join(folder, "LICENSE.txt"))
    with open(os.path.join(folder, "THIRD-PARTY-NOTICES.txt"), "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(notices())

    files = [os.path.join(base, name) for base, _, names in os.walk(folder) for name in names]
    archive = os.path.join(DIST, f"Tweakatoo-{version}-no-install.zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in files:
            z.write(path, os.path.relpath(path, WORK))
    created = [archive]
    if makensis:
        setup = os.path.join(DIST, f"Tweakatoo-{version}-setup.exe")
        size = sum(map(os.path.getsize, files)) // 1024
        subprocess.run([makensis, "/V2", "/WX", f"/DVERSION={version}", f"/DSOURCE={folder}", f"/DWORK={WORK}", f"/DOUT={setup}", f"/DSIZE_KB={size}",
                        os.path.join(HERE, "installer", "installer.nsi")], check=True)
        created.append(setup)
    else:
        print("NSIS not found: the installer was not created")
    sums = "".join(f"{sha256(path)}  {os.path.basename(path)}\n" for path in created)
    with open(os.path.join(DIST, "SHA256SUMS.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(sums)
    print(sums, end="")


if __name__ == "__main__":
    main()
