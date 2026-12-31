"""Builds the package. The engine is built by build.sh, which needs Blood 0.0.24."""
import os
import re
import subprocess
from pathlib import Path

from setuptools import Extension, setup
from setuptools.command.bdist_wheel import bdist_wheel
from setuptools.command.build_ext import build_ext

ROOT = Path(__file__).resolve().parent
VERSION = re.search(r'__version__ = "(.*)"', (ROOT / "bloodpill/__init__.py").read_text())[1]
REPO = "https://github.com/Rhomega/bloodpill"


class BuildBlood(build_ext):
    def build_extension(self, ext):
        so = Path(self.get_ext_fullpath(ext.name)).resolve()
        so.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["sh", str(ROOT / "build.sh")], check=True, env={**os.environ, "SO": str(so)})


class Wheel(bdist_wheel):
    def finalize_options(self):
        self.py_limited_api = "cp311"
        super().finalize_options()


def readme():
    """The README as PyPI needs it: a picture in place of the trailer's player, and whole addresses for pictures and files."""
    text = (ROOT / "README.md").read_text()
    text = re.sub(r"(?s)<!-- trailer -->.*?<!-- /trailer -->", f"[![Watch the trailer on GitHub](assets/trailer.jpg)]({REPO}#readme)", text)
    text = re.sub(r"\]\((assets/[^)]+)\)", rf"](https://raw.githubusercontent.com/Rhomega/bloodpill/v{VERSION}/\1)", text)
    return re.sub(r"\]\((?!https?:|#)([^)]+)\)", rf"]({REPO}/blob/v{VERSION}/\1)", text)


setup(version=VERSION, long_description=readme(), long_description_content_type="text/markdown",
      ext_modules=[Extension("bloodpill._native", ["native/csrc/native.c"], py_limited_api=True)],
      cmdclass={"build_ext": BuildBlood, "bdist_wheel": Wheel})
