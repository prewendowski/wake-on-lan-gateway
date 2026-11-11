#!/usr/bin/env python3
"""Run clang-tidy against the firmware using the ARM compiler's system headers."""

import argparse
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-dir", default="build")
    parser.add_argument("--clang-tidy", default="clang-tidy")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    compiler = subprocess.run(
        ["arm-none-eabi-g++", "-E", "-x", "c++", "-v", "/dev/null"],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    lines = compiler.stderr.splitlines()
    start = lines.index("#include <...> search starts here:") + 1
    end = lines.index("End of search list.", start)
    includes = [line.strip() for line in lines[start:end] if line.startswith(" ")]
    if not includes:
        raise RuntimeError("ARM compiler reported no system include paths")
    extra_args = [f"--extra-arg=-isystem{path}" for path in includes]
    status = 0
    for source in ("src/main.cpp", "src/tls_time.cpp"):
        result = subprocess.run(
            [args.clang_tidy, "-p", args.build_dir, *extra_args, str(root / source)],
            cwd=root, check=False,
        )
        if result.returncode:
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
