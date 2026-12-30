"""Check Cloudflare Pages' 25 MiB limit per file before uploading a static site."""

import argparse
from pathlib import Path
import stat
import sys


def assets(path):
    # Staged books can link to the SDK or payload directory. Check the files
    # served through those links, not the size of the links themselves.
    info = path.stat()
    if stat.S_ISDIR(info.st_mode):
        for child in path.iterdir():
            yield from assets(child)
    else:
        yield path, info.st_size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="built site or staged asset paths")
    count = 0
    oversized = 0
    for root in parser.parse_args().paths:
        for path, size in assets(root):
            count += 1
            if size > 25 * 1024 * 1024:
                print(f"{path}: {size:,} bytes exceeds 25 MiB", file=sys.stderr)
                oversized += 1
    if oversized:
        sys.exit(f"{oversized} of {count} files exceed the Cloudflare Pages limit")
    print(f"Checked {count} files: none exceeds 25 MiB")


if __name__ == "__main__":
    try:
        main()
    except OSError as error:
        sys.exit(str(error))
