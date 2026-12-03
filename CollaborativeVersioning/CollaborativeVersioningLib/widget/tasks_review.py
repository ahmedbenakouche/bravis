"""Tasks assign / request review / accept / decline."""

from __future__ import annotations

class TasksReviewMixin:
    def _promptTaskBranchName(
        self,
        parent=None,
        start_label: str = "",
        default_name: str = "",
    ) -> str:
        """Ask the senior to name the shared task branch. Empty = cancelled."""
        host = parent if parent is not None else slicer.util.mainWindow()
        start = str(start_label or "").strip() or "the chosen start version"
        suggested = normalize_branch_slug(default_name) or ""
        name, ok = _qt_input_text(
            host,
            "Task branch name",
            "A shared branch will be created from %s so the assigned "
            "juniors can work on this task together.\n\n"
            "Choose a name for that branch:" % start,
            suggested,
        )
        if not ok:
            return ""
        slug = normalize_branch_slug(name)
        if not slug:
            self._showTaskWarning(
                "Enter a valid branch name (letters, numbers, dashes).",
                parent=host,
            )
            return ""
        return slug

    def _showTaskWarning(self, message: str, parent=None) -> None:
        """Blocking warning box (preferred over a feed line for task pick/assign)."""
        text = str(message or "").strip() or "Something went wrong."
        host = parent
        if host is None:
            logic = getattr(self, "logic", None)
            if logic is not None:
                host = getattr(logic, "historyDialog", None)
        if host is None:
            host = getattr(self, "_open_task_dialog", None)
        if host is None:
            host = slicer.util.mainWindow()
        try:
            slicer.util.warningDisplay(text, windowTitle="Tasks", parent=host)
            return
        except TypeError:
            pass
        box = qt.QMessageBox(host)
        box.setWindowTitle("Tasks")
        box.setIcon(qt.QMessageBox.Warning)
        box.setText(text)
        box.setStandardButtons(qt.QMessageBox.Ok)
        box.exec_()

    def _currentLaneHasSubmittedReview(self) -> bool:
        """True when the checkout lane has a task in submitted (🔵) state.

        Share must pause on that lane until Accept or Decline so the tip cannot
        move past the reviewed version.
        """
        version_id = str(getattr(self, "_currentVersionId", None) or "").strip()
        lane = (self._historyLaneForVersion(version_id) or "main").strip()
        lane_key = normalize_lane_path(lane) if lane else ""
        if not lane_key or self._isMainHistoryLane(lane_key):
            return False
        for task in getattr(self, "_project_tasks", []) or []:
            if str(task.get("status") or "").strip().lower() != "submitted":
                continue
            slug = normalize_lane_path((task or {}).get("branch_slug") or "")
            if slug and (
                lane_key.lower() == slug.lower()
                or lane_key.lower().startswith(slug.lower() + "/")
            ):
                return True
        return False

    def _preferJuniorTaskStartVersion(self, version_id: str | None) -> str | None:
        """Map locked main tip → junior's …/start when they share the same SHA."""
        vid = str(version_id or "").strip()
        if not vid or not self._isVersionWriteLocked(vid):
            return version_id
        allowed = self._writableTaskLaneSlugs()
        if not allowed:
            return version_id
        bundle = getattr(self, "_project_history_bundle", None) or {}
        sha_by_id = bundle.get("sha_by_id") or {}
        current_sha = str(sha_by_id.get(vid) or "").strip().lower()
        if not current_sha:
            return version_id
        for spec in bundle.get("version_specs") or []:
            if not (spec or {}).get("lane_start"):
                continue
            lane = normalize_lane_path(str((spec or {}).get("branch") or "").strip())
            if not lane or not self._juniorMayWriteLane(lane):
                continue
            start_id = str((spec or {}).get("id") or "").strip()
            start_sha = str(sha_by_id.get(start_id) or "").strip().lower()
            if start_id and start_sha == current_sha:
                return start_id
        return version_id

    def _declineIncomingInvitation(self, invitation: dict) -> None:
        full_name = invitation.get("full_name") or "the project"
        try:
            decline_project_invitation(invitation.get("id"))
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._appendFeed(str(error).split("\n")[0], error=True)
            return
        self._appendFeed("Declined the invitation to %s." % full_name)

    def _canAssignTask(self) -> bool:
        """Assign needs a live GitHub session (writes project-info remotely)."""
        if not self._connected or not self._hasSelectedProject():
            return False
        if self._projectUsesLocalInfoOnly():
            return False
        return self._hasSeniorProjectAccess()

    def _tasksAfterMessageOp(self, message, tasks):
        current = list(tasks or [])
        op = str((message or {}).get("task_op") or "").strip()
        if not op:
            return current
        juniors = _task_junior_logins(message)
        senior = str((message or {}).get("senior") or "").strip()
        description = normalize_task_title((message or {}).get("description"))
        if op == "assign":
            if not juniors or not senior:
                raise GitHubAuthError("Select at least one junior.")
            if not description:
                raise GitHubAuthError("Write a short description first.")
            anchor_sha = str((message or {}).get("anchor_sha") or "").strip().lower()
            anchor_label = str((message or {}).get("anchor_label") or "").strip()
            if not anchor_sha or not anchor_label:
                raise GitHubAuthError("Choose a start version on the Version tree first.")
            entry = {
                "id": str(message.get("task_id") or message.get("id") or ""),
                "juniors": list(juniors),
                "junior": juniors[0],
                "senior": senior,
                "kind": "assigned",
                "description": description,
                "status": "",
                "anchor_sha": anchor_sha,
                "anchor_label": anchor_label,
            }
            branch_slug = normalize_lane_path(
                (message or {}).get("branch_slug") or ""
            )
            if branch_slug:
                entry["branch_slug"] = branch_slug
            current.append(entry)
            return current
        if op == "update":
            if not juniors or not senior:
                raise GitHubAuthError("Keep at least one junior on the task.")
            if not description:
                raise GitHubAuthError("Write a short description first.")
            tid = str((message or {}).get("task_id") or "").strip()
            updated = []
            matched = False
            for task in current:
                if str(task.get("status") or "") == "accepted":
                    updated.append(task)
                    continue
                matches = bool(tid) and str(task.get("id") or "") == tid
                if matches and not matched:
                    task = dict(task)
                    task["juniors"] = list(juniors)
                    task["junior"] = juniors[0]
                    task["description"] = description
                    matched = True
                updated.append(task)
            if not matched:
                raise GitHubAuthError("That task is no longer active.")
            return updated
        if op in ("propose", "claim"):
            # Voluntary tasks removed — ignore legacy ops if they still appear.
            return current
        if op == "submit":
            return self._tasksWithStatus(
                current,
                message,
                "submitted",
                snapshot=description,
            )
        if op == "accept":
            return self._tasksWithStatus(current, message, "accepted")
        if op == "decline":
            # Back to In progress (🟠): junior can Request review again.
            return self._tasksWithStatus(current, message, "")
        if op == "cancel":
            tid = str((message or {}).get("task_id") or "").strip()
            junior_keys = {name.lower() for name in juniors}
            kept = []
            removed = False
            for task in current:
                if str(task.get("status") or "") == "accepted":
                    kept.append(task)
                    continue
                matches = bool(tid) and str(task.get("id") or "") == tid
                if not matches and not tid and junior_keys:
                    task_keys = {name.lower() for name in _task_junior_logins(task)}
                    matches = bool(junior_keys & task_keys)
                if matches and not removed:
                    removed = True
                    continue
                kept.append(task)
            return kept
        return current

    def _tasksWithStatus(self, tasks, message, status: str, snapshot: str = ""):
        tid = str((message or {}).get("task_id") or "").strip()
        junior_keys = {name.lower() for name in _task_junior_logins(message)}
        updated = []
        matched = False
        for task in tasks or []:
            if str(task.get("status") or "") == "accepted":
                updated.append(task)
                continue
            matches = bool(tid) and str(task.get("id") or "") == tid
            if not matches and not tid and junior_keys:
                task_keys = {name.lower() for name in _task_junior_logins(task)}
                matches = bool(junior_keys & task_keys)
            if matches and not matched:
                task = dict(task)
                task["status"] = status
                if status == "submitted":
                    task["submitted_description"] = snapshot or str(task.get("description") or "")
                    submitted_vid = str(
                        (message or {}).get("submitted_version_id") or ""
                    ).strip()
                    if submitted_vid:
                        task["submitted_version_id"] = submitted_vid
                    else:
                        task.pop("submitted_version_id", None)
                elif not status:
                    task.pop("submitted_description", None)
                    task.pop("submitted_version_id", None)
                matched = True
            updated.append(task)
        if not matched:
            raise GitHubAuthError("That task is no longer active.")
        return updated

    def _enqueueTaskMessage(self, message: dict) -> None:
        try:
            self._project_tasks = self._tasksAfterMessageOp(
                message, getattr(self, "_project_tasks", []) or []
            )
        except GitHubAuthError as error:
            self._appendFeed(str(error).split("\n")[0], error=True)
            return
        message["pending"] = True
        current = list(getattr(self, "_messages", []) or [])
        current.append(message)
        self._messages = current
        stamp = str(message.get("at") or "")
        project = self._currentProjectName() if self._hasSelectedProject() else ""
        if project and stamp:
            self._bumpLocalReadCursor(project, messages_at=stamp)
        self._messages_unread = 0
        self._renderMessagesView(force_bottom=True)
        self._updateMessagesBadge()
        self._updateTaskButtonUi()
        queue = list(getattr(self, "_messageSendQueue", []) or [])
        queue.append(message)
        self._messageSendQueue = queue
        if not getattr(self, "_sending_message", False):
            self._startNextQueuedSend()

    def onOpenTask(self, draft=None) -> None:
        if not self._hasWorkspaceSession():
            self._showConnectRequired()
            return
        if not self._hasSelectedProject():
            self._appendFeed("Select a project first.", error=True)
            return
        if not self._projectDataIsLoaded():
            self._appendFeed("Open the project first.", error=True)
            return
        can_assign = self._canAssignTask()
        people = []
        button = getattr(self, "messagesTaskButton", None)
        if button is not None:
            button.setEnabled(False)
        if self._projectUsesLocalInfoOnly():
            # Browse tasks from the local Open snapshot; Assign stays hidden.
            people = list(getattr(self, "_local_project_people", None) or [])
        elif can_assign:
            self._openProgress("Tasks", "Reading who is on this project…")
            try:
                self._updateProgress("Reading who is on this project…")
                people = list_project_people(self._currentProjectName())
            except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
                self._closeProgress()
                if button is not None:
                    button.setEnabled(True)
                self._updateTaskButtonUi()
                self._appendFeed(str(error).split("\n")[0], error=True)
                return
            self._closeProgress()
        try:
            dialog = TaskDialog(
                slicer.util.mainWindow(),
                people=people,
                tasks=getattr(self, "_project_tasks", []) or [],
                me=self._githubLogin(),
                can_assign=can_assign,
                is_senior=self._hasSeniorProjectAccess(),
                draft=draft if can_assign else None,
            )
        except Exception as error:
            if button is not None:
                button.setEnabled(True)
            self._updateTaskButtonUi()
            self._appendFeed("Could not open tasks. %s" % str(error).split("\n")[0], error=True)
            return
        dialog.set_cancel_handler(self._onCancelTaskChosen)
        if can_assign:
            dialog.set_assign_handler(self._onAssignTaskChosen)
            dialog.set_update_handler(self._onUpdateTaskChosen)
            dialog.set_pick_start_handler(self._onPickStartFromTaskDialog)
        self._task_dialog_open = True
        self._open_task_dialog = dialog
        try:
            dialog.exec_()
        finally:
            self._task_dialog_open = False
            self._open_task_dialog = None
            if getattr(self, "_task_anchor_picking", False):
                self._task_anchor_picking = False
                self._closeHistoryDialog()
            if button is not None:
                button.setEnabled(True)
            self._flushMessagesUiAfterModal()
            self._updateTaskButtonUi()

    def _onPickStartFromTaskDialog(self, dialog) -> None:
        self._open_task_dialog = dialog
        self._beginTaskAnchorPick()

    def _beginTaskAnchorPick(self) -> None:
        dialog = getattr(self, "_open_task_dialog", None)
        if not self._projectDataIsLoaded():
            message = "Open the project first to choose a start version."
            self._appendFeed(message, error=True)
            if dialog is not None:
                dialog.set_status(message, error=True)
            return
        specs = list(
            (getattr(self, "_project_history_bundle", None) or {}).get("version_specs") or []
        )
        if not specs:
            message = "No versions yet to choose as a start."
            self._appendFeed(message, error=True)
            if dialog is not None:
                dialog.set_status(message, error=True)
            return
        self._task_anchor_picking = True
        self._task_anchor_pick_done = False
        self._appendFeed(
            "Click a shared version on main in the Version tree "
            "(other branches coming later; dashed nodes must be shared first)."
        )
        self.onOpenHistoryGraph(pick_mode=True, parent=dialog)

    def _finishTaskAnchorPick(self, version_id: str) -> None:
        if not getattr(self, "_task_anchor_picking", False):
            return
        dialog = getattr(self, "_open_task_dialog", None)
        logic = getattr(self, "logic", None)
        graph_parent = (
            getattr(logic, "historyDialog", None) if logic is not None else None
        )
        vid = str(version_id or "").strip()
        lane = self._historyLaneForVersion(vid)
        if not self._isMainHistoryLane(lane):
            message = (
                "Task assignment can currently use only versions on main.\n\n"
                "Selecting a start on other branches (sub-branches, task lanes, …) "
                "will come in a later update.\n\n"
                "Please choose a shared version on main."
            )
            if dialog is not None:
                dialog.set_status(
                    "Choose a shared version on main (other branches coming later).",
                    error=True,
                )
            self._showTaskWarning(message, parent=graph_parent or dialog)
            return
        if self._versionIsUnshared(vid):
            message = "You have to share this version first."
            if dialog is not None:
                dialog.set_status(message, error=True)
            self._showTaskWarning(message, parent=graph_parent or dialog)
            return
        bundle = getattr(self, "_project_history_bundle", None) or {}
        sha = str((bundle.get("sha_by_id") or {}).get(vid) or "").strip().lower()
        label = self._versionDisplayTag(vid) if vid else ""
        if not sha or not label:
            message = "Could not use that version as a start."
            if dialog is not None:
                dialog.set_status(message, error=True)
            self._showTaskWarning(message, parent=graph_parent or dialog)
            return
        local_path = getattr(self, "_local_project_path", None) or ""
        if local_path and not sha_is_shared_on_remote(local_path, sha):
            message = "You have to share this version first."
            if dialog is not None:
                dialog.set_status(message, error=True)
            self._showTaskWarning(message, parent=graph_parent or dialog)
            return
        self._task_anchor_pick_done = True
        self._task_anchor_picking = False
        self._closeHistoryDialog()
        if dialog is not None:
            dialog.set_start_version(sha, label)
            dialog.set_status("Start version set to %s." % label)
        self._appendFeed("Start version set to %s." % label)

    def _cancelTaskAnchorPick(self) -> None:
        if not getattr(self, "_task_anchor_picking", False):
            return
        if getattr(self, "_task_anchor_pick_done", False):
            return
        self._task_anchor_picking = False
        dialog = getattr(self, "_open_task_dialog", None)
        self._appendFeed("Start version not chosen.")
        if dialog is not None:
            try:
                dialog.set_status("Start version not chosen.", error=True)
            except (AttributeError, RuntimeError, TypeError):
                pass

    def _onAssignTaskChosen(
        self,
        dialog,
        juniors,
        description: str,
        anchor_sha: str = "",
        anchor_label: str = "",
    ) -> None:
        names = [str(name or "").strip() for name in (juniors or []) if str(name or "").strip()]
        if not names:
            dialog.set_status("Select at least one junior.", error=True)
            return
        sha = str(anchor_sha or "").strip().lower()
        start = str(anchor_label or "").strip()
        if not sha or not start:
            dialog.set_status("Choose a start version on the Version tree first.", error=True)
            return
        local_path = getattr(self, "_local_project_path", None) or ""
        if not local_path or not self._projectDataIsLoaded():
            dialog.set_status("Open the project first.", error=True)
            return
        if not sha_is_shared_on_remote(local_path, sha):
            message = "You have to share this version first."
            dialog.set_status(message, error=True)
            self._showTaskWarning(message, parent=dialog)
            return
        # Same alignment gate as Share: remote extras / tip divergence block Assign.
        dialog.set_status("Checking alignment with the shared project…")
        try:
            dialog.assignButton.setEnabled(False)
            dialog.pickStartButton.setEnabled(False)
        except (AttributeError, RuntimeError, TypeError):
            pass
        self._openProgress("Tasks", "Checking the shared project…")
        try:
            local_freeze = copy.deepcopy(
                getattr(self, "_project_history_bundle", None)
            )
            ensure_can_share_with_shared(
                local_path,
                local_history=local_freeze,
                action="assign",
            )
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            try:
                dialog.assignButton.setEnabled(True)
                dialog.pickStartButton.setEnabled(True)
            except (AttributeError, RuntimeError, TypeError):
                pass
            dialog.set_status(str(error).split("\n")[0], error=True)
            self._showTaskWarning(str(error), parent=dialog)
            return
        self._closeProgress()
        try:
            dialog.assignButton.setEnabled(True)
            dialog.pickStartButton.setEnabled(True)
        except (AttributeError, RuntimeError, TypeError):
            pass
        branch_slug = self._promptTaskBranchName(
            parent=dialog,
            start_label=start,
            default_name=description,
        )
        if not branch_slug:
            dialog.set_status("Branch name required to assign the task.", error=True)
            return
        label = _task_juniors_label({"juniors": names})
        senior = self._githubLogin()
        try:
            message = build_project_message(
                senior,
                "assigned %s to this task from %s: %s"
                % (label, start, _task_excerpt(description)),
                kind="task",
            )
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            dialog.set_status(str(error).split("\n")[0], error=True)
            return
        task_id = str(message.get("id") or "")
        dialog.set_status("Creating task branch %s…" % branch_slug)
        try:
            dialog.assignButton.setEnabled(False)
            dialog.pickStartButton.setEnabled(False)
        except (AttributeError, RuntimeError, TypeError):
            pass
        self._openProgress("Tasks", "Creating task branch…")
        try:
            self._updateProgress("Publishing task branch %s…" % branch_slug)
            branch_slug = create_and_publish_task_branch(
                local_path, sha, branch_slug
            )
            self._updateProgress("Updating version history…")
            history = read_project_history(local_path)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            try:
                dialog.assignButton.setEnabled(True)
                dialog.pickStartButton.setEnabled(True)
            except (AttributeError, RuntimeError, TypeError):
                pass
            err = str(error).split("\n")[0]
            dialog.set_status(err, error=True)
            self._showTaskWarning(str(error), parent=dialog)
            return
        self._applyProjectHistoryBundle(history)
        self._closeProgress()
        self._updateCommitHistoryPanel()
        self._updateVersionActionButtons()
        message["task_op"] = "assign"
        message["juniors"] = names
        message["junior"] = names[0]
        message["senior"] = senior
        message["description"] = normalize_task_title(description)
        message["task_id"] = task_id
        message["anchor_sha"] = sha
        message["anchor_label"] = start
        message["branch_slug"] = branch_slug
        dialog.accept()
        self._enqueueTaskMessage(message)
        self._appendFeed(
            "Assigned %s to this task (start %s, branch %s)."
            % (label, start, branch_slug)
        )
        # Show the new lane start on the Version tree (e.g. my-task/start).
        qt.QTimer.singleShot(0, lambda: self.onOpenHistoryGraph(pick_mode=False))

    def _onUpdateTaskChosen(self, dialog, task: dict, juniors, description: str) -> None:
        names = [str(name or "").strip() for name in (juniors or []) if str(name or "").strip()]
        if not names:
            dialog.set_status("Keep at least one junior on the task.", error=True)
            return
        title = normalize_task_title(description)
        if not title:
            dialog.set_status("Write a short description first.", error=True)
            return
        if not self._connected:
            dialog.set_status("Connect with GitHub first.", error=True)
            return
        tid = str((task or {}).get("id") or "").strip()
        if not tid:
            dialog.set_status("Could not update this task.", error=True)
            return
        old_juniors = _task_junior_logins(task)
        old_desc = normalize_task_title((task or {}).get("description") or "")
        if (
            {n.lower() for n in names} == {n.lower() for n in old_juniors}
            and title == old_desc
        ):
            dialog.set_status("No changes to save.")
            return
        senior = str((task or {}).get("senior") or self._githubLogin() or "").strip()
        label = _task_juniors_label({"juniors": names})
        try:
            message = build_project_message(
                self._githubLogin(),
                "updated the task for %s: %s" % (label, _task_excerpt(title)),
                kind="task",
            )
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            dialog.set_status(str(error).split("\n")[0], error=True)
            return
        message["task_op"] = "update"
        message["task_id"] = tid
        message["juniors"] = names
        message["junior"] = names[0]
        message["senior"] = senior
        message["description"] = title
        # Keep start / branch on the stored task; update only juniors + description.
        for key in ("anchor_sha", "anchor_label", "branch_slug", "status"):
            if (task or {}).get(key):
                message[key] = task.get(key)
        self._enqueueTaskMessage(message)
        try:
            dialog.refresh_tasks(getattr(self, "_project_tasks", []) or [])
        except (AttributeError, RuntimeError, TypeError):
            pass
        dialog.set_status("Task updated for %s." % label)
        self._appendFeed("Updated the task for %s." % label)
        self._updateTaskButtonUi()
        self._updateVersionActionButtons()

    def _onCancelTaskChosen(self, dialog, task: dict) -> None:
        juniors = _task_junior_logins(task)
        label = _task_juniors_label(task)
        try:
            message = build_project_message(
                self._githubLogin(),
                "cancelled the task for %s." % label,
                kind="task",
            )
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            dialog.set_status(str(error).split("\n")[0], error=True)
            return
        message["task_op"] = "cancel"
        message["task_id"] = str((task or {}).get("id") or "")
        message["juniors"] = list(juniors)
        if juniors:
            message["junior"] = juniors[0]
        message["senior"] = str((task or {}).get("senior") or "")
        dialog.accept()
        self._enqueueTaskMessage(message)
        self._appendFeed("Cancelled the task for %s." % label)

    def _activeTaskForBranchSlug(self, lane: str):
        """Active task for this lane (exact task root or a nested sub-branch)."""
        lane_key = normalize_lane_path(lane) or str(lane or "").strip().lower()
        if not lane_key or self._isMainHistoryLane(lane_key):
            return None
        for task in getattr(self, "_project_tasks", []) or []:
            if str(task.get("status") or "") == "accepted":
                continue
            slug = normalize_lane_path((task or {}).get("branch_slug") or "").lower()
            if slug and (lane_key == slug or lane_key.startswith(slug + "/")):
                return task
        return None

    def _reviewPendingVersionIds(self) -> set:
        """Version ids with an open review request (🔵 on that exact node)."""
        known_ids = {
            str((spec or {}).get("id") or "").strip()
            for spec in (
                (getattr(self, "_project_history_bundle", None) or {}).get(
                    "version_specs"
                )
                or []
            )
            if str((spec or {}).get("id") or "").strip()
        }
        marked = set()
        for task in getattr(self, "_project_tasks", []) or []:
            if str(task.get("status") or "") != "submitted":
                continue
            submitted_vid = str(task.get("submitted_version_id") or "").strip()
            if submitted_vid:
                # Only paint 🔵 when that exact version is already on this computer.
                if submitted_vid in known_ids:
                    marked.add(submitted_vid)
                continue
            # Legacy tasks without a stored version: tip of the lane if present.
            slug = normalize_lane_path((task or {}).get("branch_slug") or "")
            tip_id = self._tipVersionIdForLane(slug) if slug else ""
            if tip_id and tip_id in known_ids:
                marked.add(tip_id)
        return marked

    def _taskRoleForLane(self, lane: str, *, network: bool = True):
        """Return submit/review role for a lane.

        ``network=False`` uses only local task fields (fast — for Version details
        dialog). ``network=True`` may query GitHub for open review PRs.
        """
        lane_key = normalize_lane_path(lane) or str(lane or "").strip().lower()
        if not lane_key or self._isMainHistoryLane(lane_key):
            return None
        me = (self._githubLogin() or "").strip().lower()
        if not me:
            return None
        current_slug = (self._currentNamedBranchSlug() or "").lower()
        own = None
        review = None
        full_name = self._currentProjectName()

        def _lane_under_task(candidate: str, task_root: str) -> bool:
            cand = str(candidate or "").strip().lower()
            root = str(task_root or "").strip().lower()
            if not cand or not root:
                return False
            return cand == root or cand.startswith(root + "/")

        for task in getattr(self, "_project_tasks", []) or []:
            if str(task.get("status") or "") == "accepted":
                continue
            juniors = _task_junior_logins(task)
            senior = str(task.get("senior") or "").strip()
            if not juniors:
                continue
            junior_keys = {name.lower() for name in juniors}
            task_slug = normalize_lane_path(task.get("branch_slug") or "").lower()
            status = str(task.get("status") or "").strip().lower()
            lane_matches = _lane_under_task(lane_key, task_slug) or (
                current_slug and _lane_under_task(lane_key, current_slug)
            )
            if me in junior_keys:
                # Already submitted: no second Request review (🔵 shows the state).
                if status == "submitted":
                    continue
                if lane_matches:
                    own = task
                continue
            if senior.lower() != me:
                continue
            if _lane_under_task(lane_key, task_slug) and status == "submitted":
                review = task
                continue
            if not network:
                continue
            try:
                req = find_open_review_request_for_branch(full_name, lane_key)
            except (GitHubAuthError, OSError, RuntimeError, ValueError):
                req = None
            author_key = str((req or {}).get("author") or "").strip().lower()
            if req and author_key in junior_keys:
                review = task
                continue
            for junior in juniors:
                try:
                    req2 = find_open_review_request(full_name, junior)
                except (GitHubAuthError, OSError, RuntimeError, ValueError):
                    req2 = None
                if not req2:
                    continue
                head = str(req2.get("branch") or "").strip()
                if head.startswith("cv-review/"):
                    head_slug = git_suffix_to_lane_path(head.split("/", 1)[-1]).lower()
                else:
                    head_slug = head.split("/")[-1].lower() if head else ""
                if head_slug and (
                    head_slug == lane_key or _lane_under_task(head_slug, task_slug)
                ):
                    review = task
                    break
        if own:
            return ("submit", own)
        if review:
            return ("review", review)
        return None

    def _openReviewForTask(self, task: dict, lane: str = "") -> dict | None:
        """Find an open review from any junior on this task (prefers the lane)."""
        lane_key = str(lane or "").strip()
        if lane_key and lane_key.lower() != "main":
            try:
                by_lane = find_open_review_request_for_branch(
                    self._currentProjectName(), lane_key
                )
            except (GitHubAuthError, OSError, RuntimeError, ValueError):
                by_lane = None
            if by_lane:
                author = str(by_lane.get("author") or "").strip().lower()
                if author in {name.lower() for name in _task_junior_logins(task)}:
                    return by_lane
        for junior in _task_junior_logins(task):
            request = self._openReviewForJunior(junior, lane=lane)
            if request:
                return request
        return None

    def _openReviewForJunior(self, junior: str, lane: str = "") -> dict | None:
        name = str(junior or "").strip()
        if not name:
            return None
        full_name = self._currentProjectName()
        lane_key = str(lane or "").strip()
        if lane_key and lane_key.lower() != "main":
            try:
                by_lane = find_open_review_request_for_branch(full_name, lane_key)
            except (GitHubAuthError, OSError, RuntimeError, ValueError):
                by_lane = None
            if by_lane:
                return by_lane
        for item in getattr(self, "_notifications", []) or []:
            if str(item.get("kind") or "") != "review":
                continue
            if str(item.get("full_name") or "").lower() != full_name.lower():
                continue
            author = str(item.get("author") or "").strip().lower()
            item_branch = str(item.get("branch") or "").strip().lower()
            if author == name.lower() and item_branch.startswith("cv-review/"):
                if not lane_key or item_branch.endswith("/" + lane_key.lower()):
                    return item
        try:
            return find_open_review_request(full_name, name)
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            return None

    def _laneHasAcceptedTask(self, lane: str) -> bool:
        """True when a task on this lane was already Accept'd (status accepted)."""
        lane_key = normalize_lane_path(lane) or str(lane or "").strip().lower()
        if not lane_key or self._isMainHistoryLane(lane_key):
            return False
        for task in getattr(self, "_project_tasks", []) or []:
            if str(task.get("status") or "").strip().lower() != "accepted":
                continue
            slug = normalize_lane_path((task or {}).get("branch_slug") or "")
            if slug and (
                lane_key.lower() == slug.lower()
                or lane_key.lower().startswith(slug.lower() + "/")
            ):
                return True
        return False

    def _reviewActionsForVersion(self, spec, history) -> dict:
        """Build Version-details actions from local state only (no GitHub round-trip)."""
        lane = str((spec or {}).get("branch") or "")
        version_id = str((spec or {}).get("id") or "").strip()
        # …/start = lane anchor only — details + Close, never review/merge/delete.
        if (spec or {}).get("lane_start"):
            task = self._activeTaskForBranchSlug(lane)
            if task is None:
                return {}
            status = str(task.get("status") or "").strip().lower()
            text = str(
                (task.get("submitted_description") if status == "submitted" else "")
                or task.get("description")
                or ""
            ).strip()
            if not text:
                return {}
            return {
                "task_text": text,
                "task_senior": str(task.get("senior") or "").strip(),
            }
        # Not shared (dashed): Delete only — never Merge / Request review / Accept.
        if not self._versionIsSharedOnTree(version_id):
            payload = {}
            task = self._activeTaskForBranchSlug(lane)
            if task is not None:
                status = str(task.get("status") or "").strip().lower()
                text = str(
                    (task.get("submitted_description") if status == "submitted" else "")
                    or task.get("description")
                    or ""
                ).strip()
                if text:
                    payload["task_text"] = text
                    payload["task_senior"] = str(task.get("senior") or "").strip()
            return self._withDeleteAction(payload, spec)
        # Depth ≥ 2: Merge onto parent (DIY-style) — not Request review / Accept.
        if is_nested_lane_path(lane):
            payload = {}
            task = self._activeTaskForBranchSlug(lane)
            if task is not None:
                status = str(task.get("status") or "").strip().lower()
                text = str(
                    (task.get("submitted_description") if status == "submitted" else "")
                    or task.get("description")
                    or ""
                ).strip()
                if text:
                    payload["task_text"] = text
                    payload["task_senior"] = str(task.get("senior") or "").strip()
            if (
                self._canOfferNestedMerge(lane)
                and self._isTipVersionOfLane(version_id, lane)
                and not self._laneAlreadyIntegrated(lane)
                and not self._nestedParentAlreadyMergedUp(lane)
            ):
                payload["merge"] = True
            return self._withDeleteAction(payload, spec)
        # Flat task lanes — never show bare "Merge" instead of Accept/Decline.
        task = self._activeTaskForBranchSlug(lane)
        if task is not None:
            actions = self._reviewActionsForTaskLane(
                task, lane, version_id=version_id
            )
            return self._withDeleteAction(actions, spec)
        # Senior: Merge only on the shared DIY tip, and only if not yet on main
        # (after Accept / Merge → details + Close only; older lane nodes → no Merge).
        if (
            self._canAssignTask()
            and self._isDiyMergeLane(lane)
            and self._versionIsSharedOnTree(version_id)
            and self._isTipVersionOfLane(version_id, lane)
            and not self._laneAlreadyIntegrated(lane)
        ):
            return self._withDeleteAction({"merge": True}, spec)
        # Local task fields only — PR lookup happens when Accept/Decline is clicked.
        role = self._taskRoleForLane(lane, network=False)
        if not role:
            return self._withDeleteAction({}, spec)
        kind, linked = role
        if kind == "review":
            text = str(
                linked.get("submitted_description") or linked.get("description") or ""
            ).strip()
        else:
            text = str(linked.get("description") or "").strip()
        payload = {
            "task_text": text,
            "task_senior": str(linked.get("senior") or "").strip(),
        }
        if kind == "submit":
            if (
                self._versionIsSharedOnTree(version_id)
                and self._isTipVersionOfLane(version_id, lane)
            ):
                payload["submit"] = True
            return self._withDeleteAction(payload, spec)
        submitted_vid = str(linked.get("submitted_version_id") or "").strip()
        if submitted_vid:
            if version_id == submitted_vid:
                payload["accept"] = True
                payload["decline"] = True
        elif self._isTipVersionOfLane(version_id, lane):
            payload["accept"] = True
            payload["decline"] = True
        return self._withDeleteAction(payload, spec)

    def _reviewActionsForTaskLane(
        self, task: dict, lane: str, version_id: str = ""
    ) -> dict:
        """Actions for a unified task branch (1 task = 1 lane). Local-only (fast)."""
        status = str((task or {}).get("status") or "").strip().lower()
        me = (self._githubLogin() or "").strip().lower()
        senior = str((task or {}).get("senior") or "").strip().lower()
        juniors = {name.lower() for name in _task_junior_logins(task)}
        vid = str(version_id or "").strip()
        text = str(
            (task.get("submitted_description") if status == "submitted" else "")
            or task.get("description")
            or ""
        ).strip()
        payload = {
            "task_text": text,
            "task_senior": str(task.get("senior") or "").strip(),
        }
        if status == "submitted":
            submitted_vid = str(task.get("submitted_version_id") or "").strip()
            # Accept/Decline only on the exact reviewed version (or tip if legacy).
            on_review_node = (
                (submitted_vid and vid == submitted_vid)
                or (
                    not submitted_vid
                    and self._isTipVersionOfLane(vid, lane)
                )
            )
            if (
                on_review_node
                and self._canAssignTask()
                and senior
                and senior == me
            ):
                payload["accept"] = True
                payload["decline"] = True
            return payload
        if me in juniors and status != "accepted":
            # Request review only on the shared tip — never on local dashed nodes.
            if self._versionIsSharedOnTree(vid) and self._isTipVersionOfLane(
                vid, lane
            ):
                payload["submit"] = True
        return payload

    def onVersionReviewAction(self, action: str, spec) -> None:
        lane = str((spec or {}).get("branch") or "")
        version_id = str((spec or {}).get("id") or "").strip()
        if (spec or {}).get("lane_start"):
            self._appendFeed(
                "Start versions have no review actions — only details.",
                error=True,
            )
            return
        if action == "delete":
            self._deleteLocalUnsharedVersion(spec)
            return
        task = self._activeTaskForBranchSlug(lane)
        role = self._taskRoleForLane(lane)
        if action == "merge":
            if not self._versionIsSharedOnTree(version_id):
                self._appendFeed(
                    "Share this version first — Merge is only for shared versions.",
                    error=True,
                )
                return
            if is_nested_lane_path(lane):
                if not self._canOfferNestedMerge(lane):
                    self._appendFeed(
                        "You can merge this sub-branch only if you own the task "
                        "or are a senior.",
                        error=True,
                    )
                    return
                if self._laneAlreadyIntegrated(lane):
                    parent = parent_lane_slug(lane) or "its parent"
                    self._appendFeed(
                        "This sub-branch is already on %s — nothing to Merge." % parent,
                        error=True,
                    )
                    return
                if self._nestedParentAlreadyMergedUp(lane):
                    parent = parent_lane_slug(lane) or "its parent"
                    self._appendFeed(
                        "Branch %s is already merged upward — nothing to Merge "
                        "into it from this sub-branch." % parent,
                        error=True,
                    )
                    return
                self._mergeNestedIntoParent(lane)
                return
            if task is not None:
                # Flat task lanes use Accept; Merge here still closes the task after merge.
                if not self._canAssignTask():
                    self._appendFeed("Only a senior can merge a task branch.", error=True)
                    return
                self._mergeOwnReviewLine(lane)
                return
            if not self._canAssignTask() or not self._isDiyMergeLane(lane):
                self._appendFeed("You can merge only a DIY branch (no task).", error=True)
                return
            if self._laneAlreadyIntegrated(lane):
                self._appendFeed(
                    "This branch is already on main — nothing to Merge.",
                    error=True,
                )
                return
            self._mergeOwnReviewLine(lane)
            return
        if action == "submit":
            if not self._versionIsSharedOnTree(version_id):
                self._showShareBranchBeforeReviewHint()
                return
            if task is not None:
                if str(task.get("status") or "") == "submitted":
                    self._appendFeed(
                        "A review is already requested for this task (🔵 on the Version tree).",
                        error=True,
                    )
                    return
                role = ("submit", task)
            if not role or role[0] != "submit":
                self._appendFeed("You can request a review only on your own branch.", error=True)
                return
            self._submitOwnReviewLine(lane, version_id=version_id)
            return
        if action not in ("accept", "decline"):
            return
        review_task = task if task is not None else (role[1] if role and role[0] == "review" else None)
        if review_task is None:
            self._appendFeed(
                "You can Accept / Decline only a task you assigned.",
                error=True,
            )
            return
        me = (self._githubLogin() or "").strip().lower()
        senior = str(review_task.get("senior") or "").strip().lower()
        if not self._canAssignTask() or (senior and senior != me):
            self._appendFeed(
                "You can Accept / Decline only a task you assigned.",
                error=True,
            )
            return
        slug = normalize_lane_path(lane) or str(lane or "").strip()
        if action == "accept":
            # Same engine as DIY Merge: Compare cubes → Apply closes PR + marks task.
            if not slug:
                self._appendFeed("Could not resolve this review branch.", error=True)
                return
            if not self._askAcceptChoice(slug, "main"):
                return
            self._startMergeCompare(source_lane=slug, target_lane="main")
            return
        try:
            request = self._openReviewForTask(review_task, lane=lane)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._appendFeed(str(error).split("\n")[0], error=True)
            return
        if not request:
            self._appendFeed("Nothing is waiting for review on this branch.", error=True)
            return
        junior = str(request.get("author") or "").strip() or "this junior"
        confirmed = slicer.util.confirmYesNoDisplay(
            "Decline %s's review request ?\n\n"
            "The task goes back to In progress (🟠)."
            % junior,
            windowTitle="Decline",
        )
        if not confirmed:
            return
        if self._declineReviewedShareRequest(request):
            self._markTaskDeclined(review_task)
        self._updateActiveVersionIndicators()
        self._updateTaskButtonUi()

    def _mergeOwnReviewLine(self, lane: str = "") -> None:
        """Senior/owner: open Compare and Merge to put a shared named branch onto main."""
        me = (self._githubLogin() or "").strip()
        if not me or not self._canAssignTask():
            self._appendFeed("Only a senior can merge their branch onto main.", error=True)
            return
        slug = normalize_lane_path(lane) or self._currentNamedBranchSlug()
        if not slug:
            self._appendFeed("Switch to your branch first.", error=True)
            return
        if is_nested_lane_path(slug):
            self._mergeNestedIntoParent(slug)
            return
        if self._laneAlreadyIntegrated(slug):
            self._appendFeed(
                "This branch is already on main — nothing to Merge.",
                error=True,
            )
            return
        if not self._askMergeChoice(slug, "main"):
            return
        self._startMergeCompare(source_lane=slug, target_lane="main")

    def _submitOwnReviewLine(self, lane: str = "", version_id: str = "") -> None:
        slug = normalize_lane_path(lane) or self._currentNamedBranchSlug()
        if not slug:
            self._showShareBranchBeforeReviewHint()
            return
        role = self._taskRoleForLane(slug)
        if not role or role[0] != "submit":
            self._appendFeed("You can request a review only on your own branch.", error=True)
            return
        task = role[1]
        description = str(task.get("description") or "").strip()
        # Pin 🔵 to the shared tip being reviewed (clicked node, else current tip).
        submitted_vid = str(version_id or "").strip() or self._tipVersionIdForLane(slug)
        if self._openReviewForJunior(self._githubLogin(), lane=slug):
            slicer.util.infoDisplay(
                "A review is already requested for this branch.",
                windowTitle="Review already requested",
            )
            return
        local_path = str(getattr(self, "_local_project_path", None) or "").strip()
        if not local_path or not os.path.isdir(os.path.join(local_path, ".git")):
            self._appendFeed("Open the project first.", error=True)
            return
        full_name = self._currentProjectName()
        self._openProgress("Request review", "Checking the shared project…")
        try:
            local_freeze = copy.deepcopy(
                getattr(self, "_project_history_bundle", None)
            )
            ensure_can_share_with_shared(
                local_path,
                local_history=local_freeze,
                action="request review",
            )
            self._updateProgress("Asking for a review…")
            outcome = submit_review_line(full_name, slug)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            detail = str(error).split("\n")[0].strip().lower()
            if "share" in detail and "branch" in detail:
                self._showShareBranchBeforeReviewHint()
            else:
                self._showGithubError(error, box=True)
            return
        self._closeProgress()
        if outcome == "updated":
            if str(task.get("status") or "") != "submitted":
                self._markTaskSubmitted(
                    task, description, version_id=submitted_vid
                )
            slicer.util.infoDisplay(
                "A review is already requested for this branch.",
                windowTitle="Review already requested",
            )
            return
        self._markTaskSubmitted(task, description, version_id=submitted_vid)
        tip_label = self._versionDisplayTag(submitted_vid) if submitted_vid else slug
        self._appendFeed(
            "Review requested for %s. This branch is not on main yet." % tip_label
        )

    def _markTaskSubmitted(
        self, task: dict, description: str, version_id: str = ""
    ) -> None:
        juniors = _task_junior_logins(task)
        excerpt = _task_excerpt(description)
        submitted_vid = str(version_id or "").strip()
        if not submitted_vid:
            slug = normalize_lane_path((task or {}).get("branch_slug") or "")
            submitted_vid = self._tipVersionIdForLane(slug) if slug else ""
        body = (
            "requested a review for this task: %s" % excerpt
            if excerpt
            else "requested a review for this task."
        )
        try:
            message = build_project_message(self._githubLogin(), body, kind="task")
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._appendFeed(str(error).split("\n")[0], error=True)
            return
        message["task_op"] = "submit"
        message["task_id"] = str((task or {}).get("id") or "")
        message["juniors"] = list(juniors)
        if juniors:
            message["junior"] = juniors[0]
        message["senior"] = str((task or {}).get("senior") or "")
        message["description"] = normalize_task_title(description)
        branch_slug = normalize_lane_path((task or {}).get("branch_slug") or "")
        if branch_slug:
            message["branch_slug"] = branch_slug
        if submitted_vid:
            message["submitted_version_id"] = submitted_vid
        self._enqueueTaskMessage(message)
        self._updateTaskButtonUi()
        self._updateActiveVersionIndicators()
        self._updateVersionActionButtons()

    def _markTaskDeclined(self, task: dict) -> None:
        """After Decline: clear submitted → In progress (🟠); junior can resubmit."""
        juniors = _task_junior_logins(task)
        description = str(
            (task or {}).get("submitted_description")
            or (task or {}).get("description")
            or ""
        ).strip()
        excerpt = _task_excerpt(description)
        body = (
            "declined the review; task is In progress again: %s" % excerpt
            if excerpt
            else "declined the review; task is In progress again."
        )
        try:
            message = build_project_message(self._githubLogin(), body, kind="task")
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._appendFeed(str(error).split("\n")[0], error=True)
            return
        message["task_op"] = "decline"
        message["task_id"] = str((task or {}).get("id") or "")
        message["juniors"] = list(juniors)
        if juniors:
            message["junior"] = juniors[0]
        message["senior"] = str((task or {}).get("senior") or "")
        message["description"] = normalize_task_title(description)
        branch_slug = normalize_lane_path((task or {}).get("branch_slug") or "")
        if branch_slug:
            message["branch_slug"] = branch_slug
        self._enqueueTaskMessage(message)
        self._updateTaskButtonUi()
        self._updateActiveVersionIndicators()
        self._updateVersionActionButtons()

    def _activeTasksAsJunior(self) -> list:
        me = (self._githubLogin() or "").strip().lower()
        if not me:
            return []
        found = []
        for task in getattr(self, "_project_tasks", []) or []:
            if str(task.get("status") or "") == "accepted":
                continue
            if me in {login.lower() for login in _task_junior_logins(task)}:
                found.append(task)
        return found

    def _hasActiveTaskAsJunior(self) -> bool:
        return bool(self._activeTasksAsJunior())

    def _writableTaskLaneSlugs(self):
        """None = no locks. Empty set = lock all writes. Else task root lane slugs.

        Nested Create lanes under a task (``task/sub``) stay writable via
        ``_juniorMayWriteLane`` (prefix match), not only exact root equality.
        """
        if not self._juniorWriteLockApplies():
            return None
        slugs = set()
        for task in self._activeTasksAsJunior():
            slug = normalize_lane_path((task or {}).get("branch_slug") or "")
            if slug:
                slugs.add(slug.lower())
        return slugs

    def _attachGitToCurrentTaskStart(self, local_path: str) -> bool:
        """True when Git was attached to the junior's existing task …/start lane.

        Used when the Version tree shows ``test/start`` (same SHA as main) but HEAD
        is still on main — Save must continue on ``cv-review/test``, not offer
        Create a branch.
        """
        version_id = str(getattr(self, "_currentVersionId", None) or "").strip()
        if not version_id or not local_path:
            return False
        bundle = getattr(self, "_project_history_bundle", None) or {}
        spec = None
        for item in bundle.get("version_specs") or []:
            if str((item or {}).get("id") or "").strip() == version_id:
                spec = item
                break
        if not spec or not spec.get("lane_start"):
            return False
        lane = normalize_lane_path(str(spec.get("branch") or "").strip())
        if not lane:
            return False
        if not self._juniorMayWriteLane(lane):
            return False
        sha = str((bundle.get("sha_by_id") or {}).get(version_id) or "").strip()
        if not sha:
            return False
        try:
            checkout_local_version(local_path, sha, lane)
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            return False
        return True

    def _positionTaskBadge(self) -> None:
        button = getattr(self, "messagesTaskButton", None)
        badge = getattr(self, "taskBadge", None)
        if button is None or badge is None or not _qt_widget_is_valid(button):
            return
        try:
            width = button.width
            if callable(width):
                width = width()
            badge.move(max(8, int(width) - 22), 8)
            badge.raise_()
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass

    def _taskButtonAccentStyle(self) -> str:
        accent = ACCENT_ICE or "#5b9fd4"
        on_accent = TEXT_ON_ICE or "#0f172a"
        return (
            "QPushButton {"
            " background-color: palette(button); color: palette(button-text);"
            " border: 2px solid %s; font-weight: 700;"
            " border-radius: 4px; padding: 6px 10px;"
            "}"
            "QPushButton:hover {"
            " background-color: %s; border-color: %s; color: %s;"
            "}"
            "QPushButton:pressed {"
            " background-color: %s; border-color: %s; color: %s;"
            "}"
            % (accent, accent, accent, on_accent, accent, accent, on_accent)
        )

    def _updateTaskButtonUi(self) -> None:
        button = getattr(self, "messagesTaskButton", None)
        badge = getattr(self, "taskBadge", None)
        if button is None:
            return
        if not self._hasWorkspaceSession():
            button.setText("Tasks")
            button.setStyleSheet(BTN_SECONDARY)
            button.setToolTip("Connect with GitHub first.")
            if badge is not None:
                badge.hide()
            return
        button.setStyleSheet(self._taskButtonAccentStyle())
        button.setText("Tasks")
        if not self._hasSelectedProject():
            button.setToolTip("Select a project first.")
            if badge is not None:
                badge.hide()
            return
        if not self._projectDataIsLoaded():
            button.setToolTip("Open the project first.")
            if badge is not None:
                badge.hide()
            return
        # Senior online can Assign; local mode / junior: browse tasks only.
        if self._canAssignTask():
            button.setToolTip("Tasks")
            if badge is not None:
                badge.hide()
            return
        if self._projectUsesLocalInfoOnly():
            # Same as People: local_mode overrides local_only tagging.
            if getattr(self, "_local_mode", False):
                tip = (
                    "Tasks (local mode) — Assign needs Connect with GitHub."
                    if self._hasSeniorProjectAccess()
                    else "Tasks (local mode) — view only."
                )
            elif self._isCurrentProjectLocalOnly():
                tip = (
                    "Tasks (not on GitHub) — Assign unavailable for this project."
                    if self._hasSeniorProjectAccess()
                    else "Tasks (not on GitHub) — view only."
                )
            elif self._hasSeniorProjectAccess():
                tip = "Tasks (local mode) — Assign needs Connect with GitHub."
            else:
                tip = "Tasks (local mode) — view only."
            button.setToolTip(tip)
            mine = self._activeTasksAsJunior()
            if badge is not None:
                if mine:
                    badge.setText(str(len(mine)))
                    badge.show()
                    badge.raise_()
                    self._positionTaskBadge()
                else:
                    badge.hide()
            return
        mine = self._activeTasksAsJunior()
        if not mine:
            button.setToolTip("No active task — wait for a senior to Assign you one.")
            if badge is not None:
                badge.hide()
            return
        if len(mine) == 1:
            task = mine[0]
            excerpt = _task_excerpt(
                task.get("submitted_description") or task.get("description") or ""
            )
            senior = str(task.get("senior") or "").strip()
            if excerpt and senior:
                tip = "%s (Assigned by %s)" % (excerpt, senior)
            elif excerpt:
                tip = excerpt
            elif senior:
                tip = "Assigned by %s" % senior
            else:
                tip = "You have an active task"
        else:
            tip = "You have %d active tasks — open Tasks to see them." % len(mine)
        button.setToolTip(tip)
        if badge is not None:
            badge.setText(str(len(mine)))
            badge.show()
            badge.raise_()
            self._positionTaskBadge()

