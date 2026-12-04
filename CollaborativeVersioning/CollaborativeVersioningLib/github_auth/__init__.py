"""GitHub / Git collaboration backend (domain-split package).

Talk to GitHub through the Git and GitHub CLI (gh) already on the machine.

Submodules are executed into this package namespace in dependency order so
cross-calls stay identical to the former monolithic GitHubAuth.py.
"""

from __future__ import annotations

import base64
import calendar
import json
import os
import re
import shutil
import stat
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

_SHARED = globals()
_HERE = Path(__file__).resolve().parent
_LOAD_ORDER = (
    "constants",
    "errors",
    "git_runtime",
    "lanes",
    "repos",
    "share",
    "history",
    "collaboration",
)
for _name in _LOAD_ORDER:
    _path = _HERE / f"{_name}.py"
    _code = compile(_path.read_text(encoding="utf-8"), str(_path), "exec")
    exec(_code, _SHARED)

del Path, _SHARED, _HERE, _LOAD_ORDER, _name, _path, _code

__all__ = ['GITHUB_HOST', 'WORKSPACE_FOLDER_NAME', '_wait_callback', '_LANE_NEST_GIT_SEP', '_UI_SYNC_CAPS_FILE', 'PEOPLE_ACCESS_SENIOR', 'PEOPLE_ACCESS_JUNIOR', '_MESSAGES_PATH', '_PROJECT_INFO_BRANCH', 'PRESENCE_ONLINE_SECONDS', 'PRESENCE_PUBLISH_INTERVAL_SECONDS', '_MESSAGE_MAX_LEN', '_TASK_TITLE_MAX_LEN', '_ACTIVITY_MAX', '_ACTIVITY_READ_IDS_MAX', '_ACTIVITY_KINDS', 'GitHubAuthError', 'GitHubNotSignedInError', 'GitHubOfflineError', 'GitHubMissingProjectError', 'GitHubMissingDeletePermissionError', 'offline_message', 'missing_project_message', 'looks_like_missing_project_error', 'looks_like_offline_error', 'is_offline_error', 'is_missing_project_error', 'user_facing_github_error', 'raise_github_cli_error', 'missing_tools_message', 'not_signed_in_message', '_share_failure_message', '_raise_share_failure', 'set_wait_callback', '_pump_wait', 'default_workspace_dir', '_safe_login_folder', 'local_project_dir', 'list_local_project_full_names', '_windows_create_no_window', '_which', 'find_git', 'find_gh', '_run_captured', '_run_gh', '_run_gh_blocking', 'ensure_tools', '_is_under_workspace', '_make_tree_writable', '_rmtree_force', 'remove_local_project_dir', '_configure_repo_identity', '_run_git', '_stage_and_commit', '_abort_rebase_if_any', '_commit_tree_with_parent', 'checkout_local_version', '_cv_seg_digests', '_git_rev_parse', '_current_branch_name', '_is_ancestor', '_point_head_at', '_checkout_detached_at', '_checkout_branch_at', '_history_ref_sha_pairs', '_history_refs', '_first_parent_chain', '_read_repo_commits', '_start_stub_slugs_for_history', 'git_branch_for_history_lane', 'normalize_branch_slug', 'normalize_lane_path', 'lane_path_to_git_suffix', 'git_suffix_to_lane_path', 'parent_lane_slug', 'child_lane_path', 'review_lane_slug', '_farthest_ref_tip', 'review_lane_tip_integrated_into_main', 'is_nested_lane_path', 'review_lane_tip_integrated_into_parent', 'review_parent_lane_already_merged_upward', 'merge_cube_manifest_onto_lane', 'lane_local_and_origin_tips', 'review_branch_for', 'current_review_branch_slug', '_lane_ancestor_parent_slugs', '_push_review_sha_to_origin', '_parent_share_sha_on_lane', '_publish_parent_lane_tips_for_share', '_history_lane_slug', '_checkout_lane_for_branch_name', '_format_git_date', '_farthest_tip', '_prefer_farthest_review_tips', '_unique_side_chain', '_sha_is_ancestor_in_map', '_commit_date', '_lane_tips_key_lookup', '_resolve_parent_lane', '_build_parent_lane_map', '_exclusive_side_chain', '_topo_lane_order', '_prefer_unclaimed_owner', '_prefer_farther_tip', '_lane_start_anchor_sha', '_slug_from_merge', '_lane_status', 'acknowledge_remote_sync_caps_for_lanes', '_history_lane_slugs', '_normalize_conflict_lanes', '_adopt_shared_review_lane', 'adopt_shared_lanes', 'merge_remote_and_local_repos', 'sanitize_repo_name', 'token_scopes', 'has_delete_repo_scope', '_is_missing_delete_scope', 'open_delete_permission_window', 'current_login', 'logout_github_cli', 'list_accessible_repos', 'github_project_exists', 'create_private_repository', 'connect_session', 'open_or_update_local_project', 'delete_remote_owned_repository', '_split_project_name', 'normalize_github_username', 'github_username_search_args', 'parse_github_username_search', 'suggest_github_usernames', 'work_is_on_review_branch', 'head_is_side_review_commit', 'commit_local_version', 'start_local_review_branch', 'sha_is_shared_on_remote', 'delete_local_unshared_version', 'lanes_deriving_from_version', 'create_and_publish_task_branch', 'ensure_can_share_with_shared', 'publish_current_line', 'is_viewing_older_than_branch_tip', 'share_local_versions', '_merge_head_into_shared_project', 'ensure_merge_target_has_no_unshared_locals', '_is_tip_conflict_resolve_commit', 'merge_cube_manifest_resolving_tip_conflict', 'publish_review_branch', 'submit_review_line', 'find_open_review_request', 'find_open_review_request_for_branch', '_ensure_github_branch', '_share_request_head', '_restore_checkout_after_merge', 'decline_share_request', 'commit_and_push', '_shared_remote_shas', 'adopt_shared_main', 'publish_project_activity', '_unpushed_commit_shas', 'fetch_remote_updates', '_sync_origin_review_tips_from_ls_remote', '_update_local_from_origin', '_review_tips', '_review_tips_local_and_remote', '_history_log_refs', 'build_project_history_model', '_empty_history_model', '_ensure_ui_sync_caps_gitignored', 'capture_remote_sync_caps', 'save_remote_sync_caps', 'load_remote_sync_caps', '_cap_remote_tip', '_prefer_ahead_tip', 'derive_remote_sync_caps_from_history', 'read_project_history', '_first_parent_merge_base', '_history_shas', 'read_compare_project_histories', '_first_tip', '_all_reachable_shas', '_branch_merged_into_main', '_tips_diverged', 'build_scoped_reset_preview', '_build_scoped_reset_preview', '_is_contents_conflict', 'is_project_messages_conflict', 'open_login_window', 'local_cli_login', '_login_from_auth_status', '_drop_empty_local_only_review_branch', '_acknowledge_task_branch_cap', '_task_branch_slugs_from_project_info', '_review_branches_at_tip', 'people_access_for', 'remote_people_access_or_none', '_fill_missing_cv_seg_blocks_from_commit', '_review_login_from_ref', '_load_gh_json', '_PEOPLE_RIGHTS_PATH', 'normalize_people_access', 'normalize_task_title', '_normalize_people_record', '_decode_github_file_content', '_github_contents_payload', '_people_records_map', '_people_access_map', '_people_rights_file_sha', '_ensure_people_rights_branch', 'ensure_project_info_branch', 'fetch_local_project_info', '_resolve_local_project_info_ref', '_git_show_json', '_people_from_local_document', 'read_local_project_info', '_write_people_records_map', 'set_people_access', '_is_github_missing', '_normalize_stored_messages', '_normalize_task_juniors', '_normalize_stored_tasks', '_normalize_stored_activity', 'project_messages_fetch_args', '_normalize_activity_read_ids', '_normalize_stored_reads', '_presence_stamp_epoch', '_normalize_stored_presence', 'presence_is_online', 'format_presence_ago', 'utc_now_stamp', 'parse_project_messages_output', 'build_project_message', 'build_project_activity', 'project_messages_put_args', 'forget_people_access', '_person_access_fields', 'list_project_people', 'invite_project_colleague', 'remove_project_colleague', 'cancel_project_invitation', 'incoming_invitations_fetch_args', 'parse_incoming_invitations_output', 'accept_project_invitation', 'decline_project_invitation']
