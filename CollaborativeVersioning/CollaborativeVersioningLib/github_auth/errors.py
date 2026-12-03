"""GitHub / Git error types and clinician-facing messages.

Loaded into CollaborativeVersioningLib.github_auth shared namespace.
"""

class GitHubAuthError(RuntimeError):
    pass

class GitHubNotSignedInError(GitHubAuthError):
    pass

class GitHubOfflineError(GitHubAuthError):
    """GitHub/Git could not be reached (no internet, DNS, etc.)."""

class GitHubMissingProjectError(GitHubAuthError):
    """Remote project looks gone (deleted) or this account can no longer access it."""

class GitHubMissingDeletePermissionError(GitHubAuthError):
    pass

def offline_message() -> str:
    return (
        "Cannot reach GitHub.\n\n"
        "Check your internet connection, then try again."
    )

def missing_project_message() -> str:
    return (
        "This project may no longer exist on GitHub "
        "(or you may no longer have access).\n\n"
        "Ask the project owner."
    )

def looks_like_missing_project_error(text: str) -> bool:
    """True for deleted / inaccessible GitHub repositories (often the same 404)."""
    lower = (text or "").lower()
    if not lower.strip():
        return False
    # Do not steal username-lookup failures.
    if "github user not found" in lower or "user not found:" in lower:
        return False
    markers = (
        "may no longer exist on github",
        "could not resolve to a repository",
        "repository not found",
        "not found (http 404)",
        "http 404",
        '"status": "404"',
        '"status":"404"',
        "returned error: 404",
        "error: 404",
    )
    if any(marker in lower for marker in markers):
        return True
    # git: fatal: repository 'https://github.com/owner/repo.git/' not found
    if "repository '" in lower and "github.com" in lower and "not found" in lower:
        return True
    if "not found" in lower and ("repos/" in lower or "github.com" in lower):
        # Avoid generic "file not found" / path noise without GitHub context.
        if "no such file" in lower or "cannot find the path" in lower:
            return False
        return True
    return False

def looks_like_offline_error(text: str) -> bool:
    """True when CLI/Git stderr (or our own message) points to no network / unreachable GitHub."""
    lower = (text or "").lower()
    if not lower.strip():
        return False
    # Missing/deleted repo is not "offline" (GitHub answered with 404).
    if looks_like_missing_project_error(lower):
        return False
    markers = (
        "cannot reach github",
        "no internet connection",
        "could not resolve host",
        "unable to resolve host",
        "name or service not known",
        "nodename nor servname provided",
        "temporary failure in name resolution",
        "no such host",
        "getaddrinfo failed",
        "getaddrinfo(",
        "dial tcp",
        "connectex:",
        "network is unreachable",
        "no route to host",
        "failed to connect to",
        "error connecting to api.github.com",
        "couldn't connect to server",
        "could not connect to the server",
        "could not connect to server",
        "connection timed out",
        "i/o timeout",
        "tls handshake timeout",
        "handshake timeout",
        "server misbehaving",
        "github cli timed out",
        "errno 11001",
        "winerror 10060",
        "winerror 10061",
        "winerror 11001",
    )
    if any(marker in lower for marker in markers):
        return True
    # git fetch/push often: unable to access 'https://github.com/.../'
    if "unable to access" in lower and "github.com" in lower:
        authish = (
            "authentication failed",
            "permission denied",
            "write access",
            "403",
            "401",
            "invalid username",
            "access denied",
        )
        if any(part in lower for part in authish):
            return False
        return True
    return False

def is_offline_error(error) -> bool:
    if isinstance(error, GitHubOfflineError):
        return True
    return looks_like_offline_error(str(error or ""))

def is_missing_project_error(error) -> bool:
    if isinstance(error, GitHubMissingProjectError):
        return True
    return looks_like_missing_project_error(str(error or ""))

def user_facing_github_error(error) -> str:
    """Map any GitHub/Git failure to a clinician-facing string."""
    if is_offline_error(error):
        return offline_message()
    if is_missing_project_error(error):
        return missing_project_message()
    return str(error or "").strip() or "Something went wrong talking to GitHub."

def raise_github_cli_error(detail: str, fallback: str) -> None:
    """Raise Offline, missing-project, or a normal GitHubAuthError from CLI/Git stderr."""
    if looks_like_offline_error(detail) or looks_like_offline_error(fallback):
        raise GitHubOfflineError(offline_message())
    if looks_like_missing_project_error(detail) or looks_like_missing_project_error(fallback):
        raise GitHubMissingProjectError(missing_project_message())
    detail = (detail or "").strip()
    if detail:
        raise GitHubAuthError("%s\n%s" % (fallback, detail[:400]))
    raise GitHubAuthError(fallback)

def missing_tools_message() -> str:
    return (
        "Git and GitHub CLI (gh) must be installed on this computer.\n\n"
        "A technician can install them once, for example in PowerShell:\n"
        "  winget install --id Git.Git -e --source winget\n"
        "  winget install --id GitHub.cli -e --source winget\n\n"
        "Close and reopen 3D Slicer afterwards."
    )

def not_signed_in_message() -> str:
    return "GitHub CLI is not signed in on this computer."

def _share_failure_message(detail: str) -> str:
    if looks_like_offline_error(detail):
        return offline_message()
    if looks_like_missing_project_error(detail):
        return missing_project_message()
    lower = (detail or "").lower()
    if (
        "non-fast-forward" in lower
        or "failed to push some refs" in lower
        or "updates were rejected" in lower
    ):
        return (
            "Could not share. The shared project has versions that are not on this computer.\n\n"
            "Open Compare with shared first (bell / notifications), resolve the differences, "
            "then share again."
        )
    if "permission" in lower or "403" in lower or "write access" in lower:
        return "Could not share. This project is read-only for your account."
    return "Could not share the project yet.\n%s" % (detail or "")[:400]

def _raise_share_failure(detail: str) -> None:
    message = _share_failure_message(detail)
    if looks_like_offline_error(message) or looks_like_offline_error(detail):
        raise GitHubOfflineError(offline_message())
    if looks_like_missing_project_error(message) or looks_like_missing_project_error(detail):
        raise GitHubMissingProjectError(missing_project_message())
    raise GitHubAuthError(message)

