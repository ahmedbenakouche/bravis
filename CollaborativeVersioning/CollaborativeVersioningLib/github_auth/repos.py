"""Auth session, repository create/list/open/delete.

Loaded into CollaborativeVersioningLib.github_auth shared namespace.
"""

def merge_remote_and_local_repos(login: str, remote_repos: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Union of GitHub repos and local clones; local-only entries get ``local_only=True``."""
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in remote_repos or []:
        if not isinstance(item, dict):
            continue
        full_name = str(item.get("full_name") or "").strip()
        if not full_name or full_name.lower() in seen:
            continue
        seen.add(full_name.lower())
        entry = dict(item)
        entry["local_only"] = False
        merged.append(entry)
    for full_name in list_local_project_full_names(login):
        key = full_name.lower()
        if key in seen:
            continue
        seen.add(key)
        merged.append(
            {
                "full_name": full_name,
                "private": True,
                "can_push": False,
                "role": "local",
                "local_only": True,
            }
        )
    merged.sort(key=lambda item: str(item.get("full_name") or "").lower())
    return merged

def sanitize_repo_name(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", (name or "").strip())
    slug = slug.strip(".-")
    if not slug:
        raise GitHubAuthError("Project name must contain letters or numbers.")
    return slug[:100]

def token_scopes() -> list[str] | None:
    """Return OAuth scopes for the current GitHub CLI token, if they can be read."""
    result = _run_gh(["api", "-i", "user"], timeout=30)
    text = "%s\n%s" % (result.stdout or "", result.stderr or "")
    for line in text.splitlines():
        if line.lower().startswith("x-oauth-scopes:"):
            raw = line.split(":", 1)[1]
            return [part.strip().strip("'\"") for part in raw.split(",") if part.strip()]
    status = _run_gh(["auth", "status"], timeout=30)
    status_text = "%s\n%s" % (status.stdout or "", status.stderr or "")
    for line in status_text.splitlines():
        if "token scopes:" in line.lower():
            raw = line.split(":", 1)[1]
            return [part.strip().strip("'\"") for part in raw.split(",") if part.strip()]
    return None

def has_delete_repo_scope() -> bool | None:
    scopes = token_scopes()
    if scopes is None:
        return None
    return "delete_repo" in scopes

def _is_missing_delete_scope(detail: str) -> bool:
    lowered = (detail or "").lower()
    return "delete_repo" in lowered or "must have admin rights to repository" in lowered

def open_delete_permission_window() -> None:
    """Open `gh auth refresh` in a visible console so delete_repo can be granted."""
    gh = find_gh()
    if not gh:
        raise GitHubAuthError(missing_tools_message())
    args = [
        gh,
        "auth",
        "refresh",
        "--hostname",
        GITHUB_HOST,
        "--scopes",
        "repo,delete_repo",
    ]
    if os.name == "nt":
        command = 'cmd.exe /c start "GitHub delete permission" ' + subprocess.list2cmdline(args)
        subprocess.Popen(command, shell=True)
        return
    subprocess.Popen(args, start_new_session=True)

def current_login() -> str | None:
    """Return the signed-in GitHub login.

    Uses the network API when possible. If GitHub is unreachable, falls back to the
    local GitHub CLI auth status so offline Open/Save still know who you are.
    Raises ``GitHubOfflineError`` only when there is no usable local login either.
    """
    result = _run_gh(["api", "user"], timeout=30)
    if result.returncode == 0:
        try:
            payload = json.loads(result.stdout or "{}")
        except json.JSONDecodeError:
            payload = {}
        login = payload.get("login")
        if login:
            return str(login)
    detail = (result.stderr or result.stdout or "").strip()
    local_login = _login_from_auth_status()
    if looks_like_offline_error(detail):
        if local_login:
            return local_login
        raise GitHubOfflineError(offline_message())
    # API failed for another reason (token expired, etc.) — still try local identity.
    if local_login:
        return local_login
    return None

def logout_github_cli(login: str | None = None) -> None:
    """Sign GitHub CLI out of github.com so another account can sign in."""
    args = ["auth", "logout", "--hostname", GITHUB_HOST]
    if login:
        args.extend(["--user", str(login)])
    result = _run_gh([*args, "--yes"], timeout=40, stdin_text="Y\n")
    combined = "%s\n%s" % (result.stdout or "", result.stderr or "")
    if result.returncode != 0 and "unknown flag" in combined.lower():
        result = _run_gh(args, timeout=40, stdin_text="Y\n")
    if result.returncode != 0:
        result = _run_gh(args, timeout=40, stdin_text="Y\n")
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise GitHubAuthError("Could not sign out of GitHub.\n%s" % detail[:400])

def list_accessible_repos(login: str) -> list[dict[str, Any]]:
    result = _run_gh(
        ["api", "--paginate", "user/repos?affiliation=owner,collaborator&per_page=100"],
        timeout=90,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise_github_cli_error(detail, "Could not list GitHub repositories.")
    try:
        chunk = json.loads(result.stdout or "[]")
    except json.JSONDecodeError as error:
        raise GitHubAuthError("GitHub CLI returned invalid repository data.") from error
    if not isinstance(chunk, list):
        raise GitHubAuthError("Unexpected repository list from GitHub CLI.")
    repos = []
    for item in chunk:
        if not isinstance(item, dict):
            continue
        permissions = item.get("permissions") or {}
        owner_login = (item.get("owner") or {}).get("login", "")
        full_name = item.get("full_name") or ""
        if not full_name:
            continue
        repos.append(
            {
                "full_name": full_name,
                "private": bool(item.get("private")),
                "can_push": bool(permissions.get("push")),
                "role": "owner" if owner_login == login else "collaborator",
            }
        )
    repos.sort(key=lambda item: item["full_name"].lower())
    return repos

def github_project_exists(full_name: str) -> bool:
    result = _run_gh(["repo", "view", full_name, "--json", "name"], timeout=30)
    return result.returncode == 0

def create_private_repository(name: str, description: str = "") -> dict[str, Any]:
    """Create a private GitHub repo under the signed-in account and clone it locally."""
    ensure_tools()
    login = current_login()
    if not login:
        raise GitHubNotSignedInError(not_signed_in_message())
    slug = sanitize_repo_name(name)
    full_name = "%s/%s" % (login, slug)
    dest = local_project_dir(full_name, login)
    parent_dir = os.path.dirname(dest)
    os.makedirs(parent_dir, exist_ok=True)
    if github_project_exists(full_name):
        raise GitHubAuthError("A project named %s already exists." % full_name)
    if os.path.exists(dest):
        remove_local_project_dir(dest)
    args = ["repo", "create", slug, "--private", "--clone"]
    if description.strip():
        args.extend(["--description", description.strip()])
    result = _run_gh(args, timeout=120, cwd=parent_dir)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise_github_cli_error(detail, "Could not create the project.")
    if not os.path.isdir(dest):
        raise GitHubAuthError("The project was created on GitHub but was not cloned to:\n%s" % dest)
    _configure_repo_identity(dest, login)
    repos = list_accessible_repos(login)
    created = next((item for item in repos if item.get("full_name") == full_name), None)
    if created is None:
        created = {
            "full_name": full_name,
            "private": True,
            "can_push": True,
            "role": "owner",
        }
        repos.append(created)
        repos.sort(key=lambda item: item["full_name"].lower())
    created["local_path"] = dest
    return created

def connect_session() -> dict[str, Any]:
    ensure_tools()
    login = current_login()
    if not login:
        raise GitHubNotSignedInError(not_signed_in_message())
    return {"login": login, "repos": list_accessible_repos(login)}

def open_or_update_local_project(full_name: str, mode: str = "update") -> str:
    """Clone the GitHub project locally, or open/update the existing local copy."""
    ensure_tools()
    login = current_login()
    if not login:
        raise GitHubNotSignedInError(not_signed_in_message())
    dest = local_project_dir(full_name, login)
    parent = os.path.dirname(dest)
    os.makedirs(parent, exist_ok=True)
    git_dir = os.path.join(dest, ".git")
    if os.path.isdir(git_dir) and mode == "local":
        _configure_repo_identity(dest, login)
        return dest
    if os.path.isdir(git_dir) and mode != "replace":
        _update_local_from_origin(dest)
        _configure_repo_identity(dest, login)
        return dest
    if os.path.exists(dest):
        remove_local_project_dir(dest)
    result = _run_gh(["repo", "clone", full_name, dest], timeout=300)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise_github_cli_error(detail, "Could not open the project.")
    if not os.path.isdir(dest):
        raise GitHubAuthError("The project was not copied to:\n%s" % dest)
    _configure_repo_identity(dest, login)
    return dest

def delete_remote_owned_repository(full_name: str) -> None:
    """Delete the GitHub repository (owner only). Does not touch the local folder."""
    ensure_tools()
    login = current_login()
    if not login:
        raise GitHubNotSignedInError(not_signed_in_message())
    owner, _, repo = full_name.partition("/")
    if owner != login or not repo:
        raise GitHubAuthError("Only the owner can delete this project.")
    result = _run_gh(["repo", "delete", full_name, "--yes"], timeout=60)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        if _is_missing_delete_scope(detail):
            raise GitHubMissingDeletePermissionError(
                "GitHub needs an extra permission to delete a project."
            )
        raise_github_cli_error(detail, "Could not delete the project.")

def _split_project_name(full_name: str) -> tuple[str, str]:
    owner, _, repo = (full_name or "").partition("/")
    if not owner or not repo:
        raise GitHubAuthError("Invalid project name: %s" % full_name)
    return owner, repo

def normalize_github_username(username: str) -> str:
    return (username or "").strip().lstrip("@")

def github_username_search_args(prefix: str) -> list[str] | None:
    query = normalize_github_username(prefix)
    if len(query) < 2 or not re.match(r"^[A-Za-z0-9-]{2,39}$", query):
        return None
    return ["api", "search/users?q=%s+in:login&per_page=8" % query]

def parse_github_username_search(raw: str, prefix: str) -> list[str]:
    query = normalize_github_username(prefix)
    try:
        payload = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return []
    if not isinstance(payload, dict):
        return []
    items = payload.get("items")
    if not isinstance(items, list):
        return []
    names = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        login = str(item.get("login") or "").strip()
        key = login.lower()
        if not login or key in seen:
            continue
        seen.add(key)
        names.append(login)
    names.sort(key=lambda login: (not login.lower().startswith(query.lower()), login.lower()))
    return names

def suggest_github_usernames(prefix: str) -> list[str]:
    """GitHub usernames that match what the owner is typing. Empty on failure."""
    args = github_username_search_args(prefix)
    if not args:
        return []
    try:
        result = _run_gh_blocking(args, timeout=8)
        if result.returncode != 0:
            return []
        return parse_github_username_search(result.stdout or "", prefix)
    except (GitHubAuthError, OSError, ValueError, subprocess.TimeoutExpired):
        return []

