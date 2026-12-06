"""Run the command-line tool with `python -m trending_new`.

The import is absolute so that this file also works as the entry script of the standalone
executable, where it runs outside the package.
"""

from trending_new.cli import main

if __name__ == "__main__":
    main()
