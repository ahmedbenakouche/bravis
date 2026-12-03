"""Version history model, sync caps, Compare-with-shared.

Loaded into CollaborativeVersioningLib.github_auth shared namespace.
"""

def _unpushed_commit_shas(
    repo_dir: str,
    *,
    commit_by_sha: dict[str, dict] | None = None,
    shared_shas: set[str] | None = None,
    line_tip: str | None = None,
    review_tips: dict | None = None,
) -> set[str]:
    """SHAs on the current line tip that are not on any shared remote tip.

    Matches Version-tree "local" vs "pushed": shared = origin/main +
    origin/cv-review/* (see ``_shared_remote_shas``). On main (or detached
    viewing an older main commit), use the main tip; on a review branch or
    detached task-lane commit, use HEAD.

    Pass ``commit_by_sha`` / ``shared_shas`` / ``line_tip`` / ``review_tips``
    when the caller already has them — avoids a second ``git log``, shared scan,
    and a costly ``head_is_side_review_commit`` tip reload.
    """
    tip = str(line_tip or "").strip()
    if not tip:
        head = _git_rev_parse(repo_dir, "HEAD")
        main_tip = _git_rev_parse(repo_dir, "refs/heads/main")
        if work_is_on_review_branch(repo_dir) or head_is_side_review_commit(
            repo_dir, head, main_tip, review_tips
        ):
            tip = head
        else:
            tip = main_tip or head
    if not tip:
        return set()
    commits = commit_by_sha if commit_by_sha is not None else _read_repo_commits(repo_dir)
    if not commits:
        return set()
    shared = (
        shared_shas
        if shared_shas is not None
        else _shared_remote_shas(repo_dir, commits)
    )
    return {
        sha
        for sha in _first_parent_chain(commits, tip)
        if sha and sha not in shared
    }

def fetch_remote_updates(repo_dir: str) -> None:
    """Fetch remote refs into .git only. Does not change HEAD or the worktree.

    Always refreshes ``origin/cv-review/*`` explicitly — a plain ``fetch`` can
    leave stale tracking tips (e.g. still on …/start) when Compare reopens.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    fetch = _run_git(["fetch", "origin"], cwd=repo_dir, timeout=180)
    if fetch.returncode != 0:
        detail = (fetch.stderr or fetch.stdout or "").strip()
        raise_github_cli_error(detail, "Could not get the latest shared versions.")
    # Force task-lane tracking refs to match GitHub (Shared Compare truth).
    _sync_origin_review_tips_from_ls_remote(repo_dir)

def _sync_origin_review_tips_from_ls_remote(repo_dir: str) -> dict[str, list[str]]:
    """Resolve ``cv-review/*`` tips from GitHub and fast-forward local origin/* refs.

    Returns slug → [tip_sha] for Compare Shared. Never rewinds a tracking tip
    that is already ahead of GitHub (should not happen after a normal fetch).
    """
    tips: dict[str, list[str]] = {}
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        return tips
    # Full ls-remote then filter: nested lanes are cv-review/parent+child (a
    # single ``cv-review/*`` glob only matches one path segment).
    listed = _run_git(
        ["ls-remote", "--refs", "origin"],
        cwd=repo_dir,
        timeout=120,
    )
    if listed.returncode != 0:
        # Offline / auth — fall back to whatever origin/* already has.
        return _review_tips(repo_dir, remote_only=True)
    for line in (listed.stdout or "").splitlines():
        text = line.strip()
        if not text or "\t" not in text:
            continue
        sha, ref = text.split("\t", 1)
        sha = str(sha or "").strip()
        ref = str(ref or "").strip()
        if "refs/heads/cv-review/" not in ref.replace("\\", "/"):
            continue
        slug = _review_login_from_ref(ref)
        if not sha or not slug:
            continue
        key = slug.lower()
        tips[key] = [sha]
        branch = review_branch_for(slug)
        tracking = "refs/remotes/origin/%s" % branch
        current = _git_rev_parse(repo_dir, tracking)
        if current == sha:
            continue
        # Fetch the commit object if this clone does not have it yet.
        if not _git_rev_parse(repo_dir, sha):
            got = _run_git(
                ["fetch", "origin", "%s:refs/remotes/origin/%s" % (ref, branch)],
                cwd=repo_dir,
                timeout=180,
            )
            if got.returncode != 0:
                got = _run_git(["fetch", "origin", sha], cwd=repo_dir, timeout=180)
                if got.returncode != 0:
                    continue
        _run_git(["update-ref", tracking, sha], cwd=repo_dir, timeout=20)
    # Keep any origin tips ls-remote omitted (deleted remotely) from for-each-ref.
    for login, bucket in _review_tips(repo_dir, remote_only=True).items():
        key = str(login or "").strip().lower()
        if key and key not in tips and bucket:
            tips[key] = list(bucket)
    return tips

def _update_local_from_origin(repo_dir: str) -> None:
    """Update main from GitHub even if this computer is on a review line with no tracking."""
    fetch_remote_updates(repo_dir)
    origin_main = _git_rev_parse(repo_dir, "origin/main")
    if not origin_main:
        raise GitHubAuthError("Could not update the local project.")
    current = _current_branch_name(repo_dir)
    local_main = _git_rev_parse(repo_dir, "refs/heads/main")
    if current == "main":
        pull = _run_git(["pull", "--ff-only", "origin", "main"], cwd=repo_dir, timeout=180)
        if pull.returncode != 0:
            pull = _run_git(["pull", "origin", "main"], cwd=repo_dir, timeout=180)
        if pull.returncode != 0:
            detail = (pull.stderr or pull.stdout or "").strip()
            raise_github_cli_error(detail, "Could not update the local project.")
        _run_git(["branch", "--set-upstream-to=origin/main", "main"], cwd=repo_dir, timeout=20)
        return
    if not local_main or local_main == origin_main or _is_ancestor(repo_dir, local_main, origin_main):
        _run_git(["update-ref", "refs/heads/main", origin_main], cwd=repo_dir, timeout=20)
        target = origin_main
    elif _is_ancestor(repo_dir, origin_main, local_main):
        target = local_main
    else:
        raise GitHubAuthError(
            "Could not update the local project. The shared project has versions that are not on this computer.\n\n"
            "Open Compare with shared first (bell / notifications) and resolve the differences."
        )
    _checkout_branch_at(repo_dir, "main", target)
    _run_git(["branch", "--set-upstream-to=origin/main", "main"], cwd=repo_dir, timeout=20)

def _review_tips(
    repo_dir: str,
    *,
    local_only: bool = False,
    remote_only: bool = False,
) -> dict[str, list[str]]:
    """Tips for cv-review lanes. Optionally restrict to local heads or origin remotes."""
    tips: dict[str, list[str]] = {}
    for ref, sha in _history_ref_sha_pairs(repo_dir):
        if local_only and not ref.startswith("refs/heads/cv-review"):
            continue
        if remote_only and not ref.startswith("refs/remotes/origin/cv-review"):
            continue
        login = _review_login_from_ref(ref)
        if not login or not sha:
            continue
        bucket = tips.setdefault(login.lower(), [])
        if sha not in bucket:
            bucket.append(sha)
    return tips

def _review_tips_local_and_remote(
    repo_dir: str,
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Local + remote review tips from a single for-each-ref."""
    local_tips: dict[str, list[str]] = {}
    remote_tips: dict[str, list[str]] = {}
    for ref, sha in _history_ref_sha_pairs(repo_dir):
        login = _review_login_from_ref(ref)
        if not login or not sha:
            continue
        key = login.lower()
        if ref.startswith("refs/heads/cv-review"):
            bucket = local_tips.setdefault(key, [])
        elif ref.startswith("refs/remotes/origin/cv-review"):
            bucket = remote_tips.setdefault(key, [])
        else:
            continue
        if sha not in bucket:
            bucket.append(sha)
    return local_tips, remote_tips

def _history_log_refs(repo_dir: str) -> list[str]:
    """Refs for ``git log`` — minimize process spawns (esp. on Windows)."""
    refs: list[str] = []
    seen: set[str] = set()
    # One rev-parse for HEAD; main tips via for-each-ref (no per-ref verify spawn).
    if _git_rev_parse(repo_dir, "HEAD"):
        refs.append("HEAD")
        seen.add("HEAD")
    main_refs = _run_git(
        [
            "for-each-ref",
            "--format=%(refname)",
            "refs/heads/main",
            "refs/remotes/origin/main",
            "refs/heads/cv-review",
            "refs/remotes/origin/cv-review",
        ],
        cwd=repo_dir,
        timeout=30,
    )
    if main_refs.returncode == 0:
        for line in (main_refs.stdout or "").splitlines():
            ref = line.strip()
            if ref and ref not in seen:
                seen.add(ref)
                refs.append(ref)
    return refs

def build_project_history_model(
    commit_by_sha: dict[str, dict[str, Any]],
    main_tip: str,
    head_sha: str,
    review_tips: dict[str, list[str]],
    unpushed: set[str] | None = None,
    shared_shas: set[str] | None = None,
    start_stub_slugs: set[str] | None = None,
) -> dict[str, Any]:
    """Turn Git commits + review tips into version specs (DAG).

    ``start_stub_slugs``: branch slugs that keep a permanent ``…/start`` anchor
    (assigned/shared task lanes). The stub stays even after ``…/1``, ``…/2``, …
    Local DIY branches must not get a start stub.

    Side lanes form a hierarchy under main from nested names
    (``parent/child``, Git ``parent+child`` → parent_lane = parent). Parents
    are labeled before children; a tip only keeps commits after the parent line.
    """
    empty = {
        "commit_history": [],
        "version_specs": [],
        "tags_by_id": {},
        "sha_by_id": {},
        "head_id": None,
    }
    if not commit_by_sha:
        return empty
    id_by_sha: dict[str, str] = {}
    specs_by_id: dict[str, dict[str, Any]] = {}
    tags: dict[str, str] = {}
    sha_by_id: dict[str, str] = {}
    if shared_shas is None:
        # Without a repo scan: treat SHAs not in ``unpushed`` as shared.
        shared_shas = set()
        if unpushed is not None:
            shared_shas = {sha for sha in commit_by_sha if sha not in unpushed}

    def add_spec(version_id: str, sha: str, parent_id, branch: str) -> None:
        if sha in id_by_sha:
            return
        record = commit_by_sha.get(sha) or {}
        parents = record.get("parents") or []
        # Any multi-parent tip (Accept→main or nested child→parent) draws merge_from.
        is_merge = len(parents) > 1
        spec = {
            "id": version_id,
            "parent": parent_id,
            "branch": branch,
            "tag": version_id,
            "merge": is_merge,
        }
        id_by_sha[sha] = version_id
        specs_by_id[version_id] = spec
        tags[version_id] = version_id
        sha_by_id[version_id] = sha

    main_chain = _first_parent_chain(commit_by_sha, main_tip) if main_tip else []
    main_set = set(main_chain)
    for index, sha in enumerate(reversed(main_chain), start=1):
        record = commit_by_sha.get(sha) or {}
        parents = record.get("parents") or []
        first = parents[0] if parents else ""
        parent_id = id_by_sha.get(first)
        add_spec("main/%d" % index, sha, parent_id, "main")

    lane_shas: dict[str, list[str]] = {}
    # Tip per lane (even when it still points at a main commit — empty task branch).
    lane_tips: dict[str, str] = {}

    def remember_side(slug: str, tip: str) -> None:
        if not slug or not tip:
            return
        # Keep the farthest tip per slug (local + origin / merge extras).
        lane_tips[slug] = _prefer_farther_tip(
            commit_by_sha, lane_tips.get(slug) or "", tip
        )

    for login, tips in sorted(review_tips.items(), key=lambda item: item[0]):
        slug = _history_lane_slug(login)
        if isinstance(tips, str):
            tips = [tips]
        for tip in tips:
            remember_side(slug, tip)
    for merge_sha in main_chain:
        # Tip-conflict resolves are same-lane cube commits (or legacy 2-parent
        # mistakes) — not Accept lane→main. Do not map 2nd parents to task lanes.
        if _is_tip_conflict_resolve_commit(commit_by_sha, merge_sha):
            continue
        parents = (commit_by_sha.get(merge_sha) or {}).get("parents") or []
        for extra in parents[1:]:
            if not extra:
                continue
            slug = _slug_from_merge(commit_by_sha, merge_sha, extra, review_tips)
            if not slug:
                merge_msg = str(
                    (commit_by_sha.get(merge_sha) or {}).get("message") or ""
                ).strip()
                short = (merge_sha or "")[:7]
                detail = merge_msg or short or "unknown merge"
                raise GitHubAuthError(
                    "Could not map a merged version to a task lane.\n"
                    "%s\n"
                    "Ask the developer to integrate it."
                    % detail
                )
            remember_side(slug, extra)

    # Hierarchy under main: each side lane has a parent lane (\"\" = main).
    parent_of = _build_parent_lane_map(lane_tips)
    tips_by_parent: dict[str, list[str]] = {}
    for slug, tip in lane_tips.items():
        name = str(slug or "").strip()
        tip_sha = str(tip or "").strip()
        if not name or not tip_sha:
            continue
        key = parent_of.get(name) or ""
        tips_by_parent.setdefault(key, []).append(tip_sha)

    for slug, tip in lane_tips.items():
        name = str(slug or "").strip()
        tip_sha = str(tip or "").strip()
        parent_slug = parent_of.get(name) or ""
        parent_tip = str(lane_tips.get(parent_slug) or "").strip() if parent_slug else ""
        siblings = list(tips_by_parent.get(parent_slug) or [])
        lane_shas[name] = list(
            _exclusive_side_chain(
                commit_by_sha,
                tip_sha,
                main_set,
                parent_tip=parent_tip,
                sibling_tips=siblings,
            )
        )
    # Shared ancestors left unclaimed: prefer parent lane over child, then
    # farthest tip (mid-fork must not give sos/1 to q/gd).
    claimed = {sha for shas in lane_shas.values() for sha in shas}
    unclaimed_owners: dict[str, list[str]] = {}
    for slug, tip in lane_tips.items():
        for sha in _unique_side_chain(commit_by_sha, tip, main_set):
            if not sha or sha in claimed or sha in main_set:
                continue
            unclaimed_owners.setdefault(sha, []).append(slug)
    for sha, slugs in unclaimed_owners.items():
        best = _prefer_unclaimed_owner(
            slugs, lane_tips, parent_of, commit_by_sha, sha
        )
        if best:
            lane_shas.setdefault(best, []).append(sha)
            claimed.add(sha)

    # Permanent …/start anchors for Assign task lanes only (even after …/1+).
    # DIY Share branches must not be listed in start_stub_slugs.
    stub_ok = {
        str(name or "").strip().lower()
        for name in (start_stub_slugs or ())
        if str(name or "").strip()
    }
    for slug, tip in sorted(lane_tips.items()):
        if str(slug).strip().lower() not in stub_ok:
            continue
        anchor = _lane_start_anchor_sha(commit_by_sha, tip, main_set)
        parent_id = id_by_sha.get(anchor) if anchor else ""
        if not anchor or not parent_id:
            continue
        stub_id = "%s/start" % slug
        if stub_id in specs_by_id:
            continue
        specs_by_id[stub_id] = {
            "id": stub_id,
            "parent": parent_id,
            "branch": slug,
            "tag": stub_id,
            "merge": False,
            "lane_start": True,
        }
        tags[stub_id] = stub_id
        # Same SHA as main anchor — not registered in id_by_sha (main keeps the id).
        sha_by_id[stub_id] = anchor

    # Parent lanes before children so fork edges resolve (sos before q, …).
    lane_order = _topo_lane_order(lane_tips, parent_of, commit_by_sha)

    for slug in lane_order:
        shas = lane_shas.get(slug) or []
        unique = []
        seen = set()
        for sha in shas:
            if not sha or sha in seen or sha in id_by_sha:
                continue
            seen.add(sha)
            unique.append(sha)
        unique.sort(key=lambda item: str((commit_by_sha.get(item) or {}).get("date") or ""))
        stub_id = "%s/start" % slug
        stub_sha = sha_by_id.get(stub_id) or ""
        parent_slug = parent_of.get(slug) or parent_lane_slug(slug) or ""
        parent_stub_id = "%s/start" % parent_slug if parent_slug else ""
        parent_stub_sha = sha_by_id.get(parent_stub_id) or ""
        for index, sha in enumerate(unique, start=1):
            record = commit_by_sha.get(sha) or {}
            parents = record.get("parents") or []
            first = parents[0] if parents else ""
            parent_id = id_by_sha.get(first)
            # First real lane commit hangs off …/start, not directly off main.
            if stub_id in specs_by_id and first and stub_sha and first == stub_sha:
                parent_id = stub_id
            # Sub-branch created from a task …/start: Git parent SHA is the
            # main anchor (same as start). Hang under parent …/start, not main/N.
            elif (
                parent_stub_id
                and parent_stub_id in specs_by_id
                and first
                and parent_stub_sha
                and first == parent_stub_sha
            ):
                parent_id = parent_stub_id
            add_spec("%s/%d" % (slug, index), sha, parent_id, slug)

    leftover = []
    if head_sha:
        for sha in reversed(_first_parent_chain(commit_by_sha, head_sha)):
            if sha not in id_by_sha:
                leftover.append(sha)
    main_count = sum(1 for version_id in specs_by_id if version_id.startswith("main/"))
    for sha in leftover:
        record = commit_by_sha.get(sha) or {}
        parents = record.get("parents") or []
        first = parents[0] if parents else ""
        parent_id = id_by_sha.get(first)
        main_count += 1
        add_spec("main/%d" % main_count, sha, parent_id, "main")

    for extra_id in list(id_by_sha.values()):
        spec = specs_by_id.get(extra_id) or {}
        if not spec.get("merge"):
            continue
        sha = sha_by_id.get(extra_id) or ""
        parents = (commit_by_sha.get(sha) or {}).get("parents") or []
        merge_from = [id_by_sha[p] for p in parents[1:] if p in id_by_sha]
        if merge_from:
            spec["merge_from"] = merge_from

    history_rows = []
    seen_history_ids = set()
    for sha, version_id in id_by_sha.items():
        record = commit_by_sha.get(sha) or {}
        status = _lane_status(sha, shared_shas or set())
        history_rows.append(
            (
                record.get("date") or "",
                version_id,
                [
                    version_id,
                    _format_git_date(str(record.get("date") or "")),
                    str(record.get("author") or ""),
                    str(record.get("message") or ""),
                    status,
                ],
            )
        )
        seen_history_ids.add(version_id)
    # Lane-start stubs share a main SHA; still list them so Status/pick can see them.
    for version_id, spec in specs_by_id.items():
        if version_id in seen_history_ids:
            continue
        sha = sha_by_id.get(version_id) or ""
        record = commit_by_sha.get(sha) or {}
        status = _lane_status(sha, shared_shas or set())
        label = "Task start" if spec.get("lane_start") else str(record.get("message") or "")
        history_rows.append(
            (
                record.get("date") or "",
                version_id,
                [
                    version_id,
                    _format_git_date(str(record.get("date") or "")),
                    str(record.get("author") or ""),
                    label,
                    status,
                ],
            )
        )
        seen_history_ids.add(version_id)
    history_rows.sort(key=lambda item: item[0], reverse=True)
    specs = []
    seen_specs = set()
    for sha in reversed(main_chain):
        version_id = id_by_sha.get(sha)
        if version_id and version_id not in seen_specs:
            specs.append(specs_by_id[version_id])
            seen_specs.add(version_id)
    for spec in specs_by_id.values():
        if spec["id"] not in seen_specs:
            specs.append(spec)
            seen_specs.add(spec["id"])
    head_id = id_by_sha.get(head_sha) or id_by_sha.get(main_tip)
    return {
        "commit_history": [row for _date, _vid, row in history_rows],
        "version_specs": specs,
        "tags_by_id": tags,
        "sha_by_id": sha_by_id,
        "head_id": head_id,
    }

def _empty_history_model() -> dict[str, Any]:
    return {
        "commit_history": [],
        "version_specs": [],
        "tags_by_id": {},
        "sha_by_id": {},
        "head_id": None,
    }

def _ensure_ui_sync_caps_gitignored(repo_dir: str) -> None:
    """Keep .cv_ui_sync_caps.json local — never Share/push it to GitHub."""
    if not repo_dir or not os.path.isdir(repo_dir):
        return
    gitignore = os.path.join(repo_dir, ".gitignore")
    marker = _UI_SYNC_CAPS_FILE
    try:
        existing = ""
        if os.path.isfile(gitignore):
            with open(gitignore, encoding="utf-8") as handle:
                existing = handle.read()
        lines = existing.splitlines()
        if any(line.strip() == marker for line in lines):
            return
        suffix = "" if (not existing or existing.endswith("\n")) else "\n"
        with open(gitignore, "a", encoding="utf-8") as handle:
            handle.write("%s# Collaborative Versioning — local UI only\n%s\n" % (suffix, marker))
    except OSError:
        return
    # If it was staged earlier, unstage without deleting the file.
    _run_git(["rm", "--cached", "-f", "--ignore-unmatch", marker], cwd=repo_dir, timeout=20)

def capture_remote_sync_caps(repo_dir: str) -> dict[str, Any]:
    """Snapshot origin/main + origin review tips (for Version-tree display caps)."""
    origin = _git_rev_parse(repo_dir, "origin/main") or ""
    review = {}
    for login, tips in sorted(_review_tips(repo_dir, remote_only=True).items()):
        tip = ""
        for candidate in tips:
            if candidate:
                tip = candidate
        if tip:
            review[str(login).strip().lower()] = tip
    previous = load_remote_sync_caps(repo_dir) or {}
    return {
        "origin_main": origin,
        "review_tips": review,
        "task_start_slugs": list(previous.get("task_start_slugs") or []),
    }

def save_remote_sync_caps(repo_dir: str, caps: dict[str, Any] | None) -> None:
    """Persist which remote tips the Version tree is allowed to show until Update."""
    if not repo_dir or not os.path.isdir(repo_dir):
        return
    _ensure_ui_sync_caps_gitignored(repo_dir)
    path = os.path.join(repo_dir, _UI_SYNC_CAPS_FILE)
    task_starts = sorted(
        {
            str(name or "").strip().lower()
            for name in ((caps or {}).get("task_start_slugs") or [])
            if str(name or "").strip()
        }
    )
    payload = {
        "origin_main": str((caps or {}).get("origin_main") or "").strip(),
        "review_tips": dict((caps or {}).get("review_tips") or {}),
        "task_start_slugs": task_starts,
    }
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
    except OSError:
        pass

def load_remote_sync_caps(repo_dir: str) -> dict[str, Any] | None:
    if not repo_dir:
        return None
    path = os.path.join(repo_dir, _UI_SYNC_CAPS_FILE)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    tips = payload.get("review_tips")
    if tips is not None and not isinstance(tips, dict):
        tips = {}
    starts = payload.get("task_start_slugs")
    if starts is not None and not isinstance(starts, list):
        starts = []
    return {
        "origin_main": str(payload.get("origin_main") or "").strip(),
        "review_tips": {
            str(login).strip().lower(): str(sha).strip()
            for login, sha in (tips or {}).items()
            if str(login).strip() and str(sha).strip()
        },
        "task_start_slugs": sorted(
            {
                str(name or "").strip().lower()
                for name in (starts or [])
                if str(name or "").strip()
            }
        ),
    }

def _cap_remote_tip(repo_dir: str, stored: str, current: str) -> str:
    """If the user has not Validated Update, keep showing the last acknowledged tip."""
    stored = str(stored or "").strip()
    current = str(current or "").strip()
    if not stored:
        return current
    if not current or stored == current:
        return stored
    # current ahead of stored → hide newer commits until Update
    if _is_ancestor(repo_dir, stored, current):
        return stored
    return current

def _prefer_ahead_tip(repo_dir: str, capped: str, local_tip: str) -> str:
    """Prefer this computer's tip when it is ahead of (or equal to) the UI cap.

    Stale sync caps must not hide versions that already exist on local main / HEAD
    (e.g. just Shared from this computer).

    When local and capped tips have diverged (tip conflict), prefer the local tip so
    a polluted cap (e.g. full capture after Apply on another lane) cannot paint the
    shared tip as if Update/Reset had already been Validated.
    """
    capped = str(capped or "").strip()
    local_tip = str(local_tip or "").strip()
    if not local_tip:
        return capped
    if not capped:
        return local_tip
    if capped == local_tip:
        return local_tip
    if _is_ancestor(repo_dir, capped, local_tip):
        return local_tip
    if _is_ancestor(repo_dir, local_tip, capped):
        # Local behind acknowledged shared — show shared (Update/Reset already ack'd).
        return capped
    # Diverged: keep local tip until the user Validates Update / Reset / merge.
    return local_tip

def derive_remote_sync_caps_from_history(
    repo_dir: str, history: dict[str, Any] | None
) -> dict[str, Any]:
    """Build UI caps from versions already shown (Version tree / Compare Local snapshot).

    Used before a Compare peek-fetch so Open does not suddenly show newer origin tips
    that were only fetched for the compare dialog.

    Do **not** acknowledge a remote lane merely because ``main`` is an ancestor of
    its tip (that invented phantom ``…/start`` nodes after Reload). Only:
    - lanes with a unique side commit already on the freeze, or
    - lanes already acknowledged by a prior Validate Update (previous caps), kept
      when still valid.
    """
    known = _history_shas(history)
    commit_by_sha = _read_repo_commits(repo_dir)
    origin = _git_rev_parse(repo_dir, "origin/main") or ""
    main_set = set(_first_parent_chain(commit_by_sha, origin)) if origin else set()
    if not main_set and origin:
        main_set = {origin}
    previous = load_remote_sync_caps(repo_dir) or {}
    prev_review = {
        str(login).strip().lower(): str(sha).strip()
        for login, sha in (previous.get("review_tips") or {}).items()
        if str(login).strip() and str(sha).strip()
    }

    def _newest_known_on_chain(tip: str) -> str:
        if not tip:
            return ""
        for sha in _first_parent_chain(commit_by_sha, tip):
            if sha in known:
                return sha
        return ""

    def _newest_known_side_commit(tip: str) -> str:
        """Newest freeze SHA unique to this lane (stops at main — never main itself)."""
        if not tip:
            return ""
        for sha in _first_parent_chain(commit_by_sha, tip):
            if sha in main_set:
                break
            if sha in known:
                return sha
        return ""

    origin_cap = _newest_known_on_chain(origin) or origin
    remote_tips = _review_tips(repo_dir, remote_only=True)
    review: dict[str, str] = {}
    for login, tips in sorted(remote_tips.items()):
        key = str(login).strip().lower()
        current = ""
        for candidate in tips:
            if candidate:
                current = candidate
        if not key or not current:
            continue
        side_known = _newest_known_side_commit(current)
        if side_known:
            review[key] = side_known
        elif current in known and current not in main_set:
            review[key] = current

    # Preserve prior Update acks; drop polluted "main-only" acks for DIY lanes that
    # now have side commits never shown on the Version tree.
    for key, stored in prev_review.items():
        if key in review:
            continue
        current = ""
        for candidate in remote_tips.get(key) or ():
            if candidate:
                current = str(candidate).strip()
        if not current:
            current = stored
        if current in main_set:
            # Empty shared tip (Assign …/start) still on main — keep after Update.
            review[key] = current
        elif stored not in main_set:
            review[key] = _cap_remote_tip(repo_dir, stored, current) or stored
        # else: stored was main but remote tip has real side commits → do not peek-ack

    return {
        "origin_main": origin_cap,
        "review_tips": review,
        "task_start_slugs": list(previous.get("task_start_slugs") or []),
    }

def read_project_history(repo_dir: str, *, apply_ui_caps: bool = True) -> dict[str, Any]:
    """Read saved versions, including review lines, as a DAG.

    When ``apply_ui_caps`` is True (default for the Version tree UI), remote tips
    are capped to the last Validate Update / Take / explicit sync — so a Compare
    peek-fetch alone does not rewrite the Version tree on the next Open.
    """
    empty = _empty_history_model()
    commit_by_sha = _read_repo_commits(repo_dir)
    if not commit_by_sha:
        return empty
    origin = _git_rev_parse(repo_dir, "origin/main")
    local_main = _git_rev_parse(repo_dir, "refs/heads/main") or _git_rev_parse(
        repo_dir, "main"
    )
    head_sha = _git_rev_parse(repo_dir, "HEAD")
    local_tips, remote_tips = _review_tips_local_and_remote(repo_dir)
    main_tip = origin or local_main

    if apply_ui_caps:
        caps = load_remote_sync_caps(repo_dir)
        if caps:
            main_tip = (
                _cap_remote_tip(repo_dir, caps.get("origin_main") or "", origin or "")
                or local_main
            )
            stored_review = caps.get("review_tips") or {}
            capped_remote: dict[str, list[str]] = {}
            for login, tips in remote_tips.items():
                current = ""
                for candidate in tips:
                    if candidate:
                        current = candidate
                key = str(login).strip().lower()
                # Missing key = this remote branch was never acknowledged in the
                # Version tree (e.g. seen only in Compare, then Close). Do not
                # absorb it on the next Save/Open — wait for Validate Update.
                if key not in stored_review:
                    continue
                use = _cap_remote_tip(repo_dir, stored_review.get(key) or "", current)
                if use:
                    capped_remote[login] = [use]
            remote_tips = capped_remote

    # Never hide tips this computer already has on main (Share/Accept before caps refresh).
    # Do NOT advance main from HEAD when HEAD is on a side branch — that would paint
    # new branch commits as main/N (e.g. Save → Create a branch). Same when Switch
    # left HEAD detached on an older task-lane commit (not on cv-review/* by name).
    main_tip = _prefer_ahead_tip(repo_dir, main_tip or "", local_main or "")
    review_tips: dict[str, list[str]] = dict(remote_tips)
    for login, tips in local_tips.items():
        bucket = review_tips.setdefault(login, [])
        for tip in tips:
            if tip and tip not in bucket:
                bucket.append(tip)
    on_side = bool(
        head_sha
        and head_is_side_review_commit(
            repo_dir, head_sha, main_tip or local_main, review_tips
        )
    )
    if head_sha and not on_side:
        main_tip = _prefer_ahead_tip(repo_dir, main_tip or "", head_sha) or main_tip

    shared_shas = _shared_remote_shas(repo_dir, commit_by_sha)
    line_tip = (
        head_sha
        if on_side
        else (local_main or head_sha or "")
    )
    unpushed = _unpushed_commit_shas(
        repo_dir,
        commit_by_sha=commit_by_sha,
        shared_shas=shared_shas,
        line_tip=line_tip,
    )
    # Permanent …/start for Assign tasks only — not every origin/cv-review (DIY Share).
    stub_slugs = _start_stub_slugs_for_history(
        repo_dir, remote_tips, main_tip or local_main or "", commit_by_sha
    )
    model = build_project_history_model(
        commit_by_sha,
        main_tip,
        head_sha,
        review_tips,
        unpushed,
        shared_shas=shared_shas,
        start_stub_slugs=stub_slugs,
    )
    if not model.get("version_specs"):
        return empty
    return model

def _first_parent_merge_base(commit_by_sha: dict[str, dict], tip_a: str, tip_b: str) -> str:
    """Approximate merge-base using first-parent chains (main-line compare)."""
    if not tip_a or not tip_b:
        return ""
    a_set = set(_first_parent_chain(commit_by_sha, tip_a))
    for sha in _first_parent_chain(commit_by_sha, tip_b):
        if sha in a_set:
            return sha
    return ""

def _history_shas(model: dict[str, Any] | None) -> set[str]:
    return {str(sha) for sha in ((model or {}).get("sha_by_id") or {}).values() if sha}

def read_compare_project_histories(
    repo_dir: str,
    local_history: dict[str, Any] | None = None,
    remote_tips_synced: bool = False,
) -> dict[str, Any]:
    """Build local vs shared graphs for Compare (call after fetch for the remote side).

    Does not change HEAD / worktree.

    - ``local_history``: frozen Version-tree bundle from *before* fetch (exact UI state).
      If omitted, falls back to a local-only rebuild (main/HEAD + local review heads).
    - Shared graph: ``origin/main`` + ``origin/cv-review/*`` after fetch.
    - Diff (dashed boxes): SHA set difference between the two graphs
      (e.g. hemido214/1 already in local ⇒ not marked on remote; only /2 is).
    - ``conflict``: tip divergence on main and/or any named ``cv-review/*`` lane.
    - ``conflict_lanes``: lane names that diverged (``main`` and/or branch slugs).
    """
    empty = _empty_history_model()
    # Shared tips: prefer GitHub ls-remote. Skip when the caller just fetched:
    # that already ran the same listing, and a second round-trip only waits.
    if remote_tips_synced:
        remote_review_tips = _review_tips(repo_dir, remote_only=True)
    else:
        remote_review_tips = _sync_origin_review_tips_from_ls_remote(repo_dir)
    if not remote_review_tips:
        remote_review_tips = _review_tips(repo_dir, remote_only=True)
    commit_by_sha = _read_repo_commits(repo_dir)
    remote_review_tips = _prefer_farthest_review_tips(commit_by_sha, remote_review_tips)
    origin = _git_rev_parse(repo_dir, "origin/main")
    local_main = _git_rev_parse(repo_dir, "refs/heads/main") or _git_rev_parse(
        repo_dir, "main"
    )
    head_sha = _git_rev_parse(repo_dir, "HEAD")
    shared_shas = _shared_remote_shas(repo_dir, commit_by_sha)
    local_review_tips = _prefer_farthest_review_tips(
        commit_by_sha, _review_tips(repo_dir, local_only=True)
    )
    on_side = bool(
        head_sha
        and head_is_side_review_commit(
            repo_dir, head_sha, local_main or origin, local_review_tips
        )
    )
    line_tip = head_sha if on_side else (local_main or head_sha or "")
    unpushed = _unpushed_commit_shas(
        repo_dir,
        commit_by_sha=commit_by_sha,
        shared_shas=shared_shas,
        line_tip=line_tip,
    )

    remote_main_shas: set[str] = (
        set(_first_parent_chain(commit_by_sha, origin)) if origin else set()
    )
    local_main_shas: set[str] = (
        set(_first_parent_chain(commit_by_sha, local_main)) if local_main else set()
    )

    # Shared = what GitHub has now (after fetch / ls-remote sync).
    remote_stub_slugs = _start_stub_slugs_for_history(
        repo_dir, remote_review_tips, origin or local_main or "", commit_by_sha
    )
    remote_model = empty
    if (origin or remote_review_tips) and commit_by_sha:
        remote_model = build_project_history_model(
            commit_by_sha,
            origin or "",
            origin or "",
            remote_review_tips,
            set(),
            shared_shas=shared_shas,
            start_stub_slugs=remote_stub_slugs,
        )

    # Local = Version-tree freeze when it still covers this computer's tips.
    # If freeze is stale (e.g. caps hid a tip just Shared locally), rebuild from
    # local refs so Compare does not mark our own pushed tip as "only remote".
    local_model = empty
    freeze_ok = isinstance(local_history, dict) and (
        local_history.get("version_specs") or local_history.get("sha_by_id")
    )
    freeze_shas = _history_shas(local_history) if freeze_ok else set()
    local_ref_shas = set(local_main_shas)
    if head_sha:
        local_ref_shas.update(_first_parent_chain(commit_by_sha, head_sha))
    for tips in local_review_tips.values():
        tip = _first_tip(tips)
        if tip:
            local_ref_shas.update(_first_parent_chain(commit_by_sha, tip))
    freeze_misses_local = bool(
        local_ref_shas and any(sha not in freeze_shas for sha in (
            {local_main, head_sha} - {""}
        ))
    )
    if freeze_ok and not freeze_misses_local:
        local_model = dict(local_history)
    elif commit_by_sha and (local_main or head_sha or local_review_tips):
        review_for_local = dict(local_review_tips)
        # Keep named lanes already shown in the Version tree (acked remote tips).
        # Do not treat "main is an ancestor" as evidence — that pulled DIY remote
        # lanes into Compare Local as phantom …/start nodes.
        if freeze_ok:
            freeze_lanes = _history_lane_slugs(local_history)
            main_stop = remote_main_shas or local_main_shas or set()
            for slug, tips in remote_review_tips.items():
                tip = _first_tip(tips)
                if not tip:
                    continue
                key = str(slug or "").strip().lower()
                side = {
                    sha
                    for sha in _unique_side_chain(commit_by_sha, tip, main_stop)
                    if sha
                }
                on_tree = bool(side & freeze_shas) or key in freeze_lanes
                if not on_tree:
                    continue
                bucket = review_for_local.setdefault(slug, [])
                # Cap to the newest side commit already on the freeze (not newer remote).
                shown = ""
                for sha in _first_parent_chain(commit_by_sha, tip):
                    if sha in main_stop:
                        break
                    if sha in freeze_shas:
                        shown = sha
                        break
                if not shown and key in freeze_lanes and tip in main_stop:
                    # Empty / start-only lane on the freeze (Assign tip still on main).
                    shown = tip
                if shown and shown not in bucket:
                    bucket.append(shown)
        if head_is_side_review_commit(
            repo_dir, head_sha, local_main or origin, review_for_local
        ):
            main_for_local = local_main or ""
        else:
            main_for_local = _prefer_ahead_tip(
                repo_dir, local_main or "", head_sha or ""
            ) or (local_main or head_sha or "")
        if freeze_ok:
            # Newest Version-tree main SHA still on the shared/local first-parent line.
            freeze_main = ""
            for sha in _first_parent_chain(
                commit_by_sha, origin or local_main or head_sha or ""
            ):
                if sha in freeze_shas:
                    freeze_main = sha
                    break
            main_for_local = _prefer_ahead_tip(
                repo_dir, freeze_main or "", main_for_local or ""
            )
        local_model = build_project_history_model(
            commit_by_sha,
            main_for_local,
            head_sha or main_for_local,
            review_for_local,
            unpushed,
            shared_shas=shared_shas,
            start_stub_slugs=remote_stub_slugs,
        )
    elif freeze_ok:
        local_model = dict(local_history)

    local_shas = _history_shas(local_model) | local_ref_shas
    remote_shas = _history_shas(remote_model)
    only_remote_shas = remote_shas - local_shas
    only_local_shas = _history_shas(local_model) - remote_shas
    # …/start shares main's SHA and exists on both sides once the lane is known.
    # SHA-set diff alone can miss commits after that anchor — always include
    # remote unique-side commits not already in the local freeze / local refs.
    main_stop = remote_main_shas or local_main_shas or set()
    for _slug, tips in remote_review_tips.items():
        remote_tip = _first_tip(tips)
        if not remote_tip:
            continue
        for sha in _unique_side_chain(commit_by_sha, remote_tip, main_stop):
            if sha and sha not in local_shas:
                only_remote_shas.add(sha)
                remote_shas.add(sha)
    # Stale review-tip SHAs that are already ancestors of this computer's main
    # (via merge second-parents after Accept / cube Apply) are not "incoming".
    # Example: origin/cv-review/dgf tip still listed while local dgf tip moved —
    # the old tip remains reachable from main and must not block Share.
    main_reach_local = (
        _all_reachable_shas(commit_by_sha, local_main or head_sha or "")
        if commit_by_sha
        else set()
    )
    if main_reach_local:
        only_remote_shas -= main_reach_local
    has_remote_extras = bool(only_remote_shas)
    has_local_extras = bool(only_local_shas)
    # Empty task lanes share a main SHA — SHA diff misses them. Detect new remote
    # branch names that are not yet on the frozen Version tree / local heads.
    local_lane_slugs = _history_lane_slugs(local_model) | {
        str(name).strip().lower()
        for name in local_review_tips
        if str(name).strip()
    }
    main_reach_origin = (
        _all_reachable_shas(commit_by_sha, origin) if origin and commit_by_sha else set()
    )
    known_lane_tip_shas = local_shas | main_reach_local | main_reach_origin
    # First-parent main only: Assign …/start tips sit here by design (same SHA as
    # the anchor main node). Those empty lanes must still count as "new".
    main_first_parent = (
        set(_first_parent_chain(commit_by_sha, origin)) if origin and commit_by_sha else set()
    )
    if not main_first_parent and origin:
        main_first_parent = {origin}
    # Remote lane after Merge/Apply is not "new" when its tip is already known
    # *and* that tip is not an empty-on-main Assign anchor (tip on main FP).
    new_remote_lanes = []
    for name in remote_review_tips:
        key = str(name or "").strip().lower()
        if not key or key in local_lane_slugs:
            continue
        tip = _first_tip(remote_review_tips.get(name))
        empty_assign_tip = bool(tip and tip in main_first_parent)
        if tip and tip in known_lane_tip_shas and not empty_assign_tip:
            continue
        new_remote_lanes.append(key)
    new_remote_lanes = sorted(new_remote_lanes)
    has_new_remote_lanes = bool(new_remote_lanes)
    aligned = (
        not has_remote_extras
        and not has_local_extras
        and not has_new_remote_lanes
    )

    conflict_lanes: list[str] = []
    conflict_local_shas: set[str] = set()
    conflict_remote_shas: set[str] = set()

    def _mark_lane_conflict(lane: str, local_tip: str, remote_tip: str) -> None:
        if not local_tip or not remote_tip or local_tip == remote_tip:
            return
        if not _tips_diverged(commit_by_sha, local_tip, remote_tip):
            return
        key = str(lane or "").strip()
        if not key or key in conflict_lanes:
            return
        conflict_lanes.append(key)
        base = _first_parent_merge_base(commit_by_sha, local_tip, remote_tip)
        local_chain = set(_first_parent_chain(commit_by_sha, local_tip))
        remote_chain = set(_first_parent_chain(commit_by_sha, remote_tip))
        if base:
            conflict_local_shas.update(
                sha for sha in local_chain if sha != base and sha not in remote_chain
            )
            conflict_remote_shas.update(
                sha for sha in remote_chain if sha != base and sha not in local_chain
            )
        else:
            conflict_local_shas.update(local_chain - remote_chain)
            conflict_remote_shas.update(remote_chain - local_chain)

    if commit_by_sha:
        _mark_lane_conflict("main", local_main or "", origin or "")
        lane_names = sorted(
            set(local_review_tips.keys()) | set(remote_review_tips.keys()),
            key=lambda name: str(name).lower(),
        )
        for slug in lane_names:
            local_tip = _first_tip(local_review_tips.get(slug))
            remote_tip = _first_tip(remote_review_tips.get(slug))
            _mark_lane_conflict(str(slug), local_tip, remote_tip)

    conflict = bool(conflict_lanes)
    conflict_includes_main = "main" in conflict_lanes

    # Branch already merged on shared, but this computer still has a different tip.
    # Flat lanes (under main): shared tip integrated into origin/main.
    # Nested lanes (c/a under c): shared tip integrated into parent lane.
    # Covers local-ahead and local-vs-shared divergence; local-behind stays
    # shared-ahead. Obsolete lanes are removed from conflict_lanes below.
    obsolete_merged_lanes: list[str] = []
    if commit_by_sha:
        main_reach = (
            _all_reachable_shas(commit_by_sha, origin) if origin else set()
        )
        # First-parent main line only (not merge second-parents).
        main_first_parent = (
            set(_first_parent_chain(commit_by_sha, origin)) if origin else set()
        )
        for slug in sorted(
            set(local_review_tips.keys()) | set(remote_review_tips.keys()),
            key=lambda name: str(name).lower(),
        ):
            local_tip = _first_tip(local_review_tips.get(slug))
            remote_tip = _first_tip(remote_review_tips.get(slug))
            if not local_tip or not remote_tip:
                continue
            parent = parent_lane_slug(slug)
            if parent:
                # Nested: obsolete vs parent tip (remote parent preferred = shared).
                parent_tip = _first_tip(remote_review_tips.get(parent)) or _first_tip(
                    local_review_tips.get(parent)
                )
                if not parent_tip:
                    continue
                parent_reach = _all_reachable_shas(commit_by_sha, parent_tip)
                parent_fp = set(_first_parent_chain(commit_by_sha, parent_tip))
                if local_tip in parent_reach:
                    continue
                # Empty nested lane tip sits on parent first-parent — not obsolete.
                if remote_tip in parent_fp:
                    continue
                if remote_tip not in parent_reach:
                    continue
            else:
                # Flat under main: obsolete when shared tip is on main.
                if not origin or local_tip in main_reach:
                    continue
                # Empty task lanes keep origin tip on main (e.g. tache1/start).
                if remote_tip in main_first_parent:
                    continue
                if not _branch_merged_into_main(commit_by_sha, origin, remote_tip):
                    continue
            if local_tip == remote_tip:
                continue
            # Local only behind shared on this lane → shared-ahead / Update, not obsolete.
            if _sha_is_ancestor_in_map(commit_by_sha, local_tip, remote_tip):
                continue
            # Local ahead of shared tip, OR diverged from it: once shared tip is
            # already in the parent (main or nested parent), treat as obsolete and
            # Reset to the shared lane tip (do not keep a separate tip-conflict).
            obsolete_merged_lanes.append(str(slug))
    obsolete_merged = bool(obsolete_merged_lanes)

    # Obsolete wins over tip-conflict on the same lane (e.g. local c/a/2 vs shared
    # c/a/2 after that shared tip was merged into c).
    if obsolete_merged_lanes and conflict_lanes:
        obsolete_keys = {
            str(name).strip().lower()
            for name in obsolete_merged_lanes
            if str(name).strip()
        }
        conflict_lanes = [
            name
            for name in conflict_lanes
            if str(name).strip().lower() not in obsolete_keys
        ]
        conflict = bool(conflict_lanes)
        conflict_includes_main = any(
            str(name).strip().lower() == "main" for name in conflict_lanes
        )

    # Shared ahead, no tip fork: local tip is a strict ancestor of remote tip (or
    # remote tip exists with no local tip). Safe to fast-forward like Update.
    shared_ahead_lanes: list[str] = []
    conflict_keys = {
        str(name).strip().lower()
        for name in conflict_lanes
        if str(name).strip()
    }
    if commit_by_sha:
        if (
            origin
            and local_main
            and origin != local_main
            and "main" not in conflict_keys
            and not _tips_diverged(commit_by_sha, local_main, origin)
            and _sha_is_ancestor_in_map(commit_by_sha, local_main, origin)
        ):
            shared_ahead_lanes.append("main")
        for slug in sorted(
            set(local_review_tips.keys()) | set(remote_review_tips.keys()),
            key=lambda name: str(name).lower(),
        ):
            key = str(slug or "").strip().lower()
            if not key or key in conflict_keys:
                continue
            local_tip = _first_tip(local_review_tips.get(slug))
            remote_tip = _first_tip(remote_review_tips.get(slug))
            if not remote_tip:
                continue
            if not local_tip:
                # No local branch ref, but the shared tip is already in this
                # computer's tree (merged into main, branch pointer dropped).
                # Not a catch-up — nothing new to draw.
                if remote_tip in local_shas or remote_tip in main_reach_local:
                    continue
                shared_ahead_lanes.append(str(slug))
                continue
            if local_tip == remote_tip:
                continue
            if _tips_diverged(commit_by_sha, local_tip, remote_tip):
                continue
            if _sha_is_ancestor_in_map(commit_by_sha, local_tip, remote_tip):
                shared_ahead_lanes.append(str(slug))
        ahead_keys = {str(name).strip().lower() for name in shared_ahead_lanes}
        for name in new_remote_lanes:
            key = str(name or "").strip().lower()
            if key and key not in conflict_keys and key not in ahead_keys:
                shared_ahead_lanes.append(str(name).strip())
                ahead_keys.add(key)

    reset_lanes = list(conflict_lanes)
    if obsolete_merged and not conflict:
        # Reset obsolete tips to shared. Include main only when a *flat* lane was
        # merged into main (same as before). Nested obsolete (into parent) must
        # not force a main reset — only the obsolete child lane(s).
        reset_lanes = [
            name
            for name in obsolete_merged_lanes
            if str(name).strip().lower() != "main"
        ]
        has_flat_obsolete = any(
            not parent_lane_slug(name) for name in obsolete_merged_lanes
        )
        if has_flat_obsolete:
            reset_lanes = ["main"] + [
                name
                for name in reset_lanes
                if str(name).strip().lower() != "main"
            ]
    elif conflict:
        # Reset all / per-lane plan: also catch up shared-ahead + obsolete lanes.
        seen_reset = {str(name).strip().lower() for name in reset_lanes}
        for name in list(shared_ahead_lanes) + list(obsolete_merged_lanes):
            key = str(name).strip().lower()
            if key and key not in seen_reset:
                reset_lanes.append(str(name).strip())
                seen_reset.add(key)

    # Result preview: pedagogical union (merge coming — not applied).
    result_model = empty
    if commit_by_sha:
        merged_tips = dict(remote_review_tips)
        for login, tips in local_review_tips.items():
            bucket = merged_tips.setdefault(login, [])
            for tip in tips:
                if tip not in bucket:
                    bucket.append(tip)
        result_model = build_project_history_model(
            commit_by_sha,
            origin or local_main or head_sha,
            head_sha or origin or local_main,
            merged_tips,
            unpushed,
            shared_shas=shared_shas,
            start_stub_slugs=remote_stub_slugs,
        )

    if reset_lanes:
        # Scoped reset preview: shared tips for conflict + shared-ahead lanes.
        reset_model = _build_scoped_reset_preview(
            local_model, remote_model, reset_lanes
        )
    else:
        reset_model = remote_model

    def _ids_for_shas(model: dict[str, Any], shas: set[str]) -> set[str]:
        sha_by_id = model.get("sha_by_id") or {}
        return {vid for vid, sha in sha_by_id.items() if sha in shas}

    def _ids_for_lanes(model: dict[str, Any], lanes) -> set[str]:
        wanted = {str(name).strip().lower() for name in (lanes or ()) if str(name).strip()}
        if not wanted:
            return set()
        found: set[str] = set()
        for spec in (model or {}).get("version_specs") or []:
            if not isinstance(spec, dict):
                continue
            branch = str(spec.get("branch") or "").strip().lower()
            vid = str(spec.get("id") or "").strip()
            if vid and branch in wanted:
                found.add(vid)
        return found

    only_remote_ids = _ids_for_shas(remote_model, only_remote_shas) | _ids_for_lanes(
        remote_model, new_remote_lanes
    )
    # Result / Update preview uses the union model — mark new empty lanes there too.
    only_remote_ids_result = only_remote_ids | _ids_for_lanes(
        result_model, new_remote_lanes
    )

    return {
        "local": local_model,
        "remote": remote_model,
        "result": result_model,
        "reset": reset_model,
        "only_local_shas": only_local_shas,
        "only_remote_shas": only_remote_shas,
        "only_local_ids_local": _ids_for_shas(local_model, only_local_shas),
        "only_remote_ids_remote": only_remote_ids,
        "only_remote_ids_result": only_remote_ids_result,
        "conflict_ids_local": _ids_for_shas(local_model, conflict_local_shas),
        "conflict_ids_remote": _ids_for_shas(remote_model, conflict_remote_shas),
        "conflict_lanes": list(conflict_lanes),
        "conflict_includes_main": conflict_includes_main,
        "obsolete_merged": obsolete_merged,
        "obsolete_merged_lanes": list(obsolete_merged_lanes),
        "shared_ahead_lanes": list(shared_ahead_lanes),
        "reset_lanes": list(reset_lanes),
        "has_local_extras": has_local_extras,
        "has_remote_extras": has_remote_extras,
        "has_new_remote_lanes": has_new_remote_lanes,
        "new_remote_lanes": list(new_remote_lanes),
        "conflict": conflict,
        "aligned": aligned,
    }

def _first_tip(tips) -> str:
    if isinstance(tips, str):
        return tips.strip()
    if isinstance(tips, (list, tuple)):
        for tip in tips:
            text = str(tip or "").strip()
            if text:
                return text
    return ""

def _all_reachable_shas(commit_by_sha: dict[str, dict], tip: str) -> set[str]:
    """All ancestors of tip following every parent (merges included)."""
    if not tip or not commit_by_sha:
        return set()
    seen: set[str] = set()
    stack = [tip]
    while stack:
        sha = stack.pop()
        if not sha or sha in seen:
            continue
        seen.add(sha)
        parents = (commit_by_sha.get(sha) or {}).get("parents") or []
        for parent in parents:
            if parent and parent not in seen:
                stack.append(parent)
    return seen

def _branch_merged_into_main(
    commit_by_sha: dict[str, dict], origin: str, branch_tip: str
) -> bool:
    """True when this exact tip is already reachable from shared main.

    Do not treat ancestor commits as proof: a nested lane that forked from a
    tip later merged onto main is not itself merged (false obsolete otherwise).
    """
    if not origin or not branch_tip or not commit_by_sha:
        return False
    return branch_tip in _all_reachable_shas(commit_by_sha, origin)

def _tips_diverged(commit_by_sha: dict[str, dict], tip_a: str, tip_b: str) -> bool:
    """True when neither tip is an ancestor of the other (same lane conflict).

    Uses all parents (not only first-parent) so a branch tip that was merged into
    main is still recognized as an ancestor of the merge commit — otherwise Compare
    falsely reports a tip conflict on that branch when only main advanced.
    """
    if not tip_a or not tip_b or tip_a == tip_b or not commit_by_sha:
        return False
    a_reach = _all_reachable_shas(commit_by_sha, tip_a)
    b_reach = _all_reachable_shas(commit_by_sha, tip_b)
    return tip_a not in b_reach and tip_b not in a_reach

def build_scoped_reset_preview(
    local_model: dict[str, Any],
    remote_model: dict[str, Any],
    conflict_lanes: list[str],
) -> dict[str, Any]:
    """Local graph, but listed lanes replaced by the shared (remote) tips.

    ``conflict_lanes`` may also include shared-ahead (non-conflict) lanes to catch up.
    Used by Compare Reset all and by the per-lane plan Result preview.
    """
    return _build_scoped_reset_preview(local_model, remote_model, conflict_lanes)

def _build_scoped_reset_preview(
    local_model: dict[str, Any],
    remote_model: dict[str, Any],
    conflict_lanes: list[str],
) -> dict[str, Any]:
    """Local graph, but listed lanes replaced by the shared (remote) tips.

    ``conflict_lanes`` may also include shared-ahead (non-conflict) lanes to catch up.
    """
    lanes = {str(name).strip().lower() for name in (conflict_lanes or []) if name}
    # No lanes to replace → local graph unchanged (never collapse to remote-only).
    if not lanes:
        return dict(local_model or _empty_history_model())

    local_specs = list((local_model or {}).get("version_specs") or [])
    remote_specs = list((remote_model or {}).get("version_specs") or [])
    # Always: keep non-listed local lanes; swap listed lanes to shared tips.
    # (Former shortcut "main alone → entire remote" dropped local-only branches.)
    kept = [
        dict(spec)
        for spec in local_specs
        if str((spec or {}).get("branch") or "main").strip().lower() not in lanes
    ]
    added = [
        dict(spec)
        for spec in remote_specs
        if str((spec or {}).get("branch") or "main").strip().lower() in lanes
    ]
    specs = kept + added
    local_sha = dict((local_model or {}).get("sha_by_id") or {})
    remote_sha = dict((remote_model or {}).get("sha_by_id") or {})
    sha_by_id = {}
    for spec in specs:
        vid = str((spec or {}).get("id") or "")
        if not vid:
            continue
        branch = str((spec or {}).get("branch") or "main").strip().lower()
        if branch in lanes:
            sha_by_id[vid] = remote_sha.get(vid) or local_sha.get(vid) or ""
        else:
            sha_by_id[vid] = local_sha.get(vid) or remote_sha.get(vid) or ""
    tags = dict((local_model or {}).get("tags_by_id") or {})
    tags.update(dict((remote_model or {}).get("tags_by_id") or {}))
    # Prefer remote history rows for replaced lanes, else local.
    history_rows = []
    seen = set()
    for row in list((remote_model or {}).get("commit_history") or []) + list(
        (local_model or {}).get("commit_history") or []
    ):
        if not row:
            continue
        vid = str(row[0] or "")
        if not vid or vid not in sha_by_id or vid in seen:
            continue
        seen.add(vid)
        history_rows.append(list(row))
    # Head: keep local head when it still exists; else shared.
    local_head = (local_model or {}).get("head_id")
    remote_head = (remote_model or {}).get("head_id")
    head_id = local_head if local_head in sha_by_id else remote_head
    if head_id not in sha_by_id:
        head_id = remote_head or local_head
    return {
        "commit_history": history_rows,
        "version_specs": specs,
        "tags_by_id": tags,
        "sha_by_id": sha_by_id,
        "head_id": head_id,
    }

def _is_contents_conflict(detail: str) -> bool:
    lower = (detail or "").lower()
    return (
        "409" in lower
        or "sha does not match" in lower
        or "sha doesn't match" in lower
        or "is not a blob" in lower
    )

def is_project_messages_conflict(stdout: str = "", stderr: str = "") -> bool:
    return _is_contents_conflict("%s\n%s" % (stderr or "", stdout or ""))

