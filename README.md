# scalingo-utils

Command-line tools for [Scalingo](https://scalingo.com) apps that use only
the Scalingo HTTP API: no Scalingo CLI, no `git push` to Scalingo and no
GitHub or GitLab integration.

Requires Python 3.11 or later and nothing else.

## Install

```
pipx install .
```

or `python3 -m pip install --user .`. Both install a `scalingo-utils`
command. Without installing, run `python3 -m scalingo_utils` from this
directory.

## Development

Run the tests, which need no network access:

```
python3 -m unittest
```

## License

MIT; see [LICENSE](LICENSE).
