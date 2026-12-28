# PyInstaller recipe, used by build_app.py. A folder and not a single .exe: a single file would extract itself to %TEMP% at
# every start, where any program could replace its parts.
import os

ROOT = os.path.dirname(SPECPATH)
WORK = os.environ["TWEAKATOO_WORK"]

a = Analysis(
    [os.path.join(ROOT, "monitor.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, name), ".") for name in ("index.html", "crash_analyzer.ps1")] + [(os.path.join(ROOT, "languages"), "languages")],
    excludes=["tkinter", "unittest", "pydoc", "numpy", "setuptools", "defusedxml", "PIL._avif", "PIL._webp", "PIL._imagingcms", "PIL._imagingtk", "PIL.ImageQt"],
    module_collection_mode={"pystray": "py"},  # plain files: its license (LGPL) wants the user to be able to replace it
)
unexpected = {name.split(".")[0] for name, path, _ in a.pure if "site-packages" in path} - {"PIL", "psutil", "pystray", "six"}
if unexpected:
    raise SystemExit(f"Libraries without a license in build_app.py: {unexpected}")
exe = EXE(
    PYZ(a.pure), a.scripts, [],
    exclude_binaries=True,
    name="Tweakatoo",
    icon=os.path.join(WORK, "tweakatoo.ico"),
    version=os.path.join(WORK, "version.txt"),
    console=False,
    upx=False,
)
COLLECT(exe, a.binaries, a.datas, name="Tweakatoo", upx=False)
