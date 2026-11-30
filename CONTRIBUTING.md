# Contributing

Bug reports and pull requests are welcome.

- Run from source: `python sorter.py` (Windows, Python 3.11+, Tkinter included).
- Run the tests: `python -m unittest discover -s tests -v`. On Linux the GUI tests need `python3-tk` and `xvfb-run -a` in front. Tests use fake Steam folders and never touch a real Steam install.
- Lint: `python -m pyflakes sorter.py`.
- Keep the program dependency-free (standard library only).
- Add a line to `CHANGELOG.md` under an `## [Unreleased]` heading for user-visible changes.

## Making a release (maintainers)

1. Set `APP_VERSION` in `sorter.py` and turn `## [Unreleased]` in `CHANGELOG.md` into `## [x.y] - date`.
2. Merge to `main`, then tag: `git tag vX.Y && git push origin vX.Y` (the tag must match `APP_VERSION`).
3. The Release workflow builds everything and creates a **draft** release. Check the files, then publish it on GitHub.
