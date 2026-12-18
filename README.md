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

## Deploy

```
scalingo-utils deploy [--dry-run] [--no-wait] [--timeout SECONDS] APP [REF]
```

Deploys one commit of the git repository in the current directory: `REF`,
a branch, tag or commit (default: `HEAD`). The commit is packed with
`git archive`, uploaded to Scalingo and deployed as an archive; then the
command waits for the result and, if the build fails, shows the end of its
output. Uncommitted changes, untracked files, submodules and Git LFS
contents are not deployed; the command warns when they exist.

The deployment ID is printed on stdout; progress goes to stderr. Exit
status: 0 deployed, 1 failed, 2 usage or configuration error, 3 still
running when `--timeout` (default: 1800 seconds) passed. Neither the
timeout nor Ctrl-C stops the deployment itself.

```
scalingo-utils deploy my-app
scalingo-utils deploy my-app v1.4.2
SCALINGO_REGION=osc-secnum-fr1 scalingo-utils deploy my-app
```

With `--dry-run`, the commit is packed and the API token and the app are
checked with read-only requests; then the command prints what it would
upload and deploy, and stops. Nothing changes on Scalingo.

### From a private GitLab repository

```
scalingo-utils deploy --gitlab https://gitlab.com/group/project.git APP [REF]
```

Deploys `REF` of a GitLab repository instead of the local one; there need
not be a local clone. `REF` is a branch or tag, by default the default
branch. The commit is fetched into a temporary repository with a GitLab
deploy token, packed and deployed as above; Scalingo gets no access to
GitLab.

Create the token in the GitLab project under Settings, Repository, Deploy
tokens, with the `read_repository` scope only, and put its username and the
token in the environment:

| Variable | Meaning |
| --- | --- |
| `GITLAB_DEPLOY_USER` | Username of the deploy token, such as `gitlab+deploy-token-42` |
| `GITLAB_DEPLOY_TOKEN` | The deploy token |

The token reaches git through the environment, never on a command line,
and is sent to the given URL only: for this fetch, your git configuration
and credential helpers are ignored, redirects are not followed and only
HTTPS is allowed. This needs git 2.31 or later.

### Permissions

The token's user needs a role on the app that may deploy. Scalingo's
"Limited Collaborator" role may not be enough; use "Collaborator" if
starting the deployment fails with HTTP 403.

## Logs

```
scalingo-utils logs [-n N] [--filter FILTER] APP
```

Prints the `N` most recent log lines of the app (default: 100, up to
100000), with terminal escape sequences removed. `--filter` keeps the lines
of one container (`web-1`), one container type (`web`) or of the types that
match a simple pattern (`web|worker`). Following new lines as they come is
not supported.

```
scalingo-utils logs -n 2000 my-app > my-app.log
scalingo-utils logs --filter web my-app | less
```

## Show the configuration

```
scalingo-utils show-config
```

Lists each setting, its value and where it comes from: an environment
variable, the token file or the default. Tokens are shown by their first and
last characters only. Nothing is sent over the network. The exit status is
2 if a setting is unusable, for example a token file that others can read.

```
region        osc-fr1                           default
API URL       https://api.osc-fr1.scalingo.com  default
auth URL      https://auth.scalingo.com         default
API token     tk-us-...Xy7Q                     file /home/me/.config/scalingo/api-token
GitLab user   -                                 not set; only deploy --gitlab needs GITLAB_DEPLOY_USER
GitLab token  -                                 not set; only deploy --gitlab needs GITLAB_DEPLOY_TOKEN
```

## API token

The tools authenticate with an ordinary Scalingo API token (it starts with
`tk-us-`), created in the Scalingo dashboard on the API tokens page of your
profile. Store it in `~/.config/scalingo/api-token`, readable by you only;
this way it never reaches your shell history:

```
mkdir -p ~/.config/scalingo
(umask 077 && cat > ~/.config/scalingo/api-token)
```

Paste the token, press Enter, then Ctrl-D. A token file that group or
others can access is refused.

Where a file is impractical, as in CI jobs, put the token in the
`SCALINGO_API_TOKEN` environment variable instead; it takes precedence over
the file. Other processes of the same user can read environment variables,
so on a workstation prefer the file.

Scalingo tokens have no scopes: a token can do everything its user can do,
on every app that user can access. To limit the damage a leaked token can
do, create a separate Scalingo user, invite it as a collaborator on the
apps it needs only, and create the token as that user.

## Environment

Nothing has to be set for an app in the `osc-fr1` region with the token in
the default file.

| Variable | Meaning | Default |
| --- | --- | --- |
| `SCALINGO_API_TOKEN` | The API token; takes precedence over the file | not set |
| `SCALINGO_API_TOKEN_FILE` | File holding the API token on one line | `~/.config/scalingo/api-token` |
| `SCALINGO_REGION` | Region of the app: `osc-fr1` or `osc-secnum-fr1` | `osc-fr1` |
| `SCALINGO_API_URL` | Regional API, `https://HOST` without a path | `https://api.$SCALINGO_REGION.scalingo.com` |
| `SCALINGO_AUTH_URL` | Authentication API, `https://HOST` without a path | `https://auth.scalingo.com` |
| `GITLAB_DEPLOY_USER` | Username of a GitLab deploy token, for `deploy --gitlab` | not set |
| `GITLAB_DEPLOY_TOKEN` | The GitLab deploy token, for `deploy --gitlab` | not set |

## Development

Run the tests, which need no network access:

```
python3 -m unittest
```

GitHub Actions runs them on Python 3.11 and the newest Python for every
push and pull request to `master`.
