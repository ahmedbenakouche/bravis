"""People, tasks, messages, presence, project-info.

Loaded into CollaborativeVersioningLib.github_auth shared namespace.
"""

def open_login_window() -> None:
    """Open `gh auth login --web` in a visible console and return immediately."""
    gh = find_gh()
    if not gh:
        raise GitHubAuthError(missing_tools_message())
    args = [
        gh,
        "auth",
        "login",
        "--hostname",
        GITHUB_HOST,
        "--git-protocol",
        "https",
        "--web",
        "--clipboard",
        "--skip-ssh-key",
        "--scopes",
        "repo,delete_repo",
    ]
    if os.name == "nt":
        command = 'cmd.exe /c start "GitHub sign-in" ' + subprocess.list2cmdline(args)
        subprocess.Popen(command, shell=True)
        return
    subprocess.Popen(args, start_new_session=True)

def local_cli_login() -> str | None:
    """Active GitHub CLI account from local ``gh auth status`` (no network)."""
    return _login_from_auth_status()

def _login_from_auth_status() -> str | None:
    """Read the active GitHub CLI account from local credentials.

    Prefer ``gh auth status --json``: plain ``gh auth status`` *tests* tokens
    against the network and can exit 1 / hide logins when offline.
    ``--json`` still lists stored accounts locally (exit 0 even if token check fails).
    """
    # JSON path first (offline-friendly).
    result = _run_gh(
        ["auth", "status", "--hostname", GITHUB_HOST, "--json", "hosts"],
        timeout=20,
    )
    raw = (result.stdout or "").strip()
    if raw:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            hosts = payload.get("hosts") or {}
            accounts = hosts.get(GITHUB_HOST) if isinstance(hosts, dict) else None
            if isinstance(accounts, list) and accounts:
                active = None
                first = None
                for item in accounts:
                    if not isinstance(item, dict):
                        continue
                    login = str(item.get("login") or "").strip()
                    if not login:
                        continue
                    if first is None:
                        first = login
                    if item.get("active"):
                        active = login
                        break
                if active or first:
                    return active or first

    # Text fallback (older gh / odd output). Merge stdout+stderr: status often uses stderr.
    result = _run_gh(["auth", "status", "--hostname", GITHUB_HOST, "--active"], timeout=20)
    text = "%s\n%s" % (result.stdout or "", result.stderr or "")
    if not text.strip():
        result = _run_gh(["auth", "status", "--hostname", GITHUB_HOST], timeout=20)
        text = "%s\n%s" % (result.stdout or "", result.stderr or "")
    fallback = None
    current = None
    for line in text.splitlines():
        match = re.search(
            r"logged in to\s+github\.com\s+(?:account\s+)?([A-Za-z0-9-]+)",
            line,
            re.IGNORECASE,
        )
        if match:
            current = match.group(1)
            if fallback is None:
                fallback = current
            continue
        if current and "active account: true" in line.lower():
            return current
    return fallback

def _drop_empty_local_only_review_branch(repo_dir: str, branch: str, tip_sha: str) -> str:
    """If a DIY local review branch has no unique commits and no origin tip, remove it.

    Returns the SHA to treat as current (main tip when the branch was dropped).
    Assigned/shared task branches (origin/cv-review/*) are left alone so …/start stays.

    Sub-branches forked from another DIY/task lane are empty when their tip only
    sits on that parent lane's history (e.g. delete gd/1 → tip falls back to
    lol/2). The old "ahead of main" check kept those zombie refs and they
    reappeared on the next Save.
    """
    if not branch.startswith("cv-review/"):
        return tip_sha
    if _git_rev_parse(repo_dir, "refs/remotes/origin/%s" % branch):
        return tip_sha
    main_tip = (
        _git_rev_parse(repo_dir, "refs/heads/main")
        or _git_rev_parse(repo_dir, "main")
        or ""
    )
    tip = _git_rev_parse(repo_dir, tip_sha) or str(tip_sha or "").strip()
    if not tip or not main_tip:
        return tip_sha
    commit_by_sha = _read_repo_commits(repo_dir)
    main_set = set(_first_parent_chain(commit_by_sha, main_tip)) if main_tip else set()
    if not main_set and main_tip:
        main_set = {main_tip}
    our_side = set(_unique_side_chain(commit_by_sha, tip, main_set))
    other_side: set[str] = set()
    for slug, tips in _review_tips(repo_dir, local_only=True).items():
        other_branch = review_branch_for(slug)
        if other_branch == branch:
            continue
        for other_tip in tips or ():
            sha = str(other_tip or "").strip()
            if not sha:
                continue
            other_side.update(_unique_side_chain(commit_by_sha, sha, main_set))
            other_side.add(sha)
    # Also treat main-line commits as not unique to this DIY lane.
    unique = {sha for sha in our_side if sha and sha not in other_side and sha not in main_set}
    # Tip coincides with another lane tip → no identity of its own.
    if tip in other_side or tip in main_set:
        unique = set()
    if unique:
        return tip_sha
    # Empty DIY lane (incl. sub-branch whose tip fell back onto the parent lane).
    login = current_login()
    if login:
        _configure_repo_identity(repo_dir, login)
    checkout = _run_git(["checkout", "main"], cwd=repo_dir, timeout=30)
    if checkout.returncode != 0:
        return tip_sha
    _run_git(["branch", "-D", branch], cwd=repo_dir, timeout=20)
    return main_tip

def _acknowledge_task_branch_cap(repo_dir: str, slug: str, sha: str) -> None:
    """Allow the new task lane tip in the Version tree without a full remote absorb."""
    key = str(slug or "").strip().lower()
    tip = str(sha or "").strip()
    if not key or not tip:
        return
    caps = load_remote_sync_caps(repo_dir) or capture_remote_sync_caps(repo_dir)
    tips = dict(caps.get("review_tips") or {})
    tips[key] = tip
    if not caps.get("origin_main"):
        caps["origin_main"] = _git_rev_parse(repo_dir, "origin/main") or ""
    caps["review_tips"] = tips
    # Permanent …/start is for Assign tasks only — not DIY Share branches.
    starts = {
        str(name or "").strip().lower()
        for name in (caps.get("task_start_slugs") or [])
        if str(name or "").strip()
    }
    starts.add(key)
    caps["task_start_slugs"] = sorted(starts)
    save_remote_sync_caps(repo_dir, caps)

def _task_branch_slugs_from_project_info(repo_dir: str) -> set[str]:
    """Branch slugs recorded on active/past tasks in local project-info (no network)."""
    ref = _resolve_local_project_info_ref(repo_dir)
    if not ref:
        return set()
    try:
        doc = _git_show_json(repo_dir, ref, _MESSAGES_PATH)
    except (GitHubAuthError, OSError, RuntimeError, TypeError, ValueError):
        return set()
    slugs: set[str] = set()
    for task in _normalize_stored_tasks(doc):
        slug = normalize_lane_path((task or {}).get("branch_slug") or "")
        if slug:
            slugs.add(slug.lower())
    return slugs

def _review_branches_at_tip(repo_dir: str, sha: str) -> list[str]:
    """Local/remote ``cv-review/*`` branch names whose tip is exactly ``sha``."""
    tip = str(sha or "").strip()
    if not tip or not repo_dir:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for ref in _history_refs(repo_dir):
        if not (
            ref.startswith("refs/heads/cv-review/")
            or ref.startswith("refs/remotes/origin/cv-review/")
        ):
            continue
        if _git_rev_parse(repo_dir, ref) != tip:
            continue
        if ref.startswith("refs/heads/"):
            name = ref[len("refs/heads/") :]
        else:
            name = ref[len("refs/remotes/origin/") :]
        if not name or name in seen:
            continue
        seen.add(name)
        found.append(name)
    return found

def people_access_for(full_name: str, login: str | None = None) -> str:
    """senior = share now; junior = needs review. Owner is always senior."""
    owner, _repo = _split_project_name(full_name)
    name = normalize_github_username(login or current_login() or "")
    if not name or name.lower() == owner.lower():
        return PEOPLE_ACCESS_SENIOR
    return _people_access_map(full_name).get(name.lower()) or PEOPLE_ACCESS_JUNIOR

def remote_people_access_or_none(full_name: str, login: str | None = None) -> str | None:
    """Read Senior/Junior from GitHub people.json, or None if the remote file is unreadable.

    None = network/404/deleted project/missing project-info — callers should keep a
    local snapshot role instead of treating that as Junior.
    A successful read with no entry for this login still returns Junior (explicit default).
    """
    owner, repo = _split_project_name(full_name)
    name = normalize_github_username(login or current_login() or "")
    if not name:
        return None
    payload = _github_contents_payload(owner, repo, _PEOPLE_RIGHTS_PATH, _PROJECT_INFO_BRANCH)
    if payload is None:
        return None
    if name.lower() == owner.lower():
        return PEOPLE_ACCESS_SENIOR
    try:
        document = json.loads(_decode_github_file_content(payload) or "{}")
    except json.JSONDecodeError:
        return PEOPLE_ACCESS_JUNIOR
    colleagues = document.get("colleagues") if isinstance(document, dict) else None
    if not isinstance(colleagues, dict):
        return PEOPLE_ACCESS_JUNIOR
    record = colleagues.get(name) or colleagues.get(name.lower())
    if record is None:
        # Case-insensitive lookup
        for key, value in colleagues.items():
            if normalize_github_username(str(key)).lower() == name.lower():
                record = value
                break
    if record is None:
        return PEOPLE_ACCESS_JUNIOR
    return normalize_people_access(_normalize_people_record(name, record).get("access"))

def _fill_missing_cv_seg_blocks_from_commit(
    repo_dir: str, source_sha: str, digests: set[str]
) -> None:
    """Bring missing block files from ``source_sha`` into the current worktree.

    Does not switch HEAD: ``git checkout <sha> -- path`` only materializes those
    paths (binary-safe). Digests already present on disk are skipped. Paths absent
    from the source tip (e.g. zero cubes with no block file) are ignored.
    """
    from CollaborativeVersioningLib import SegmentationCubes

    tip = str(source_sha or "").strip()
    if not tip or not digests:
        return
    missing: list[str] = []
    for digest in sorted(digests):
        try:
            abs_path = SegmentationCubes.block_file_path(repo_dir, digest)
        except ValueError:
            continue
        if os.path.isfile(abs_path):
            continue
        rel = os.path.relpath(abs_path, repo_dir).replace("\\", "/")
        missing.append(rel)
    if not missing:
        return
    # Keep argv short on Windows; cube Apply usually needs only a handful of paths.
    batch_size = 40
    for index in range(0, len(missing), batch_size):
        batch = missing[index : index + batch_size]
        result = _run_git(
            ["checkout", tip, "--", *batch],
            cwd=repo_dir,
            timeout=120,
        )
        if result.returncode == 0:
            continue
        # Batch failed (one path missing on source) — retry path-by-path.
        for rel in batch:
            _run_git(["checkout", tip, "--", rel], cwd=repo_dir, timeout=60)

def _review_login_from_ref(ref: str) -> str:
    """Lane path from a cv-review/* ref (``…/sos+kg`` → ``sos/kg``)."""
    text = (ref or "").replace("\\", "/").strip()
    marker = "cv-review/"
    if marker not in text:
        return ""
    slug = text.split(marker, 1)[-1].strip().strip("/")
    return git_suffix_to_lane_path(slug) or ""

def _load_gh_json(result: subprocess.CompletedProcess, fail_message: str):
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise_github_cli_error(detail, fail_message)
    raw = (result.stdout or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError as error:
        raise GitHubAuthError(fail_message) from error

_PEOPLE_RIGHTS_PATH = ".collaborative-versioning/people.json"

def normalize_people_access(value: str | None) -> str:
    text = str(value or "").strip().lower().replace("_", "-").replace(" ", "-")
    if text in ("senior", "co-owner", "coowner", "admin"):
        return PEOPLE_ACCESS_SENIOR
    return PEOPLE_ACCESS_JUNIOR

def normalize_task_title(value: str | None) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > _TASK_TITLE_MAX_LEN:
        text = text[:_TASK_TITLE_MAX_LEN].rstrip()
    return text

def _normalize_people_record(login: str, value) -> dict[str, str]:
    name = normalize_github_username(login)
    if isinstance(value, dict):
        access = value.get("access") or value.get("right") or ""
    else:
        access = value
    return {
        "login": name,
        "access": normalize_people_access(str(access) if access is not None else ""),
    }

def _decode_github_file_content(payload) -> str:
    if not isinstance(payload, dict):
        return ""
    raw = str(payload.get("content") or "").replace("\n", "")
    if not raw:
        return ""
    try:
        return base64.b64decode(raw).decode("utf-8")
    except (ValueError, TypeError, UnicodeDecodeError):
        return ""

def _github_contents_payload(owner: str, repo: str, path: str, branch: str):
    result = _run_gh(
        ["api", "repos/%s/%s/contents/%s?ref=%s" % (owner, repo, path, branch)],
        timeout=40,
    )
    if result.returncode != 0:
        return None
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return payload

def _people_records_map(full_name: str) -> dict[str, dict[str, str]]:
    owner, repo = _split_project_name(full_name)
    payload = _github_contents_payload(owner, repo, _PEOPLE_RIGHTS_PATH, _PROJECT_INFO_BRANCH)
    if payload is None:
        return {}
    try:
        document = json.loads(_decode_github_file_content(payload) or "{}")
    except json.JSONDecodeError:
        return {}
    colleagues = document.get("colleagues") if isinstance(document, dict) else None
    if not isinstance(colleagues, dict):
        return {}
    records = {}
    for login, value in colleagues.items():
        name = normalize_github_username(str(login))
        if not name:
            continue
        records[name.lower()] = _normalize_people_record(name, value)
    return records

def _people_access_map(full_name: str) -> dict[str, str]:
    return {
        key: normalize_people_access(record.get("access"))
        for key, record in _people_records_map(full_name).items()
    }

def _people_rights_file_sha(owner: str, repo: str) -> str:
    payload = _github_contents_payload(owner, repo, _PEOPLE_RIGHTS_PATH, _PROJECT_INFO_BRANCH)
    if payload is None:
        return ""
    return str(payload.get("sha") or "").strip()

def _ensure_people_rights_branch(owner: str, repo: str) -> None:
    existing = _run_gh(
        ["api", "repos/%s/%s/git/ref/heads/%s" % (owner, repo, _PROJECT_INFO_BRANCH)],
        timeout=30,
    )
    if existing.returncode == 0:
        return
    repo_info = _run_gh(["api", "repos/%s/%s" % (owner, repo)], timeout=30)
    info = _load_gh_json(repo_info, "Could not read this project.")
    default = str((info or {}).get("default_branch") or "main")
    head = _run_gh(
        ["api", "repos/%s/%s/git/ref/heads/%s" % (owner, repo, default)],
        timeout=30,
    )
    head_payload = _load_gh_json(head, "Could not read the project branch.")
    sha = str(((head_payload or {}).get("object") or {}).get("sha") or "")
    if not sha:
        raise GitHubAuthError("Could not record colleague access for this project.")
    created = _run_gh(
        [
            "api",
            "-X",
            "POST",
            "repos/%s/%s/git/refs" % (owner, repo),
            "-f",
            "ref=refs/heads/%s" % _PROJECT_INFO_BRANCH,
            "-f",
            "sha=%s" % sha,
        ],
        timeout=30,
    )
    if created.returncode == 0:
        return
    detail = (created.stderr or created.stdout or "").strip()
    lower = detail.lower()
    if "already exists" in lower or "reference already exists" in lower:
        return
    raise GitHubAuthError("Could not record colleague access.\n%s" % detail[:400])

def ensure_project_info_branch(full_name: str) -> None:
    """Create the hidden project-info branch once main exists. Safe to call again."""
    owner, repo = _split_project_name(full_name)
    _ensure_people_rights_branch(owner, repo)

def fetch_local_project_info(repo_dir: str) -> None:
    """Fetch only ``origin/project-info`` into the local clone (no worktree checkout).

    Used as a rare offline cache refresh after a task assign — not on the 1s poll.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    branch = _PROJECT_INFO_BRANCH
    fetch = _run_git(
        [
            "fetch",
            "origin",
            "+refs/heads/%s:refs/remotes/origin/%s" % (branch, branch),
        ],
        cwd=repo_dir,
        timeout=60,
    )
    if fetch.returncode != 0:
        detail = (fetch.stderr or fetch.stdout or "").strip()
        raise_github_cli_error(detail, "Could not refresh local project-info.")

def _resolve_local_project_info_ref(repo_dir: str) -> str:
    """Best local ref for project-info (no network). Empty if never fetched/cloned."""
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        return ""
    for candidate in (
        "refs/remotes/origin/%s" % _PROJECT_INFO_BRANCH,
        "refs/heads/%s" % _PROJECT_INFO_BRANCH,
        "origin/%s" % _PROJECT_INFO_BRANCH,
        _PROJECT_INFO_BRANCH,
    ):
        if _git_rev_parse(repo_dir, candidate):
            return candidate
    return ""

def _git_show_json(repo_dir: str, ref: str, path: str) -> dict[str, Any]:
    """Read a JSON file from a local git ref (``git show ref:path``). No network."""
    if not repo_dir or not ref or not path:
        return {}
    result = _run_git(["show", "%s:%s" % (ref, path)], cwd=repo_dir, timeout=30)
    if result.returncode != 0:
        return {}
    raw = (result.stdout or "").strip()
    if not raw:
        return {}
    try:
        document = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return document if isinstance(document, dict) else {}

def _people_from_local_document(full_name: str, document: dict[str, Any] | None) -> list[dict[str, str]]:
    """Owner + colleagues from a local people.json document (no collaborators API)."""
    owner, _repo = _split_project_name(full_name)
    people: list[dict[str, str]] = [{"login": owner, "role": "owner"}]
    seen = {owner.lower()}
    colleagues = document.get("colleagues") if isinstance(document, dict) else None
    if not isinstance(colleagues, dict):
        return people
    rows = []
    for login, value in colleagues.items():
        name = normalize_github_username(str(login))
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        record = _normalize_people_record(name, value)
        person = {"login": name, "role": "colleague"}
        person.update(_person_access_fields({name.lower(): record}, name))
        rows.append(person)
    rows.sort(key=lambda item: item["login"].lower())
    people.extend(rows)
    return people

def read_local_project_info(repo_dir: str, full_name: str, login: str | None = None) -> dict[str, Any]:
    """One-shot offline snapshot of project-info from the local clone (no API, no fetch).

    Reads ``messages.json`` + ``people.json`` from a local ``project-info`` ref if present.
    Missing ref → empty messages/tasks/activity and owner-only people list.
    """
    owner, _repo = _split_project_name(full_name)
    me = normalize_github_username(login or "") or str(login or "").strip()
    ref = _resolve_local_project_info_ref(repo_dir)
    messages_doc = _git_show_json(repo_dir, ref, _MESSAGES_PATH) if ref else {}
    people_doc = _git_show_json(repo_dir, ref, _PEOPLE_RIGHTS_PATH) if ref else {}
    people = _people_from_local_document(full_name, people_doc)
    access_map: dict[str, str] = {}
    colleagues = people_doc.get("colleagues") if isinstance(people_doc, dict) else None
    if isinstance(colleagues, dict):
        for login_key, value in colleagues.items():
            name = normalize_github_username(str(login_key))
            if not name:
                continue
            access_map[name.lower()] = normalize_people_access(
                _normalize_people_record(name, value).get("access")
            )
    if me and me.lower() == owner.lower():
        my_access = PEOPLE_ACCESS_SENIOR
    elif me:
        my_access = access_map.get(me.lower()) or PEOPLE_ACCESS_JUNIOR
    else:
        my_access = PEOPLE_ACCESS_JUNIOR
    return {
        "ref": ref,
        "messages": _normalize_stored_messages(messages_doc),
        "tasks": _normalize_stored_tasks(messages_doc),
        "activity": _normalize_stored_activity(messages_doc),
        "reads": _normalize_stored_reads(messages_doc),
        "presence": _normalize_stored_presence(messages_doc),
        "people": people,
        "my_access": my_access,
    }

def _write_people_records_map(full_name: str, records: dict[str, dict[str, str]]) -> None:
    owner, repo = _split_project_name(full_name)
    colleagues = {}
    for login, record in (records or {}).items():
        stored = record if isinstance(record, dict) else {}
        name = normalize_github_username(str(stored.get("login") or login))
        if not name:
            continue
        entry: dict[str, str] = {"access": normalize_people_access(stored.get("access"))}
        colleagues[name] = entry
    document = json.dumps({"colleagues": colleagues}, separators=(",", ":"), sort_keys=True)
    encoded = base64.b64encode(document.encode("utf-8")).decode("ascii")
    args = [
        "api",
        "--method",
        "PUT",
        "repos/%s/%s/contents/%s" % (owner, repo, _PEOPLE_RIGHTS_PATH),
        "-f",
        "message=Record colleague access",
        "-f",
        "content=%s" % encoded,
        "-f",
        "branch=%s" % _PROJECT_INFO_BRANCH,
    ]
    sha = _people_rights_file_sha(owner, repo)
    if sha:
        args.extend(["-f", "sha=%s" % sha])
    result = _run_gh(args, timeout=40)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise GitHubAuthError("Could not record colleague access.\n%s" % detail[:400])

def set_people_access(full_name: str, username: str, access: str, task: str | None = None) -> None:
    name = normalize_github_username(username)
    if not name:
        raise GitHubAuthError("Enter a GitHub username.")
    current = _people_records_map(full_name)
    records = {key: value for key, value in current.items() if key != name.lower()}
    records[name.lower()] = {
        "login": name,
        "access": normalize_people_access(access),
    }
    _write_people_records_map(full_name, records)

def _is_github_missing(result) -> bool:
    detail = "%s\n%s" % (getattr(result, "stderr", "") or "", getattr(result, "stdout", "") or "")
    lower = detail.lower()
    return "404" in lower or "not found" in lower

def _normalize_stored_messages(document) -> list[dict[str, str]]:
    raw = document.get("messages") if isinstance(document, dict) else None
    if not isinstance(raw, list):
        return []
    messages = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        author = str(item.get("author") or "Someone").strip() or "Someone"
        stamp = str(item.get("at") or "").strip()
        mid = str(item.get("id") or "").strip()
        if not mid:
            mid = "%s|%s|%s" % (author, stamp, text[:40])
        entry = {"id": mid, "author": author, "text": text, "at": stamp}
        kind = str(item.get("kind") or "").strip()
        if kind:
            entry["kind"] = kind
        messages.append(entry)
    return messages

def _normalize_task_juniors(item: dict) -> list[str]:
    """One task may list several juniors (``juniors``). Legacy single ``junior`` still loads."""
    names = []
    seen = set()
    raw = item.get("juniors") if isinstance(item, dict) else None
    if isinstance(raw, (list, tuple)):
        candidates = list(raw)
    else:
        one = item.get("junior") if isinstance(item, dict) else None
        candidates = [one] if one else []
    for value in candidates:
        login = normalize_github_username(str(value or ""))
        key = login.lower()
        if not login or key in seen:
            continue
        seen.add(key)
        names.append(login)
    return names

def _normalize_stored_tasks(document) -> list[dict]:
    raw = document.get("tasks") if isinstance(document, dict) else None
    if not isinstance(raw, list):
        return []
    tasks = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        juniors = _normalize_task_juniors(item)
        senior = normalize_github_username(str(item.get("senior") or ""))
        if not juniors or not senior:
            continue
        tid = str(item.get("id") or "").strip() or (
            "%s-%s" % ("+".join(juniors), senior)
        )
        key = tid.lower()
        if key in seen:
            continue
        seen.add(key)
        status = str(item.get("status") or "").strip().lower()
        if status not in ("accepted", "submitted"):
            status = ""
        kind = str(item.get("kind") or "").strip().lower()
        if kind not in ("assigned", "voluntary"):
            kind = "assigned"
        entry = {
            "id": tid,
            "juniors": juniors,
            # First junior kept for older readers; UI prefers ``juniors``.
            "junior": juniors[0],
            "senior": senior,
            "kind": kind,
            "description": normalize_task_title(item.get("description") or item.get("task") or ""),
            "status": status,
        }
        anchor_sha = str(item.get("anchor_sha") or "").strip().lower()
        anchor_label = str(item.get("anchor_label") or "").strip()
        if anchor_sha:
            entry["anchor_sha"] = anchor_sha
        if anchor_label:
            entry["anchor_label"] = anchor_label
        branch_slug = normalize_lane_path(item.get("branch_slug") or "")
        if branch_slug:
            entry["branch_slug"] = branch_slug
        submitted = normalize_task_title(item.get("submitted_description") or "")
        if submitted:
            entry["submitted_description"] = submitted
        submitted_version_id = str(item.get("submitted_version_id") or "").strip()
        if submitted_version_id and status == "submitted":
            entry["submitted_version_id"] = submitted_version_id
        tasks.append(entry)
    return tasks

def _normalize_stored_activity(document) -> list[dict[str, str]]:
    raw = document.get("activity") if isinstance(document, dict) else None
    if not isinstance(raw, list):
        return []
    activity = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "").strip().lower()
        if kind not in _ACTIVITY_KINDS:
            continue
        text = " ".join(str(item.get("text") or "").split())
        if not text:
            continue
        if len(text) > _MESSAGE_MAX_LEN:
            text = text[:_MESSAGE_MAX_LEN]
        author = normalize_github_username(str(item.get("author") or "")) or str(
            item.get("author") or "Someone"
        ).strip() or "Someone"
        stamp = str(item.get("at") or "").strip()
        aid = str(item.get("id") or "").strip()
        if not aid:
            aid = "%s|%s|%s|%s" % (kind, author, stamp, text[:40])
        key = aid.lower()
        if key in seen:
            continue
        seen.add(key)
        activity.append(
            {
                "id": aid,
                "kind": kind,
                "author": author,
                "text": text,
                "at": stamp,
            }
        )
    if len(activity) > _ACTIVITY_MAX:
        activity = activity[-_ACTIVITY_MAX:]
    return activity

def project_messages_fetch_args(full_name: str) -> list[str]:
    owner, repo = _split_project_name(full_name)
    return [
        "api",
        "repos/%s/%s/contents/%s?ref=%s" % (owner, repo, _MESSAGES_PATH, _PROJECT_INFO_BRANCH),
    ]

def _normalize_activity_read_ids(raw) -> list[str]:
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    ids = []
    seen = set()
    for item in raw:
        aid = str(item or "").strip()
        if not aid or aid in seen:
            continue
        seen.add(aid)
        ids.append(aid)
    if len(ids) > _ACTIVITY_READ_IDS_MAX:
        ids = ids[-_ACTIVITY_READ_IDS_MAX:]
    return ids

def _normalize_stored_reads(document) -> dict[str, dict]:
    raw = document.get("reads") if isinstance(document, dict) else None
    if not isinstance(raw, dict):
        return {}
    reads: dict[str, dict] = {}
    for key, value in raw.items():
        login = normalize_github_username(str(key or ""))
        if not login or not isinstance(value, dict):
            continue
        entry: dict = {}
        for field in ("activity_at", "messages_at", "versions_at"):
            stamp = str(value.get(field) or "").strip()
            if stamp:
                entry[field] = stamp
        ids = _normalize_activity_read_ids(value.get("activity_ids"))
        if ids:
            entry["activity_ids"] = ids
        if entry:
            reads[login.lower()] = entry
    return reads

def _presence_stamp_epoch(stamp: str) -> float | None:
    text = str(stamp or "").strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1]
    if "." in text:
        text = text.split(".", 1)[0]
    try:
        parsed = time.strptime(text[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    return float(calendar.timegm(parsed))

def _normalize_stored_presence(document) -> dict[str, dict[str, str]]:
    """Per-login last-seen stamps published while a project is open."""
    raw = document.get("presence") if isinstance(document, dict) else None
    if not isinstance(raw, dict):
        return {}
    presence: dict[str, dict[str, str]] = {}
    for key, value in raw.items():
        login = normalize_github_username(str(key or ""))
        if not login:
            continue
        if isinstance(value, dict):
            stamp = str(value.get("at") or "").strip()
        else:
            stamp = str(value or "").strip()
        if not stamp or _presence_stamp_epoch(stamp) is None:
            continue
        presence[login.lower()] = {"login": login, "at": stamp}
    return presence

def presence_is_online(
    stamp: str,
    *,
    now_epoch: float | None = None,
    threshold_sec: int = PRESENCE_ONLINE_SECONDS,
) -> bool:
    """True when ``stamp`` is newer than the online threshold (default ~2.5 min)."""
    epoch = _presence_stamp_epoch(stamp)
    if epoch is None:
        return False
    now = time.time() if now_epoch is None else float(now_epoch)
    return (now - epoch) <= max(1, int(threshold_sec))

def format_presence_ago(stamp: str, *, now_epoch: float | None = None) -> str:
    """Short relative label for People / Messages (e.g. '12 min ago')."""
    epoch = _presence_stamp_epoch(stamp)
    if epoch is None:
        return ""
    now = time.time() if now_epoch is None else float(now_epoch)
    delta = max(0, int(now - epoch))
    if delta < 60:
        return "just now"
    if delta < 3600:
        minutes = delta // 60
        return "%d min ago" % minutes
    if delta < 86400:
        hours = delta // 3600
        return "%d h ago" % hours
    days = delta // 86400
    return "%d d ago" % days

def utc_now_stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def parse_project_messages_output(
    stdout: str, stderr: str = "", returncode: int = 0
) -> tuple[
    list[dict[str, str]],
    str,
    list[dict[str, str]],
    list[dict[str, str]],
    dict[str, dict[str, str]],
    dict[str, dict[str, str]],
]:
    class _Result:
        pass

    result = _Result()
    result.stdout = stdout or ""
    result.stderr = stderr or ""
    result.returncode = returncode
    if returncode != 0:
        if _is_github_missing(result):
            return [], "", [], [], {}, {}
        detail = (stderr or stdout or "").strip()
        raise_github_cli_error(detail, "Could not read messages.")
    try:
        payload = json.loads(stdout or "{}")
    except json.JSONDecodeError:
        return [], "", [], [], {}, {}
    if not isinstance(payload, dict):
        return [], "", [], [], {}, {}
    try:
        document = json.loads(_decode_github_file_content(payload) or "{}")
    except json.JSONDecodeError:
        document = {}
    return (
        _normalize_stored_messages(document),
        str(payload.get("sha") or "").strip(),
        _normalize_stored_tasks(document),
        _normalize_stored_activity(document),
        _normalize_stored_reads(document),
        _normalize_stored_presence(document),
    )

def build_project_message(author: str, text: str, kind: str = "") -> dict[str, str]:
    body = str(text or "").strip()
    if not body:
        raise GitHubAuthError("Write a message first.")
    if len(body) > _MESSAGE_MAX_LEN:
        body = body[:_MESSAGE_MAX_LEN]
    name = normalize_github_username(author) or str(author or "").strip() or "Someone"
    payload = {
        "id": "%s-%s-%s" % (int(time.time() * 1000), name, os.urandom(3).hex()),
        "author": name,
        "text": body,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    marker = str(kind or "").strip()
    if marker:
        payload["kind"] = marker
    return payload

def build_project_activity(author: str, kind: str, text: str) -> dict[str, str]:
    marker = str(kind or "").strip().lower()
    if marker not in _ACTIVITY_KINDS:
        raise GitHubAuthError("Unknown activity.")
    body = " ".join(str(text or "").split())
    if not body:
        raise GitHubAuthError("Missing activity text.")
    if len(body) > _MESSAGE_MAX_LEN:
        body = body[:_MESSAGE_MAX_LEN]
    name = normalize_github_username(author) or str(author or "").strip() or "Someone"
    return {
        "id": "%s-%s-%s" % (int(time.time() * 1000), name, os.urandom(3).hex()),
        "kind": marker,
        "author": name,
        "text": body,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

def project_messages_put_args(
    full_name: str,
    messages: list,
    sha: str = "",
    tasks: list | None = None,
    activity: list | None = None,
    reads: dict | None = None,
    presence: dict | None = None,
) -> list[str]:
    owner, repo = _split_project_name(full_name)
    stored = []
    for item in messages or []:
        if not isinstance(item, dict):
            continue
        entry = {
            "id": str(item.get("id") or ""),
            "author": str(item.get("author") or "Someone"),
            "text": str(item.get("text") or ""),
            "at": str(item.get("at") or ""),
        }
        kind = str(item.get("kind") or "").strip()
        if kind:
            entry["kind"] = kind
        stored.append(entry)
    presence_stored = {}
    for key, value in _normalize_stored_presence({"presence": dict(presence or {})}).items():
        stamp = str((value or {}).get("at") or "").strip()
        if stamp:
            presence_stored[key] = {"at": stamp}
    document = json.dumps(
        {
            "messages": stored,
            "tasks": _normalize_stored_tasks({"tasks": list(tasks or [])}),
            "activity": _normalize_stored_activity({"activity": list(activity or [])}),
            "reads": _normalize_stored_reads({"reads": dict(reads or {})}),
            "presence": presence_stored,
        },
        separators=(",", ":"),
    )
    encoded = base64.b64encode(document.encode("utf-8")).decode("ascii")
    args = [
        "api",
        "--method",
        "PUT",
        "repos/%s/%s/contents/%s" % (owner, repo, _MESSAGES_PATH),
        "-f",
        "message=Add project message",
        "-f",
        "content=%s" % encoded,
        "-f",
        "branch=%s" % _PROJECT_INFO_BRANCH,
    ]
    if sha:
        args.extend(["-f", "sha=%s" % sha])
    return args

def forget_people_access(full_name: str, username: str) -> None:
    name = normalize_github_username(username)
    if not name:
        return
    try:
        records = _people_records_map(full_name)
        cleaned = {key: value for key, value in records.items() if key != name.lower()}
        if cleaned == records:
            return
        _write_people_records_map(full_name, cleaned)
    except (GitHubAuthError, OSError, ValueError):
        return

def _person_access_fields(records: dict[str, dict[str, str]], login: str) -> dict[str, str]:
    record = records.get(login.lower()) or {}
    return {"access": normalize_people_access(record.get("access"))}

def list_project_people(full_name: str) -> list[dict[str, str]]:
    """Owner, colleagues, and pending invitations for a project."""
    owner, repo = _split_project_name(full_name)
    records = _people_records_map(full_name)
    people: list[dict[str, str]] = [{"login": owner, "role": "owner"}]
    seen = {owner.lower()}
    collab = _run_gh(
        ["api", "repos/%s/%s/collaborators?per_page=100" % (owner, repo)],
        timeout=60,
    )
    payload = _load_gh_json(collab, "Could not read who is on this project.")
    if isinstance(payload, list):
        colleagues = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            login = str(item.get("login") or "").strip()
            if not login or login.lower() in seen:
                continue
            seen.add(login.lower())
            person = {"login": login, "role": "colleague"}
            person.update(_person_access_fields(records, login))
            colleagues.append(person)
        colleagues.sort(key=lambda item: item["login"].lower())
        people.extend(colleagues)
    invites = _run_gh(
        ["api", "repos/%s/%s/invitations?per_page=100" % (owner, repo)],
        timeout=60,
    )
    if invites.returncode != 0:
        detail = (invites.stderr or invites.stdout or "").strip().lower()
        if (
            "403" in detail
            or "404" in detail
            or "not found" in detail
            or "resource not accessible" in detail
        ):
            return people
        raise GitHubAuthError("Could not read pending invitations.\n%s" % (invites.stderr or invites.stdout or "")[:400])
    invite_payload = _load_gh_json(invites, "Could not read pending invitations.")
    if isinstance(invite_payload, list):
        pending = []
        for item in invite_payload:
            if not isinstance(item, dict):
                continue
            invitee = item.get("invitee") if isinstance(item.get("invitee"), dict) else {}
            login = str((invitee or {}).get("login") or item.get("email") or "").strip()
            if not login or login.lower() in seen:
                continue
            seen.add(login.lower())
            person = {
                "login": login,
                "role": "pending",
                "invitation_id": item.get("id"),
            }
            person.update(_person_access_fields(records, login))
            pending.append(person)
        pending.sort(key=lambda item: item["login"].lower())
        people.extend(pending)
    return people

def invite_project_colleague(
    full_name: str,
    username: str,
    access: str = PEOPLE_ACCESS_JUNIOR,
    task: str = "",
) -> str:
    """Invite a GitHub user as senior or junior. Returns invited or already."""
    owner, repo = _split_project_name(full_name)
    name = normalize_github_username(username)
    chosen = normalize_people_access(access)
    if not name:
        raise GitHubAuthError("Enter a GitHub username.")
    if not re.match(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$", name):
        raise GitHubAuthError("That GitHub username is not valid.")
    if name.lower() == owner.lower():
        raise GitHubAuthError("You are already the owner of this project.")
    result = _run_gh(
        [
            "api",
            "-X",
            "PUT",
            "repos/%s/%s/collaborators/%s" % (owner, repo, name),
            "-f",
            "permission=push",
        ],
        timeout=40,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        lower = detail.lower()
        if "not found" in lower or "404" in lower:
            raise GitHubAuthError("GitHub user not found: %s." % name)
        raise GitHubAuthError("Could not send the invitation.\n%s" % detail[:400])
    set_people_access(full_name, name, chosen)
    if not (result.stdout or "").strip():
        return "already"
    return "invited"

def remove_project_colleague(full_name: str, username: str) -> None:
    """Remove a colleague's access to the project."""
    owner, repo = _split_project_name(full_name)
    name = normalize_github_username(username)
    if not name:
        raise GitHubAuthError("Select a colleague first.")
    if name.lower() == owner.lower():
        raise GitHubAuthError("You cannot remove the owner.")
    result = _run_gh_blocking(
        [
            "api",
            "--hostname",
            "github.com",
            "--method",
            "DELETE",
            "--input",
            "NUL" if os.name == "nt" else "/dev/null",
            "repos/%s/%s/collaborators/%s" % (owner, repo, name),
        ],
        timeout=20,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise GitHubAuthError("Could not remove %s.\n%s" % (name, detail[:400]))

def cancel_project_invitation(full_name: str, invitation_id) -> None:
    """Cancel a pending invitation without opening a web browser."""
    owner, repo = _split_project_name(full_name)
    if invitation_id is None:
        raise GitHubAuthError("Could not cancel the invitation.")
    result = _run_gh_blocking(
        [
            "api",
            "--hostname",
            "github.com",
            "--method",
            "DELETE",
            "--input",
            "NUL" if os.name == "nt" else "/dev/null",
            "repos/%s/%s/invitations/%s" % (owner, repo, invitation_id),
        ],
        timeout=20,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise GitHubAuthError("Could not cancel the invitation.\n%s" % detail[:400])

def incoming_invitations_fetch_args() -> list[str]:
    return ["api", "user/repository_invitations?per_page=20"]

def parse_incoming_invitations_output(
    stdout: str, stderr: str = "", returncode: int = 0
) -> list[dict[str, Any]]:
    if returncode != 0:
        detail = (stderr or stdout or "").strip()
        raise GitHubAuthError("Could not check invitations.\n%s" % detail[:400])
    try:
        payload = json.loads(stdout or "[]")
    except json.JSONDecodeError:
        return []
    invitations = []
    if not isinstance(payload, list):
        return invitations
    for item in payload:
        if not isinstance(item, dict):
            continue
        invitation_id = item.get("id")
        repository = item.get("repository") if isinstance(item.get("repository"), dict) else {}
        full_name = str((repository or {}).get("full_name") or "").strip()
        inviter = item.get("inviter") if isinstance(item.get("inviter"), dict) else {}
        if invitation_id is None or not full_name:
            continue
        invitations.append(
            {
                "id": invitation_id,
                "full_name": full_name,
                "inviter": str((inviter or {}).get("login") or "").strip(),
                "kind": "invite",
            }
        )
    invitations.sort(key=lambda item: item["full_name"].lower())
    return invitations

def accept_project_invitation(invitation_id) -> None:
    """Accept a project invitation without opening a web browser."""
    ensure_tools()
    result = _run_gh(
        ["api", "-X", "PATCH", "user/repository_invitations/%s" % invitation_id],
        timeout=40,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise GitHubAuthError("Could not join the project.\n%s" % detail[:400])

def decline_project_invitation(invitation_id) -> None:
    """Decline a project invitation without opening a web browser."""
    ensure_tools()
    result = _run_gh(
        ["api", "-X", "DELETE", "user/repository_invitations/%s" % invitation_id],
        timeout=40,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise GitHubAuthError("Could not decline the invitation.\n%s" % detail[:400])

