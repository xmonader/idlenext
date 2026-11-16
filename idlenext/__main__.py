"""Entry point for running IdleNext as a module: python -m idlenext"""

import os
import sys
from typing import List


def resolve_cli_files(args: List[str]) -> List[str]:
    """Return absolute paths of the regular files named on the command line.

    Missing paths and directories are reported on stderr and skipped, so a
    typo never aborts startup.
    """
    files = []
    for arg in args:
        path = os.path.abspath(os.path.expanduser(arg))
        if os.path.isdir(path):
            print(f"idlenext: {arg}: is a directory, skipping", file=sys.stderr)
        elif not os.path.exists(path):
            print(f"idlenext: {arg}: no such file, skipping", file=sys.stderr)
        else:
            files.append(path)
    return files


def main():
    """Main entry point for IdleNext."""
    from idlenext.app import IdleNextApp

    app = IdleNextApp()

    # Handle command-line arguments (files to open)
    for filepath in resolve_cli_files(sys.argv[1:]):
        app.open_file(filepath)

    app.run()


if __name__ == "__main__":
    main()
