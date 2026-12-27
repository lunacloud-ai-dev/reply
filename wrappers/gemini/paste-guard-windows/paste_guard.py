"""Run by the AI tool before every prompt: python paste_guard.py TOOL

It ends with 0 only after it has printed an answer. Python looks for modules beside this file and
not in the open project, so a file in the project cannot take the place of Reply.
"""

import faulthandler
import os
import sys

SECONDS = 10  # Shorter than the time limit of the AI tool, which may let the prompt through.


def main() -> int:
    # Ends the process with code 1, even in the middle of a search.
    nowhere = open(os.devnull, "w")
    faulthandler.dump_traceback_later(SECONDS, exit=True, file=nowhere)
    # Tools show this only if there is no answer.
    print("The Reply paste guard did not finish, so the prompt is blocked.", file=sys.stderr)
    try:
        from luna_app_reply import guard
    except Exception:
        # Nothing was read yet, so the Gemini CLI hook can try another Python after a 3.
        print(f"Reply is not installed for {sys.executable}, or is broken.", file=sys.stderr)
        return 2 if sys.argv[1:] == ["claude-code"] else 3
    return guard.run(sys.argv[1])


if __name__ == "__main__":
    try:
        code = main()
    except BaseException:
        code = 2
    sys.stderr.flush()
    os._exit(code)
