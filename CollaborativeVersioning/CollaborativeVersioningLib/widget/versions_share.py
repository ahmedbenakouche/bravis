"""Save / Share / Switch / Version tree actions."""

from __future__ import annotations

class VersionsShareMixin:
    def _promptCommitMessage(self, title: str, label: str, default: str = "") -> str | None:
        message, ok = _qt_input_text(slicer.util.mainWindow(), title, label, default)
        if not ok or not message:
            return None
        return message

    def _promptSwitchVersion(self, version_id: str) -> bool:
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle("Switch version")
        box.setText("Switch to %s?" % self._versionDisplayTag(version_id))
        info = "Click Save first if you want to keep your current work."
        if self._isVersionWriteLocked(version_id):
            info = (
                "You can view this version, but you can't Save or Share from here "
                "(🔒 view only).\n\n"
                "To work, switch to your task branch (nodes without a lock).\n\n"
                "Click Save first if you want to keep your current work."
            )
        box.setInformativeText(info)
        switch_btn = box.addButton("Switch version", qt.QMessageBox.AcceptRole)
        cancel_btn = box.addButton("Cancel", qt.QMessageBox.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.exec_()
        return box.clickedButton() == switch_btn

    def _promptSaveDestination(
        self,
        from_older_main: bool = False,
        junior: bool = False,
        older_lane: str = "",
        at_lane_tip: bool = False,
        merged_tip: bool = False,
    ) -> str:
        """Ask where to save. Returns main | same | branch | cancel.

        - Tip of main (senior): Put on main / Create a branch.
        - Tip of a side lane: Save on this branch / Create a branch (fork).
        - Tip of a merged lane: Create a branch only (do not advance the tip).
        - Older tip view: Create a branch only (do not rewind the tip).
        - Junior (legacy path): Create a branch only.
        """
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle("Save version")
        lane_label = str(older_lane or "").strip() or "main"
        if merged_tip:
            box.setText("This branch is already merged.")
            box.setInformativeText(
                "Create a branch from here to keep working. "
                "The merged branch tip stays unchanged."
            )
            branch_btn = box.addButton("Create a branch", qt.QMessageBox.AcceptRole)
            box.addButton("Cancel", qt.QMessageBox.RejectRole)
            box.setDefaultButton(branch_btn)
            box.exec_()
            return "branch" if box.clickedButton() == branch_btn else "cancel"
        if at_lane_tip:
            box.setText("Where should this version be saved?")
            box.setInformativeText(
                "Save on this branch — continue on %s.\n"
                "Create a branch — start a new branch from here."
                % lane_label
            )
            same_btn = box.addButton("Save on this branch", qt.QMessageBox.AcceptRole)
            branch_btn = box.addButton("Create a branch", qt.QMessageBox.ActionRole)
            box.addButton("Cancel", qt.QMessageBox.RejectRole)
            box.setDefaultButton(same_btn)
            box.exec_()
            clicked = box.clickedButton()
            if clicked == same_btn:
                return "same"
            if clicked == branch_btn:
                return "branch"
            return "cancel"
        if junior or from_older_main:
            if from_older_main:
                box.setText("Save from this older %s version?" % lane_label)
                box.setInformativeText(
                    "%s still has later versions on this computer.\n"
                    "Create a branch from here — those later versions stay."
                    % lane_label
                )
            else:
                box.setText("Save on a branch?")
                box.setInformativeText("Create a branch to save this version.")
            branch_btn = box.addButton("Create a branch", qt.QMessageBox.AcceptRole)
            box.addButton("Cancel", qt.QMessageBox.RejectRole)
            box.setDefaultButton(branch_btn)
            box.exec_()
            return "branch" if box.clickedButton() == branch_btn else "cancel"
        box.setText("Where should this version be saved?")
        box.setInformativeText(
            "Put on main — save on main.\n"
            "Create a branch — create a new branch and save your changes there."
        )
        main_btn = box.addButton("Put on main", qt.QMessageBox.AcceptRole)
        branch_btn = box.addButton("Create a branch", qt.QMessageBox.ActionRole)
        box.addButton("Cancel", qt.QMessageBox.RejectRole)
        box.setDefaultButton(main_btn)
        box.exec_()
        clicked = box.clickedButton()
        if clicked == main_btn:
            return "main"
        if clicked == branch_btn:
            return "branch"
        return "cancel"

    def _isMainHistoryLane(self, lane: str) -> bool:
        """True for main (incl. normalize_branch_slug('main') → branch-main)."""
        raw = str(lane or "").strip().lower()
        if not raw or raw == "main":
            return True
        path = normalize_lane_path(lane).lower()
        return path in ("", "main", "branch-main")

    def _forkParentLaneForCreate(self, hint_lane: str = "") -> str:
        """Lane to nest under for Create (empty = flat under main / cv-review).

        Prefers the Version-tree checkout: a ``…/start`` node still belongs to
        its task lane (same SHA as main must not clear the parent). Never nest
        under main itself (cv-review/<name>, not cv-review/branch-main/<name>).
        """
        version_id = str(getattr(self, "_currentVersionId", None) or "").strip()
        bundle = getattr(self, "_project_history_bundle", None) or {}
        for spec in bundle.get("version_specs") or []:
            if str((spec or {}).get("id") or "").strip() != version_id:
                continue
            branch = str((spec or {}).get("branch") or "").strip()
            if branch and not self._isMainHistoryLane(branch):
                return normalize_lane_path(branch)
            break
        if hint_lane and not self._isMainHistoryLane(hint_lane):
            return normalize_lane_path(hint_lane)
        return ""

    def _promptBranchName(self, parent_lane: str = "") -> str:
        """Ask for a branch name (Create a branch). Empty = cancelled.

        When ``parent_lane`` is a side lane, Git becomes parent+child; under main
        the name stays flat (cv-review/<name>).
        """
        parent = ""
        if parent_lane and not self._isMainHistoryLane(parent_lane):
            parent = normalize_lane_path(parent_lane)
        name, ok = _qt_input_text(
            slicer.util.mainWindow(),
            "Branch name",
            "Name for this branch:",
            "",
        )
        if not ok:
            return ""
        if any(ch in str(name or "") for ch in ("/", "\\", "+")):
            self._appendFeed(
                "Use a short name without '/' or '+' — the parent is added automatically.",
                error=True,
            )
            return ""
        leaf = normalize_branch_slug(name)
        if not leaf:
            self._appendFeed("Enter a valid branch name.", error=True)
            return ""
        if parent:
            return child_lane_path(parent, leaf)
        return leaf

    def _effectiveShareBranchSlug(self, local_path: str) -> str:
        """Lane to Share: Git cv-review/* if attached, else Version-tree checkout lane.

        Switch to an older task node leaves HEAD detached (tip preserved). Share must
        still use that lane (e.g. cdcxcx), not fall back to main.
        """
        try:
            if work_is_on_review_branch(local_path):
                slug = current_review_branch_slug(local_path) or ""
                if slug:
                    return slug
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            pass
        version_id = str(getattr(self, "_currentVersionId", None) or "").strip()
        lane = (self._historyLaneForVersion(version_id) or "main").strip()
        if not lane or lane.lower() == "main":
            return ""
        return normalize_lane_path(lane) or ""

    def _confirmShareCurrentLine(self, local_path: str) -> bool:
        """Explain exactly what Share will publish on the current branch."""
        slug = self._effectiveShareBranchSlug(local_path)
        branch = slug or "main"
        tip = str(getattr(self, "_currentVersionId", None) or "").strip() or "the current tip"
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle("Share")
        box.setIcon(qt.QMessageBox.Question)
        box.setText("Publish this branch to the shared project?")
        box.setInformativeText(
            "Branch: %s\n"
            "Up to: %s\n\n"
            "This shares this branch up to that tip, including any unshared "
            "ancestor commits that history needs.\n"
            "Other local branch tips stay unchanged."
            % (branch, tip)
        )
        share_btn = box.addButton("Share", qt.QMessageBox.AcceptRole)
        box.addButton("Cancel", qt.QMessageBox.RejectRole)
        box.setDefaultButton(share_btn)
        box.exec_()
        return box.clickedButton() == share_btn

    def _canOpenVersionTree(self) -> bool:
        if not self._hasWorkspaceSession():
            return False
        if not self._hasSelectedProject():
            return False
        return self._server_pulled

    def _markUnsavedChanges(self) -> None:
        if getattr(self, "_suppress_dirty", 0):
            return
        if getattr(self, "_ignore_data_modified", False):
            return
        if self._suppress_asset_ui_updates > 0:
            return
        if not self._projectDataIsLoaded():
            return
        if self._unsaved_changes:
            return
        self._unsaved_changes = True
        self._updateVersionActionButtons()

    def _markAssetDirty(self, kind: str) -> None:
        if getattr(self, "_suppress_dirty", 0):
            return
        if getattr(self, "_ignore_data_modified", False):
            return
        if self._suppress_asset_ui_updates > 0:
            return
        if not self._projectDataIsLoaded():
            return
        if kind == "volume":
            return
        if kind == "segmentation":
            self._dirty_segmentation = True
        elif kind == "ontology":
            self._dirty_ontology = True
        else:
            return
        self._markUnsavedChanges()

    def _clearDirtyAssets(self) -> None:
        self._dirty_segmentation = False
        self._dirty_ontology = False
        self._unsaved_changes = False

    def _hasExplicitUnsavedEdits(self) -> bool:
        return bool(
            getattr(self, "_dirty_segmentation", False)
            or getattr(self, "_dirty_ontology", False)
        )

    def _dirtyAssetsToWrite(self) -> tuple[bool, bool, bool]:
        segmentation = bool(getattr(self, "_dirty_segmentation", False))
        ontology = bool(getattr(self, "_dirty_ontology", False))
        if self._unsaved_changes and not (segmentation or ontology):
            return False, True, True
        return False, segmentation, ontology

    def _canShare(self) -> bool:
        if not self._connected:
            return False
        if not self._projectDataIsLoaded():
            return False
        if self._isCurrentProjectLocalOnly():
            return False
        if self._isCurrentVersionWriteLocked():
            return False
        if self._currentLaneHasSubmittedReview():
            return False
        if not self._unshared_version:
            return False
        repo = self._currentRemoteRepo()
        if repo and not repo.get("can_push"):
            return False
        return True

    def _shareDisabledReason(self) -> str:
        if not self._connected:
            return "Connect with GitHub first."
        if not self._hasSelectedProject():
            return "Create or open a project first."
        if not self._projectDataIsLoaded():
            return "Open the project first."
        if self._isCurrentProjectLocalOnly():
            return "This project is not on GitHub."
        if self._isCurrentVersionWriteLocked():
            return self._writeLockBlockedReason("Share")
        if self._currentLaneHasSubmittedReview():
            return (
                "Review already requested — Share is paused until Accept or Decline."
            )
        repo = self._currentRemoteRepo()
        if repo and not repo.get("can_push"):
            return "This project is read-only for your account."
        if not self._unshared_version:
            return "Save a version first."
        return ""

    def _canSaveVersion(self) -> bool:
        if not self._projectDataIsLoaded():
            return False
        if self._isCurrentVersionWriteLocked():
            return False
        if not self._hasExplicitUnsavedEdits():
            return False
        return self._hasVolume() and self._ontologyReadyForCreate()

    def _saveVersionDisabledReason(self) -> str:
        if not self._hasWorkspaceSession():
            return "Connect with GitHub first."
        if not self._hasSelectedProject():
            return "Create or open a project first."
        if not self._projectDataIsLoaded():
            return "Open the project first."
        if self._isCurrentVersionWriteLocked():
            return self._writeLockBlockedReason("Save")
        if not self._hasExplicitUnsavedEdits():
            return "No changes to save."
        missing = []
        if not self._hasVolume():
            missing.append("3D Volume")
        if not self._ontologyReadyForCreate():
            missing.append("Ontology map")
        if missing:
            return "Fill project data first: %s." % missing
        return ""

    def _updateVersionActionButtons(self) -> None:
        if not self._hasWorkspaceSession() or self._suppress_asset_ui_updates > 0:
            return
        if not _qt_widget_is_valid(getattr(self, "shareButton", None)):
            return
        create_ok = self._canCreateProject()
        self.createButton.setStyleSheet(BTN_CREATE)
        self.createButton.setEnabled(True)
        self.createButton.setToolTip("Create a new project" if create_ok else self._createDisabledReason())
        open_ok = self._canOpenProject()
        self.openButton.setStyleSheet(BTN_PULL)
        self.openButton.setEnabled(True)
        self.openButton.setToolTip("Open the selected project" if open_ok else self._openDisabledReason())
        save_ok = self._canSaveVersion()
        self.saveVersionButton.setStyleSheet(BTN_SAVE_VERSION)
        self.saveVersionButton.setEnabled(True)
        self.saveVersionButton.setToolTip("" if save_ok else self._saveVersionDisabledReason())
        share_ok = self._canShare()
        self.shareButton.setStyleSheet(BTN_PUSH)
        self.shareButton.setEnabled(True)
        if not share_ok:
            self.shareButton.setToolTip(self._shareDisabledReason())
        else:
            self.shareButton.setToolTip(
                "Publish the current branch (main or another branch) to the shared project"
            )
        can_people = self._canOpenPeople()
        self.peopleButton.setStyleSheet(BTN_PEOPLE)
        self.peopleButton.setEnabled(True)
        self.peopleButton.setToolTip(
            "See who is on this project" if can_people else self._peopleDisabledReason()
        )
        can_delete = self._canDeleteProject()
        self.deleteButton.setStyleSheet(BTN_DELETE)
        self.deleteButton.setEnabled(True)
        if not can_delete:
            self.deleteButton.setToolTip(self._deleteDisabledReason())
        elif self._canDeleteRemoteProject():
            self.deleteButton.setToolTip(
                "Remove this project on this computer and/or on GitHub"
            )
        elif self._isCurrentProjectLocalOnly():
            self.deleteButton.setToolTip("Remove this project folder on this computer")
        else:
            self.deleteButton.setToolTip(
                "Remove the local copy on this computer (GitHub stays)"
            )

    def _shareNeedsApproval(self) -> bool:
        if self._hasSeniorProjectAccess():
            return False
        full_name = self._currentProjectName()
        if not full_name:
            return False
        cache = getattr(self, "_people_access_cache", {}) or {}
        access = cache.get(full_name.lower())
        return access == PEOPLE_ACCESS_JUNIOR

    def _applyProjectHistoryBundle(self, history: dict | None, follow_head: bool = False) -> str | None:
        previous_id = getattr(self, "_currentVersionId", None)
        previous_sha = (
            ((getattr(self, "_project_history_bundle", None) or {}).get("sha_by_id") or {}).get(
                previous_id
            )
            if previous_id
            else None
        )
        bundle = history or {}
        self._project_history_bundle = bundle
        sha_by_id = bundle.get("sha_by_id") or {}
        id_by_sha = {sha: version_id for version_id, sha in sha_by_id.items()}
        head_id = bundle.get("head_id")
        if follow_head and head_id:
            self._currentVersionId = head_id
        elif previous_sha and previous_sha in id_by_sha:
            self._currentVersionId = id_by_sha[previous_sha]
        else:
            self._currentVersionId = head_id
            if not self._currentVersionId:
                specs = bundle.get("version_specs") or []
                self._currentVersionId = specs[-1].get("id") if specs else None
        # Junior default: same SHA as locked main → prefer writable …/start
        # (Open / Delete after Save) so Save is not blocked by mistake.
        self._currentVersionId = self._preferJuniorTaskStartVersion(
            self._currentVersionId
        )
        return self._currentVersionId

    def _historyHasUnsharedVersion(self, history: dict | None = None) -> bool:
        bundle = history if history is not None else getattr(self, "_project_history_bundle", None)
        for row in (bundle or {}).get("commit_history") or []:
            if len(row) > 4 and str(row[4]).lower() == "local":
                return True
        return False

    def _shouldShowCommitHistory(self) -> bool:
        return self._hasSelectedProject() and self._server_pulled

    def _updateCommitHistoryPanel(self) -> None:
        if not getattr(self, "historyTableWidget", None):
            return
        if self._shouldShowCommitHistory():
            self.historyPlaceholder.setVisible(False)
            self.historyTableWidget.setVisible(True)
            self._refreshHistoryTable()
            return

        self.historyPlaceholder.setVisible(True)
        self.historyTableWidget.setVisible(False)
        self.historyTableWidget.setRowCount(0)
        if getattr(self, "checkedOutLabel", None):
            self.checkedOutLabel.setVisible(False)
        if not self._hasWorkspaceSession():
            self.historyPlaceholder.setText("Connect with GitHub to begin.")
        elif self._hasSelectedProject():
            self.historyPlaceholder.setText("Open a project to load version history.")
        else:
            self.historyPlaceholder.setText(
                "Version history appears after you create or open a project."
            )

    def _versionDisplayTag(self, version_id: str) -> str:
        bundle = getattr(self, "_project_history_bundle", None) or {}
        tags = bundle.get("tags_by_id") or {}
        return str(tags.get(version_id, version_id))

    def getVersionTreePayload(self):
        if not self._hasWorkspaceSession():
            return {
                "specs": [],
                "title": "Version tree",
                "description": "Connect with GitHub to begin.",
            }
        if not self._hasSelectedProject():
            return {
                "specs": [],
                "title": "Version tree",
                "description": "Version tree is not available — no project selected.",
            }
        if not self._server_pulled:
            return {
                "specs": [],
                "title": "Version tree",
                "description": "Version tree is not available — Open a project first.",
            }
        return {
            "specs": list((getattr(self, "_project_history_bundle", None) or {}).get("version_specs", [])),
            "title": self._currentProjectName() or "Version tree",
            "description": "",
        }

    def _writeProjectFiles(
        self,
        folder: str,
        volume_node,
        segmentation_node,
        stem: str,
        write_volume: bool = True,
        write_segmentation: bool = True,
        write_ontology: bool = True,
    ) -> tuple[str, dict | None]:
        if not folder:
            raise GitHubAuthError("The project folder is missing.")
        if not (write_volume or write_segmentation or write_ontology):
            raise GitHubAuthError("No new changes to save.")
        manager = DataManager()
        cube_stats = None
        if write_volume:
            self._saveNodeAsNifti(manager, volume_node, folder, "%s_volume.nii.gz" % stem)
        if write_segmentation:
            # Cubes + manifest under .cv_seg/ (not a versioned full NIfTI).
            cube_stats = self._saveSegmentationAsCubes(
                manager,
                segmentation_node,
                folder,
                stem,
                reference_volume=volume_node,
            )
        ontology_path = os.path.join(folder, "%s_ontologie.json" % stem)
        if write_ontology:
            save_ontology_file(self._ontology_document, ontology_path)
        return ontology_path, cube_stats

    def _versionIsUnshared(self, version_id: str) -> bool:
        vid = str(version_id or "").strip()
        if not vid:
            return True
        for row in (
            (getattr(self, "_project_history_bundle", None) or {}).get("commit_history")
            or []
        ):
            if not row or str(row[0] or "").strip() != vid:
                continue
            if len(row) > 4 and str(row[4] or "").strip().lower() == "local":
                return True
            return False
        return False

    def _closeHistoryDialog(self) -> None:
        logic = getattr(self, "logic", None)
        if logic is None:
            return
        dialog = getattr(logic, "historyDialog", None)
        logic.historyDialog = None
        logic._historyCanvas = None
        if dialog is None:
            return
        try:
            dialog.close()
        except (AttributeError, RuntimeError, TypeError):
            pass
        try:
            dialog.deleteLater()
        except (AttributeError, RuntimeError, TypeError):
            pass

    def _applySharedVersionsUpdate(self, local_path: str, fetched: bool = False) -> None:
        """Rebuild the version tree from origin refs; does not change open assets."""
        project = self._currentProjectName()
        self._openProgress("Update from shared", "Updating version history…")
        try:
            if not fetched:
                self._updateProgress("Reading the shared project…")
                fetch_remote_updates(local_path)
            # Acknowledge current origin tips so Open/Version tree may show them.
            save_remote_sync_caps(local_path, capture_remote_sync_caps(local_path))
            self._updateProgress("Updating version history…")
            history = read_project_history(local_path)
            self._applyProjectHistoryBundle(history, follow_head=False)
            stamp = self._newestVersionsSyncStamp() or time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
            )
            if project and stamp:
                self._persistReadCursor(project, versions_at=stamp)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._showGithubError(error, box=True)
            return
        self._closeProgress()
        unshared = self._historyHasUnsharedVersion(history)
        self._unshared_version = unshared
        self._updateCommitHistoryPanel()
        self._updateVersionActionButtons()
        self._updateNotificationsBadge()
        self._appendFeed("Updated the version tree from the shared project.")

    def _resetToSharedVersions(
        self,
        local_path: str,
        conflict_lanes=None,
        remaining_merge_lanes=None,
        keep_progress_open: bool = False,
    ) -> bool:
        """Adopt shared tips for reset lanes. Returns False if cancelled / failed."""
        lanes = [
            str(name).strip()
            for name in (conflict_lanes or ())
            if str(name).strip()
        ] or ["main"]
        remaining = [
            str(name).strip()
            for name in (remaining_merge_lanes or ())
            if str(name).strip()
        ]
        lanes_label = ", ".join(lanes)
        remaining_label = ", ".join(remaining)
        box = qt.QMessageBox(slicer.util.mainWindow())
        partial = bool(remaining)
        box.setWindowTitle(
            "Apply plan resets" if partial else "Reset all to shared"
        )
        box.setIcon(qt.QMessageBox.Warning)
        includes_main = any(str(name).strip().lower() == "main" for name in lanes)
        warn_main = (
            "\n\nWarning: main is included — unshared versions on main leave the tree."
            if includes_main
            else ""
        )
        remaining_line = (
            "\n\nNext: Compare and merge for %s"
            % remaining_label
            if partial
            else ""
        )
        box.setText(
            "Move these branches to the shared tips?\n\n"
            "Branches: %s\n"
            "(Includes tip-conflict resets and any shared-ahead catch-up.)\n"
            "Other local branches stay unchanged.\n\n"
            "Warning: saved versions on reset conflict branches leave those lines."
            "%s%s"
            % (lanes_label, remaining_line, warn_main)
        )
        box.setStandardButtons(qt.QMessageBox.Ok | qt.QMessageBox.Cancel)
        box.button(qt.QMessageBox.Ok).setText(
            "Apply resets" if partial else "Reset all to shared"
        )
        box.setDefaultButton(qt.QMessageBox.Cancel)
        if box.exec_() != qt.QMessageBox.Ok:
            return False
        project = self._currentProjectName()
        progress_title = (
            "Apply plan" if (partial and keep_progress_open) else (
                "Apply plan resets" if partial else "Reset all to shared"
            )
        )
        self._openProgress(progress_title, "Moving branches to shared tips…")
        try:
            self._updateProgress("Moving branches to shared tips…")
            adopt_shared_lanes(local_path, lanes)
            # When MergeCompare lanes remain, only ack the reset/shared-ahead
            # lanes — do not absorb pending tip-conflict shared tips into the tree.
            if remaining:
                acknowledge_remote_sync_caps_for_lanes(local_path, lanes)
            else:
                save_remote_sync_caps(
                    local_path, capture_remote_sync_caps(local_path)
                )
            self._updateProgress("Updating version history…")
            history = read_project_history(local_path)
            version_id = self._applyProjectHistoryBundle(history, follow_head=True)
            if remaining:
                # Lock caps to the post-reset tree so pending merge lanes stay frozen.
                save_remote_sync_caps(
                    local_path,
                    derive_remote_sync_caps_from_history(local_path, history),
                )
            stamp = self._newestVersionsSyncStamp() or time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
            )
            if project and stamp:
                # Partial plan (resets then merge queue): do not clear versions
                # notifications until merge lanes are finished too.
                if not remaining:
                    self._persistReadCursor(project, versions_at=stamp)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._showGithubError(error, box=True)
            return False
        if not keep_progress_open:
            self._closeProgress()
        unshared = self._historyHasUnsharedVersion(history)
        self._unshared_version = unshared
        self._updateCommitHistoryPanel()
        self._updateVersionActionButtons()
        self._updateNotificationsBadge()
        if version_id:
            self._appendFeed(
                "Reset/updated branches to shared (%s). Tip: %s."
                % (lanes_label, version_id)
            )
        else:
            self._appendFeed(
                "Reset/updated branches to shared (%s)." % lanes_label
            )
        return True

    def _versionIsSharedOnTree(self, version_id: str) -> bool:
        """True when this Version-tree node is shared (solid), not local dashed."""
        if not str(version_id or "").strip():
            return False
        # Empty status = shared (legacy rows); only explicit "local" is dashed.
        return self._versionHistoryStatus(version_id) != "local"

    def _versionHistoryStatus(self, version_id: str) -> str:
        vid = str(version_id or "").strip()
        if not vid:
            return ""
        for row in (
            (getattr(self, "_project_history_bundle", None) or {}).get("commit_history")
            or []
        ):
            if not row or str(row[0] or "").strip() != vid:
                continue
            if len(row) > 4:
                return str(row[4] or "").strip().lower()
            return ""
        return ""

    def _canDeleteLocalUnsharedVersion(self, spec) -> bool:
        """True for any local (not shared) version on a lane — not stubs / shared."""
        if not self._projectDataIsLoaded():
            return False
        if (spec or {}).get("lane_start"):
            return False
        version_id = str((spec or {}).get("id") or "").strip()
        if not version_id:
            return False
        if self._versionHistoryStatus(version_id) != "local":
            return False
        # Juniors may only delete on their writable task lanes.
        if self._isVersionWriteLocked(version_id):
            return False
        return True

    def _deleteLocalUnsharedVersion(self, spec) -> None:
        """Remove a local unsaved-to-shared version (this computer only)."""
        if not self._canDeleteLocalUnsharedVersion(spec):
            self._appendFeed(
                "Delete is only for local versions that are not shared yet.",
                error=True,
            )
            return
        version_id = str((spec or {}).get("id") or "").strip()
        lane = str((spec or {}).get("branch") or "main").strip() or "main"
        display = self._versionDisplayTag(version_id)
        local_path = getattr(self, "_local_project_path", None) or ""
        bundle = getattr(self, "_project_history_bundle", None) or {}
        sha = str((bundle.get("sha_by_id") or {}).get(version_id) or "").strip()
        if not local_path or not sha:
            self._appendFeed("Could not delete that version.", error=True)
            return
        blocking = lanes_deriving_from_version(local_path, sha, lane)
        if blocking:
            listed = ", ".join(blocking)
            message = (
                "Cannot delete %s: other branches still start from this version (%s).\n\n"
                "Delete the versions on those branches first, then try again."
                % (display, listed)
            )
            self._appendFeed(message, error=True)
            slicer.util.errorDisplay(message, windowTitle="Delete version")
            return
        tip_id = self._tipVersionIdForLane(lane)
        middle_note = ""
        if tip_id and tip_id != version_id:
            middle_note = (
                "\n\nNewer local versions on this branch will be kept "
                "(same content, new ids may appear on the tree)."
            )
        confirmed = slicer.util.confirmYesNoDisplay(
            "Delete %s from this computer?\n\n"
            "This only removes a saved local version that is not shared yet.\n"
            "Shared versions cannot be deleted. This cannot be undone."
            "%s" % (display, middle_note),
            windowTitle="Delete version",
        )
        if not confirmed:
            return
        self._openProgress("Delete version", "Removing %s…" % display)
        try:
            self._updateProgress("Updating the local branch…")
            delete_local_unshared_version(local_path, sha, lane)
            self._updateProgress("Reloading project files…")
            self._loadOpenedProjectAssets(local_path, volume_folder=local_path)
            self._rememberProjectSceneNodes(
                self._selectorCurrentNode("volumeSelector"),
                self._selectorCurrentNode("segmentationSelector"),
            )
            self._syncAssetDataObservers()
            self._clearDirtyAssets()
            self._updateProgress("Updating version history…")
            history = read_project_history(local_path)
            version_id_after = self._applyProjectHistoryBundle(history, follow_head=True)
            self._unshared_version = self._historyHasUnsharedVersion(history)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._updateVersionActionButtons()
            self._showGithubError(error, box=True)
            return
        self._closeProgress()
        self._updateCommitHistoryPanel()
        self._updateActiveVersionIndicators()
        self._updateVersionActionButtons()
        self._armLoadSettle()
        if version_id_after:
            self._appendFeed(
                "Deleted %s (local only). Now on %s."
                % (display, self._versionDisplayTag(version_id_after))
            )
        else:
            self._appendFeed("Deleted %s (local only)." % display)
        # Refresh an open Version tree so the node disappears immediately.
        logic = getattr(self, "logic", None)
        dialog = getattr(logic, "historyDialog", None) if logic is not None else None
        if dialog is not None and _qt_widget_is_valid(dialog):
            qt.QTimer.singleShot(0, lambda: self.onOpenHistoryGraph(pick_mode=False))

    def _showShareBranchBeforeReviewHint(self) -> None:
        """Junior tried Request review before Share — box + feed."""
        text = (
            "Share your branch first.\n\n"
            "Request review is only available after this version has been shared."
        )
        slicer.util.warningDisplay(text, windowTitle="Request review")
        self._appendFeed("Share your branch first.", error=True)

    def _refreshOpenVersionTreeIfNeeded(self) -> None:
        """Rebuild an open Version tree dialog so Merge/Accept/Share topology shows up."""
        logic = getattr(self, "logic", None)
        dialog = getattr(logic, "historyDialog", None) if logic is not None else None
        if dialog is None or not _qt_widget_is_valid(dialog):
            return
        qt.QTimer.singleShot(0, lambda: self.onOpenHistoryGraph(pick_mode=False))

    def _declineReviewedShareRequest(self, request: dict) -> bool:
        author = request.get("author") or "the colleague"
        self._openProgress("Review version", "Declining the version…")
        try:
            self._updateProgress("Declining the version…")
            decline_share_request(
                request.get("full_name") or "",
                request.get("number"),
                branch=request.get("branch") or "",
            )
            local_path = getattr(self, "_local_project_path", None) or ""
            if (
                local_path
                and (request.get("full_name") or "") == (self._currentProjectName() or "")
            ):
                self._updateProgress("Updating version history…")
                # Decline must not hide already-known remote lanes via UI caps
                # (e.g. nested hindbrain/pass2). Caps stay for Compare/Update.
                history = read_project_history(local_path, apply_ui_caps=False)
                previous_unshared = self._unshared_version
                self._applyProjectHistoryBundle(history)
                self._unshared_version = previous_unshared or self._historyHasUnsharedVersion(history)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._appendFeed(str(error).split("\n")[0], error=True)
            return False
        self._closeProgress()
        # Activity / notif comes only from `_markTaskDeclined` (task_op) — do not
        # also `_recordActivity` here or the junior gets two Decline notifications.
        self._appendFeed(
            "Declined %s's review request. The task is In progress again (🟠)."
            % author
        )
        self._refreshUiState()
        self._runNotificationChecks(announce=False)
        return True

    def onSaveVersion(self) -> None:
        if self._blockIfMergeCompare("saving"):
            return
        if not self._hasWorkspaceSession():
            self._showConnectRequired()
            return
        if self._warnIfWriteLocked("Save"):
            return
        if not self._canSaveVersion():
            reason = self._saveVersionDisabledReason()
            if reason:
                self._showActionUnavailable(reason)
            return
        local_path = getattr(self, "_local_project_path", None) or ""
        if not local_path or not os.path.isdir(os.path.join(local_path, ".git")):
            self._appendFeed("Open the project first.", error=True)
            return
        write_volume, write_segmentation, write_ontology = self._dirtyAssetsToWrite()
        if not (write_volume or write_segmentation or write_ontology):
            self._appendFeed("No changes to save.", error=True)
            return
        volume_node = self.volumeSelector.currentNode() if self.volumeSelector else None
        segmentation_node = (
            self.segmentationSelector.currentNode() if self.segmentationSelector else None
        )
        if write_segmentation and volume_node is None:
            self._appendFeed("Save needs a 3D volume.", error=True)
            return
        if write_segmentation and segmentation_node is None:
            self._appendFeed("Save needs a segmentation.", error=True)
            return
        if write_segmentation:
            name_error = self._segmentationOntologyNameError(segmentation_node)
            if name_error:
                self._appendFeed(name_error, error=True)
                return
        if write_ontology:
            self._ensureOntologyFromCombo()
            if not self._ontology_document:
                self._appendFeed("Fill project data first: Ontology map.", error=True)
                return
        # Git tip / reattach / merged-lane checks before the Save dialog — show
        # progress so the UI does not feel frozen with no feedback.
        self._openProgress("Save version", "Checking…")
        on_branch = False
        from_older_line = False
        older_lane = ""
        lane_slug = ""
        tip_lane = "branch"
        merged_tip = False
        try:
            lane_slug = self._effectiveShareBranchSlug(local_path)
            try:
                on_branch = work_is_on_review_branch(local_path)
                if on_branch:
                    tip_lane = current_review_branch_slug(local_path) or lane_slug or "main"
                    from_older_line = is_viewing_older_than_branch_tip(local_path, tip_lane)
                    if from_older_line:
                        older_lane = tip_lane
                elif lane_slug:
                    # Detached on a task lane (Switch kept the tip): same as older main —
                    # do not offer Put on main; Create a branch so the tip stays.
                    from_older_line = is_viewing_older_than_branch_tip(
                        local_path, lane_slug
                    )
                    if from_older_line:
                        older_lane = lane_slug
                    else:
                        # At the lane tip but detached — reattach, then Save on that branch.
                        bundle = getattr(self, "_project_history_bundle", None) or {}
                        version_id = str(
                            getattr(self, "_currentVersionId", None) or ""
                        ).strip()
                        sha = str(
                            (bundle.get("sha_by_id") or {}).get(version_id) or ""
                        ).strip()
                        if sha:
                            checkout_local_version(local_path, sha, lane_slug)
                            on_branch = work_is_on_review_branch(local_path)
                else:
                    from_older_line = is_viewing_older_than_branch_tip(local_path, "main")
                    if from_older_line:
                        older_lane = "main"
            except (GitHubAuthError, OSError, RuntimeError, ValueError):
                on_branch = False
                from_older_line = False
                older_lane = ""
            # Junior on …/start (task lane already exists): UI can show test/start while
            # Git is still on main (same SHA). Attach to that branch — do not ask to
            # "Create a branch".
            if (
                not on_branch
                and not from_older_line
                and self._shareNeedsApproval()
                and self._attachGitToCurrentTaskStart(local_path)
            ):
                try:
                    on_branch = work_is_on_review_branch(local_path)
                except (GitHubAuthError, OSError, RuntimeError, ValueError):
                    on_branch = False
            if on_branch and from_older_line:
                # Attached name but viewing older tip should not happen often; still
                # force Create a branch so we never rewind the tip on Save.
                on_branch = False
            tip_lane = lane_slug or older_lane or "branch"
            if on_branch and not from_older_line:
                # Already merged upward → Create a branch only (same gate as hide Merge).
                # Exception: …/start tip SHA still sits on main, so
                # review_lane_tip_integrated_into_main is True — that is for
                # hiding Merge, not for Save. Keep Save on this branch / Create.
                if not self._currentVersionIsLaneStart():
                    merged_tip = self._laneAlreadyIntegrated(tip_lane)
        finally:
            self._closeProgress()
        new_branch_slug = ""
        if on_branch and not from_older_line:
            # Tip of a side lane: continue here or fork parent/<child>.
            if merged_tip:
                destination = self._promptSaveDestination(
                    merged_tip=True,
                    older_lane=tip_lane,
                )
                if destination == "cancel":
                    self._appendFeed("Save cancelled.")
                    return
                fork_parent = self._forkParentLaneForCreate(
                    tip_lane or older_lane or lane_slug
                )
                new_branch_slug = self._promptBranchName(parent_lane=fork_parent)
                if not new_branch_slug:
                    self._appendFeed("Save cancelled.")
                    return
            else:
                destination = self._promptSaveDestination(
                    at_lane_tip=True,
                    older_lane=tip_lane,
                )
                if destination == "cancel":
                    self._appendFeed("Save cancelled.")
                    return
                if destination == "branch":
                    fork_parent = self._forkParentLaneForCreate(
                        tip_lane or older_lane or lane_slug
                    )
                    new_branch_slug = self._promptBranchName(parent_lane=fork_parent)
                    if not new_branch_slug:
                        self._appendFeed("Save cancelled.")
                        return
                # "same" → keep on_branch and commit on the current lane.
        elif not on_branch:
            # Junior: Create a branch only (cannot Share from main).
            # Older tip (main or task): Create a branch only.
            # From a side-lane node (incl. …/start): nest under that lane.
            destination = self._promptSaveDestination(
                from_older_main=from_older_line,
                junior=self._shareNeedsApproval(),
                older_lane=older_lane or lane_slug,
            )
            if destination == "cancel":
                self._appendFeed("Save cancelled.")
                return
            if destination == "branch":
                fork_parent = self._forkParentLaneForCreate(
                    older_lane or lane_slug
                )
                new_branch_slug = self._promptBranchName(parent_lane=fork_parent)
                if not new_branch_slug:
                    self._appendFeed("Save cancelled.")
                    return
            if destination == "main":
                pass
        default_message = "First version" if not self._currentVersionId else "New version"
        message = self._promptCommitMessage(
            "Save version",
            "Version message:",
            default_message,
        )
        if message is None:
            return
        if write_segmentation and not write_volume and not write_ontology:
            progress_label = "Saving the segmentation…"
        elif write_volume and not write_segmentation and not write_ontology:
            progress_label = "Saving the 3D volume…"
        elif write_ontology and not write_volume and not write_segmentation:
            progress_label = "Saving the ontology map…"
        else:
            progress_label = "Saving project files…"
        self.saveVersionButton.setEnabled(False)
        self._appendFeed("Saving version…")
        self._openProgress("Save version", progress_label)
        version_id = None
        cube_stats = None
        self._suppress_dirty += 1
        try:
            self._updateProgress(progress_label)
            _ontology_path, cube_stats = self._writeProjectFiles(
                local_path,
                volume_node,
                segmentation_node,
                self._savedProjectFileStem(local_path),
                write_volume=write_volume,
                write_segmentation=write_segmentation,
                write_ontology=write_ontology,
            )
            if new_branch_slug:
                self._updateProgress("Creating branch %s…" % new_branch_slug)
                start_local_review_branch(local_path, new_branch_slug)
            self._updateProgress("Saving the version…")
            commit_local_version(local_path, message)
            self._updateProgress("Updating version history…")
            history = read_project_history(local_path)
            version_id = self._applyProjectHistoryBundle(history, follow_head=True)
            self._clearDirtyAssets()
            self._unshared_version = True
            self._syncAssetDataObservers()
            self._closeProgress()
            self._refreshUiState()
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._updateVersionActionButtons()
            # Empty / unchanged mask: UI was dirty, Git had nothing to commit.
            if write_segmentation and str(error).strip() == "No new changes to save.":
                error = GitHubAuthError(
                    "Nothing new in the segmentation to save "
                    "(empty segment or no painted voxels)."
                )
            self._showGithubError(error, box=True)
            return
        finally:
            self._suppress_dirty -= 1
        self._clearDirtyAssets()
        self._unshared_version = True
        self._updateVersionActionButtons()
        self._armLoadSettle()
        if version_id:
            self._appendFeed("Version saved: %s — %s" % (version_id, message))
        else:
            self._appendFeed("Version saved: %s" % message)
        if cube_stats is not None:
            written = int(cube_stats.get("written") or 0)
            total = int(cube_stats.get("chunks") or 0)
            self._appendFeed("New segmentation cubes written: %d/%d" % (written, total))
        if new_branch_slug:
            self._appendFeed(
                "Saved on branch %s (local only until you Share)." % new_branch_slug
            )

    def onShare(self) -> None:
        if not self._connected:
            self._showConnectRequired()
            return
        if self._warnIfWriteLocked("Share"):
            return
        if not self._canShare():
            reason = self._shareDisabledReason()
            if reason:
                self._showActionUnavailable(reason)
            return
        local_path = getattr(self, "_local_project_path", None) or ""
        if not local_path or not os.path.isdir(os.path.join(local_path, ".git")):
            self._appendFeed("Open the project first.", error=True)
            return
        # Juniors publish a branch only (main stays for seniors / Merge-Accept).
        # Use Version-tree lane when HEAD is detached on an older task node.
        share_slug = self._effectiveShareBranchSlug(local_path)
        if self._shareNeedsApproval() and not share_slug:
            self._appendFeed(
                "Save on a branch first (Create a branch), then Share.",
                error=True,
            )
            self._updateVersionActionButtons()
            return
        if not self._confirmShareCurrentLine(local_path):
            self._appendFeed("Share cancelled.")
            self._updateVersionActionButtons()
            return
        self.shareButton.setEnabled(False)
        self._publishCurrentLine(local_path)

    def _publishCurrentLine(self, local_path: str) -> None:
        """Push only the current branch (main or another branch) to the shared project."""
        slug = self._effectiveShareBranchSlug(local_path)
        branch = slug or "main"
        self._appendFeed("Sharing %s…" % branch)
        self._openProgress("Share", "Publishing %s…" % branch)
        history = {}
        published = branch
        try:
            # Strict: fetch + refuse if shared is ahead / tips diverged (Update first).
            local_freeze = copy.deepcopy(
                getattr(self, "_project_history_bundle", None)
            )
            self._updateProgress("Checking the shared project…")
            ensure_can_share_with_shared(local_path, local_history=local_freeze)
            self._updateProgress("Publishing %s…" % branch)
            published = publish_current_line(local_path, branch_name=slug or None)
            save_remote_sync_caps(local_path, capture_remote_sync_caps(local_path))
            self._updateProgress("Updating version history…")
            history = read_project_history(local_path)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._updateVersionActionButtons()
            self._showGithubError(error, box=True)
            return
        unshared = self._historyHasUnsharedVersion(history)
        self._applyProjectHistoryBundle(history, follow_head=True)
        self._unshared_version = unshared
        me = self._githubLogin() or "Someone"
        if published == "main":
            feed_msg = "Shared on main."
            share_event = self._buildActivityEvent(
                "share", "%s shared versions on main." % me
            )
        else:
            label = published or branch
            feed_msg = "Shared on branch %s." % label
            share_event = self._buildActivityEvent(
                "share", "%s shared versions on branch %s." % (me, label)
            )
        # Do NOT _refreshUiState / rebuild the history table here: Share only
        # flips local→pushed (dashed box on the graph), and the table does not
        # show that column — a full rebuild was pure freeze. Keep the progress
        # dialog open through the light UI pass + activity network write, or the
        # freeze appears after the bar closes (_recordActivity → gh API).
        self._updateProgress("Updating the Version tree…")
        self._updateVersionActionButtons()
        self._updateActiveVersionIndicators()
        if share_event:
            self._updateProgress("Recording activity…")
            self._recordActivity(self._currentProjectName(), event=share_event)
        self._closeProgress()
        self._appendFeed(feed_msg)
        if published != "main":
            # Juniors get a next-step hint; seniors already have the feed (like Share on main).
            next_step = self._shareLineNextStepMessage()
            if next_step:
                slicer.util.infoDisplay(next_step, windowTitle="Share")
        if self._unsaved_changes:
            self._appendFeed(
                "Unsaved changes are still on this computer. Save a version if you want them shared later."
            )

    def _shareLineNextStepMessage(self) -> str:
        """Junior-only hint after Share on a branch. Empty for seniors (feed only)."""
        if self._canAssignTask():
            return ""
        if self._hasActiveTaskAsJunior():
            return (
                "Shared on the task branch. "
                "If you want a review, open that branch in the Version tree → "
                "Request review."
            )
        return (
            "Shared on your branch. To request a review, ask a senior to "
            "Assign you a task first."
        )

    def onHistorySelectionChanged(self) -> None:
        if getattr(self, "_suppress_history_selection_signal", False):
            return
        if self._blockIfMergeCompare("switching version"):
            return
        selected_version_id = self._selectedVersionId()
        if not selected_version_id:
            return
        if selected_version_id == self._currentVersionId:
            return
        if not self._checkoutVersion(selected_version_id, notify=True, sync_table=False):
            self._selectHistoryRowForVersion(self._currentVersionId)

    def _historyLaneForVersion(self, version_id: str) -> str:
        bundle = getattr(self, "_project_history_bundle", None) or {}
        for spec in bundle.get("version_specs") or []:
            if str((spec or {}).get("id") or "") == str(version_id or ""):
                return str((spec or {}).get("branch") or "main") or "main"
        return "main"

    def _checkoutVersion(
        self,
        version_id: str,
        notify: bool = False,
        sync_table: bool = True,
        prompt: bool = True,
    ) -> bool:
        if not version_id:
            return False
        if version_id == self._currentVersionId:
            if sync_table:
                self._selectHistoryRowForVersion(version_id)
            self._updateActiveVersionIndicators()
            return True
        if not self._projectDataIsLoaded():
            self._appendFeed("Open the project first.", error=True)
            return False
        if prompt and not self._promptSwitchVersion(version_id):
            self._appendFeed("Switch version cancelled.")
            return False
        bundle = getattr(self, "_project_history_bundle", None) or {}
        sha = (bundle.get("sha_by_id") or {}).get(version_id)
        local_path = getattr(self, "_local_project_path", None) or ""
        if not sha or not local_path:
            self._appendFeed(
                "Could not switch to %s." % self._versionDisplayTag(version_id),
                error=True,
            )
            return False
        lane = "main"
        for spec in bundle.get("version_specs") or []:
            if str((spec or {}).get("id") or "") == str(version_id):
                lane = str((spec or {}).get("branch") or "main")
                break
        display = self._versionDisplayTag(version_id)
        previous_id = self._currentVersionId
        from CollaborativeVersioningLib import SegmentationCubes

        # Snapshot cube manifest before checkout (for changed-cube feed line only).
        before_manifest = SegmentationCubes.try_load_manifest(local_path)
        cube_diff = None
        self._suppress_history_selection_signal = True
        try:
            self._currentVersionId = version_id
            self._updateActiveVersionIndicators()
            self._selectHistoryRowForVersion(version_id)
            self._openProgress("Switch version", "Loading %s…" % display)
            try:
                checkout_local_version(local_path, sha, lane)
                # Load from the project folder (volume untouched; seg/ontology restored above).
                # volume_folder=local_path keeps soft reload: reuse volume + inject seg, no temp copy.
                # Ontology combo is set inside _loadOpenedProjectAssets — no second discover.
                self._loadOpenedProjectAssets(local_path, volume_folder=local_path)
                self._rememberProjectSceneNodes(
                    self._selectorCurrentNode("volumeSelector"),
                    self._selectorCurrentNode("segmentationSelector"),
                )
                self._syncAssetDataObservers()
                self._clearDirtyAssets()
                after_manifest = SegmentationCubes.try_load_manifest(local_path)
                cube_diff = SegmentationCubes.diff_manifest_chunks(
                    before_manifest,
                    after_manifest,
                )
            except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
                self._currentVersionId = previous_id
                self._updateActiveVersionIndicators()
                if previous_id:
                    self._selectHistoryRowForVersion(previous_id)
                try:
                    self._loadOpenedProjectAssets(local_path)
                    self._rememberProjectSceneNodes(
                        self._selectorCurrentNode("volumeSelector"),
                        self._selectorCurrentNode("segmentationSelector"),
                    )
                    self._syncAssetDataObservers()
                    self._clearDirtyAssets()
                except Exception:
                    pass
                self._showGithubError(error, box=True)
                return False
            self._currentVersionId = version_id
            self._updateActiveVersionIndicators()
            self._selectHistoryRowForVersion(version_id)
        finally:
            self._suppress_history_selection_signal = False
            self._closeProgress()
        if notify:
            self._appendFeed("Checked out %s." % display)
        if cube_diff is not None:
            changed = int(cube_diff.get("changed") or 0)
            total = int(cube_diff.get("total") or 0)
            self._appendFeed("Segmentation cubes changed: %d/%d" % (changed, total))
        self._painted_ids_cache_key = None
        self._painted_ids_cache = set()
        self._scheduleAnatomyTreeCoverageRefresh()
        self._updateVersionActionButtons()
        self._armLoadSettle()
        return True

    def _selectHistoryRowForVersion(self, version_id: str) -> None:
        table = self.historyTableWidget
        if not version_id or not _qt_widget_is_valid(table):
            return
        was_suppressed = bool(getattr(self, "_suppress_history_selection_signal", False))
        self._suppress_history_selection_signal = True
        table.blockSignals(True)
        try:
            for row in range(_qt_table_row_count(table)):
                id_item = table.item(row, 0)
                if id_item and self._historyVersionIdFromItem(id_item) == version_id:
                    table.selectRow(row)
                    break
        finally:
            table.blockSignals(False)
            self._suppress_history_selection_signal = was_suppressed

    def _updateActiveVersionIndicators(self) -> None:
        active = self._currentVersionId
        table = self.historyTableWidget
        if _qt_widget_is_valid(table) and table.isVisible():
            for row in range(_qt_table_row_count(table)):
                id_item = table.item(row, 0)
                if not id_item:
                    continue
                version_id = self._historyVersionIdFromItem(id_item)
                display = self._versionDisplayTag(version_id)
                if version_id == active:
                    display = "▸ " + display
                id_item.setText(display)
        if _qt_widget_is_valid(getattr(self, "checkedOutLabel", None)):
            if active and self._shouldShowCommitHistory():
                self.checkedOutLabel.setText("Checked out: %s" % self._versionDisplayTag(active))
                self.checkedOutLabel.setVisible(True)
            else:
                self.checkedOutLabel.setVisible(False)
        canvas = getattr(self.logic, "_historyCanvas", None) if self.logic else None
        if canvas is None:
            return
        try:
            bundle = getattr(self, "_project_history_bundle", None) or {}
            specs = list(bundle.get("version_specs") or [])
            prev_spec_ids = tuple(
                str((spec or {}).get("id") or "")
                for spec in (getattr(canvas, "version_specs", None) or [])
            )
            new_spec_ids = tuple(
                str((spec or {}).get("id") or "") for spec in specs
            )
            specs_changed = bool(specs) and prev_spec_ids != new_spec_ids
            # Share: same node ids, only local → pushed (dashed → solid). Compare
            # status before replacing commit_history_by_id or badges-only skips draw.
            def _share_status_key(lookup) -> tuple:
                return tuple(
                    sorted(
                        (
                            str(vid),
                            str((info or {}).get("status") or "").strip().lower(),
                        )
                        for vid, info in (lookup or {}).items()
                    )
                )

            prev_share = _share_status_key(
                getattr(canvas, "commit_history_by_id", None)
            )
            new_lookup = CollaborativeVersioningLib.GraphCanvas.commit_history_lookup(
                bundle.get("commit_history", [])
            )
            share_status_changed = prev_share != _share_status_key(new_lookup)
            if specs and hasattr(canvas, "version_specs"):
                canvas.version_specs = specs
                canvas._specs_by_id = {spec["id"]: spec for spec in specs}
                canvas.commit_history_by_id = new_lookup
            pending = set(self._reviewPendingVersionIds() or ())
            locked = set(self._writeLockedVersionIds() or ())
            # After Merge/Accept/Share the graph topology or share status changes
            # but 🔵/🔒/checkout may stay the same — refresh_status_badges would
            # skip draw. Force a full redraw when specs or local/pushed change.
            if (specs_changed or share_status_changed) and hasattr(canvas, "draw"):
                canvas.review_pending_ids = pending
                canvas.write_locked_ids = locked
                canvas.active_version_id = active
                scroll = None
                if hasattr(canvas, "_capture_view_scroll"):
                    scroll = canvas._capture_view_scroll()
                canvas.draw()
                if hasattr(canvas, "_pad_scene_rect"):
                    canvas._pad_scene_rect()
                if scroll is not None and hasattr(canvas, "_restore_view_scroll"):
                    canvas._restore_view_scroll(scroll)
            elif hasattr(canvas, "refresh_status_badges"):
                canvas.refresh_status_badges(
                    review_pending_ids=pending,
                    write_locked_ids=locked,
                    active_version_id=active,
                )
            else:
                if hasattr(canvas, "review_pending_ids"):
                    canvas.review_pending_ids = pending
                if hasattr(canvas, "write_locked_ids"):
                    canvas.write_locked_ids = locked
                canvas.active_version_id = None
                if hasattr(canvas, "set_active_version_id"):
                    canvas.set_active_version_id(active)
        except (RuntimeError, ValueError, AttributeError, TypeError):
            pass

    def onOpenHistoryGraph(self, pick_mode: bool = False, parent=None) -> None:
        if self._blockIfMergeCompare("opening the version tree"):
            return
        if not self._canOpenVersionTree():
            payload = self.getVersionTreePayload()
            self._appendFeed(payload["description"], error=True)
            if pick_mode:
                self._task_anchor_picking = False
                dialog = getattr(self, "_open_task_dialog", None)
                if dialog is not None:
                    dialog.set_status(payload["description"], error=True)
            return
        self.logic.openVersionHistoryGraph(
            pick_mode=bool(pick_mode),
            parent=parent,
        )

    def _normalizeHistoryVersionId(self, value) -> str:
        text = str(value or "").strip()
        if text.startswith("▸"):
            text = text.lstrip("▸").strip()
        return text

    def _historyVersionIdFromItem(self, item: qt.QTableWidgetItem) -> str:
        version_id = self._normalizeHistoryVersionId(item.data(qt.Qt.UserRole))
        if version_id:
            return version_id
        return self._normalizeHistoryVersionId(item.text())

    def _styleHistoryCell(self, item: qt.QTableWidgetItem, column: int, version_id: str = "") -> None:
        if column == 0:
            lane = self._historyLaneForVersion(
                version_id or self._historyVersionIdFromItem(item)
            )
            color = CollaborativeVersioningLib.GraphCanvas.branch_color(lane) or TEXT_MUTED
            item.setForeground(qt.QColor(color))
            font = item.font()
            font.setBold(True)
            item.setFont(font)
        elif column == 2:
            item.setForeground(qt.QColor(TEXT_SECONDARY))

    def _refreshHistoryTable(self) -> None:
        bundle = getattr(self, "_project_history_bundle", None) or {}
        commit_history = bundle.get("commit_history", [])
        # Same lane→color map as the Version tree (unique among displayed branches).
        CollaborativeVersioningLib.GraphCanvas.prepare_branch_colors(
            (spec or {}).get("branch", "main")
            for spec in (bundle.get("version_specs") or [])
        )
        self.historyTableWidget.setRowCount(len(commit_history))
        for row_index, row_values in enumerate(commit_history):
            version_id = row_values[0]
            # Table shows Version / Date / Author / Message only (status = dashed box on graph).
            for column_index, value in enumerate(row_values[:4]):
                if column_index == 0:
                    display = self._versionDisplayTag(version_id)
                    item = qt.QTableWidgetItem(display)
                    item.setData(qt.Qt.UserRole, version_id)
                else:
                    item = qt.QTableWidgetItem(str(value))
                self._styleHistoryCell(item, column_index, version_id=version_id)
                self.historyTableWidget.setItem(row_index, column_index, item)
        self.historyTableWidget.resizeColumnsToContents()
        if self._currentVersionId:
            self._selectHistoryRowForVersion(self._currentVersionId)
        self._updateActiveVersionIndicators()

