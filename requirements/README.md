# Locked versions

Each file lists exact versions with their hashes, so an installation stops if a package was replaced.

| File | For |
|---|---|
| `build.txt` | building MyBot |
| `dev.txt` | lint and type checks |
| `names.txt` | the optional name model |

MyBot itself needs no other package. To install it with locked versions, from the repository folder:

```sh
python -m pip install --require-hashes -r requirements/build.txt -r requirements/names.txt
python -m pip install --no-build-isolation --no-deps .
```

Leave out `names.txt` if you do not use the name model.

To update the files, run this with [uv](https://docs.astral.sh/uv/), then read the changes before you commit them:

```sh
export UV_CUSTOM_COMPILE_COMMAND="see requirements/README.md"
OPTIONS="--universal --python-version 3.11 --generate-hashes --upgrade"
echo "setuptools>=77" | uv pip compile - $OPTIONS -o requirements/build.txt
uv pip compile pyproject.toml --extra dev $OPTIONS -o requirements/dev.txt
uv pip compile pyproject.toml --extra names $OPTIONS -o requirements/names.txt
```
