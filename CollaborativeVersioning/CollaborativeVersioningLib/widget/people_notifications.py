"""People dialog + notifications bell."""

from __future__ import annotations

class PeopleNotificationsMixin:
    def _rememberPeopleAccess(self, full_name: str, access: str | None = None) -> str:
        name = (full_name or "").strip()
        if not name:
            return PEOPLE_ACCESS_JUNIOR
        if access is None:
            if self._isCurrentProjectOwner() or self._repoOwnerMatchesLogin():
                access = PEOPLE_ACCESS_SENIOR
            elif self._projectUsesLocalInfoOnly():
                # Offline / (not shared): never hit the API; default junior until snapshot.
                access = PEOPLE_ACCESS_JUNIOR
            else:
                access = people_access_for(name, self._githubLogin())
        cache = getattr(self, "_people_access_cache", None)
        if cache is None:
            self._people_access_cache = {}
            cache = self._people_access_cache
        cache[name.lower()] = access
        return access

    def _canOpenPeople(self) -> bool:
        # Same gate as Share / Delete: live GitHub session (not local mode).
        return bool(
            self._connected
            and self._hasSelectedProject()
            and self._projectDataIsLoaded()
        )

    def _peopleDisabledReason(self) -> str:
        if not self._connected:
            return "Connect with GitHub first."
        if not self._hasSelectedProject():
            return "Select a project first."
        if not self._projectDataIsLoaded():
            return "Open the project first."
        return ""

    def onPeople(self) -> None:
        if not self._canOpenPeople():
            reason = self._peopleDisabledReason()
            if reason:
                self._showActionUnavailable(reason)
            return
        full_name = self._currentProjectName()
        self.peopleButton.setEnabled(False)
        # Local mode / (not shared): colleagues from Open snapshot (no API). Add stays off.
        if self._projectUsesLocalInfoOnly():
            people = list(getattr(self, "_local_project_people", None) or [])
            if not people and full_name and "/" in full_name:
                owner = full_name.split("/", 1)[0].strip()
                if owner:
                    people = [{"login": owner, "role": "owner"}]
            self._updateVersionActionButtons()
            qt.QTimer.singleShot(
                0,
                lambda n=full_name, p=people: self._showPeopleDialog(n, p, False),
            )
            return
        self._openProgress("People", "Reading who is on this project…")
        try:
            self._updateProgress("Reading who is on this project…")
            people = list_project_people(full_name)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._updateVersionActionButtons()
            self._showGithubError(error, box=True)
            return
        self._closeProgress()
        self._updateVersionActionButtons()
        can_add = self._isCurrentProjectOwner()
        qt.QTimer.singleShot(
            0,
            lambda n=full_name, p=people, a=can_add: self._showPeopleDialog(n, p, a),
        )

    def _showPeopleDialog(self, full_name: str, people, can_add: bool) -> None:
        current = list(people or [])
        # Presence comes from the Messages poll (same project-info document).
        self._maybeTouchPresence(force=False)
        while True:
            self._pending_people_action = None
            dialog = None
            try:
                local_view = self._projectUsesLocalInfoOnly()
                dialog = PeopleDialog(
                    slicer.util.mainWindow(),
                    current,
                    can_add=can_add,
                    # Snapshot-only projects: no live presence stamps.
                    presence=(
                        {}
                        if local_view
                        else (getattr(self, "_project_presence", {}) or {})
                    ),
                    me=self._githubLogin() or "",
                )
                if (
                    local_view
                    and not can_add
                    and getattr(dialog, "colleagueHint", None) is not None
                ):
                    # Prefer local-mode wording: enterLocalMode tags every repo
                    # local_only, so "not on GitHub" must not win that case.
                    if getattr(self, "_local_mode", False):
                        dialog.colleagueHint.setText(
                            "Local mode — viewing colleagues from this computer. "
                            "Add or remove requires Connect with GitHub."
                        )
                    elif self._isCurrentProjectLocalOnly():
                        dialog.colleagueHint.setText(
                            "This project is not on GitHub — "
                            "viewing colleagues from this computer. "
                            "Add or remove is unavailable."
                        )
                    else:
                        dialog.colleagueHint.setText(
                            "Local mode — viewing colleagues from this computer. "
                            "Add or remove requires Connect with GitHub."
                        )
                if can_add:
                    dialog.set_add_handler(
                        lambda dlg, name=full_name: self._queueAddColleague(name, dlg)
                    )
                    dialog.set_remove_handler(
                        lambda dlg, name=full_name: self._queueRemoveColleague(name, dlg)
                    )
                self._people_dialog_open = True
                try:
                    dialog.exec_()
                finally:
                    self._people_dialog_open = False
                    self._flushMessagesUiAfterModal()
            except (RuntimeError, TypeError, AttributeError, ValueError) as error:
                self._appendFeed(str(error).split("\n")[0], error=True)
                return
            action = self._pending_people_action
            self._pending_people_action = None
            if not action:
                return
            kind, payload = action
            if kind == "add":
                current = self._applyAddColleague(full_name, payload, current)
            else:
                current = self._applyRemoveColleague(full_name, payload, current)

    def _closePeopleDialog(self, dialog) -> None:
        try:
            dialog.hide_username_dropdown()
        except (RuntimeError, AttributeError):
            pass
        try:
            qt.QDialog.done(dialog, 1)
        except (TypeError, RuntimeError, AttributeError):
            try:
                dialog.close()
            except (TypeError, RuntimeError, AttributeError):
                pass

    def _queueAddColleague(self, full_name: str, dialog) -> None:
        username = dialog.username()
        if not username:
            dialog.set_status("Enter a GitHub username.", error=True)
            return
        for person in dialog.people():
            login = str(person.get("login") or "")
            if login.lower() != username.lower():
                continue
            role = person.get("role")
            if role == "pending":
                dialog.set_status("An invitation is already waiting for %s." % login, error=True)
            elif role == "owner":
                dialog.set_status("You are already the owner of this project.", error=True)
            else:
                dialog.set_status("%s is already on this project." % login, error=True)
            return
        self._pending_people_action = ("add", {
            "username": username,
            "access": dialog.selected_access(),
        })
        self._closePeopleDialog(dialog)

    def _queueRemoveColleague(self, full_name: str, dialog) -> None:
        person = dialog.selected_person()
        if not person:
            dialog.set_status("Select a colleague first.", error=True)
            return
        login = str(person.get("login") or "").strip()
        role = person.get("role")
        if role == "owner":
            dialog.set_status("You cannot remove the owner.", error=True)
            return
        if role == "pending":
            question = "Cancel the invitation for %s?" % login
        else:
            question = (
                "Remove %s from this project?\n\n"
                "They will no longer see it after they Connect."
                % login
            )
        confirmed = slicer.util.confirmYesNoDisplay(question, windowTitle="People")
        if not confirmed:
            return
        self._pending_people_action = ("remove", dict(person))
        self._closePeopleDialog(dialog)

    def _applyAddColleague(self, full_name: str, payload, current):
        if isinstance(payload, dict):
            username = str(payload.get("username") or "").strip()
            access = str(payload.get("access") or PEOPLE_ACCESS_JUNIOR)
        else:
            username = str(payload or "").strip()
            access = PEOPLE_ACCESS_JUNIOR
        if access == PEOPLE_ACCESS_SENIOR:
            access_label = "Senior"
        else:
            access_label = "Junior"
        self._openProgress("People", "Adding colleague…")
        try:
            self._updateProgress("Adding colleague…")
            outcome = invite_project_colleague(full_name, username, access)
            self._updateProgress("Updating the people list…")
            people = list_project_people(full_name)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._showGithubError(error, box=True)
            return current
        if outcome == "already":
            message = "%s is already on this project." % username
        else:
            message = (
                "Invitation sent to %s (%s). They can join from 3D Slicer after they Connect."
                % (username, access_label)
            )
            me = self._githubLogin() or "Someone"
            self._updateProgress("Recording activity…")
            self._recordActivity(
                full_name,
                "people_add",
                "%s invited %s (%s)." % (me, username, access_label),
            )
        self._closeProgress()
        self._appendFeed(message)
        return people

    def _applyRemoveColleague(self, full_name: str, person: dict, current):
        login = str(person.get("login") or "").strip()
        role = person.get("role")
        if role == "pending":
            progress_label = "Cancelling invitation…"
        else:
            progress_label = "Removing colleague…"
        self._openProgress("People", progress_label)
        try:
            self._updateProgress(progress_label)
            if role == "pending":
                cancel_project_invitation(full_name, person.get("invitation_id"))
            else:
                remove_project_colleague(full_name, login)
            forget_people_access(full_name, login)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._showGithubError(error, box=True)
            return current
        login_key = login.lower()
        people = [
            item
            for item in (current or [])
            if str(item.get("login") or "").strip().lower() != login_key
            or item.get("role") == "owner"
        ]
        me = self._githubLogin() or "Someone"
        if role == "pending":
            message = "Cancelled the invitation for %s." % login
            activity_text = "%s cancelled the invitation for %s." % (me, login)
        else:
            message = "Removed %s from the project." % login
            activity_text = "%s removed %s from the project." % (me, login)
        self._updateProgress("Recording activity…")
        self._recordActivity(full_name, "people_remove", activity_text)
        self._closeProgress()
        self._appendFeed(message)
        return people

    def _startNotificationsPolling(self) -> None:
        self._stopNotificationsPolling()
        parent = getattr(self, "notificationsBell", None)
        if parent is None or not _qt_widget_is_valid(parent):
            parent = slicer.util.mainWindow()
        timer = qt.QTimer(parent)
        timer.setInterval(_NOTIFICATIONS_POLL_MS)
        timer.connect("timeout()", self._onNotificationsPoll)
        self._notificationsTimer = timer
        timer.start()
        self._runNotificationChecks(announce=False)

    def _stopNotificationsPolling(self) -> None:
        timer = getattr(self, "_notificationsTimer", None)
        self._notificationsTimer = None
        if timer is not None:
            try:
                timer.stop()
                timer.deleteLater()
            except (RuntimeError, ValueError):
                pass
        self._stopNotificationsFetch()

    def _stopNotificationsFetch(self) -> None:
        process = getattr(self, "_notificationsProcess", None)
        self._notificationsProcess = None
        self._notificationFetchQueue = []
        self._notificationFetchResults = []
        self._notificationFetchKind = ""
        self._notificationFetchProject = ""
        self._refreshing_notifications = False
        if process is None:
            return
        try:
            if int(process.state()) != 0:
                process.kill()
            process.deleteLater()
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass

    def _onNotificationsPoll(self) -> None:
        self._runNotificationChecks(announce=True)

    def _runNotificationChecks(self, announce: bool = False) -> None:
        process = getattr(self, "_notificationsProcess", None)
        if process is not None:
            try:
                if int(process.state()) != 0:
                    return
            except (AttributeError, RuntimeError, TypeError, ValueError):
                return
        if not self._connected:
            self._clearNotificationsDisplay()
            return
        progress = getattr(self, "_progressDialog", None)
        if progress is not None and _qt_widget_is_valid(progress):
            return
        if getattr(self, "_offering_invitations", False):
            return
        if getattr(self, "_people_dialog_open", False):
            return
        if getattr(self, "_notifications_popup_open", False):
            return
        # Invites only (global). Project activity comes from the Messages poll.
        queue = [{"kind": "invite", "args": incoming_invitations_fetch_args(), "full_name": ""}]
        self._notificationFetchQueue = queue
        self._notificationFetchResults = []
        self._notificationFetchAnnounce = bool(announce)
        self._refreshing_notifications = True
        self._startNextNotificationFetch()

    def _startNextNotificationFetch(self) -> None:
        queue = getattr(self, "_notificationFetchQueue", None) or []
        if not queue:
            incoming = list(getattr(self, "_notificationFetchResults", []) or [])
            announce = bool(getattr(self, "_notificationFetchAnnounce", False))
            self._notificationsProcess = None
            self._notificationFetchKind = ""
            self._notificationFetchProject = ""
            self._refreshing_notifications = False
            self._applyNotificationRequests(incoming, announce=announce)
            return
        job = queue.pop(0)
        self._notificationFetchQueue = queue
        self._notificationFetchKind = job.get("kind") or ""
        self._notificationFetchProject = job.get("full_name") or ""
        gh = find_gh()
        if not gh:
            self._startNextNotificationFetch()
            return
        parent = getattr(self, "notificationsBell", None)
        if parent is None or not _qt_widget_is_valid(parent):
            parent = slicer.util.mainWindow()
        fetch = qt.QProcess(parent)
        try:
            env = qt.QProcessEnvironment.systemEnvironment()
            env.insert("GH_PAGER", "")
            env.insert("GIT_PAGER", "")
            env.insert("GH_PROMPT_DISABLED", "1")
            env.insert("GIT_TERMINAL_PROMPT", "0")
            fetch.setProcessEnvironment(env)
        except (AttributeError, TypeError, RuntimeError):
            pass
        fetch.connect("finished(int)", self._onNotificationFetchFinished)
        self._notificationsProcess = fetch
        fetch.start(gh, job.get("args") or [])

    def _onNotificationFetchFinished(self, _code=0) -> None:
        process = getattr(self, "_notificationsProcess", None)
        kind = getattr(self, "_notificationFetchKind", "")
        self._notificationsProcess = None
        self._notificationFetchKind = ""
        self._notificationFetchProject = ""
        if not getattr(self, "_refreshing_notifications", False):
            if process is not None:
                try:
                    process.deleteLater()
                except (RuntimeError, ValueError):
                    pass
            return
        if process is None:
            self._startNextNotificationFetch()
            return
        stdout = self._qprocess_text(process)
        stderr = self._qprocess_text(process, standard_error=True)
        try:
            code = int(process.exitCode())
        except (AttributeError, RuntimeError, TypeError, ValueError):
            code = 1
        try:
            process.deleteLater()
        except (RuntimeError, ValueError):
            pass
        items = []
        try:
            if kind == "invite":
                items = parse_incoming_invitations_output(stdout, stderr, code)
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            items = []
        results = getattr(self, "_notificationFetchResults", None)
        if results is None:
            results = []
            self._notificationFetchResults = results
        results.extend(items or [])
        self._startNextNotificationFetch()

    def _notificationKey(self, item: dict) -> str:
        kind = item.get("kind") or ""
        if kind == "invite":
            return "invite#%s" % item.get("id")
        return "activity#%s#%s" % (item.get("full_name") or "", item.get("id") or "")

    def _rebuildNotificationsDisplay(self) -> None:
        invites = list(getattr(self, "_notification_invites", []) or [])
        activity = list(getattr(self, "_notification_activity", []) or [])
        self._notifications = invites + activity
        self._updateNotificationsBadge()

    def _applyNotificationRequests(self, requests: list, announce: bool = False) -> None:
        """Apply invitation-only poll results; keep project activity from Messages."""
        invites = [
            item
            for item in (requests or [])
            if str(item.get("kind") or "") == "invite"
        ]
        previous_keys = {
            self._notificationKey(item)
            for item in getattr(self, "_notification_invites", []) or []
        }
        if announce:
            for item in invites:
                key = self._notificationKey(item)
                if key in previous_keys:
                    continue
                if not self._isNotificationUnread(item):
                    continue
                self._appendFeed(
                    "You were invited to %s." % (item.get("full_name") or "a project")
                )
        self._notification_invites = invites
        self._rebuildNotificationsDisplay()

    def _clearNotificationsDisplay(self) -> None:
        self._notifications = []
        self._notification_invites = []
        self._notification_activity = []
        self._invite_read_ids = set()
        self._reads_by_project = {}
        self._updateNotificationsBadge()

    def _notificationsEmptyText(self) -> str:
        if not self._connected:
            return "Connect with GitHub to see notifications."
        return "No new notifications."

    def _isNotificationUnread(self, item: dict) -> bool:
        kind = str((item or {}).get("kind") or "")
        key = self._notificationKey(item or {})
        if kind == "invite":
            return bool(key) and key not in getattr(self, "_invite_read_ids", set())
        entry = self._projectReadEntry((item or {}).get("full_name") or "")
        aid = str((item or {}).get("id") or "").strip()
        ids = entry.get("activity_ids") or []
        if aid and isinstance(ids, list) and aid in ids:
            return False
        stamp = str((item or {}).get("at") or "")
        cursor = str(entry.get("activity_at") or "")
        if cursor and stamp and stamp <= cursor:
            return False
        return True

    def _unreadNotificationKeys(self) -> set:
        unread = set()
        for item in getattr(self, "_notifications", []) or []:
            key = self._notificationKey(item)
            if key and self._isNotificationUnread(item):
                unread.add(key)
        return unread

    def _unreadNotificationCount(self) -> int:
        return len(self._unreadNotificationKeys())

    def _isNotificationLaggingVersions(self, item: dict) -> bool:
        if not self._isVersionsSyncRelevant(item):
            return False
        stamp = str((item or {}).get("at") or "").strip()
        if not stamp:
            return False
        cursor = self._versionsSyncCursor((item or {}).get("full_name") or "")
        return (not cursor) or stamp > cursor

    def _laggingVersionNotificationKeys(self) -> set:
        lagging = set()
        for item in getattr(self, "_notifications", []) or []:
            if not self._isNotificationLaggingVersions(item):
                continue
            key = self._notificationKey(item)
            if key:
                lagging.add(key)
        return lagging

    def _markNotificationRead(self, item: dict) -> None:
        kind = str((item or {}).get("kind") or "")
        key = self._notificationKey(item or {})
        if kind == "invite":
            if key:
                invite_ids = getattr(self, "_invite_read_ids", set())
                invite_ids.add(key)
                self._invite_read_ids = invite_ids
            self._updateNotificationsBadge()
            return
        project = str((item or {}).get("full_name") or "").strip()
        aid = str((item or {}).get("id") or "").strip()
        if project and aid:
            self._persistReadCursor(project, activity_ids=[aid])
        self._updateNotificationsBadge()

    def _markAllNotificationsRead(self) -> None:
        newest_by_project = {}
        ids_by_project = {}
        invite_ids = getattr(self, "_invite_read_ids", set())
        for item in getattr(self, "_notifications", []) or []:
            if str(item.get("kind") or "") == "invite":
                key = self._notificationKey(item)
                if key:
                    invite_ids.add(key)
                continue
            project = str(item.get("full_name") or "").strip()
            stamp = str(item.get("at") or "").strip()
            aid = str(item.get("id") or "").strip()
            if not project:
                continue
            if stamp and stamp > str(newest_by_project.get(project) or ""):
                newest_by_project[project] = stamp
            if aid:
                ids_by_project.setdefault(project, []).append(aid)
        self._invite_read_ids = invite_ids
        projects = set(newest_by_project) | set(ids_by_project)
        for project in projects:
            self._persistReadCursor(
                project,
                activity_at=newest_by_project.get(project) or "",
                activity_ids=ids_by_project.get(project) or [],
            )
        self._updateNotificationsBadge()

    def _updateNotificationsBadge(self) -> None:
        badge = getattr(self, "notificationsBadge", None)
        behind_badge = getattr(self, "notificationsBehindBadge", None)
        bell = getattr(self, "notificationsBell", None)
        count = self._unreadNotificationCount()
        behind = bool(
            self._projectDataIsLoaded()
            and not self._projectUsesLocalInfoOnly()
            and (
                self._projectVersionsBehind() or self._planMergeComparePending()
            )
        )
        if badge is not None:
            if count <= 0:
                badge.hide()
            else:
                badge.setText("9+" if count > 9 else str(count))
                badge.show()
                badge.raise_()
        if behind_badge is not None:
            if behind:
                behind_badge.show()
                behind_badge.raise_()
            else:
                behind_badge.hide()
        if bell is not None:
            tips = []
            if count == 1:
                tips.append("1 notification")
            elif count > 1:
                tips.append("%d notifications" % count)
            if behind:
                tips.append("Local project is not aligned with the remote copy")
            bell.setToolTip(" · ".join(tips) if tips else "Notifications")

    def _setNotificationsEnabled(self, enabled: bool) -> None:
        bell = getattr(self, "notificationsBell", None)
        if bell is not None:
            bell.setEnabled(bool(enabled))
        if not enabled:
            self._updateNotificationsBadge()

    def _onNotificationsBellClicked(self) -> None:
        try:
            self._showNotificationsPopup()
        except Exception as error:
            logging.exception("Notifications popup failed")
            self._appendFeed(str(error).split("\n")[0], error=True)

    def _showNotificationsPopup(self) -> None:
        items = []
        for item in getattr(self, "_notifications", []) or []:
            row = dict(item)
            row["_key"] = self._notificationKey(item)
            items.append(row)
        project_open = bool(
            self._hasSelectedProject()
            and (getattr(self, "_local_project_path", None) or "")
            and getattr(self, "_server_pulled", False)
        )
        # (not shared) / offline snapshot: no "aligned with shared" — there is no remote.
        sync_eligible = bool(project_open and not self._projectUsesLocalInfoOnly())
        behind = bool(sync_eligible and self._projectVersionsBehind())
        plan_merge_pending = bool(sync_eligible and self._planMergeComparePending())
        show_compare = bool(behind or plan_merge_pending)
        if sync_eligible and plan_merge_pending:
            sync_status = (
                "⚠  Compare and merge still pending for: %s."
                % ", ".join(getattr(self, "_pending_plan_merge_lanes", None) or [])
            )
        elif sync_eligible and behind:
            sync_status = "⚠  Local project is not aligned with the remote copy."
        elif sync_eligible:
            sync_status = "✅  Local project is aligned with the shared project."
        else:
            sync_status = ""
        dialog = NotificationsDialog(
            slicer.util.mainWindow(),
            items=items,
            empty_text=self._notificationsEmptyText(),
            unread_keys=self._unreadNotificationKeys(),
            lagging_keys=self._laggingVersionNotificationKeys() if sync_eligible else set(),
            sync_status_text=sync_status,
            show_sync_button=bool(sync_eligible and show_compare),
        )
        self._notifications_popup_open = True
        try:
            result = dialog.exec_()
        finally:
            self._notifications_popup_open = False
            self._flushMessagesUiAfterModal()
        if getattr(dialog, "compare_requested", False) or getattr(
            dialog, "sync_requested", False
        ):
            self._openCompareWithShared()
            return
        if getattr(dialog, "mark_all", False):
            self._markAllNotificationsRead()
            return
        chosen = getattr(dialog, "chosen", None)
        if not chosen or result != qt.QDialog.Accepted:
            return
        self._markNotificationRead(chosen)
        self._openNotificationDetail(chosen)

    def _openNotificationDetail(self, item: dict) -> None:
        detail = NotificationDetailDialog(
            slicer.util.mainWindow(),
            item,
            guidance=self._notificationGuidance(item),
        )
        detail.exec_()
        if str((item or {}).get("kind") or "") != "invite":
            return
        choice = str(getattr(detail, "choice", "") or "")
        if choice == "join":
            self._offering_invitations = True
            try:
                self._joinIncomingInvitation(item)
            finally:
                self._offering_invitations = False
                if self._connected:
                    self._runNotificationChecks(announce=False)
        elif choice == "decline":
            self._offering_invitations = True
            try:
                self._declineIncomingInvitation(item)
            finally:
                self._offering_invitations = False
                if self._connected:
                    self._runNotificationChecks(announce=False)

    def _notificationGuidance(self, item: dict) -> str:
        """Extra help under the notif body (role-specific for review requests)."""
        if str((item or {}).get("kind") or "") != "activity":
            return ""
        if str((item or {}).get("activity_kind") or "").strip().lower() != "submit":
            return ""
        branch = self._branchSlugFromSubmitNotification(item)
        branch_bit = (" on branch %s" % branch) if branch else ""
        if self._canAssignTask():
            return (
                "Open the Version tree, find the node marked 🔵 (awaiting review)%s, "
                "double-click it, then Accept and Merge or Decline."
                % branch_bit
            )
        return (
            "A teammate already requested a review%s. "
            "Wait for a senior — no need to request again. "
            "The Version tree shows 🔵 on that branch."
            % branch_bit
        )

    def _branchSlugFromSubmitNotification(self, item: dict) -> str:
        text = str((item or {}).get("text") or "")
        found = re.search(
            r"\bbranch\s+([A-Za-z0-9._+/-]+)", text, flags=re.IGNORECASE
        )
        if found:
            return normalize_lane_path(found.group(1)) or found.group(1)
        for task in getattr(self, "_project_tasks", []) or []:
            if str(task.get("status") or "") != "submitted":
                continue
            slug = normalize_lane_path(task.get("branch_slug") or "")
            if slug:
                return slug
        return ""

