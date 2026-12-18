"""Command-line interface: arguments, configuration and exit status."""

import argparse
import os
import sys
from collections.abc import Callable

from . import __version__, config, deploy, logs, rules, show_config
from .api import Client
from .config import load_config
from .console import note
from .errors import ScalingoError, UsageError

EXIT_USAGE = 2
EXIT_INTERRUPTED = 130

EPILOG = """\
environment:
  SCALINGO_API_TOKEN       the API token; takes precedence over the file
  SCALINGO_API_TOKEN_FILE  file holding the API token on one line, readable
                           by you only (default: ~/.config/scalingo/api-token)
  SCALINGO_REGION          osc-fr1 (default) or osc-secnum-fr1
  SCALINGO_API_URL         default: https://api.$SCALINGO_REGION.scalingo.com
  SCALINGO_AUTH_URL        default: https://auth.scalingo.com
  GITLAB_DEPLOY_USER       username of a GitLab deploy token (deploy --gitlab)
  GITLAB_DEPLOY_TOKEN      the GitLab deploy token (deploy --gitlab)

API token:
  An ordinary Scalingo API token (tk-us-...), created in the Scalingo
  dashboard on the API tokens page of your profile. It can do everything
  its user can do. To limit that, create a separate Scalingo user that is a
  collaborator on the needed apps only, and create the token as that user.

exit status:
  0 success, 1 failure, 2 usage or configuration error,
  3 deploy: still running when --timeout passed, 130 interrupted
"""


DEPLOY_DESCRIPTION = """\
Pack one commit of the git repository in the current directory, or of a
GitLab repository with --gitlab, with git archive; upload it to Scalingo,
start an archive deployment and wait for the result. Uncommitted changes,
untracked files, submodules and Git LFS contents are not deployed. On
failure, the end of the build output is shown. The deployment ID is printed
on stdout; progress goes to stderr.
"""

SHOW_CONFIG_DESCRIPTION = """\
Show each setting, where it comes from (an environment variable, the token
file or the default) and what is wrong with it. Tokens are shown by their
first and last characters only. Nothing is sent over the network. The exit
status is 2 if a setting is unusable.
"""

LOGS_DESCRIPTION = """\
Print the most recent log lines of an app on stdout, with terminal escape
sequences removed. Following new lines as they come (like tail -f) is not
supported.
"""


def checked(rule: rules.Rule, what: str) -> Callable[[str], str]:
    """An argparse type that accepts only values the rule accepts."""
    def parse(value: str) -> str:
        if not rule.accepts(value):
            raise argparse.ArgumentTypeError(f"invalid {what}: {value!r}")
        return value
    return parse


def integer(low: int, high: int) -> Callable[[str], int]:
    def parse(value: str) -> int:
        if not rules.DECIMAL.accepts(value) or not low <= int(value) <= high:
            raise argparse.ArgumentTypeError(f"must be a whole number from {low} to {high}")
        return int(value)
    return parse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scalingo-utils",
        description="Tools for Scalingo apps that use only the Scalingo HTTP API.",
        epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(title="commands", metavar="COMMAND", required=True)
    app_name = checked(rules.APP_NAME, "app name")

    deploy_parser = commands.add_parser(
        "deploy", help="deploy a commit of the local or a GitLab repository",
        description=DEPLOY_DESCRIPTION,
        epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    deploy_parser.add_argument("app", metavar="APP", type=app_name,
                               help="name of the Scalingo app")
    deploy_parser.add_argument("ref", metavar="REF", nargs="?", default="HEAD",
                               type=checked(rules.GIT_REF, "git revision"),
                               help="branch, tag or commit to deploy (default: HEAD)")
    deploy_parser.add_argument("--dry-run", action="store_true",
                               help="pack the commit and check the token and the "
                                    "app, then print what would be done; nothing "
                                    "is uploaded or deployed")
    deploy_parser.add_argument("--gitlab", metavar="REPO_URL",
                               type=checked(rules.GITLAB_REPO_URL, "GitLab repository URL"),
                               help="deploy REF of this GitLab repository instead of "
                                    "the local one, such as https://gitlab.com/group/"
                                    "project.git; REF defaults to its default branch. "
                                    "Needs GITLAB_DEPLOY_USER and GITLAB_DEPLOY_TOKEN")
    deploy_parser.add_argument("--no-wait", action="store_true",
                               help="exit once the deployment has started")
    deploy_parser.add_argument("-t", "--timeout", metavar="SECONDS",
                               type=integer(60, 86400), default=deploy.DEFAULT_TIMEOUT,
                               help="how long to wait for the result, 60 to 86400 "
                                    "(default: %(default)s); the deployment "
                                    "continues after it")
    deploy_parser.set_defaults(command=lambda args: deploy.run(
        connect(), args.app, args.ref, wait=not args.no_wait, timeout=args.timeout,
        dry_run=args.dry_run, gitlab=gitlab_source(args.gitlab)))

    logs_parser = commands.add_parser(
        "logs", help="print the most recent log lines of an app",
        description=LOGS_DESCRIPTION,
        epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    logs_parser.add_argument("app", metavar="APP", type=app_name,
                             help="name of the Scalingo app")
    logs_parser.add_argument("-n", "--lines", metavar="N",
                             type=integer(1, logs.MAX_LINES), default=logs.DEFAULT_LINES,
                             help=f"how many lines, 1 to {logs.MAX_LINES} "
                                  "(default: %(default)s)")
    logs_parser.add_argument("--filter", metavar="FILTER",
                             type=checked(rules.LOG_FILTER, "filter"),
                             help="only lines of one container (web-1), one "
                                  "container type (web), or types matching a "
                                  "simple pattern (web|worker)")
    logs_parser.set_defaults(command=lambda args: logs.run(
        connect(), args.app, args.lines, args.filter))

    show_config_parser = commands.add_parser(
        "show-config", help="show the settings and where they come from",
        description=SHOW_CONFIG_DESCRIPTION,
        epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    show_config_parser.set_defaults(command=lambda args: show_config.run(os.environ))
    return parser


def connect() -> Client:
    """A client for the configuration in the environment."""
    return Client(load_config(os.environ))


def gitlab_source(url: str | None) -> deploy.GitLabSource | None:
    """The GitLab repository to deploy from, with the deploy token from the
    environment; None to deploy from the local repository."""
    if url is None:
        return None
    return deploy.GitLabSource(url, config.gitlab_user(os.environ).value,
                               config.gitlab_token(os.environ).value)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.command(args)
    except UsageError as err:
        note(f"error: {err}")
        return EXIT_USAGE
    except ScalingoError as err:
        note(f"error: {err}")
        return 1
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        # The reader went away, as with "| head"; say nothing more on stdout.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
