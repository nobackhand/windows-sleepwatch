"""Start command: `sleepwatch`, `sleepwatch --example` or `sleepwatch report.xml`."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import __version__


def main() -> None:
    parser = argparse.ArgumentParser(prog="sleepwatch", description="Shows how well a Windows laptop sleeps.")
    parser.add_argument("report", nargs="?", type=Path, help="a report made with: powercfg /sleepstudy /xml")
    parser.add_argument("--example", action="store_true", help="look around with made-up data")
    parser.add_argument("--version", action="version", version=f"SleepWatch {__version__}")
    options = parser.parse_args()

    from .app import App

    app = App()
    if options.example:
        app.show_example()
    elif options.report:
        app.open_file(options.report)
    else:
        app.show_start()
    app.mainloop()


if __name__ == "__main__":
    main()
