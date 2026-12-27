"""Entry point for `python -EP -m luna_app_reply`, which the command `luna-app-reply` runs."""

import sys

# Without -P, Python looks for modules in the open folder first, so a file there could run in place
# of Reply. Without -E, the variable PYTHONPATH can name such a folder. This check cannot stop a
# file that already took Reply's place. It is here so that nobody gets used to the unsafe form.
if not (getattr(sys.flags, "safe_path", False) and sys.flags.ignore_environment):
    print(
        "Reply: start it with -EP, so that no file in the open folder can take its place:\n"
        "  luna-app-reply ...\n"
        "or, without that command:\n"
        "  python -EP -m luna_app_reply ...",
        file=sys.stderr,
    )
    raise SystemExit(1)

from luna_app_reply.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
