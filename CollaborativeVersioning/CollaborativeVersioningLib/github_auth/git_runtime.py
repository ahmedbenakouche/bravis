"""Git/GitHub CLI runners, workspace paths, checkout helpers.

Loaded into CollaborativeVersioningLib.github_auth shared namespace.
"""

def set_wait_callback(callback) -> None:
    """Called while Git/GitHub CLI is running so the UI can keep a busy animation alive."""
    global _wait_callback
    _wait_callback = callback

def _pump_wait() -> None:
    callback = _wait_callback
    if callback is not None:
        callback()

def default_workspace_dir() -> str:
    """Fixed clone root — clinicians are not asked to pick a folder.

    Per-user clones live under ``{workspace}/{github_login}/{owner}/{repo}``.
    """
    return os.path.join(os.path.expanduser("~"), "Documents", WORKSPACE_FOLDER_NAME)

def _safe_login_folder(login: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", (login or "").strip()).strip(".-") or "user"

def local_project_dir(full_name: str, login: str | None = None) -> str:
    """Local clone path for the signed-in GitHub user (isolated per account on a shared PC)."""
    owner, _, repo = full_name.partition("/")
    if not owner or not repo:
        raise GitHubAuthError("Invalid project name: %s" % full_name)
    user = str(login or current_login() or "").strip()
    if not user:
        raise GitHubNotSignedInError(not_signed_in_message())
    return os.path.join(default_workspace_dir(), _safe_login_folder(user), owner, repo)

def list_local_project_full_names(login: str) -> list[str]:
    """Return owner/repo names cloned under this user's local workspace folder."""
    user = _safe_login_folder(login)
    root = os.path.join(default_workspace_dir(), user)
    if not user or not os.path.isdir(root):
        return []
    names: list[str] = []
    try:
        owners = sorted(os.listdir(root))
    except OSError:
        return []
    for owner in owners:
        owner_path = os.path.join(root, owner)
        if not os.path.isdir(owner_path) or owner.startswith("."):
            continue
        try:
            repos = sorted(os.listdir(owner_path))
        except OSError:
            continue
        for repo in repos:
            dest = os.path.join(owner_path, repo)
            if os.path.isdir(os.path.join(dest, ".git")):
                names.append("%s/%s" % (owner, repo))
    return names

def _windows_create_no_window():
    if os.name != "nt":
        return {}
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}

def _which(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    if os.name != "nt":
        return None
    extra = [
        os.path.expandvars(r"%ProgramFiles%\GitHub CLI\gh.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\GitHub CLI\gh.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\GitHub CLI\gh.exe"),
        os.path.expandvars(r"%ProgramFiles%\Git\cmd\git.exe"),
        os.path.expandvars(r"%ProgramFiles%\Git\bin\git.exe"),
    ]
    for path in extra:
        if path and os.path.isfile(path):
            if name.lower() in os.path.basename(path).lower():
                return path
    return None

def find_git() -> str | None:
    return _which("git")

def find_gh() -> str | None:
    return _which("gh")

def _run_captured(
    command: list[str],
    timeout: int,
    cwd: str | None,
    timeout_label: str,
    stdin_text: str | None = None,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["GH_PAGER"] = ""
    env["GIT_PAGER"] = ""
    env["GH_PROMPT_DISABLED"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    if env_extra:
        env.update(env_extra)
    stdin = subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL
    try:
        process = subprocess.Popen(
            command,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=cwd,
            env=env,
            **_windows_create_no_window(),
        )
    except OSError as error:
        raise GitHubAuthError("Could not run %s: %s" % (timeout_label, error)) from error
    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []

    def _drain(stream, chunks: list[str]) -> None:
        try:
            chunks.append(stream.read() or "")
        except Exception:
            chunks.append("")

    readers = [
        threading.Thread(target=_drain, args=(process.stdout, stdout_chunks)),
        threading.Thread(target=_drain, args=(process.stderr, stderr_chunks)),
    ]
    for reader in readers:
        reader.daemon = True
        reader.start()
    if stdin_text is not None:
        try:
            process.stdin.write(stdin_text)
            process.stdin.close()
        except OSError:
            pass
    start = time.time()
    while True:
        remaining = timeout - (time.time() - start)
        if remaining <= 0:
            process.kill()
            for reader in readers:
                reader.join(timeout=1)
            # Network waits are the usual cause; surface as the unified offline message.
            if "github" in (timeout_label or "").lower() or "git" in (timeout_label or "").lower():
                raise GitHubOfflineError(offline_message())
            raise GitHubAuthError("%s timed out." % timeout_label)
        if process.poll() is not None:
            for reader in readers:
                reader.join(timeout=2)
            return subprocess.CompletedProcess(
                command,
                process.returncode,
                "".join(stdout_chunks),
                "".join(stderr_chunks),
            )
        _pump_wait()
        time.sleep(0.05)

def _run_gh(
    args: list[str],
    timeout: int = 60,
    cwd: str | None = None,
    stdin_text: str | None = None,
) -> subprocess.CompletedProcess:
    gh = find_gh()
    if not gh:
        raise GitHubAuthError(missing_tools_message())
    return _run_captured([gh, *args], timeout, cwd, "GitHub CLI", stdin_text=stdin_text)

def _run_gh_blocking(args: list[str], timeout: int = 25) -> subprocess.CompletedProcess:
    """Hard timeout, no Qt event pumping. Use for short API calls started from a dialog."""
    gh = find_gh()
    if not gh:
        raise GitHubAuthError(missing_tools_message())
    env = os.environ.copy()
    env["GH_PAGER"] = ""
    env["GIT_PAGER"] = ""
    env["GH_PROMPT_DISABLED"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        return subprocess.run(
            [gh, *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            env=env,
            **_windows_create_no_window(),
        )
    except subprocess.TimeoutExpired as error:
        raise GitHubOfflineError(offline_message()) from error

def ensure_tools() -> None:
    if not find_git() or not find_gh():
        raise GitHubAuthError(missing_tools_message())
    git_probe = subprocess.run(
        [find_git(), "--version"],
        capture_output=True,
        text=True,
        timeout=20,
        **_windows_create_no_window(),
    )
    if git_probe.returncode != 0:
        raise GitHubAuthError(missing_tools_message())
    gh_probe = _run_gh(["--version"], timeout=20)
    if gh_probe.returncode != 0:
        raise GitHubAuthError(missing_tools_message())

def _is_under_workspace(path: str) -> bool:
    workspace = os.path.abspath(default_workspace_dir())
    target = os.path.abspath(path)
    try:
        return os.path.commonpath([workspace, target]) == workspace
    except ValueError:
        return False

def _make_tree_writable(path: str) -> None:
    if not os.path.exists(path):
        return
    for root, dirs, files in os.walk(path):
        for name in dirs + files:
            target = os.path.join(root, name)
            try:
                os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
            except OSError:
                pass
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass

def _rmtree_force(path: str) -> None:
    def _on_error(func, target, _exc):
        try:
            os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
            func(target)
        except OSError:
            pass

    try:
        shutil.rmtree(path, onexc=_on_error)
    except TypeError:
        shutil.rmtree(path, onerror=lambda func, target, _exc: _on_error(func, target, None))

def remove_local_project_dir(path: str) -> None:
    """Delete a local project folder. Windows git files are often read-only."""
    if not path or not os.path.exists(path):
        return
    if not _is_under_workspace(path):
        raise GitHubAuthError("Could not remove the local folder.")
    last_error = None
    for _attempt in range(6):
        try:
            _make_tree_writable(path)
            if os.path.isdir(path):
                _rmtree_force(path)
            elif os.path.exists(path):
                os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
                os.remove(path)
            if not os.path.exists(path):
                return
        except OSError as error:
            last_error = error
        time.sleep(0.4)
    detail = str(last_error) if last_error else path
    raise GitHubAuthError("Could not remove the local folder:\n%s" % detail)

def _configure_repo_identity(repo_dir: str, login: str) -> None:
    git = find_git()
    if not git:
        return
    email = "%s@users.noreply.github.com" % login
    for key, value in (("user.name", login), ("user.email", email)):
        subprocess.run(
            [git, "config", key, value],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            timeout=20,
            **_windows_create_no_window(),
        )

def _run_git(
    args: list[str],
    cwd: str,
    timeout: int = 120,
    stdin_text: str | None = None,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    git = find_git()
    if not git:
        raise GitHubAuthError(missing_tools_message())
    return _run_captured(
        [git, *args],
        timeout,
        cwd,
        "Git",
        stdin_text=stdin_text,
        env_extra=env_extra,
    )

def _stage_and_commit(repo_dir: str, message: str, fail_prefix: str) -> None:
    login = current_login()
    if login:
        _configure_repo_identity(repo_dir, login)
    add = _run_git(["add", "-A"], cwd=repo_dir)
    if add.returncode != 0:
        raise GitHubAuthError("Could not add project files.\n%s" % (add.stderr or add.stdout or "")[:400])
    status = _run_git(["status", "--porcelain"], cwd=repo_dir, timeout=30)
    if status.returncode == 0 and not (status.stdout or "").strip():
        raise GitHubAuthError("No new changes to save.")
    commit = _run_git(["commit", "-m", message], cwd=repo_dir)
    if commit.returncode != 0:
        detail = (commit.stderr or commit.stdout or "").strip()
        if "nothing to commit" in detail.lower():
            raise GitHubAuthError("No new changes to save.")
        raise GitHubAuthError("%s\n%s" % (fail_prefix, detail[:400]))

def _abort_rebase_if_any(repo_dir: str) -> None:
    git_dir = os.path.join(repo_dir, ".git")
    if os.path.isdir(os.path.join(git_dir, "rebase-merge")) or os.path.isdir(
        os.path.join(git_dir, "rebase-apply")
    ):
        _run_git(["rebase", "--abort"], cwd=repo_dir, timeout=60)

def _commit_tree_with_parent(
    repo_dir: str, tree_sha: str, parent_sha: str, message: str
) -> str:
    """Create a commit with an exact tree (snapshot) and one parent."""
    commit = _run_git(
        [
            "commit-tree",
            tree_sha,
            "-p",
            parent_sha,
            "-m",
            message or "New version",
        ],
        cwd=repo_dir,
        timeout=30,
    )
    new_sha = (commit.stdout or "").strip()
    if commit.returncode != 0 or not new_sha:
        detail = (commit.stderr or commit.stdout or "").strip()
        raise GitHubAuthError("Could not delete that version.\n%s" % detail[:400])
    return new_sha

def checkout_local_version(
    repo_dir: str,
    sha: str,
    lane: str = "main",
    *,
    attach_branch: bool = True,
) -> None:
    """Point HEAD at this version and sync the full worktree (Switch).

    When the target is an older commit on the same lane, leave the branch tip
    where it is (detached HEAD) so later unshared versions stay on that line.
    Switching to the tip (or ahead) attaches the branch again.

    ``attach_branch=False`` (Compare / temporary loads): always detach — never
    rewrite lane tips via ``branch -f``.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    if not sha:
        raise GitHubAuthError("Could not switch version.")
    target = _git_rev_parse(repo_dir, sha) or str(sha).strip()
    if not attach_branch:
        _checkout_detached_at(repo_dir, target)
        return
    branch = git_branch_for_history_lane(lane)
    head = _git_rev_parse(repo_dir, "HEAD")
    current = _current_branch_name(repo_dir)
    tip = _git_rev_parse(repo_dir, "refs/heads/%s" % branch)
    if head == target and current == branch:
        # HEAD already names this tip, but the worktree may still hold another
        # version's files (update-ref while on the branch moves HEAD only —
        # tip-conflict Apply hit this and reloaded the old local cubes).
        reset = _run_git(["reset", "--hard", target], cwd=repo_dir, timeout=180)
        if reset.returncode != 0:
            detail = (reset.stderr or reset.stdout or "").strip()
            raise GitHubAuthError(
                "Could not update the local project.\n%s" % detail[:400]
            )
        return
    # Already viewing this older commit with tip preserved.
    if (
        head == target
        and not current
        and tip
        and tip != target
        and _is_ancestor(repo_dir, target, tip)
    ):
        return
    # Older version on this lane: load it without moving the tip (keeps main/2–3).
    if tip and tip != target and _is_ancestor(repo_dir, target, tip):
        _checkout_detached_at(repo_dir, target)
        return
    # Review lanes: never ``branch -f`` onto a commit that is already another
    # review branch's tip (stolen tip / wrong Version-tree label). View detached.
    if branch != "main" and tip != target:
        owners = [
            name
            for name in _review_branches_at_tip(repo_dir, target)
            if name != branch
        ]
        if owners:
            _checkout_detached_at(repo_dir, target)
            return
        # Diverged from this lane's tip (not a fast-forward): keep tip intact.
        if tip and not _is_ancestor(repo_dir, tip, target):
            _checkout_detached_at(repo_dir, target)
            return
    _checkout_branch_at(repo_dir, branch, target)

def _cv_seg_digests(manifest: dict) -> set[str]:
    """Content-addressed block hashes referenced by a cube-store manifest."""
    out: set[str] = set()
    chunks = manifest.get("chunks") if isinstance(manifest, dict) else None
    if not isinstance(chunks, dict):
        return out
    for raw in chunks.values():
        digest = str(raw or "").strip().lower()
        if len(digest) >= 2:
            out.add(digest)
    return out

def _git_rev_parse(repo_dir: str, ref: str) -> str:
    if not ref:
        return ""
    result = _run_git(["rev-parse", "--verify", "--quiet", ref], cwd=repo_dir, timeout=30)
    if result.returncode != 0:
        return ""
    return (result.stdout or "").strip()

def _current_branch_name(repo_dir: str) -> str:
    result = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_dir, timeout=20)
    name = (result.stdout or "").strip()
    if result.returncode != 0 or not name or name == "HEAD":
        return ""
    return name

def _is_ancestor(repo_dir: str, ancestor: str, descendant: str) -> bool:
    if not ancestor or not descendant:
        return False
    result = _run_git(
        ["merge-base", "--is-ancestor", ancestor, descendant],
        cwd=repo_dir,
        timeout=30,
    )
    return result.returncode == 0

def _point_head_at(repo_dir: str, branch: str, sha: str) -> None:
    """Move HEAD/branch to sha without updating worktree files (reset --mixed)."""
    current = _current_branch_name(repo_dir)
    if current == branch:
        reset = _run_git(["reset", "--mixed", sha], cwd=repo_dir, timeout=30)
        if reset.returncode != 0:
            detail = (reset.stderr or reset.stdout or "").strip()
            raise GitHubAuthError("Could not update the local project.\n%s" % detail[:400])
        return
    created = _run_git(["branch", "-f", branch, sha], cwd=repo_dir, timeout=30)
    if created.returncode != 0:
        detail = (created.stderr or created.stdout or "").strip()
        raise GitHubAuthError("Could not update the local project.\n%s" % detail[:400])
    pointed = _run_git(
        ["symbolic-ref", "HEAD", "refs/heads/%s" % branch],
        cwd=repo_dir,
        timeout=20,
    )
    if pointed.returncode != 0:
        detail = (pointed.stderr or pointed.stdout or "").strip()
        raise GitHubAuthError("Could not update the local project.\n%s" % detail[:400])
    reset = _run_git(["reset", "--mixed", sha], cwd=repo_dir, timeout=30)
    if reset.returncode != 0:
        detail = (reset.stderr or reset.stdout or "").strip()
        raise GitHubAuthError("Could not update the local project.\n%s" % detail[:400])

def _checkout_detached_at(repo_dir: str, sha: str) -> None:
    """Sync the worktree to sha without moving any branch tip."""
    result = _run_git(
        ["checkout", "--force", "--detach", sha],
        cwd=repo_dir,
        timeout=180,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise GitHubAuthError("Could not update the local project.\n%s" % detail[:400])

def _checkout_branch_at(repo_dir: str, branch: str, sha: str) -> None:
    """Move HEAD/branch to sha and sync the full worktree (reset --hard)."""
    current = _current_branch_name(repo_dir)
    if current != branch:
        created = _run_git(["branch", "-f", branch, sha], cwd=repo_dir, timeout=30)
        if created.returncode != 0:
            detail = (created.stderr or created.stdout or "").strip()
            raise GitHubAuthError("Could not update the local project.\n%s" % detail[:400])
        pointed = _run_git(
            ["symbolic-ref", "HEAD", "refs/heads/%s" % branch],
            cwd=repo_dir,
            timeout=20,
        )
        if pointed.returncode != 0:
            detail = (pointed.stderr or pointed.stdout or "").strip()
            raise GitHubAuthError("Could not update the local project.\n%s" % detail[:400])
    reset = _run_git(["reset", "--hard", sha], cwd=repo_dir, timeout=180)
    if reset.returncode != 0:
        detail = (reset.stderr or reset.stdout or "").strip()
        raise GitHubAuthError("Could not update the local project.\n%s" % detail[:400])

def _history_ref_sha_pairs(repo_dir: str) -> list[tuple[str, str]]:
    """One ``for-each-ref`` for cv-review heads + origin tips (name, sha)."""
    result = _run_git(
        [
            "for-each-ref",
            "--format=%(refname)\t%(objectname)",
            "refs/heads/cv-review",
            "refs/remotes/origin/cv-review",
        ],
        cwd=repo_dir,
        timeout=30,
    )
    if result.returncode != 0:
        return []
    pairs: list[tuple[str, str]] = []
    for line in (result.stdout or "").splitlines():
        raw = line.strip()
        if not raw:
            continue
        if "\t" in raw:
            ref, sha = raw.split("\t", 1)
        else:
            parts = raw.split(None, 1)
            if len(parts) != 2:
                continue
            ref, sha = parts
        ref = ref.strip()
        sha = sha.strip()
        if ref and sha:
            pairs.append((ref, sha))
    return pairs

def _history_refs(repo_dir: str) -> list[str]:
    return [ref for ref, _sha in _history_ref_sha_pairs(repo_dir)]

def _first_parent_chain(commit_by_sha: dict[str, dict], tip: str) -> list[str]:
    chain = []
    seen = set()
    current = tip
    while current and current not in seen:
        seen.add(current)
        chain.append(current)
        parents = (commit_by_sha.get(current) or {}).get("parents") or []
        current = parents[0] if parents else ""
    return chain

def _read_repo_commits(repo_dir: str) -> dict[str, dict[str, Any]]:
    """Load commit metadata for history / compare views."""
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        return {}
    refs = _history_log_refs(repo_dir)
    if not refs:
        return {}
    result = _run_git(
        ["log", "--parents", "--reverse", "--format=%H%x1f%P%x1f%cI%x1f%an%x1f%s", *refs],
        cwd=repo_dir,
        timeout=60,
    )
    if result.returncode != 0:
        return {}
    commit_by_sha: dict[str, dict[str, Any]] = {}
    for line in (result.stdout or "").splitlines():
        if not line.strip():
            continue
        parts = line.split("\x1f")
        if len(parts) < 5:
            continue
        sha, parent_text, iso, author, message = parts[0], parts[1], parts[2], parts[3], parts[4]
        parents = [item for item in parent_text.split() if item]
        commit_by_sha[sha] = {
            "parents": parents,
            "date": iso,
            "author": author,
            "message": message,
        }
    return commit_by_sha

