"""Share / publish / cube-merge / review-request flows.

Loaded into CollaborativeVersioningLib.github_auth shared namespace.
"""

def work_is_on_review_branch(repo_dir: str) -> bool:
    return _current_branch_name(repo_dir).startswith("cv-review/")

def head_is_side_review_commit(
    repo_dir: str,
    head_sha: str | None = None,
    main_tip: str | None = None,
    review_tips: dict | None = None,
) -> bool:
    """True when HEAD is on a cv-review lane beyond main (incl. detached older task node).

    Switch to an older task tip leaves HEAD detached — ``work_is_on_review_branch``
    is then false. Callers must not treat that HEAD as a main-line tip.
    """
    if work_is_on_review_branch(repo_dir):
        return True
    head = str(head_sha or "").strip() or _git_rev_parse(repo_dir, "HEAD")
    if not head:
        return False
    main = str(main_tip or "").strip() or _git_rev_parse(
        repo_dir, "refs/heads/main"
    ) or _git_rev_parse(repo_dir, "origin/main")
    tips = review_tips
    if tips is None:
        tips = {}
        for src in (
            _review_tips(repo_dir, local_only=True),
            _review_tips(repo_dir, remote_only=True),
        ):
            for slug, bucket in (src or {}).items():
                dest = tips.setdefault(slug, [])
                for tip in bucket or []:
                    if tip and tip not in dest:
                        dest.append(tip)
    for bucket in (tips or {}).values():
        for tip in bucket or []:
            tip_sha = str(tip or "").strip()
            if not tip_sha:
                continue
            if tip_sha != head and not _is_ancestor(repo_dir, head, tip_sha):
                continue
            # Shared fork with main (e.g. …/start == main tip): still main-line.
            if main and (head == main or _is_ancestor(repo_dir, head, main)):
                continue
            # Ahead of main on the review lane, or diverged from main.
            if not main or _is_ancestor(repo_dir, main, head) or not _is_ancestor(
                repo_dir, head, main
            ):
                return True
    return False

def commit_local_version(repo_dir: str, message: str) -> None:
    """Commit all files in the local project folder. Does not publish them."""
    _stage_and_commit(repo_dir, message, "Could not save the version.")

def start_local_review_branch(repo_dir: str, branch_name: str) -> str:
    """Create or switch to cv-review/<slug> at HEAD without publishing. Returns slug.

    ``branch_name`` may be nested (``parent/child``). Keeps the worktree (mixed
    reset) so a following Save can commit on that branch.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    slug = normalize_lane_path(branch_name)
    if not slug:
        raise GitHubAuthError("Choose a branch name first.")
    branch = review_branch_for(slug)
    head = _git_rev_parse(repo_dir, "HEAD")
    if not head:
        raise GitHubAuthError("Could not save the version.")
    existing = _git_rev_parse(repo_dir, "refs/heads/%s" % branch) or _git_rev_parse(
        repo_dir, "refs/remotes/origin/%s" % branch
    )
    if existing and existing != head:
        if _is_ancestor(repo_dir, head, existing):
            raise GitHubAuthError(
                "Branch '%s' already has versions ahead of this one.\n\n"
                "Switch to that branch in the version tree, then Save." % slug
            )
        if not _is_ancestor(repo_dir, existing, head):
            raise GitHubAuthError(
                "Branch '%s' already exists with different versions.\n\n"
                "Choose another name, or switch to that branch first." % slug
            )
    login = current_login()
    if login:
        _configure_repo_identity(repo_dir, login)
    _point_head_at(repo_dir, branch, head)
    return slug

def sha_is_shared_on_remote(repo_dir: str, sha: str) -> bool:
    """True when this commit is already on origin/main or origin/cv-review/*."""
    tip = _git_rev_parse(repo_dir, sha)
    if not tip or not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        return False
    commit_by_sha = _read_repo_commits(repo_dir)
    if not commit_by_sha:
        return False
    shared = _shared_remote_shas(repo_dir, commit_by_sha)
    return tip.lower() in {item.lower() for item in shared}

def _history_lane_key(lane: str) -> str:
    """Stable lane id for comparisons (``main`` or normalized review path)."""
    name = str(lane or "").strip()
    if not name or name.lower() == "main":
        return "main"
    return normalize_lane_path(name) or name.lower()

def lanes_deriving_from_version(
    repo_dir: str, sha: str, lane: str = "main"
) -> list[str]:
    """Other review-lane slugs whose tip is this commit or a descendant of it.

    Used to refuse Delete when side branches still fork from the node (avoids
    rewriting history that silently moves the node under another lane).
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        return []
    target = _git_rev_parse(repo_dir, sha)
    if not target:
        return []
    current = _history_lane_key(lane)
    deriving: list[str] = []
    seen: set[str] = set()
    local_tips, remote_tips = _review_tips_local_and_remote(repo_dir)
    for source in (local_tips, remote_tips):
        for slug, bucket in (source or {}).items():
            key = normalize_lane_path(slug) or str(slug or "").strip().lower()
            if not key or key == current or key in seen:
                continue
            depends = False
            for tip in bucket or []:
                tip_sha = str(tip or "").strip()
                if not tip_sha:
                    continue
                if tip_sha.lower() == target.lower() or _is_ancestor(
                    repo_dir, target, tip_sha
                ):
                    depends = True
                    break
            if depends:
                seen.add(key)
                deriving.append(key)
    deriving.sort()
    return deriving

def _refuse_delete_if_derived_lanes(
    repo_dir: str, target: str, lane: str
) -> None:
    blocking = lanes_deriving_from_version(repo_dir, target, lane)
    if not blocking:
        return
    listed = ", ".join(blocking)
    raise GitHubAuthError(
        "Cannot delete this version: other branches still start from it (%s).\n\n"
        "Delete the versions on those branches first, then try again."
        % listed
    )

def delete_local_unshared_version(repo_dir: str, sha: str, lane: str = "main") -> str:
    """Drop a local commit that was never shared. Returns the SHA to check out after.

    Works for any unshared commit on the lane's first-parent line (tip or middle).
    Shared commits are refused.

    Tip → move branch to parent.
    Middle → rebuild newer commits with the same file trees onto the parent
    (no patch rebase — avoids conflicts on full project snapshots).

    Refuses when another review lane still forks from this commit (user must
    delete those derived versions first).

    If that leaves a local-only review branch with no unique commits (DIY branch,
    not an assigned task on origin), the empty branch is removed and main is checked out.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    # Clear a stuck rebase from a previous failed delete attempt.
    _abort_rebase_if_any(repo_dir)
    target = _git_rev_parse(repo_dir, sha)
    if not target:
        raise GitHubAuthError("Could not find that version.")
    branch = git_branch_for_history_lane(lane)
    branch_tip = _git_rev_parse(repo_dir, "refs/heads/%s" % branch)
    if not branch_tip:
        raise GitHubAuthError("Could not find that branch tip.")
    if sha_is_shared_on_remote(repo_dir, target):
        raise GitHubAuthError(
            "Shared versions cannot be deleted.\n\n"
            "Delete is only for versions saved on this computer and not shared yet."
        )
    _refuse_delete_if_derived_lanes(repo_dir, target, lane)
    commit_by_sha = _read_repo_commits(repo_dir)
    chain = _first_parent_chain(commit_by_sha, branch_tip)
    if target not in set(chain):
        raise GitHubAuthError(
            "That version is not on this branch line.\n\n"
            "Open it on its own branch, then try Delete again."
        )
    # Do not rewrite history that already includes a shared newer tip.
    for sha_on_line in chain:
        if sha_on_line == target:
            break
        if sha_is_shared_on_remote(repo_dir, sha_on_line):
            raise GitHubAuthError(
                "Cannot delete this version: a newer shared version depends on it."
            )
    parents = (commit_by_sha.get(target) or {}).get("parents") or []
    parent = parents[0] if parents else ""
    if not parent:
        raise GitHubAuthError("Cannot delete the first version of this project.")
    login = current_login()
    if login:
        _configure_repo_identity(repo_dir, login)
    if target.lower() == branch_tip.lower():
        _checkout_branch_at(repo_dir, branch, parent)
        return _drop_empty_local_only_review_branch(repo_dir, branch, parent)
    # Newer commits on the line (tip → … → child of target), tip first.
    newer = []
    for sha_on_line in chain:
        if sha_on_line == target:
            break
        newer.append(sha_on_line)
    # Replay oldest-first, keeping each version's exact project tree.
    new_parent = parent
    for old_sha in reversed(newer):
        tree = _run_git(
            ["rev-parse", "%s^{tree}" % old_sha],
            cwd=repo_dir,
            timeout=20,
        )
        tree_sha = (tree.stdout or "").strip()
        if tree.returncode != 0 or not tree_sha:
            raise GitHubAuthError("Could not delete that version.")
        message = str((commit_by_sha.get(old_sha) or {}).get("message") or "New version")
        new_parent = _commit_tree_with_parent(repo_dir, tree_sha, new_parent, message)
    _checkout_branch_at(repo_dir, branch, new_parent)
    return _drop_empty_local_only_review_branch(repo_dir, branch, new_parent)

def create_and_publish_task_branch(repo_dir: str, sha: str, branch_name: str) -> str:
    """Create cv-review/<slug> at sha and push only that ref. Does not move HEAD/main.

    The start commit must already be shared. Other local unshared versions are not pushed.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    slug = normalize_lane_path(branch_name)
    if not slug:
        raise GitHubAuthError("Could not name the task branch.")
    tip = _git_rev_parse(repo_dir, sha)
    if not tip:
        raise GitHubAuthError("Start version not found in the local project.")
    # Refresh remote refs only (no worktree change) so we see existing task branches.
    fetch_remote_updates(repo_dir)
    if not sha_is_shared_on_remote(repo_dir, tip):
        raise GitHubAuthError(
            "You have to share this version first before using it as a task start."
        )
    branch = review_branch_for(slug)
    remote_tip = _git_rev_parse(repo_dir, "refs/remotes/origin/%s" % branch)
    local_tip = _git_rev_parse(repo_dir, "refs/heads/%s" % branch)
    existing = remote_tip or local_tip
    if existing and existing.lower() != tip.lower():
        raise GitHubAuthError(
            "Task branch '%s' already exists with different versions.\n\n"
            "Choose another branch name." % slug
        )
    created = _run_git(["branch", "-f", branch, tip], cwd=repo_dir, timeout=30)
    if created.returncode != 0:
        detail = (created.stderr or created.stdout or "").strip()
        raise GitHubAuthError(
            "Could not create the task branch.\n%s" % detail[:400]
        )
    if remote_tip and remote_tip.lower() == tip.lower():
        _acknowledge_task_branch_cap(repo_dir, slug, tip)
        return slug
    push = _run_git(
        ["push", "origin", "%s:refs/heads/%s" % (tip, branch)],
        cwd=repo_dir,
        timeout=180,
    )
    if push.returncode != 0:
        _raise_share_failure((push.stderr or push.stdout or "").strip())
    _run_git(
        ["update-ref", "refs/remotes/origin/%s" % branch, tip],
        cwd=repo_dir,
        timeout=20,
    )
    _acknowledge_task_branch_cap(repo_dir, slug, tip)
    return slug

def ensure_can_share_with_shared(
    repo_dir: str,
    local_history: dict[str, Any] | None = None,
    action: str = "share",
) -> None:
    """Fetch and refuse publish actions when the shared project is ahead or tips diverged.

    Used before Share and before Assign (task-branch push). Local unshared
    versions alone do not block. Remote extras, new remote lanes, or tip
    conflicts require Compare → Update/resolve first.

    ``obsolete_merged`` is not a Share gate: Save on an already-integrated tip
    already forces Create a branch. Obsolete (flat→main or nested→parent) is
    resolved in Compare, not blocked here.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    fetch_remote_updates(repo_dir)
    # fetch already listed origin/cv-review/* — do not ls-remote GitHub again.
    compare = read_compare_project_histories(
        repo_dir,
        local_history=local_history,
        remote_tips_synced=True,
    )
    if (
        compare.get("has_remote_extras")
        or compare.get("has_new_remote_lanes")
        or compare.get("conflict")
    ):
        verb = str(action or "share").strip().lower() or "share"
        label = verb[:1].upper() + verb[1:]
        raise GitHubAuthError(
            "Could not %s. The shared project has versions that are not on "
            "this computer yet (or tips diverged).\n\n"
            "Open Compare with shared (bell), Update or resolve, then %s again."
            % (verb, label)
        )

def publish_current_line(repo_dir: str, branch_name: str | None = None) -> str:
    """Publish only the current branch (main or another branch). Returns 'main' or slug.

    ``branch_name`` is the Version-tree lane (e.g. cdcxcx). Needed when Switch left
    HEAD detached on an older task-lane commit — Git is not on cv-review/* then.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    slug = normalize_lane_path(branch_name) if branch_name else ""
    if slug:
        return publish_review_branch(repo_dir, slug)
    if work_is_on_review_branch(repo_dir):
        return publish_review_branch(repo_dir, None)
    share_local_versions(repo_dir)
    return "main"

def is_viewing_older_than_branch_tip(repo_dir: str, lane: str = "main") -> bool:
    """True when HEAD is a strict ancestor of the lane's **local** tip.

    Happens after Switch to an older version: the tip (e.g. unshared main/2–3)
    stays on the branch while the worktree shows an earlier commit.

    Only ``refs/heads/…`` counts (main and side lanes). Origin ahead without
    Validate Update must not force Create a branch — same rule as main — so a
    user on the local tip can Save to diverge when shared has advanced.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        return False
    branch = git_branch_for_history_lane(lane)
    head = _git_rev_parse(repo_dir, "HEAD")
    if not head:
        return False
    tip = _git_rev_parse(repo_dir, "refs/heads/%s" % branch)
    if not tip or tip == head:
        return False
    return _is_ancestor(repo_dir, head, tip)

def share_local_versions(repo_dir: str) -> None:
    """Publish the current main-line version to origin/main. Does not create a new version.

    Named branches are published separately via ``publish_review_branch`` /
    ``publish_current_line`` — this path never creates or updates a side branch.

    When Switch left HEAD on an older main commit (tip still ahead locally),
    Share publishes only up to HEAD — later unshared tips (e.g. main/3 while
    viewing main/2) stay local until you Switch there and Share again.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    if work_is_on_review_branch(repo_dir):
        raise GitHubAuthError(
            "You are on a branch (not main).\n\n"
            "Share publishes this named branch only — not main."
        )
    head = _git_rev_parse(repo_dir, "HEAD")
    main_tip = _git_rev_parse(repo_dir, "refs/heads/main") or head
    if (
        head
        and main_tip
        and head != main_tip
        and _is_ancestor(repo_dir, head, main_tip)
    ):
        share_sha = head
    else:
        share_sha = main_tip or head
    if not share_sha:
        raise GitHubAuthError("Could not share the project yet.")
    origin_sha = _git_rev_parse(repo_dir, "origin/main")
    if origin_sha and (
        origin_sha == share_sha
        or (_is_ancestor(repo_dir, share_sha, origin_sha) and share_sha != origin_sha)
    ):
        raise GitHubAuthError("No new versions to share.")
    login = current_login()
    if login:
        _configure_repo_identity(repo_dir, login)
    # Shared main diverged from this share point — merge using the worktree HEAD.
    if origin_sha and not _is_ancestor(repo_dir, origin_sha, share_sha):
        _merge_head_into_shared_project(repo_dir, login or "owner")
        return
    push = _run_git(
        ["push", "-u", "origin", "%s:refs/heads/main" % share_sha],
        cwd=repo_dir,
        timeout=180,
    )
    if push.returncode != 0:
        _raise_share_failure((push.stderr or push.stdout or "").strip())
    _run_git(["update-ref", "refs/remotes/origin/main", share_sha], cwd=repo_dir, timeout=20)
    _run_git(["branch", "--set-upstream-to=origin/main", "main"], cwd=repo_dir, timeout=20)

def _merge_head_into_shared_project(repo_dir: str, login: str) -> None:
    """Merge this computer's line into the shared project. No pull request.

    The shared project keeps its history as the first parent. The files at the
    merge are this computer's current version (the work that was just saved).
    """
    origin = _git_rev_parse(repo_dir, "origin/main")
    head = _git_rev_parse(repo_dir, "HEAD")
    if not origin or not head:
        raise GitHubAuthError("Could not share the project yet.")
    tree = _run_git(["rev-parse", "%s^{tree}" % head], cwd=repo_dir, timeout=20)
    tree_sha = (tree.stdout or "").strip()
    if tree.returncode != 0 or not tree_sha:
        raise GitHubAuthError("Could not share the project yet.")
    name = normalize_github_username(login) or "owner"
    commit = _run_git(
        [
            "commit-tree",
            tree_sha,
            "-p",
            origin,
            "-p",
            head,
            "-m",
            "Accept version from %s" % name,
        ],
        cwd=repo_dir,
        timeout=30,
    )
    merge_sha = (commit.stdout or "").strip()
    if commit.returncode != 0 or not merge_sha:
        detail = (commit.stderr or commit.stdout or "").strip()
        raise GitHubAuthError("Could not share the project yet.\n%s" % detail[:400])
    _run_git(["update-ref", "refs/heads/main", merge_sha], cwd=repo_dir, timeout=20)
    push = _run_git(
        ["push", "origin", "%s:refs/heads/main" % merge_sha],
        cwd=repo_dir,
        timeout=180,
    )
    if push.returncode != 0:
        _raise_share_failure((push.stderr or push.stdout or "").strip())
    _run_git(["update-ref", "refs/remotes/origin/main", merge_sha], cwd=repo_dir, timeout=20)
    checkout_local_version(repo_dir, merge_sha, "main")
    _run_git(["branch", "--set-upstream-to=origin/main", "main"], cwd=repo_dir, timeout=20)

def ensure_merge_target_has_no_unshared_locals(
    repo_dir: str, target_lane: str = "main"
) -> None:
    """Block Merge/Accept when the target tip has local-only work ahead of shared.

    Merge/Accept build on the shared target tip then move the local tip there.
    Unshared local versions on that target would otherwise disappear silently.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    raw = str(target_lane or "main").strip() or "main"
    if raw.lower() == "main":
        display = "main"
        local_tip = _git_rev_parse(repo_dir, "refs/heads/main")
        shared_tip = _git_rev_parse(
            repo_dir, "refs/remotes/origin/main"
        ) or _git_rev_parse(repo_dir, "origin/main")
    else:
        path = normalize_lane_path(raw)
        if not path:
            return
        display = path
        branch = review_branch_for(path)
        local_tip = _git_rev_parse(repo_dir, "refs/heads/%s" % branch)
        shared_tip = _git_rev_parse(repo_dir, "refs/remotes/origin/%s" % branch)
    if not local_tip or not shared_tip or local_tip == shared_tip:
        return
    # Shared tip already contains local → nothing local-only to lose.
    if _is_ancestor(repo_dir, local_tip, shared_tip):
        return
    # Local ahead of shared, or tips diverged: shared-based merge would drop locals.
    raise GitHubAuthError(
        "Could not continue.\n\n"
        "Branch %s has local versions that are not shared yet.\n\n"
        "Share branch %s first, then try again."
        % (display, display)
    )

def _is_tip_conflict_resolve_commit(
    commit_by_sha: dict[str, dict], merge_sha: str
) -> bool:
    """True for tip-conflict cube resolves (not Accept lane→parent merges)."""
    message = str((commit_by_sha.get(merge_sha) or {}).get("message") or "")
    if re.search(r"Resolve tip conflict on\s+\S+", message, re.I):
        return True
    # Legacy 2-parent Apply message (wrong Accept-like topology) — still skip
    # task-lane mapping so history/Compare can open again.
    if re.search(r"Merge cubes \(shared \+ local\) on\s+\S+", message, re.I):
        return True
    return False

def merge_cube_manifest_resolving_tip_conflict(
    repo_dir: str,
    lane: str,
    merged_manifest: dict,
) -> str:
    """Resolve a same-lane tip conflict via cube content on top of the shared tip.

    Not an Accept-style 2-parent merge: one parent = shared tip, new local tip
    with merged cubes (unshared until Share). Avoids Version-tree task-lane mapping.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    if not isinstance(merged_manifest, dict):
        raise GitHubAuthError("Could not apply the cube merge.")
    raw = str(lane or "").strip() or "main"
    if raw.lower() == "main":
        display = "main"
        branch = "main"
    else:
        path = normalize_lane_path(raw)
        if not path:
            raise GitHubAuthError("Could not apply the cube merge.")
        display = path
        branch = review_branch_for(display)
    local_tip, origin_tip = lane_local_and_origin_tips(repo_dir, display)
    if not origin_tip:
        raise GitHubAuthError(
            "Could not find the shared tip for branch '%s'." % display
        )
    if not local_tip:
        raise GitHubAuthError(
            "Could not find the local tip for branch '%s'." % display
        )
    if local_tip == origin_tip:
        raise GitHubAuthError(
            "Branch %s already matches shared — nothing to Apply." % display
        )

    login = current_login()
    if login:
        _configure_repo_identity(repo_dir, login)

    from CollaborativeVersioningLib import SegmentationCubes

    # No restore of the pre-Compare version (success or failure): that checkout
    # could move another lane's tip (e.g. main back onto an abandoned local tip
    # after Reset). Success lands on the merged tip; failure leaves detached work.
    digests = _cv_seg_digests(merged_manifest)
    # Base = shared tip; pull any missing cube blocks from the local tip.
    checkout_local_version(repo_dir, origin_tip, display, attach_branch=False)
    _fill_missing_cv_seg_blocks_from_commit(repo_dir, local_tip, digests)
    SegmentationCubes.save_manifest(repo_dir, merged_manifest)

    add = _run_git(
        ["add", "-A", "--", SegmentationCubes.STORE_DIRNAME],
        cwd=repo_dir,
        timeout=120,
    )
    if add.returncode != 0:
        detail = (add.stderr or add.stdout or "").strip()
        raise GitHubAuthError(
            "Could not apply the cube merge.\n%s" % detail[:400]
        )
    tree = _run_git(["write-tree"], cwd=repo_dir, timeout=60)
    tree_sha = (tree.stdout or "").strip()
    if tree.returncode != 0 or not tree_sha:
        detail = (tree.stderr or tree.stdout or "").strip()
        raise GitHubAuthError(
            "Could not apply the cube merge.\n%s" % detail[:400]
        )
    # Single parent (shared tip) — ordinary local version, not Accept topology.
    commit = _run_git(
        [
            "commit-tree",
            tree_sha,
            "-p",
            origin_tip,
            "-m",
            "Resolve tip conflict on %s" % display,
        ],
        cwd=repo_dir,
        timeout=30,
    )
    new_sha = (commit.stdout or "").strip()
    if commit.returncode != 0 or not new_sha:
        detail = (commit.stderr or commit.stdout or "").strip()
        raise GitHubAuthError(
            "Could not apply the cube merge.\n%s" % detail[:400]
        )
    # Drop dirty worktree from the write; stay detached until we attach new tip.
    reset = _run_git(
        ["reset", "--hard", origin_tip], cwd=repo_dir, timeout=120
    )
    if reset.returncode != 0:
        detail = (reset.stderr or reset.stdout or "").strip()
        raise GitHubAuthError(
            "Could not apply the cube merge.\n%s" % detail[:400]
        )

    # Local tip only — do not push; no remote activity (Share when ready).
    _run_git(
        ["update-ref", "refs/heads/%s" % branch, new_sha],
        cwd=repo_dir,
        timeout=20,
    )
    if branch == "main":
        _run_git(
            ["branch", "--set-upstream-to=origin/main", "main"],
            cwd=repo_dir,
            timeout=20,
        )
    # Land on the merged unshared tip only.
    checkout_local_version(repo_dir, new_sha, display)
    return display

def publish_review_branch(repo_dir: str, branch_name: str | None = None) -> str:
    """Share current versions on a named branch beside main. Returns the slug used.

    Does not rewind local main. Unshared main commits beyond the fork stay local
    until Share on main; the fork point on main is published when needed so
    colleagues keep ``main/N`` labels.

    When HEAD is detached on an older lane commit (tip still ahead locally), Share
    publishes only up to HEAD and does not move the local tip backward — same idea
    as sharing an older main commit.

    Parent tips on origin are created/advanced first (main, then nested root →
    parent) so remotes reconstruct the same hierarchy as this computer.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    login = current_login()
    if not login:
        raise GitHubNotSignedInError(not_signed_in_message())
    _configure_repo_identity(repo_dir, login)
    slug = (
        normalize_lane_path(branch_name)
        if branch_name
        else current_review_branch_slug(repo_dir)
    )
    if not slug:
        raise GitHubAuthError("Choose a branch name first.")
    branch = review_branch_for(slug)
    head = _git_rev_parse(repo_dir, "HEAD")
    if not head:
        raise GitHubAuthError("Could not share the project yet.")
    remote_tip = _git_rev_parse(repo_dir, "refs/remotes/origin/%s" % branch)
    local_tip = _git_rev_parse(repo_dir, "refs/heads/%s" % branch)
    if remote_tip and remote_tip != head and not _is_ancestor(repo_dir, remote_tip, head):
        raise GitHubAuthError(
            "Could not share on this branch.\n\n"
            "Switch to a version on this branch first, then Save, then Share again."
        )
    if remote_tip and (
        remote_tip == head
        or (_is_ancestor(repo_dir, head, remote_tip) and head != remote_tip)
    ):
        raise GitHubAuthError("No new versions to share.")
    current = _current_branch_name(repo_dir)
    tip_ahead = bool(
        local_tip
        and head != local_tip
        and _is_ancestor(repo_dir, head, local_tip)
    )
    # Attach only when not already on the branch and attaching would not rewind the tip.
    if current != branch and not tip_ahead:
        _point_head_at(repo_dir, branch, head)
    _publish_parent_lane_tips_for_share(repo_dir, slug, head)
    _push_review_sha_to_origin(repo_dir, head, branch)
    # Local refs/heads/main is left as-is (may stay ahead of the published fork).
    return slug

def submit_review_line(full_name: str, branch_name: str | None = None) -> str:
    """Open a review for an already shared named branch. Does not push."""
    login = current_login()
    if not login:
        raise GitHubNotSignedInError(not_signed_in_message())
    slug = normalize_lane_path(branch_name) if branch_name else ""
    if not slug:
        dest = local_project_dir(full_name, login)
        slug = current_review_branch_slug(dest)
    if not slug:
        raise GitHubAuthError("Share a branch first.")
    branch = review_branch_for(slug)
    owner, repo = _split_project_name(full_name)
    existing = _run_gh(
        ["api", "repos/%s/%s/git/ref/heads/%s" % (owner, repo, branch)],
        timeout=30,
    )
    if existing.returncode != 0:
        raise GitHubAuthError("Share your branch first.")
    title = "Share request from %s (%s)" % (login, slug)
    body = "A colleague sent a version for review in 3D Slicer."
    created = _run_gh(
        [
            "pr",
            "create",
            "--repo",
            full_name,
            "--base",
            "main",
            "--head",
            branch,
            "--title",
            title,
            "--body",
            body,
        ],
        timeout=60,
    )
    if created.returncode == 0:
        return "sent"
    detail = (created.stderr or created.stdout or "").strip()
    lower = detail.lower()
    if "already exists" in lower or "already a pull request" in lower:
        return "updated"
    raise GitHubAuthError("Could not send the version for review.\n%s" % detail[:400])

def find_open_review_request(full_name: str, login: str) -> dict[str, Any] | None:
    """Open review opened by this person on any named cv-review/* branch."""
    name = normalize_github_username(login)
    if not name or not full_name:
        return None
    result = _run_gh(
        [
            "pr",
            "list",
            "--repo",
            full_name,
            "--state",
            "open",
            "--limit",
            "30",
            "--json",
            "number,headRefName,title,author",
        ],
        timeout=40,
    )
    if result.returncode != 0:
        return None
    try:
        payload = json.loads(result.stdout or "[]")
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, list):
        return None
    title_prefix = "share request from %s" % name.lower()
    fallback = None
    for item in payload:
        if not isinstance(item, dict) or item.get("number") is None:
            continue
        head = str(item.get("headRefName") or "").strip()
        title = str(item.get("title") or "").strip().lower()
        author = item.get("author") or {}
        author_login = ""
        if isinstance(author, dict):
            author_login = normalize_github_username(str(author.get("login") or ""))
        if head.startswith("cv-review/") and author_login.lower() == name.lower():
            return {
                "number": item.get("number"),
                "full_name": full_name,
                "author": name,
                "branch": head,
            }
        if title.startswith(title_prefix) and head.startswith("cv-review/") and fallback is None:
            fallback = {
                "number": item.get("number"),
                "full_name": full_name,
                "author": name,
                "branch": head,
            }
    return fallback

def find_open_review_request_for_branch(full_name: str, branch: str) -> dict[str, Any] | None:
    """Open review whose head is this named branch (cv-review/<slug> or full ref name)."""
    head_name = str(branch or "").strip()
    if head_name and not head_name.startswith("cv-review/"):
        head_name = review_branch_for(head_name)
    if not head_name or not full_name:
        return None
    result = _run_gh(
        [
            "pr",
            "list",
            "--repo",
            full_name,
            "--state",
            "open",
            "--limit",
            "30",
            "--json",
            "number,headRefName,title,author",
        ],
        timeout=40,
    )
    if result.returncode != 0:
        return None
    try:
        payload = json.loads(result.stdout or "[]")
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, list):
        return None
    for item in payload:
        if not isinstance(item, dict) or item.get("number") is None:
            continue
        head = str(item.get("headRefName") or "").strip()
        if head.lower() != head_name.lower():
            continue
        author = item.get("author") or {}
        author_login = ""
        if isinstance(author, dict):
            author_login = normalize_github_username(str(author.get("login") or ""))
        return {
            "number": item.get("number"),
            "full_name": full_name,
            "author": author_login,
            "branch": head or head_name,
        }
    return None

def _ensure_github_branch(full_name: str, branch: str, sha: str) -> None:
    """Recreate a review line on GitHub if Accept/Decline removed the name."""
    if not full_name or not branch or not sha:
        return
    owner, repo = _split_project_name(full_name)
    existing = _run_gh(
        ["api", "repos/%s/%s/git/ref/heads/%s" % (owner, repo, branch)],
        timeout=30,
    )
    if existing.returncode == 0:
        return
    created = _run_gh(
        [
            "api",
            "-X",
            "POST",
            "repos/%s/%s/git/refs" % (owner, repo),
            "-f",
            "ref=refs/heads/%s" % branch,
            "-f",
            "sha=%s" % sha,
        ],
        timeout=40,
    )
    if created.returncode == 0:
        return
    detail = (created.stderr or created.stdout or "").strip().lower()
    if "already exists" in detail or "reference already exists" in detail:
        return

def _share_request_head(full_name: str, number) -> tuple[str, str]:
    result = _run_gh(
        [
            "pr",
            "view",
            str(number),
            "--repo",
            full_name,
            "--json",
            "headRefName,headRefOid",
        ],
        timeout=30,
    )
    if result.returncode != 0:
        return "", ""
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return "", ""
    if not isinstance(payload, dict):
        return "", ""
    branch = str(payload.get("headRefName") or "").strip()
    sha = str(payload.get("headRefOid") or "").strip()
    return branch, sha

def _restore_checkout_after_merge(
    repo_dir: str, restore_sha: str, restore_lane: str
) -> None:
    """Put HEAD + worktree back on the version that was displayed before merge.

    Accept/Merge must not leave the user on the merge-target tip when the Version
    tree selector still points at another node (e.g. local DIY). Other branch
    tips stay untouched.
    """
    tip = _git_rev_parse(repo_dir, restore_sha) or str(restore_sha or "").strip()
    lane = str(restore_lane or "main").strip() or "main"
    if not tip:
        return
    checkout_local_version(repo_dir, tip, lane)

def decline_share_request(full_name: str, number, branch: str = "") -> None:
    """Close the review request but keep the colleague's versions."""
    head_branch, head_sha = _share_request_head(full_name, number)
    keep_branch = (branch or head_branch or "").strip()
    result = _run_gh(
        [
            "pr",
            "close",
            str(number),
            "--repo",
            full_name,
        ],
        timeout=40,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        lower = detail.lower()
        if "already" not in lower and "not found" not in lower:
            raise GitHubAuthError("Could not decline the version.\n%s" % detail[:400])
    if keep_branch and head_sha:
        try:
            _ensure_github_branch(full_name, keep_branch, head_sha)
        except (GitHubAuthError, OSError, ValueError):
            pass

def commit_and_push(repo_dir: str, message: str) -> None:
    """Commit all files in the local project folder and publish them."""
    _stage_and_commit(repo_dir, message, "Could not save the first version.")
    _run_git(["branch", "-M", "main"], cwd=repo_dir)
    push = _run_git(["push", "-u", "origin", "main"], cwd=repo_dir, timeout=180)
    if push.returncode != 0:
        raise GitHubAuthError(
            "Could not share the project yet.\n%s" % (push.stderr or push.stdout or "").strip()[:400]
        )

def _shared_remote_shas(repo_dir: str, commit_by_sha: dict[str, dict]) -> set[str]:
    """SHAs already on GitHub: origin/main (+ merge sides) and origin/cv-review/*."""
    shared: set[str] = set()
    origin = _git_rev_parse(repo_dir, "origin/main")
    if origin:
        main_chain = _first_parent_chain(commit_by_sha, origin)
        shared.update(main_chain)
        for sha in main_chain:
            parents = (commit_by_sha.get(sha) or {}).get("parents") or []
            for extra in parents[1:]:
                if extra:
                    shared.update(_first_parent_chain(commit_by_sha, extra))
    for ref, tip in _history_ref_sha_pairs(repo_dir):
        if not ref.startswith("refs/remotes/origin/cv-review"):
            continue
        if tip:
            shared.update(_first_parent_chain(commit_by_sha, tip))
    return shared

def adopt_shared_main(repo_dir: str) -> None:
    """Point local main (and worktree) at origin/main. Prefer calling after fetch."""
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    origin = _git_rev_parse(repo_dir, "origin/main")
    if not origin:
        raise GitHubAuthError("Could not find the shared project tip.")
    login = current_login()
    if login:
        _configure_repo_identity(repo_dir, login)
    _run_git(["update-ref", "refs/heads/main", origin], cwd=repo_dir, timeout=20)
    checkout_local_version(repo_dir, origin, "main")
    _run_git(["branch", "--set-upstream-to=origin/main", "main"], cwd=repo_dir, timeout=20)
    _run_git(["update-ref", "refs/remotes/origin/main", origin], cwd=repo_dir, timeout=20)

def publish_project_activity(
    full_name: str,
    kind: str = "",
    text: str = "",
    event: dict | None = None,
) -> None:
    """Append one project activity event. Safe to call after Share / People / Join.

    Pass a pre-built event to keep its timestamp (e.g. built at Share time, published
    after a UI popup so the network wait does not delay the dialog).
    """
    if not full_name:
        return
    try:
        ensure_project_info_branch(full_name)
    except (GitHubAuthError, OSError, ValueError):
        pass
    if event is None:
        event = build_project_activity(current_login() or "Someone", kind, text)
    elif not isinstance(event, dict) or not str(event.get("id") or "").strip():
        return
    last_error = ""
    for _attempt in range(4):
        fetch = _run_gh(project_messages_fetch_args(full_name), timeout=40)
        try:
            messages, sha, tasks, activity, reads, presence = parse_project_messages_output(
                fetch.stdout or "",
                fetch.stderr or "",
                fetch.returncode,
            )
        except GitHubAuthError as error:
            last_error = str(error)
            break
        merged = list(activity or [])
        if not any(str(item.get("id") or "") == event["id"] for item in merged):
            merged.append(event)
        put = _run_gh(
            project_messages_put_args(
                full_name,
                messages,
                sha=sha,
                tasks=tasks,
                activity=merged,
                reads=reads,
                presence=presence,
            ),
            timeout=40,
        )
        if put.returncode == 0:
            return
        detail = "%s\n%s" % (put.stderr or "", put.stdout or "")
        if is_project_messages_conflict(put.stdout or "", put.stderr or ""):
            continue
        last_error = detail.strip()
        break
    if last_error:
        raise GitHubAuthError("Could not record the notification.\n%s" % last_error[:400])

