"""Validation rules for values from the command line, the environment and
the Scalingo API.

A rule pairs a compiled regular expression, anchored with \\A and \\Z, with
length bounds that are checked before the pattern runs. Every repetition
in the patterns is delimited by a character the next part cannot match,
so matching takes linear time.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    pattern: re.Pattern[str]
    min_length: int
    max_length: int

    def accepts(self, value: str) -> bool:
        return (self.min_length <= len(value) <= self.max_length
                and self.pattern.match(value) is not None)


def _rule(pattern: str, min_length: int, max_length: int) -> Rule:
    return Rule(re.compile(pattern, re.ASCII), min_length, max_length)


# Scalingo's rule for app names.
APP_NAME = _rule(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z", 6, 48)
REGION = _rule(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z", 1, 32)
# Scheme and host, optional port; no path, so paths can be appended.
BASE_URL = _rule(r"\Ahttps://[A-Za-z0-9.-]+(?::[0-9]{1,5})?\Z", 9, 255)
API_TOKEN = _rule(r"\A[A-Za-z0-9_-]+\Z", 8, 256)
# RFC 6750 b64token.
BEARER_TOKEN = _rule(r"\A[A-Za-z0-9._~+/-]+=*\Z", 16, 8192)
# A signed URL from the API: HTTPS and RFC 3986 characters only, so no
# whitespace, quotes or backslashes.
SIGNED_URL = _rule(r"\Ahttps://[A-Za-z0-9._~:/?#@!$&'()*+,;=%-]+\Z", 9, 4096)
# Retry-After in seconds; the HTTP-date form is not used.
RETRY_AFTER = _rule(r"\A[0-9]+\Z", 1, 5)
DECIMAL = _rule(r"\A[1-9][0-9]*\Z", 1, 6)
# Any git revision that cannot be taken for an option.
GIT_REF = _rule(r"\A[^-\s\x00-\x1f\x7f][^\s\x00-\x1f\x7f]*\Z", 1, 255)
# A full SHA-1 or SHA-256 commit ID, as printed by git rev-parse.
COMMIT_ID = _rule(r"\A(?:[0-9a-f]{40}|[0-9a-f]{64})\Z", 40, 64)
DEPLOYMENT_ID = _rule(r"\A[A-Za-z0-9-]+\Z", 1, 64)
DEPLOYMENT_STATUS = _rule(r"\A[a-z]+(?:-[a-z]+)*\Z", 1, 32)
# A GitLab repository: HTTPS, a host and a path; no credentials, query or
# "." and ".." segments.
GITLAB_REPO_URL = _rule(
    r"\Ahttps://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)+\Z", 10, 2048)
# A deploy token's username, such as gitlab+deploy-token-42, and the token.
GITLAB_USER = _rule(r"\A[A-Za-z0-9_][A-Za-z0-9._+-]*\Z", 1, 255)
GITLAB_TOKEN = _rule(r"\A[A-Za-z0-9_-]+\Z", 8, 256)
# A log filter for Scalingo: a container name or type, or a simple pattern
# such as "web|worker" that Scalingo evaluates. Printable ASCII, no spaces.
LOG_FILTER = _rule(r"\A[!-~]+\Z", 1, 100)

# A .gitattributes line that routes files through Git LFS. Bounded by
# whitespace or line ends; used with search().
LFS_ATTRIBUTE = re.compile(r"(?:^|[ \t])filter=lfs(?:[ \t]|$)", re.MULTILINE)

# Terminal escape sequences, and control characters other than tab and
# newline. A scanning pattern for re.sub, not a validation rule.
TERMINAL_CONTROL = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]")
