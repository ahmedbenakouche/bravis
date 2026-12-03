"""Review-lane naming, hierarchy, and parent-share helpers.

Loaded into CollaborativeVersioningLib.github_auth shared namespace.
"""

def _start_stub_slugs_for_history(
    repo_dir: str,
    remote_tips: dict[str, list[str]],
    main_tip: str,
    commit_by_sha: dict[str, dict],
) -> set[str]:
    """Slugs that keep a permanent ``…/start`` node (Assign tasks only).

    DIY Share also creates ``origin/cv-review/*`` — those must NOT get a Task start
    stub. Include: task branch_slugs from project-info / caps, and empty shared
    lanes whose tip still sits on main (Assign before any Save).
    """
    stubs: set[str] = set()
    caps = load_remote_sync_caps(repo_dir) or {}
    for name in caps.get("task_start_slugs") or []:
        key = str(name or "").strip().lower()
        if key:
            stubs.add(key)
    stubs.update(_task_branch_slugs_from_project_info(repo_dir))
    main_set = set(_first_parent_chain(commit_by_sha, main_tip)) if main_tip else set()
    if not main_set and main_tip:
        main_set = {main_tip}
    for slug, tips in (remote_tips or {}).items():
        key = str(slug or "").strip().lower()
        tip = _first_tip(tips)
        if key and tip and tip in main_set:
            stubs.add(key)
    return stubs

def git_branch_for_history_lane(lane: str) -> str:
    """Map a version-tree lane name to the local git branch that owns it."""
    name = str(lane or "").strip()
    if not name or name.lower() == "main":
        return "main"
    return review_branch_for(name)

def normalize_branch_slug(name: str) -> str:
    """Safe single-segment lane name (no ``/``). Use ``normalize_lane_path`` for nests."""
    text = " ".join(str(name or "").strip().split())
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip(".-_")
    if not text:
        return ""
    if text.lower() == "main":
        return "branch-main"
    return text[:64]

def normalize_lane_path(name: str) -> str:
    """Lane path ``parent/child/...`` (each segment sanitized). Empty if invalid."""
    raw = str(name or "").strip().replace("\\", "/")
    if not raw:
        return ""
    # Accept git-encoded form sos+kg as well as UI form sos/kg.
    if _LANE_NEST_GIT_SEP in raw and "/" not in raw:
        raw = raw.replace(_LANE_NEST_GIT_SEP, "/")
    parts: list[str] = []
    for piece in raw.split("/"):
        seg = normalize_branch_slug(piece)
        if not seg:
            return ""
        parts.append(seg)
    return "/".join(parts)

def lane_path_to_git_suffix(name: str) -> str:
    """``sos/kg`` → ``sos+kg`` for refs under cv-review/."""
    path = normalize_lane_path(name)
    if not path:
        return ""
    return path.replace("/", _LANE_NEST_GIT_SEP)

def git_suffix_to_lane_path(suffix: str) -> str:
    """``sos+kg`` (or legacy ``sos/kg``) → lane path ``sos/kg``."""
    return normalize_lane_path(suffix)

def parent_lane_slug(name: str) -> str:
    """Immediate parent path (``lol/sq`` → ``lol``), or \"\" under main."""
    path = normalize_lane_path(name)
    if "/" not in path:
        return ""
    return path.rsplit("/", 1)[0]

def child_lane_path(parent: str, child_name: str) -> str:
    """Build ``parent/child`` (parent may itself be nested). Child is one segment."""
    leaf = normalize_branch_slug(child_name)
    if not leaf:
        return ""
    base = normalize_lane_path(parent)
    if not base:
        return leaf
    return "%s/%s" % (base, leaf)

def review_lane_slug(name: str) -> str:
    """Version-tree column for a named work branch (may be nested)."""
    return normalize_lane_path(name) or ""

def _farthest_ref_tip(repo_dir: str, refs: list[str]) -> str:
    """Prefer the tip that has the others as ancestors (local vs origin after Update)."""
    best = ""
    for ref in refs or []:
        tip = _git_rev_parse(repo_dir, ref)
        if not tip:
            continue
        if not best:
            best = tip
            continue
        if tip == best:
            continue
        if _is_ancestor(repo_dir, best, tip):
            best = tip
    return best

def review_lane_tip_integrated_into_main(repo_dir: str, lane: str) -> bool:
    """True when this named lane's tip is already reachable from main (Accept/Merge done).

    Empty tip still on main counts as integrated (nothing left to Merge).
    Uses the farthest local/origin tips so a stale local main after Update does not
    keep showing Merge.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        return False
    slug = normalize_lane_path(lane)
    if not slug:
        return False
    branch = review_branch_for(slug)
    tip = _farthest_ref_tip(
        repo_dir,
        ["refs/heads/%s" % branch, "refs/remotes/origin/%s" % branch],
    )
    main_tip = _farthest_ref_tip(
        repo_dir,
        ["refs/heads/main", "refs/remotes/origin/main", "origin/main"],
    )
    if not tip or not main_tip:
        return False
    if tip == main_tip:
        return True
    return _is_ancestor(repo_dir, tip, main_tip)

def is_nested_lane_path(name: str) -> bool:
    """True for depth ≥ 2 (``parent/child``). Flat lanes stay on the main Merge/Accept path."""
    path = normalize_lane_path(name)
    return bool(path and "/" in path)

def review_lane_tip_integrated_into_parent(repo_dir: str, lane: str) -> bool:
    """True when a nested lane tip is already reachable from its parent tip.

    Used so Version details hides Merge after child → parent Merge (depth ≥ 2).
    Prefers farthest local/origin tips — juniors often still have an old local
    parent head while ``origin/<parent>`` already has the merge commit.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        return False
    slug = normalize_lane_path(lane)
    parent = parent_lane_slug(slug)
    if not slug or not parent:
        return False
    child_branch = review_branch_for(slug)
    parent_branch = review_branch_for(parent)
    child_tip = _farthest_ref_tip(
        repo_dir,
        [
            "refs/heads/%s" % child_branch,
            "refs/remotes/origin/%s" % child_branch,
        ],
    )
    parent_tip = _farthest_ref_tip(
        repo_dir,
        [
            "refs/heads/%s" % parent_branch,
            "refs/remotes/origin/%s" % parent_branch,
        ],
    )
    if not child_tip or not parent_tip:
        return False
    if child_tip == parent_tip:
        return True
    return _is_ancestor(repo_dir, child_tip, parent_tip)

def review_parent_lane_already_merged_upward(repo_dir: str, lane: str) -> bool:
    """True when this nested lane's parent tip is already merged into its parent.

    Example: ``sos/ok`` tip is in ``sos`` → hide Merge on ``sos/ok/yoi`` (parent
    line is closed upward; merging into it would require re-merging ``sos/ok``).
    Flat parent under main: closed when that parent tip is already on main.
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        return False
    slug = normalize_lane_path(lane)
    parent = parent_lane_slug(slug)
    if not slug or not parent:
        return False
    if is_nested_lane_path(parent):
        return review_lane_tip_integrated_into_parent(repo_dir, parent)
    return review_lane_tip_integrated_into_main(repo_dir, parent)

def merge_cube_manifest_onto_lane(
    repo_dir: str,
    source_lane: str,
    target_lane: str,
    merged_manifest: dict,
    *,
    full_name: str = "",
    pr_number=None,
) -> str:
    """Publish a hybrid cube-store tip onto ``target_lane`` (two parents).

    Unlike Accept (child tip tree wholesale), this keeps the target tip tree and
    only replaces ``.cv_seg`` with ``merged_manifest`` plus any content-addressed
    blocks missing on the target tip (pulled from the source tip). Returns the
    target lane display name (``main`` or parent slug).
    """
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    if not isinstance(merged_manifest, dict):
        raise GitHubAuthError("Could not apply the cube merge.")
    source_slug = normalize_lane_path(source_lane) or str(source_lane or "").strip()
    if not source_slug:
        raise GitHubAuthError("Could not apply the cube merge.")
    target_raw = str(target_lane or "").strip() or "main"
    target_is_main = target_raw.lower() == "main"
    if not target_is_main:
        target_norm = normalize_lane_path(target_raw)
        if not target_norm:
            target_is_main = True
        else:
            target_raw = target_norm
    if target_is_main:
        target_display = "main"
        target_branch = "main"
    else:
        target_display = target_raw
        target_branch = review_branch_for(target_display)
    source_branch = review_branch_for(source_slug)

    ensure_merge_target_has_no_unshared_locals(repo_dir, target_display)
    login = current_login()
    if login:
        _configure_repo_identity(repo_dir, login)

    child_tip = (
        _git_rev_parse(repo_dir, "refs/remotes/origin/%s" % source_branch)
        or _git_rev_parse(repo_dir, "refs/heads/%s" % source_branch)
    )
    if target_branch == "main":
        parent_tip = (
            _git_rev_parse(repo_dir, "refs/remotes/origin/main")
            or _git_rev_parse(repo_dir, "origin/main")
            or _git_rev_parse(repo_dir, "refs/heads/main")
        )
    else:
        parent_tip = (
            _git_rev_parse(repo_dir, "refs/remotes/origin/%s" % target_branch)
            or _git_rev_parse(repo_dir, "refs/heads/%s" % target_branch)
        )
    if not child_tip:
        raise GitHubAuthError(
            "Could not find this branch tip.\n\n"
            "Share it first, then try Apply again."
        )
    if not parent_tip:
        raise GitHubAuthError(
            "Could not find the merge target tip.\n\n"
            "Open the shared project first, then try again."
        )
    if child_tip == parent_tip or _is_ancestor(repo_dir, child_tip, parent_tip):
        raise GitHubAuthError(
            "This branch is already on %s — nothing to Apply." % target_display
        )

    from CollaborativeVersioningLib import SegmentationCubes

    restore_sha = _git_rev_parse(repo_dir, "HEAD") or ""
    restore_lane = _checkout_lane_for_branch_name(_current_branch_name(repo_dir))
    digests = _cv_seg_digests(merged_manifest)
    restored_early = False
    try:
        # Detached target tip: Apply must not rewrite unrelated lane tips.
        checkout_local_version(
            repo_dir, parent_tip, target_display, attach_branch=False
        )
        _fill_missing_cv_seg_blocks_from_commit(repo_dir, child_tip, digests)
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
        commit = _run_git(
            [
                "commit-tree",
                tree_sha,
                "-p",
                parent_tip,
                "-p",
                child_tip,
                "-m",
                "Merge cubes from %s onto %s" % (source_slug, target_display),
            ],
            cwd=repo_dir,
            timeout=30,
        )
        merge_sha = (commit.stdout or "").strip()
        if commit.returncode != 0 or not merge_sha:
            detail = (commit.stderr or commit.stdout or "").strip()
            raise GitHubAuthError(
                "Could not apply the cube merge.\n%s" % detail[:400]
            )
        # Hybrid tree is in the merge commit — clear the dirty worktree, then leave
        # the target branch so update-ref does not drag a symbolic HEAD along.
        reset = _run_git(
            ["reset", "--hard", parent_tip], cwd=repo_dir, timeout=120
        )
        if reset.returncode != 0:
            detail = (reset.stderr or reset.stdout or "").strip()
            raise GitHubAuthError(
                "Could not apply the cube merge.\n%s" % detail[:400]
            )
        if restore_sha:
            _restore_checkout_after_merge(repo_dir, restore_sha, restore_lane)
            restored_early = True

        push = _run_git(
            ["push", "origin", "%s:refs/heads/%s" % (merge_sha, target_branch)],
            cwd=repo_dir,
            timeout=180,
        )
        if push.returncode != 0:
            _raise_share_failure((push.stderr or push.stdout or "").strip())
        _run_git(
            ["update-ref", "refs/remotes/origin/%s" % target_branch, merge_sha],
            cwd=repo_dir,
            timeout=20,
        )
        _run_git(
            ["update-ref", "refs/heads/%s" % target_branch, merge_sha],
            cwd=repo_dir,
            timeout=20,
        )
        # Keep a local source-lane tip (same SHA as origin) so Share/Compare do not
        # treat the still-published review branch as a brand-new remote lane.
        _run_git(
            ["update-ref", "refs/heads/%s" % source_branch, child_tip],
            cwd=repo_dir,
            timeout=20,
        )
        _run_git(
            ["update-ref", "refs/remotes/origin/%s" % source_branch, child_tip],
            cwd=repo_dir,
            timeout=20,
        )
        if target_branch == "main":
            _run_git(
                ["branch", "--set-upstream-to=origin/main", "main"],
                cwd=repo_dir,
                timeout=20,
            )
            # Keep the review line tip (same idea as Accept); only close the PR label.
            if full_name and pr_number not in (None, ""):
                closed = _run_gh(
                    [
                        "pr",
                        "close",
                        str(pr_number),
                        "--repo",
                        str(full_name),
                        "--comment",
                        "Accepted in Collaborative Versioning.",
                    ],
                    timeout=40,
                )
                if closed.returncode != 0:
                    detail = (closed.stderr or closed.stdout or "").strip().lower()
                    if (
                        "already" not in detail
                        and "not found" not in detail
                        and "merged" not in detail
                    ):
                        pass
                try:
                    _ensure_github_branch(str(full_name), source_branch, child_tip)
                except (GitHubAuthError, OSError, ValueError):
                    pass
    finally:
        if restore_sha and not restored_early:
            try:
                _restore_checkout_after_merge(repo_dir, restore_sha, restore_lane)
            except Exception:
                pass
    return target_display

def lane_local_and_origin_tips(repo_dir: str, lane: str) -> tuple[str, str]:
    """Return ``(local_tip, origin_tip)`` SHAs for main or a review lane."""
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        return "", ""
    raw = str(lane or "").strip() or "main"
    if raw.lower() == "main":
        local_tip = _git_rev_parse(repo_dir, "refs/heads/main") or ""
        origin_tip = (
            _git_rev_parse(repo_dir, "refs/remotes/origin/main")
            or _git_rev_parse(repo_dir, "origin/main")
            or ""
        )
        return local_tip, origin_tip
    path = normalize_lane_path(raw)
    if not path:
        return "", ""
    branch = review_branch_for(path)
    local_tip = _git_rev_parse(repo_dir, "refs/heads/%s" % branch) or ""
    origin_tip = _git_rev_parse(repo_dir, "refs/remotes/origin/%s" % branch) or ""
    return local_tip, origin_tip

def review_branch_for(name: str) -> str:
    """Git branch for a lane: ``cv-review/sos`` or ``cv-review/sos+kg`` (nested)."""
    safe = lane_path_to_git_suffix(name) or "branch"
    return "cv-review/%s" % safe

def current_review_branch_slug(repo_dir: str) -> str:
    """Slug of the current cv-review/* branch, or empty if on main / detached."""
    current = _current_branch_name(repo_dir)
    if not current.startswith("cv-review/"):
        return ""
    return git_suffix_to_lane_path(current.split("/", 1)[-1])

def _lane_ancestor_parent_slugs(slug: str) -> list[str]:
    """Parent chain root → … → immediate parent (excludes ``slug`` itself).

    ``sos/gh/mptf`` → ``[sos, sos/gh]``.
    """
    path = normalize_lane_path(slug)
    if not path or "/" not in path:
        return []
    parts = path.split("/")
    return ["/".join(parts[:index]) for index in range(1, len(parts))]

def _push_review_sha_to_origin(repo_dir: str, sha: str, branch: str) -> None:
    """Push ``sha`` to ``origin`` branch ref and refresh the local origin/* tip."""
    tip = str(sha or "").strip()
    ref = str(branch or "").strip()
    if not tip or not ref:
        return
    push = _run_git(
        ["push", "origin", "%s:refs/heads/%s" % (tip, ref)],
        cwd=repo_dir,
        timeout=180,
    )
    if push.returncode != 0:
        _raise_share_failure((push.stderr or push.stdout or "").strip())
    _run_git(
        ["update-ref", "refs/remotes/origin/%s" % ref, tip],
        cwd=repo_dir,
        timeout=20,
    )

def _parent_share_sha_on_lane(
    repo_dir: str, parent_local_tip: str, share_sha: str
) -> str:
    """SHA to publish for a parent lane when Share tip may have diverged.

    Walk share → root; return the first commit that still lies on the parent
    tip's first-parent history. Example: Share ``drtg/pmpl/1`` while parent tip
    is local-only ``drtg/2`` → publish ``drtg/1`` (fork point), not skip and not
    ``drtg/2``.
    """
    parent_tip = str(parent_local_tip or "").strip()
    share = str(share_sha or "").strip()
    if not parent_tip or not share:
        return ""
    if parent_tip == share or _is_ancestor(repo_dir, parent_tip, share):
        return parent_tip
    # Parent tip diverged ahead of the fork (e.g. drtg/2 vs pmpl). Use the
    # nearest ancestor of share that is still on the parent line.
    current = share
    seen = set()
    while current and current not in seen:
        seen.add(current)
        if current == parent_tip or _is_ancestor(repo_dir, current, parent_tip):
            return current
        parents = _run_git(
            ["rev-parse", "%s^" % current],
            cwd=repo_dir,
            timeout=20,
        )
        if parents.returncode != 0:
            break
        current = (parents.stdout or "").strip()
    return ""

def _publish_parent_lane_tips_for_share(
    repo_dir: str, share_slug: str, share_sha: str
) -> None:
    """Create/advance origin tips for parent lanes needed by this Share history.

    Order: ``main`` (root parent of every review lane), then nested parents
    root → nearest. Publishes the parent SHA required by the shared tip (fork
    point if the parent tip has diverged ahead locally). Does not move local
    ``refs/heads/main`` — only ``origin/main`` when a fast-forward is possible.
    """
    share = str(share_sha or "").strip()
    if not share:
        return

    def _publish_parent_ref(local_tip: str, origin_ref: str, push_branch: str) -> None:
        tip = str(local_tip or "").strip()
        if not tip:
            return
        publish_sha = _parent_share_sha_on_lane(repo_dir, tip, share)
        if not publish_sha:
            return
        remote_tip = _git_rev_parse(repo_dir, origin_ref)
        if remote_tip == publish_sha:
            return
        if remote_tip and not _is_ancestor(repo_dir, remote_tip, publish_sha):
            return
        _push_review_sha_to_origin(repo_dir, publish_sha, push_branch)

    # Flat and nested review lanes both hang under main in the Version tree.
    local_main = _git_rev_parse(repo_dir, "refs/heads/main")
    _publish_parent_ref(local_main, "refs/remotes/origin/main", "main")

    for parent in _lane_ancestor_parent_slugs(share_slug):
        branch = review_branch_for(parent)
        local_tip = _git_rev_parse(repo_dir, "refs/heads/%s" % branch)
        _publish_parent_ref(
            local_tip,
            "refs/remotes/origin/%s" % branch,
            branch,
        )

def _history_lane_slug(name: str) -> str:
    return review_lane_slug(name) or "colleague"

def _checkout_lane_for_branch_name(branch_name: str) -> str:
    """History lane slug for checkout_local_version (``main`` or review slug).

    Nested git refs use ``+`` (``cv-review/sos+lopj`` → lane ``sos/lopj``). Never run
    that suffix through ``normalize_branch_slug`` (it turns ``+`` into ``-`` and
    creates zombie heads like ``cv-review/sos-lopj``).
    """
    current = str(branch_name or "").strip()
    if not current or current == "main":
        return "main"
    if current.startswith("cv-review/"):
        return git_suffix_to_lane_path(current.split("/", 1)[-1]) or "main"
    return normalize_lane_path(current) or "main"

def _format_git_date(iso: str) -> str:
    text = (iso or "").replace("T", " ")
    if len(text) >= 16:
        return text[:16]
    return text.strip()

def _farthest_tip(commit_by_sha: dict[str, dict], tips) -> str:
    """Prefer the tip that has the others as ancestors (newest on the lane)."""
    candidates = []
    if isinstance(tips, str):
        text = tips.strip()
        if text:
            candidates.append(text)
    elif isinstance(tips, (list, tuple)):
        for tip in tips:
            text = str(tip or "").strip()
            if text and text not in candidates:
                candidates.append(text)
    if not candidates:
        return ""
    if len(candidates) == 1:
        return candidates[0]
    best = candidates[0]
    for cand in candidates[1:]:
        best_reach = _all_reachable_shas(commit_by_sha, best) if commit_by_sha else set()
        cand_reach = _all_reachable_shas(commit_by_sha, cand) if commit_by_sha else set()
        if best in cand_reach and cand not in best_reach:
            best = cand
        elif cand not in best_reach and best not in cand_reach:
            # Diverged — keep the one with the newer commit date when possible.
            best_date = str((commit_by_sha.get(best) or {}).get("date") or "")
            cand_date = str((commit_by_sha.get(cand) or {}).get("date") or "")
            if cand_date > best_date:
                best = cand
    return best

def _prefer_farthest_review_tips(
    commit_by_sha: dict[str, dict], review_tips: dict[str, list[str]]
) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for login, tips in (review_tips or {}).items():
        tip = _farthest_tip(commit_by_sha, tips)
        if tip:
            out[str(login).strip().lower()] = [tip]
    return out

def _unique_side_chain(commit_by_sha: dict[str, dict], tip: str, stop: set[str]) -> list[str]:
    chain = []
    seen = set()
    current = tip
    while current and current not in seen and current not in stop:
        seen.add(current)
        chain.append(current)
        parents = (commit_by_sha.get(current) or {}).get("parents") or []
        current = parents[0] if parents else ""
    chain.reverse()
    return chain

def _sha_is_ancestor_in_map(
    commit_by_sha: dict[str, dict], ancestor: str, descendant: str
) -> bool:
    """True when ancestor is on descendant's first-parent chain (incl. equal)."""
    anc = str(ancestor or "").strip()
    desc = str(descendant or "").strip()
    if not anc or not desc:
        return False
    if anc == desc:
        return True
    for sha in _first_parent_chain(commit_by_sha, desc):
        if sha == anc:
            return True
    return False

def _commit_date(commit_by_sha: dict[str, dict], sha: str) -> str:
    return str((commit_by_sha.get(str(sha or "").strip()) or {}).get("date") or "")

def _lane_tips_key_lookup(lane_tips: dict[str, str], want: str) -> str:
    """Return the actual key in lane_tips matching want (case-insensitive)."""
    target = normalize_lane_path(want)
    if not target:
        return ""
    if target in (lane_tips or {}):
        return target
    lower = target.lower()
    for key in (lane_tips or {}):
        if str(key or "").strip().lower() == lower:
            return str(key).strip()
    return ""

def _resolve_parent_lane(slug: str, lane_tips: dict[str, str]) -> str:
    """Parent lane from naming convention ``parent/child`` (\"\" = under main).

    Nested Create uses ``parent/child`` paths (Git: ``parent+child``). Longest
    existing prefix wins (``sos/p/w`` → ``sos/p`` if present).
    """
    path = normalize_lane_path(slug)
    if "/" not in path:
        return ""
    parts = path.split("/")
    for end in range(len(parts) - 1, 0, -1):
        prefix = "/".join(parts[:end])
        found = _lane_tips_key_lookup(lane_tips, prefix)
        if found:
            return found
    return "/".join(parts[:-1])

def _build_parent_lane_map(lane_tips: dict[str, str]) -> dict[str, str]:
    """slug → parent slug (missing/\"\" = under main). Breaks cycles safely."""
    parent_of: dict[str, str] = {}
    for slug in (lane_tips or {}):
        name = str(slug or "").strip()
        if not name:
            continue
        parent_of[name] = _resolve_parent_lane(name, lane_tips)
    for slug in list(parent_of):
        seen = {slug}
        cur = parent_of.get(slug) or ""
        while cur:
            if cur in seen:
                parent_of[slug] = ""
                break
            seen.add(cur)
            cur = parent_of.get(cur) or ""
    return parent_of

def _exclusive_side_chain(
    commit_by_sha: dict[str, dict],
    tip: str,
    main_set: set[str],
    parent_tip: str = "",
    sibling_tips: list[str] | None = None,
) -> list[str]:
    """Side commits owned by this tip for the Version tree (hierarchy-aware).

    Walk tip → main. Stop at main, at the parent-lane tip, or at history that
    belongs on the parent line. Sibling tips under the same parent still stop
    at their shared fork point.
    """
    tip_sha = str(tip or "").strip()
    if not tip_sha or tip_sha in (main_set or set()):
        return []
    parent_tip_sha = str(parent_tip or "").strip()
    siblings = [
        str(other or "").strip()
        for other in (sibling_tips or [])
        if str(other or "").strip() and str(other or "").strip() != tip_sha
    ]
    chain: list[str] = []
    for sha in _first_parent_chain(commit_by_sha, tip_sha):
        if not sha or sha in (main_set or set()):
            break
        if parent_tip_sha and sha == parent_tip_sha:
            break
        if parent_tip_sha and sha != tip_sha and _sha_is_ancestor_in_map(
            commit_by_sha, sha, parent_tip_sha
        ):
            break
        # Diverged siblings (same parent / both under main): do not take the
        # shared trunk — the parent lane (or main) keeps the fork point.
        shared_with_sibling = False
        for other in siblings:
            if sha == other or _sha_is_ancestor_in_map(commit_by_sha, sha, other):
                shared_with_sibling = True
                break
        if shared_with_sibling:
            break
        chain.append(sha)
    chain.reverse()
    return chain

def _topo_lane_order(
    lane_tips: dict[str, str],
    parent_of: dict[str, str],
    commit_by_sha: dict[str, dict] | None = None,
) -> list[str]:
    """Parent lanes before children; older tip first among siblings."""
    pending = {str(s).strip() for s in (lane_tips or {}) if str(s).strip()}
    ordered: list[str] = []

    def _ready_key(slug: str) -> tuple:
        tip = str((lane_tips or {}).get(slug) or "").strip()
        return (_commit_date(commit_by_sha or {}, tip), tip, slug)

    while pending:
        ready = [
            slug
            for slug in pending
            if (parent_of.get(slug) or "") not in pending
        ]
        if not ready:
            ordered.extend(sorted(pending, key=_ready_key))
            break
        for slug in sorted(ready, key=_ready_key):
            ordered.append(slug)
            pending.discard(slug)
    return ordered

def _prefer_unclaimed_owner(
    candidates: list[str],
    lane_tips: dict[str, str],
    parent_of: dict[str, str],
    commit_by_sha: dict[str, dict],
    sha: str,
) -> str:
    """Prefer parent lane over child, then farthest tip, then older tip."""
    best = ""
    best_tip = ""
    best_depth = 10**9
    best_date = ""
    for slug in candidates:
        name = str(slug or "").strip()
        tip = str((lane_tips or {}).get(name) or "").strip()
        if not name or not tip:
            continue
        if not _sha_is_ancestor_in_map(commit_by_sha, sha, tip):
            continue
        depth = 0
        walk = name
        seen = set()
        while walk and walk not in seen:
            seen.add(walk)
            parent = parent_of.get(walk) or ""
            if not parent:
                break
            depth += 1
            walk = parent
        tip_date = _commit_date(commit_by_sha, tip)
        farther = bool(
            best_tip and _sha_is_ancestor_in_map(commit_by_sha, best_tip, tip)
        )
        closer_hier = depth < best_depth
        same_hier_farther = depth == best_depth and farther
        incomparable = not farther and not (
            best_tip and _sha_is_ancestor_in_map(commit_by_sha, tip, best_tip)
        )
        same_hier_older = (
            depth == best_depth
            and incomparable
            and bool(best_date and tip_date and tip_date < best_date)
        )
        same_hier_tie_tip = (
            depth == best_depth
            and incomparable
            and tip_date == best_date
            and bool(best_tip)
            and tip < best_tip
        )
        if not best or closer_hier or same_hier_farther or same_hier_older or same_hier_tie_tip:
            best = name
            best_tip = tip
            best_depth = depth
            best_date = tip_date
    return best

def _prefer_farther_tip(
    commit_by_sha: dict[str, dict], current: str, candidate: str
) -> str:
    """Keep the tip that has the other as ancestor; else prefer candidate if newer."""
    cur = str(current or "").strip()
    cand = str(candidate or "").strip()
    if not cand:
        return cur
    if not cur:
        return cand
    if cur == cand:
        return cur
    if _sha_is_ancestor_in_map(commit_by_sha, cur, cand):
        return cand
    if _sha_is_ancestor_in_map(commit_by_sha, cand, cur):
        return cur
    cur_date = str((commit_by_sha.get(cur) or {}).get("date") or "")
    cand_date = str((commit_by_sha.get(cand) or {}).get("date") or "")
    return cand if cand_date > cur_date else cur

def _lane_start_anchor_sha(
    commit_by_sha: dict[str, dict], tip: str, main_set: set[str]
) -> str:
    """SHA of the main commit where a task lane was anchored (…/start).

    Empty lane: tip still on main → tip itself. After …/1+: walk first-parent
    until main. Shared with main in Git; UI keeps a separate ``lane_start`` node.
    """
    tip_sha = str(tip or "").strip()
    if not tip_sha:
        return ""
    if tip_sha in (main_set or set()):
        return tip_sha
    for sha in _first_parent_chain(commit_by_sha, tip_sha):
        if sha in (main_set or set()):
            return sha
    return ""

def _slug_from_merge(
    commit_by_sha: dict[str, dict],
    merge_sha: str,
    extra_sha: str,
    review_tips: dict[str, list[str]],
) -> str:
    """Map a merge 2nd parent to a task lane slug.

    Order: exact ``cv-review`` tip match, then known auto commit messages.
    Returns ``\"\"`` when unknown (caller must not invent a lane / show error).
    """
    extra = str(extra_sha or "").strip()
    if not extra:
        return ""
    # 1) Safe: 2nd parent is exactly a known task tip.
    for login, tips in sorted((review_tips or {}).items(), key=lambda item: item[0]):
        if isinstance(tips, str):
            tips = [tips]
        for tip in tips:
            if str(tip or "").strip() == extra:
                return _history_lane_slug(login)
    # 2) Messages we write ourselves (Accept / Merge cubes / cv-review/…).
    message = str((commit_by_sha.get(merge_sha) or {}).get("message") or "")
    found = re.search(r"Accept version from\s+(\S+)", message, re.I)
    if found:
        return _history_lane_slug(found.group(1))
    found = re.search(r"Merge cubes from\s+(\S+)\s+onto\b", message, re.I)
    if found:
        return _history_lane_slug(found.group(1))
    found = re.search(
        r"cv-review/([A-Za-z0-9._+/-]+)",
        message,
    )
    if found:
        return _history_lane_slug(found.group(1).rstrip("/.,)+"))
    # 3) Unknown — no chain-intersection guess (too easy to steal another lane).
    return ""

def _lane_status(sha: str, shared_shas: set[str]) -> str:
    """Same for main and named branches: local (not on remote) or pushed (shared)."""
    return "pushed" if sha in (shared_shas or set()) else "local"

def acknowledge_remote_sync_caps_for_lanes(repo_dir: str, lanes=None) -> None:
    """Advance Version-tree UI caps only for the listed lanes.

    Other lanes keep their previous freeze so Apply/Reset on one branch cannot
    absorb shared tips the user has not treated yet.
    """
    if not repo_dir or not os.path.isdir(repo_dir):
        return
    ordered: list[str] = []
    seen: set[str] = set()
    for raw in lanes or ():
        name = str(raw or "").strip()
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        ordered.append(name)
    if not ordered:
        return
    previous = load_remote_sync_caps(repo_dir) or {}
    caps = {
        "origin_main": str(previous.get("origin_main") or "").strip(),
        "review_tips": dict(previous.get("review_tips") or {}),
        "task_start_slugs": list(previous.get("task_start_slugs") or []),
    }
    tips = dict(caps.get("review_tips") or {})
    for name in ordered:
        if str(name).strip().lower() == "main":
            origin = _git_rev_parse(repo_dir, "origin/main") or ""
            if origin:
                caps["origin_main"] = origin
            continue
        path = normalize_lane_path(name) or name
        key = str(path).strip().lower()
        if not key:
            continue
        _local_tip, origin_tip = lane_local_and_origin_tips(repo_dir, path)
        _ = _local_tip
        if origin_tip:
            tips[key] = origin_tip
    caps["review_tips"] = tips
    save_remote_sync_caps(repo_dir, caps)

def _history_lane_slugs(model: dict[str, Any] | None) -> set[str]:
    """Side-lane names already shown in a history model (excludes main)."""
    slugs: set[str] = set()
    for spec in (model or {}).get("version_specs") or []:
        if not isinstance(spec, dict):
            continue
        branch = str(spec.get("branch") or "").strip().lower()
        if branch and branch != "main":
            slugs.add(branch)
    return slugs

def _normalize_conflict_lanes(lanes) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for raw in lanes or ():
        name = str(raw or "").strip()
        if not name:
            continue
        raw_key = name.lower()
        if raw_key == "main":
            lane = "main"
        else:
            # Lane paths (gfb/jhj), not single-segment slug — nests use + in Git refs.
            lane = normalize_lane_path(name) or name
        key = str(lane).strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        ordered.append(lane)
    return ordered or ["main"]

def _adopt_shared_review_lane(repo_dir: str, slug: str) -> None:
    """Point local cv-review/<slug> at the shared tip; move worktree only if on that branch."""
    branch = review_branch_for(slug)
    origin = _git_rev_parse(repo_dir, "refs/remotes/origin/%s" % branch) or _git_rev_parse(
        repo_dir, "origin/%s" % branch
    )
    if not origin:
        raise GitHubAuthError(
            "Could not find the shared tip for branch '%s'." % (slug or "branch")
        )
    _run_git(["update-ref", "refs/heads/%s" % branch, origin], cwd=repo_dir, timeout=20)
    _run_git(
        ["update-ref", "refs/remotes/origin/%s" % branch, origin],
        cwd=repo_dir,
        timeout=20,
    )
    if _current_branch_name(repo_dir) == branch:
        checkout_local_version(repo_dir, origin, slug)

def adopt_shared_lanes(repo_dir: str, lanes=None) -> None:
    """Reset only the conflicting lanes to their shared tips (others stay local)."""
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        raise GitHubAuthError("Open the project first.")
    lane_list = _normalize_conflict_lanes(lanes)
    login = current_login()
    if login:
        _configure_repo_identity(repo_dir, login)
    for lane in lane_list:
        if lane.lower() == "main":
            adopt_shared_main(repo_dir)
        else:
            _adopt_shared_review_lane(repo_dir, lane)

