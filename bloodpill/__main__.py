"""`python -m bloodpill on` makes `from PIL import ...` use this package in this environment; `off` undoes it."""
import os
import shutil
import sys
import sysconfig

PTH = os.path.join(sysconfig.get_paths()["purelib"], "bloodpill.pth")
PIL = os.path.join(sysconfig.get_paths()["purelib"], "PIL")
NOTE = '"""Placed here by `python -m bloodpill on`, for tools that look for a PIL folder. bloodpill itself does the work."""\n'
# Python runs this line at every start, so it stays silent once the package has been uninstalled.
LINE = r'import sys; exec("try:\n import bloodpill\nexcept ModuleNotFoundError: pass\nelse: bloodpill.replace_pillow()")' + "\n"


def main(argv):
    if argv == ["on"]:
        with open(PTH, "w") as f:
            f.write(LINE)
        if not os.path.exists(PIL):
            os.mkdir(PIL)
            with open(os.path.join(PIL, "__init__.py"), "w") as f:
                f.write(NOTE)
    elif argv == ["off"]:
        if os.path.exists(PTH):
            os.remove(PTH)
        if os.path.isdir(PIL) and os.listdir(PIL) in (["__init__.py"], ["__init__.py", "__pycache__"], ["__pycache__", "__init__.py"]):
            with open(os.path.join(PIL, "__init__.py")) as f:
                mine = f.read() == NOTE
            if mine:
                shutil.rmtree(PIL)
    elif argv:
        sys.exit("usage: python -m bloodpill [on|off]")
    from . import _pillow
    where = _pillow.find()
    print("from PIL import ... uses", "bloodpill" if os.path.exists(PTH) else "Pillow" if where else "Pillow, which isn't installed")
    print("Work outside this package goes to", f"Pillow in {where}" if where else "an error that says so (pip install pillow adds the rest)")


main(sys.argv[1:])
