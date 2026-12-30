"""PyInstaller-friendly launcher for the Portfolium package."""

from portfolium.__main__ import main


if __name__ == "__main__":
    raise SystemExit(main())

