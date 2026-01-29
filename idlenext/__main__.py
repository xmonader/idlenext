"""Entry point for running IdleNext as a module: python -m idlenext"""

import sys


def main():
    """Main entry point for IdleNext."""
    from idlenext.app import IdleNextApp

    app = IdleNextApp()

    # Handle command-line arguments (files to open)
    if len(sys.argv) > 1:
        for filepath in sys.argv[1:]:
            app.open_file(filepath)

    app.run()


if __name__ == "__main__":
    main()
