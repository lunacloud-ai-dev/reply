"""Entry point for `python -EP -m mybot`."""

import sys

# Without -P, Python looks for modules in the open folder first, so a file there could run in place
# of MyBot. Without -E, the variable PYTHONPATH can name such a folder. This check cannot stop a
# file that already took MyBot's place. It is here so that nobody gets used to the unsafe form.
if not (getattr(sys.flags, "safe_path", False) and sys.flags.ignore_environment):
    print(
        "MyBot: start it with -EP, so that no file in the open folder can take its place:\n"
        "  python -EP -m mybot ...",
        file=sys.stderr,
    )
    raise SystemExit(1)

from mybot.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
