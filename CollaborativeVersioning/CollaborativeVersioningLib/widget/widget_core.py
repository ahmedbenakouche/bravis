"""Main Slicer widget (split from CollaborativeVersioning.py). Behavior unchanged."""
from __future__ import annotations

import copy
import html
import logging
import os
import re
import time
from datetime import datetime

import ctk
import qt
import slicer
import vtk
from slicer.ScriptedLoadableModule import *
from slicer.util import VTKObservationMixin

import CollaborativeVersioningLib
import CollaborativeVersioningLib.GraphCanvas
import CollaborativeVersioningLib.UiStyles

from CollaborativeVersioningLib.GitHubAuth import (
    GitHubAuthError,
    GitHubMissingDeletePermissionError,
    GitHubNotSignedInError,
    GitHubMissingProjectError,
    GitHubOfflineError,
    is_missing_project_error,
    is_offline_error,
    looks_like_offline_error,
    missing_project_message,
    offline_message,
    user_facing_github_error,
    accept_project_invitation,
    commit_and_push,
    commit_local_version,
    checkout_local_version,
    connect_session,
    create_private_repository,
    decline_project_invitation,
    delete_remote_owned_repository,
    remove_local_project_dir,
    ensure_tools,
    ensure_project_info_branch,
    find_gh,
    forget_people_access,
    has_delete_repo_scope,
    local_project_dir,
    invite_project_colleague,
    list_accessible_repos,
    list_local_project_full_names,
    local_cli_login,
    merge_remote_and_local_repos,
    read_local_project_info,
    incoming_invitations_fetch_args,
    parse_incoming_invitations_output,
    list_project_people,
    parse_project_messages_output,
    project_messages_fetch_args,
    project_messages_put_args,
    build_project_activity,
    publish_project_activity,
    build_project_message,
    normalize_task_title,
    is_project_messages_conflict,
    logout_github_cli,
    open_delete_permission_window,
    open_login_window,
    open_or_update_local_project,
    fetch_remote_updates,
    fetch_local_project_info,
    adopt_shared_lanes,
    capture_remote_sync_caps,
    acknowledge_remote_sync_caps_for_lanes,
    derive_remote_sync_caps_from_history,
    save_remote_sync_caps,
    people_access_for,
    remote_people_access_or_none,
    read_project_history,
    read_compare_project_histories,
    remove_project_colleague,
    cancel_project_invitation,
    set_wait_callback,
    publish_current_line,
    ensure_can_share_with_shared,
    start_local_review_branch,
    create_and_publish_task_branch,
    review_lane_tip_integrated_into_main,
    review_lane_tip_integrated_into_parent,
    review_parent_lane_already_merged_upward,
    is_nested_lane_path,
    merge_cube_manifest_onto_lane,
    merge_cube_manifest_resolving_tip_conflict,
    lane_local_and_origin_tips,
    parent_lane_slug,
    delete_local_unshared_version,
    lanes_deriving_from_version,
    sha_is_shared_on_remote,
    decline_share_request,
    work_is_on_review_branch,
    is_viewing_older_than_branch_tip,
    current_review_branch_slug,
    normalize_branch_slug,
    normalize_lane_path,
    child_lane_path,
    git_suffix_to_lane_path,
    submit_review_line,
    find_open_review_request,
    find_open_review_request_for_branch,
    PEOPLE_ACCESS_SENIOR,
    PEOPLE_ACCESS_JUNIOR,
    PRESENCE_PUBLISH_INTERVAL_SECONDS,
    presence_is_online,
    utc_now_stamp,
)

from CollaborativeVersioningLib.OntologyLoader import (
    _qt_input_text,
    OntologyEditorDialog,
    OntologyJsonHelpDialog,
    ONTOLOGY_JSON_FILE_FILTER,
    document_to_graph_specs,
    load_ontology_file,
    load_preset,
    preset_choices,
    save_ontology_file,
)

from CollaborativeVersioningLib.UiStyles import (
    ACCENT_ICE,
    BTN_CONNECT,
    BTN_CREATE,
    BTN_DELETE,
    BTN_DEPENDENCY,
    BTN_HISTORY,
    BTN_PEOPLE,
    BTN_PULL,
    BTN_PUSH,
    BTN_SAVE_VERSION,
    BTN_SECONDARY,
    BTN_NOTIFICATIONS,
    CHECKED_OUT_LABEL_STYLE,
    DIALOG_HINT_STYLE,
    DOCK_LOCK_BANNER_STYLE,
    DOCK_BTN_LOCKED_STYLE,
    DOCK_LOCKED_STYLE,
    DOCK_STYLE,
    DOCK_WIDGET_LOCKED_STYLE,
    FEED_COLOR_ERROR,
    FEED_COLOR_INFO,
    FEED_LOCKED_STYLE,
    FEED_STYLE,
    FIELD_STYLE,
    MESSAGES_HEADER_STYLE,
    MESSAGES_VIEW_STYLE,
    NOTIFICATIONS_BADGE_STYLE,
    PLACEHOLDER_LOCKED_STYLE,
    PLACEHOLDER_STYLE,
    SECTION_TITLE_LOCKED_STYLE,
    SECTION_TITLE_STYLE,
    SEPARATOR_STYLE,
    STATUS_NEUTRAL,
    STATUS_OK,
    TABLE_LOCKED_STYLE,
    TABLE_STYLE,
    TEXT_MUTED,
    TEXT_ON_ICE,
    TEXT_SECONDARY,
    notification_bell_url,
)

from CollaborativeVersioningLib.ModuleConstants import (
    DISCONNECT_GITHUB_HELP,
    ONTOLOGY_COMBO_NONE_INDEX,
    ONTOLOGY_COMBO_NONE_LABEL,
    PROJECT_NONE_LABEL,
    PROJECT_NOT_ON_GITHUB_SUFFIX,
    _MESSAGES_POLL_MS,
    _MESSAGE_MONTHS,
    _NOTIFICATIONS_POLL_MS,
    _VERSIONS_SYNC_ACTIVITY_KINDS,
)
from CollaborativeVersioningLib.QtHelpers import (
    _qt_combo_count,
    _qt_combo_index,
    _qt_combo_text,
    _qt_line_text,
    _qt_table_row_count,
    _qt_widget_is_valid,
    _safe_qt_call,
)
from CollaborativeVersioningLib.Helpers import (
    _task_excerpt,
    _task_junior_logins,
    _task_juniors_label,
)
from CollaborativeVersioningLib.Dialogs import (
    CompareWithSharedDialog,
    NotificationDetailDialog,
    NotificationsDialog,
    PeopleDialog,
    ProjectConfigDialog,
    TaskDialog,
)
from CollaborativeVersioningLib.DataManager import DataManager
from CollaborativeVersioningLib.Logic import CollaborativeVersioningLogic
from CollaborativeVersioningLib import MergeCompare
from CollaborativeVersioningLib import SegmentationCubes

_STYLE_EXPORTS = (
    "ACCENT_ICE",
    "BTN_CONNECT",
    "BTN_CREATE",
    "BTN_DELETE",
    "BTN_DEPENDENCY",
    "BTN_HISTORY",
    "BTN_PEOPLE",
    "BTN_PULL",
    "BTN_PUSH",
    "BTN_SAVE_VERSION",
    "BTN_SECONDARY",
    "BTN_NOTIFICATIONS",
    "CHECKED_OUT_LABEL_STYLE",
    "DIALOG_HINT_STYLE",
    "DOCK_LOCK_BANNER_STYLE",
    "DOCK_BTN_LOCKED_STYLE",
    "DOCK_LOCKED_STYLE",
    "DOCK_STYLE",
    "DOCK_WIDGET_LOCKED_STYLE",
    "FEED_COLOR_ERROR",
    "FEED_COLOR_INFO",
    "FEED_LOCKED_STYLE",
    "FEED_STYLE",
    "FIELD_STYLE",
    "MESSAGES_HEADER_STYLE",
    "MESSAGES_VIEW_STYLE",
    "NOTIFICATIONS_BADGE_STYLE",
    "PLACEHOLDER_LOCKED_STYLE",
    "PLACEHOLDER_STYLE",
    "SECTION_TITLE_LOCKED_STYLE",
    "SECTION_TITLE_STYLE",
    "SEPARATOR_STYLE",
    "STATUS_NEUTRAL",
    "STATUS_OK",
    "TABLE_LOCKED_STYLE",
    "TABLE_STYLE",
    "TEXT_MUTED",
    "TEXT_ON_ICE",
    "TEXT_SECONDARY",
)


# Mixin methods are defined in sibling modules; Python resolves free names in
# *those* module globals. Hydrate them from this file so qt/slicer/imports work
# (same idea as github_auth's shared exec namespace).
_MIXIN_MODULE_NAMES = (
    "CollaborativeVersioningLib.widget.ui_shell",
    "CollaborativeVersioningLib.widget.ontology_assets",
    "CollaborativeVersioningLib.widget.project_session",
    "CollaborativeVersioningLib.widget.versions_share",
    "CollaborativeVersioningLib.widget.compare_merge",
    "CollaborativeVersioningLib.widget.people_notifications",
    "CollaborativeVersioningLib.widget.tasks_review",
    "CollaborativeVersioningLib.widget.messages_activity",
)
_HYDRATE_SKIP = frozenset(
    {
        "__name__",
        "__file__",
        "__package__",
        "__loader__",
        "__spec__",
        "__doc__",
        "__builtins__",
        "__cached__",
        "__all__",
    }
)


def _hydrate_mixin_namespaces() -> None:
    import sys

    shared = {key: value for key, value in globals().items() if key not in _HYDRATE_SKIP}
    for module_name in _MIXIN_MODULE_NAMES:
        module = sys.modules.get(module_name)
        if module is not None:
            module.__dict__.update(shared)


def _bindIceClinicTheme() -> None:
    from CollaborativeVersioningLib import UiStyles

    UiStyles.apply_theme()
    module_globals = globals()
    for name in _STYLE_EXPORTS:
        module_globals[name] = getattr(UiStyles, name)
    _hydrate_mixin_namespaces()


from CollaborativeVersioningLib.widget.ui_shell import UiShellMixin
from CollaborativeVersioningLib.widget.ontology_assets import OntologyAssetsMixin
from CollaborativeVersioningLib.widget.project_session import ProjectSessionMixin
from CollaborativeVersioningLib.widget.versions_share import VersionsShareMixin
from CollaborativeVersioningLib.widget.compare_merge import CompareMergeMixin
from CollaborativeVersioningLib.widget.people_notifications import PeopleNotificationsMixin
from CollaborativeVersioningLib.widget.tasks_review import TasksReviewMixin
from CollaborativeVersioningLib.widget.messages_activity import MessagesActivityMixin

_hydrate_mixin_namespaces()

class CollaborativeVersioningWidget(UiShellMixin, OntologyAssetsMixin, ProjectSessionMixin, VersionsShareMixin, CompareMergeMixin, PeopleNotificationsMixin, TasksReviewMixin, MessagesActivityMixin, ScriptedLoadableModuleWidget, VTKObservationMixin):
    """Main BRAVIS widget (logic split across widget/* mixins)."""

    pass
