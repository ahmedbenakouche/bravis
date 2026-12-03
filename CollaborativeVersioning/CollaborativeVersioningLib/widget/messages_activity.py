"""Messages, activity feed, presence."""

from __future__ import annotations

class MessagesActivityMixin:
    def _buildMessagesSection(self) -> None:
        self.messagesTaskButton = qt.QPushButton("Tasks")
        self.messagesTaskButton.setStyleSheet(BTN_SECONDARY)
        self.messagesTaskButton.setMinimumHeight(32)
        self.messagesTaskButton.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
        self.messagesTaskButton.setEnabled(False)
        self.messagesTaskButton.setToolTip("Connect with GitHub first.")
        self.layout.addWidget(self.messagesTaskButton)
        self.taskBadge = qt.QLabel(self.messagesTaskButton)
        self.taskBadge.setAlignment(qt.Qt.AlignCenter)
        self.taskBadge.setFixedSize(16, 16)
        self.taskBadge.setStyleSheet(NOTIFICATIONS_BADGE_STYLE)
        try:
            self.taskBadge.setAttribute(qt.Qt.WA_TransparentForMouseEvents, True)
        except (AttributeError, TypeError, RuntimeError):
            pass
        self.taskBadge.hide()

        messagesButton = qt.QPushButton("Messages")
        messagesButton.setCheckable(True)
        messagesButton.setChecked(False)
        messagesButton.setAutoDefault(False)
        messagesButton.setDefault(False)
        try:
            messagesButton.setFocusPolicy(qt.Qt.NoFocus)
        except (AttributeError, TypeError, RuntimeError):
            pass
        messagesButton.setStyleSheet(MESSAGES_HEADER_STYLE)
        messagesButton.setMinimumHeight(32)
        messagesButton.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
        messagesButton.setToolTip("Messages")
        self.messagesButton = messagesButton
        self.layout.addWidget(messagesButton)

        self.messagesBadge = qt.QLabel(messagesButton)
        self.messagesBadge.setAlignment(qt.Qt.AlignCenter)
        self.messagesBadge.setFixedSize(16, 16)
        self.messagesBadge.setStyleSheet(NOTIFICATIONS_BADGE_STYLE)
        try:
            self.messagesBadge.setAttribute(qt.Qt.WA_TransparentForMouseEvents, True)
        except (AttributeError, TypeError, RuntimeError):
            pass
        self.messagesBadge.hide()

        messagesBody = qt.QWidget()
        self.messagesBody = messagesBody
        messagesLayout = qt.QVBoxLayout(messagesBody)
        messagesLayout.setSpacing(6)
        messagesLayout.setContentsMargins(0, 6, 0, 0)

        self.messagesPresenceLabel = qt.QLabel("")
        self.messagesPresenceLabel.setWordWrap(True)
        self.messagesPresenceLabel.setStyleSheet(DIALOG_HINT_STYLE)
        self.messagesPresenceLabel.setVisible(False)

        self.messagesView = qt.QTextEdit()
        self.messagesView.setReadOnly(True)
        self.messagesView.setStyleSheet(MESSAGES_VIEW_STYLE)
        self.messagesView.setMinimumHeight(120)
        self.messagesView.setMaximumHeight(200)
        try:
            self.messagesView.setAcceptRichText(True)
        except (AttributeError, TypeError, RuntimeError):
            pass

        compose = qt.QWidget()
        composeLayout = qt.QHBoxLayout(compose)
        composeLayout.setContentsMargins(0, 0, 0, 0)
        composeLayout.setSpacing(6)
        self.messagesInput = qt.QLineEdit()
        self.messagesInput.setStyleSheet(FIELD_STYLE)
        self.messagesInput.setPlaceholderText("Write a message")
        self.messagesSend = qt.QPushButton("Send")
        self.messagesSend.setStyleSheet(BTN_SECONDARY)
        self.messagesSend.setMinimumHeight(32)
        composeLayout.addWidget(self.messagesInput, 1)
        composeLayout.addWidget(self.messagesSend, 0)

        messagesLayout.addWidget(self.messagesPresenceLabel)
        messagesLayout.addWidget(self.messagesView)
        messagesLayout.addWidget(compose)
        messagesBody.hide()
        self.layout.addWidget(messagesBody)

        self._renderMessagesView()
        self._setMessagesComposerEnabled(False)
        self._updateTaskButtonUi()
        messagesButton.connect("toggled(bool)", self._onMessagesToggled)
        qt.QTimer.singleShot(0, self._positionMessagesBadge)
        qt.QTimer.singleShot(0, self._positionTaskBadge)

    def _setMessagesSectionEnabled(self, enabled: bool) -> None:
        button = getattr(self, "messagesButton", None)
        if button is not None:
            button.setEnabled(bool(enabled))
        task_button = getattr(self, "messagesTaskButton", None)
        if task_button is not None:
            # Same as other action buttons: clickable when connected, even with no project.
            task_button.setEnabled(bool(enabled))
        if not enabled:
            self._setMessagesComposerEnabled(False)
        self._updateTaskButtonUi()

    def _setMessagesComposerEnabled(self, enabled: bool) -> None:
        can_write = bool(
            enabled
            and self._connected
            and self._projectDataIsLoaded()
            and not self._projectUsesLocalInfoOnly()
        )
        for name in ("messagesInput", "messagesSend"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setEnabled(can_write)
        self._updateTaskButtonUi()

    def _syncNotificationActivityFromProject(self, announce: bool = False) -> None:
        """Fill the bell with activity for the selected project (from Messages poll)."""
        # Local mode / (not shared): no project activity in the bell.
        if self._projectUsesLocalInfoOnly():
            self._notification_activity = []
            self._rebuildNotificationsDisplay()
            return
        project = self._currentProjectName() if self._hasSelectedProject() else ""
        me = (self._githubLogin() or "").lower()
        items = []
        if project:
            for event in getattr(self, "_project_activity", []) or []:
                author = str((event or {}).get("author") or "").strip()
                if author.lower() == me:
                    continue
                items.append(
                    {
                        "kind": "activity",
                        "activity_kind": str((event or {}).get("kind") or ""),
                        "id": str((event or {}).get("id") or ""),
                        "author": author,
                        "text": str((event or {}).get("text") or ""),
                        "at": str((event or {}).get("at") or ""),
                        "full_name": project,
                        "when": self._formatMessageTime((event or {}).get("at") or ""),
                    }
                )
        items.sort(key=lambda item: str(item.get("at") or ""), reverse=True)
        items = items[:40]
        previous_keys = {
            self._notificationKey(item)
            for item in getattr(self, "_notification_activity", []) or []
        }
        saw_task_cache_refresh = False
        if announce:
            for item in items:
                key = self._notificationKey(item)
                if key in previous_keys:
                    continue
                if not self._isNotificationUnread(item):
                    continue
                text = str(item.get("text") or "").strip()
                if text:
                    self._appendFeed(text)
                kind = str(item.get("activity_kind") or "").strip().lower()
                # Keep offline project-info cache aligned with remote task changes.
                if kind in (
                    "assign",
                    "update",
                    "submit",
                    "accept",
                    "decline",
                    "cancel",
                ):
                    saw_task_cache_refresh = True
        self._notification_activity = items
        self._rebuildNotificationsDisplay()
        if saw_task_cache_refresh:
            self._scheduleLocalProjectInfoFetch()
        if getattr(self, "_pending_versions_behind_hint", False):
            self._pending_versions_behind_hint = False
            if self._projectVersionsBehind():
                slicer.util.infoDisplay(
                    "Your local project is not aligned with the remote copy.\n\n"
                    "Open Notifications → Compare with shared to review differences "
                    "before updating.",
                    windowTitle="Local project",
                )

    def _projectReadEntry(self, full_name: str) -> dict:
        project = str(full_name or "").strip()
        if not project:
            return {}
        return dict((getattr(self, "_reads_by_project", {}) or {}).get(project) or {})

    def _bumpLocalReadCursor(
        self,
        full_name: str,
        activity_at: str = "",
        messages_at: str = "",
        versions_at: str = "",
        activity_ids=None,
    ) -> None:
        project = str(full_name or "").strip()
        if not project:
            return
        by_project = getattr(self, "_reads_by_project", None)
        if not isinstance(by_project, dict):
            by_project = {}
            self._reads_by_project = by_project
        entry = dict(by_project.get(project) or {})
        activity_stamp = str(activity_at or "").strip()
        messages_stamp = str(messages_at or "").strip()
        versions_stamp = str(versions_at or "").strip()
        if activity_stamp and activity_stamp > str(entry.get("activity_at") or ""):
            entry["activity_at"] = activity_stamp
        if messages_stamp and messages_stamp > str(entry.get("messages_at") or ""):
            entry["messages_at"] = messages_stamp
        if versions_stamp and versions_stamp > str(entry.get("versions_at") or ""):
            entry["versions_at"] = versions_stamp
        ids = list(entry.get("activity_ids") or []) if isinstance(entry.get("activity_ids"), list) else []
        seen = set(ids)
        for aid in activity_ids or []:
            text = str(aid or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            ids.append(text)
        if ids:
            entry["activity_ids"] = ids[-200:]
        by_project[project] = entry
        current = self._currentProjectName() if self._hasSelectedProject() else ""
        if project == current:
            self._project_reads = dict(entry)

    def _persistReadCursor(
        self,
        full_name: str,
        activity_at: str = "",
        messages_at: str = "",
        versions_at: str = "",
        activity_ids=None,
    ) -> None:
        # Update local cursor immediately; push to GitHub async (same path as chat).
        self._bumpLocalReadCursor(
            full_name,
            activity_at=activity_at,
            messages_at=messages_at,
            versions_at=versions_at,
            activity_ids=activity_ids,
        )
        self._enqueueReadCursor(
            full_name,
            activity_at=activity_at,
            messages_at=messages_at,
            versions_at=versions_at,
            activity_ids=activity_ids,
        )

    def _enqueueReadCursor(
        self,
        full_name: str,
        activity_at: str = "",
        messages_at: str = "",
        versions_at: str = "",
        activity_ids=None,
    ) -> None:
        project = str(full_name or "").strip()
        activity_stamp = str(activity_at or "").strip()
        messages_stamp = str(messages_at or "").strip()
        versions_stamp = str(versions_at or "").strip()
        ids = [str(aid).strip() for aid in (activity_ids or []) if str(aid).strip()]
        if not project or (
            not activity_stamp and not messages_stamp and not versions_stamp and not ids
        ):
            return

        def _bump_payload(payload: dict) -> None:
            if activity_stamp and activity_stamp > str(payload.get("activity_at") or ""):
                payload["activity_at"] = activity_stamp
            if messages_stamp and messages_stamp > str(payload.get("messages_at") or ""):
                payload["messages_at"] = messages_stamp
            if versions_stamp and versions_stamp > str(payload.get("versions_at") or ""):
                payload["versions_at"] = versions_stamp
            existing = list(payload.get("activity_ids") or [])
            seen = set(existing)
            for aid in ids:
                if aid not in seen:
                    seen.add(aid)
                    existing.append(aid)
            if existing:
                payload["activity_ids"] = existing[-200:]

        current = getattr(self, "_messageSendCurrent", None) or {}
        if (
            getattr(self, "_sending_message", False)
            and str(current.get("kind") or "") == "reads"
            and str(current.get("full_name") or "") == project
        ):
            _bump_payload(current)
            return
        queue = list(getattr(self, "_messageSendQueue", []) or [])
        for item in queue:
            if str(item.get("kind") or "") == "reads" and str(item.get("full_name") or "") == project:
                _bump_payload(item)
                self._messageSendQueue = queue
                return
        payload = {
            "id": "reads-%s-%s" % (project, int(time.time() * 1000)),
            "kind": "reads",
            "full_name": project,
            "author": self._githubLogin() or "Someone",
            "text": "",
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "activity_at": activity_stamp,
            "messages_at": messages_stamp,
            "versions_at": versions_stamp,
            "activity_ids": list(ids),
        }
        queue.append(payload)
        self._messageSendQueue = queue
        if not getattr(self, "_sending_message", False):
            self._startNextQueuedSend()

    def _messagesPanelOpen(self) -> bool:
        button = getattr(self, "messagesButton", None)
        if button is None:
            return False
        try:
            checked = button.checked
            if callable(checked):
                checked = checked()
            return bool(checked)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            return False

    def _onMessagesToggled(self, checked: bool) -> None:
        body = getattr(self, "messagesBody", None)
        if body is not None:
            body.setVisible(bool(checked))
        if checked:
            self._markMessagesRead()
            self._scrollMessagesToEnd()
            self._updateMessagesPresenceBanner()
            self._maybeTouchPresence(force=False)
        button = getattr(self, "messagesButton", None)
        if button is not None:
            try:
                button.clearFocus()
            except (AttributeError, RuntimeError, TypeError):
                pass
        self._positionMessagesBadge()

    def _resetMessagesState(self, project: str) -> None:
        self._stopMessageSend()
        self._open_project_chat_stash = None
        self._messages = []
        self._project_tasks = []
        self._project_activity = []
        self._project_reads = {}
        self._project_presence = {}
        self._presence_last_publish_mono = 0.0
        self._messages_unread = 0
        self._messages_project = project or ""
        self._notification_activity = []
        self._rebuildNotificationsDisplay()
        self._renderMessagesView()
        self._updateMessagesPresenceBanner()
        self._updateMessagesBadge()
        self._updateTaskButtonUi()

    def _messagesProjectActive(self) -> str:
        """Only after Open: Messages / project activity / versions sync are for the loaded copy."""
        if not self._connected or not self._projectDataIsLoaded():
            return ""
        # (not shared) local-only projects: no Connected project-info poll.
        if self._projectUsesLocalInfoOnly():
            return ""
        return self._currentProjectName()

    def _syncMessagesPolling(self) -> None:
        name = self._messagesProjectActive()
        seeded = str(getattr(self, "_messages_project", "") or "").strip()
        loaded = (
            self._projectDataIsLoaded()
            and seeded
            and seeded == self._currentProjectName()
        )
        # Local mode / (not shared): keep Open snapshot in memory; no poll.
        if not name and loaded and self._projectUsesLocalInfoOnly():
            self._stopMessagesPolling()
            self._setMessagesComposerEnabled(False)
            self._renderMessagesView()
            self._updateMessagesBadge()
            self._updateTaskButtonUi()
            return
        # Chat already parked by _parkOpenProjectChatUi while browsing away.
        if not name and getattr(self, "_open_project_chat_stash", None):
            self._stopMessagesPolling()
            self._setMessagesComposerEnabled(False)
            self._renderMessagesView()
            self._updateMessagesBadge()
            self._updateTaskButtonUi()
            return
        changed = name != seeded
        if changed:
            self._resetMessagesState(name)
        self._setMessagesComposerEnabled(bool(name))
        if not name:
            self._stopMessagesPolling()
            self._renderMessagesView()
            self._updateMessagesBadge()
            return
        timer = getattr(self, "_messagesTimer", None)
        if changed or timer is None:
            self._startMessagesPolling()

    def _startMessagesPolling(self) -> None:
        self._stopMessagesPolling()
        parent = getattr(self, "messagesButton", None)
        if parent is None or not _qt_widget_is_valid(parent):
            parent = slicer.util.mainWindow()
        timer = qt.QTimer(parent)
        timer.setInterval(_MESSAGES_POLL_MS)
        timer.connect("timeout()", self._onMessagesPoll)
        self._messagesTimer = timer
        timer.start()
        self._runMessageChecks()

    def _stopMessagesPolling(self) -> None:
        timer = getattr(self, "_messagesTimer", None)
        self._messagesTimer = None
        if timer is not None:
            try:
                timer.stop()
                timer.deleteLater()
            except (RuntimeError, ValueError):
                pass
        self._stopMessagesFetch()

    def _stopMessagesFetch(self) -> None:
        process = getattr(self, "_messagesProcess", None)
        self._messagesProcess = None
        self._messagesFetchProject = ""
        self._refreshing_messages = False
        if process is None:
            return
        try:
            if int(process.state()) != 0:
                process.kill()
            process.deleteLater()
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass

    def _onMessagesPoll(self) -> None:
        self._runMessageChecks()

    def _runMessageChecks(self) -> None:
        if getattr(self, "_sending_message", False):
            return
        process = getattr(self, "_messagesProcess", None)
        if process is not None:
            try:
                if int(process.state()) != 0:
                    return
            except (AttributeError, RuntimeError, TypeError, ValueError):
                return
        if not self._connected or not self._hasSelectedProject():
            return
        if self._projectUsesLocalInfoOnly():
            return
        progress = getattr(self, "_progressDialog", None)
        if progress is not None and _qt_widget_is_valid(progress):
            return
        if getattr(self, "_offering_invitations", False):
            return
        # People / Tasks / Notifications open: keep polling (and presence), but
        # _applyProjectMessages will skip UI refresh until those dialogs close.
        gh = find_gh()
        if not gh:
            return
        name = self._currentProjectName()
        parent = getattr(self, "messagesButton", None)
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
        fetch.connect("finished(int)", self._onMessagesFetchFinished)
        self._messagesProcess = fetch
        self._messagesFetchProject = name
        self._refreshing_messages = True
        fetch.start(gh, project_messages_fetch_args(name))

    def _messagesUiRefreshBlocked(self) -> bool:
        """True while a modal project dialog should not have lists rewritten under it."""
        return bool(
            getattr(self, "_people_dialog_open", False)
            or getattr(self, "_task_dialog_open", False)
            or getattr(self, "_notifications_popup_open", False)
        )

    def _flushMessagesUiAfterModal(self) -> None:
        """Apply cached Messages/presence state to the UI after a blocking dialog closes."""
        if self._messagesUiRefreshBlocked():
            return
        if not self._connected or not self._projectDataIsLoaded():
            return
        self._applyProjectMessages(
            list(getattr(self, "_messages", []) or []),
            tasks=list(getattr(self, "_project_tasks", []) or []),
            activity=list(getattr(self, "_project_activity", []) or []),
            reads=None,
            presence=dict(getattr(self, "_project_presence", {}) or {}),
            refresh_ui=True,
            announce_activity=False,
        )
        self._maybeTouchPresence(force=False)

    def _onMessagesFetchFinished(self, _code=0) -> None:
        process = getattr(self, "_messagesProcess", None)
        expected = getattr(self, "_messagesFetchProject", "")
        self._messagesProcess = None
        self._messagesFetchProject = ""
        self._refreshing_messages = False
        if process is None:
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
        if expected != self._currentProjectName():
            return
        try:
            incoming, _sha, tasks, activity, reads, presence = parse_project_messages_output(
                stdout, stderr, code
            )
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            return
        blocked = self._messagesUiRefreshBlocked()
        self._applyProjectMessages(
            incoming,
            tasks,
            activity,
            reads,
            presence,
            refresh_ui=not blocked,
            announce_activity=not blocked,
        )
        self._maybeTouchPresence(force=False)

    def _messagesCursor(self) -> str:
        return str((getattr(self, "_project_reads", {}) or {}).get("messages_at") or "")

    def _newestMessageStamp(self, messages=None) -> str:
        newest = ""
        for item in messages if messages is not None else (getattr(self, "_messages", []) or []):
            stamp = str((item or {}).get("at") or "")
            if stamp > newest:
                newest = stamp
        return newest

    def _applyProjectMessages(
        self,
        incoming: list,
        tasks=None,
        activity=None,
        reads=None,
        presence=None,
        refresh_ui: bool = True,
        announce_activity: bool = True,
    ) -> None:
        remapped_to_start = False
        if tasks is not None:
            self._project_tasks = list(tasks or [])
            # Open loads history before tasks — remap locked main → …/start now.
            preferred = self._preferJuniorTaskStartVersion(self._currentVersionId)
            if preferred and preferred != self._currentVersionId:
                self._currentVersionId = preferred
                remapped_to_start = True
        if activity is not None:
            self._project_activity = list(activity or [])
        if presence is not None:
            self._project_presence = dict(presence or {})
        messages = list(incoming or [])
        me = (self._githubLogin() or "").lower()
        project = self._currentProjectName() if self._hasSelectedProject() else ""
        if reads is not None and project:
            my_reads = (reads or {}).get(me) or {}
            previous = getattr(self, "_project_reads", {}) or {}
            ids = []
            seen_ids = set()
            for source in (previous.get("activity_ids"), my_reads.get("activity_ids")):
                if not isinstance(source, list):
                    continue
                for aid in source:
                    text = str(aid or "").strip()
                    if not text or text in seen_ids:
                        continue
                    seen_ids.add(text)
                    ids.append(text)
            merged = {
                "activity_at": max(
                    str(previous.get("activity_at") or ""),
                    str(my_reads.get("activity_at") or ""),
                ),
                "messages_at": max(
                    str(previous.get("messages_at") or ""),
                    str(my_reads.get("messages_at") or ""),
                ),
                "versions_at": max(
                    str(previous.get("versions_at") or ""),
                    str(my_reads.get("versions_at") or ""),
                ),
            }
            if ids:
                merged["activity_ids"] = ids[-200:]
            self._project_reads = {key: value for key, value in merged.items() if value}
            by_project = getattr(self, "_reads_by_project", None)
            if not isinstance(by_project, dict):
                by_project = {}
                self._reads_by_project = by_project
            by_project[project] = dict(self._project_reads)
        cursor = self._messagesCursor()
        # While a modal dialog is open, do not auto-mark the chat as read.
        panel_open = self._messagesPanelOpen() and refresh_ui
        if panel_open:
            newest = self._newestMessageStamp(messages)
            if project and newest and newest > cursor:
                self._persistReadCursor(project, messages_at=newest)
            self._messages_unread = 0
        else:
            unread = 0
            for item in messages:
                if str((item or {}).get("kind") or "") == "task":
                    continue
                author = str(item.get("author") or "").lower()
                stamp = str(item.get("at") or "")
                if not stamp or author == me:
                    continue
                if stamp > cursor:
                    unread += 1
            self._messages_unread = unread
        self._messages = self._mergePendingMessages(messages)
        if not refresh_ui:
            # Memory + presence heartbeat only; UI catches up when the dialog closes.
            return
        self._renderMessagesView()
        self._updateMessagesPresenceBanner()
        self._updateMessagesBadge()
        self._updateTaskButtonUi()
        # Task assign/cancel can change junior write-lock lanes (Save/Share).
        self._updateVersionActionButtons()
        if remapped_to_start:
            self._updateCommitHistoryPanel()
        # Keep open Version tree 🔵 in sync when submit / decline arrives via poll.
        if tasks is not None:
            self._updateActiveVersionIndicators()
        self._syncNotificationActivityFromProject(announce=bool(announce_activity))

    def _onlinePresenceLogins(self, *, exclude_me: bool = False) -> list[str]:
        presence = getattr(self, "_project_presence", {}) or {}
        me = (self._githubLogin() or "").strip().lower()
        names = []
        for key, entry in sorted(presence.items(), key=lambda item: item[0]):
            login = str((entry or {}).get("login") or key or "").strip()
            stamp = str((entry or {}).get("at") or "").strip()
            if not login:
                continue
            if exclude_me and me and login.lower() == me:
                continue
            if presence_is_online(stamp) or (me and login.lower() == me):
                names.append(login)
        if me and not exclude_me:
            # Always count myself when the project is open locally.
            if not any(name.lower() == me for name in names):
                names.insert(0, self._githubLogin() or me)
        names.sort(key=lambda item: item.lower())
        return names

    def _updateMessagesPresenceBanner(self) -> None:
        label = getattr(self, "messagesPresenceLabel", None)
        if label is None or not _qt_widget_is_valid(label):
            return
        if not self._projectDataIsLoaded():
            label.setText("")
            label.setVisible(False)
            return
        # Local mode / (not shared): no live presence poll — hide the online banner.
        if not self._connected or self._projectUsesLocalInfoOnly():
            label.setText("")
            label.setVisible(False)
            return
        others = self._onlinePresenceLogins(exclude_me=True)
        if others:
            text = "🟢 Online: %s" % ", ".join(others)
        else:
            text = "🟢 Online: only you (nobody else in the last ~2–3 min)"
        label.setText(text)
        label.setVisible(True)

    def _maybeTouchPresence(self, force: bool = False) -> None:
        """Publish my last-seen stamp (throttled) while this project is open."""
        if not self._connected or not self._projectDataIsLoaded():
            return
        if self._projectUsesLocalInfoOnly():
            return
        project = self._currentProjectName()
        me = (self._githubLogin() or "").strip()
        if not project or not me:
            return
        now_mono = time.monotonic()
        last = float(getattr(self, "_presence_last_publish_mono", 0.0) or 0.0)
        if not force and last and (now_mono - last) < PRESENCE_PUBLISH_INTERVAL_SECONDS:
            return
        # Optimistic local mark so People/Messages update before the PUT returns.
        stamp = utc_now_stamp()
        presence = dict(getattr(self, "_project_presence", {}) or {})
        presence[me.lower()] = {"login": me, "at": stamp}
        self._project_presence = presence
        self._presence_last_publish_mono = now_mono
        self._updateMessagesPresenceBanner()
        self._enqueuePresenceTouch(project, stamp)

    def _enqueuePresenceTouch(self, full_name: str, stamp: str = "") -> None:
        project = str(full_name or "").strip()
        me = (self._githubLogin() or "").strip()
        at = str(stamp or "").strip() or utc_now_stamp()
        if not project or not me:
            return
        current = getattr(self, "_messageSendCurrent", None) or {}
        if (
            getattr(self, "_sending_message", False)
            and str(current.get("kind") or "") == "presence"
            and str(current.get("full_name") or "") == project
        ):
            current["at"] = at
            current["author"] = me
            return
        queue = list(getattr(self, "_messageSendQueue", []) or [])
        for item in queue:
            if (
                str(item.get("kind") or "") == "presence"
                and str(item.get("full_name") or "") == project
            ):
                item["at"] = at
                item["author"] = me
                self._messageSendQueue = queue
                return
        queue.append(
            {
                "id": "presence-%s-%s" % (project, int(time.time() * 1000)),
                "kind": "presence",
                "full_name": project,
                "author": me,
                "text": "",
                "at": at,
            }
        )
        self._messageSendQueue = queue
        if not getattr(self, "_sending_message", False):
            self._startNextQueuedSend()

    def _mergePresenceForPut(self, remote_presence, touch_stamp: str = "") -> dict:
        merged = dict(remote_presence or {})
        local = dict(getattr(self, "_project_presence", {}) or {})
        for key, entry in local.items():
            remote_entry = merged.get(key) or {}
            local_at = str((entry or {}).get("at") or "")
            remote_at = str((remote_entry or {}).get("at") or "")
            if local_at and local_at >= remote_at:
                merged[key] = {
                    "login": str((entry or {}).get("login") or key),
                    "at": local_at,
                }
        me = (self._githubLogin() or "").strip()
        stamp = str(touch_stamp or "").strip()
        if me and stamp:
            merged[me.lower()] = {"login": me, "at": stamp}
        return merged

    def _markMessagesRead(self) -> None:
        project = self._currentProjectName() if self._hasSelectedProject() else ""
        newest = self._newestMessageStamp()
        if project and newest:
            self._persistReadCursor(project, messages_at=newest)
        self._messages_unread = 0
        self._updateMessagesBadge()

    def _updateMessagesBadge(self) -> None:
        badge = getattr(self, "messagesBadge", None)
        button = getattr(self, "messagesButton", None)
        count = int(getattr(self, "_messages_unread", 0) or 0)
        if badge is None:
            return
        if count <= 0:
            badge.hide()
            if button is not None:
                button.setToolTip("Messages")
        else:
            badge.setText("9+" if count > 9 else str(count))
            badge.show()
            if button is not None:
                if count == 1:
                    button.setToolTip("1 new message")
                else:
                    button.setToolTip("%d new messages" % count)
        self._positionMessagesBadge()

    def _positionMessagesBadge(self) -> None:
        button = getattr(self, "messagesButton", None)
        badge = getattr(self, "messagesBadge", None)
        if button is None or badge is None or not _qt_widget_is_valid(button):
            return
        try:
            width = button.width
            if callable(width):
                width = width()
            badge.move(max(8, int(width) - 22), 3)
            badge.raise_()
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass

    def _messagesEmptyText(self) -> str:
        if not self._connected:
            return "Connect with GitHub to use messages."
        if not self._projectDataIsLoaded():
            return "Select a project and open it to access messages."
        return "No messages yet."

    def _formatMessageTime(self, stamp: str) -> str:
        text = str(stamp or "").strip()
        if not text:
            return ""
        parsed = None
        try:
            normalized = text[:-1] + "+0000" if text.endswith("Z") else text
            parsed = datetime.strptime(normalized.replace("+00:00", "+0000"), "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            try:
                parsed = datetime.strptime(text[:19], "%Y-%m-%dT%H:%M:%S")
            except ValueError:
                return ""
        if parsed.tzinfo is None:
            local = parsed
            now = datetime.now()
        else:
            local = parsed.astimezone()
            now = datetime.now().astimezone()
        time_part = local.strftime("%H:%M")
        if local.date() == now.date():
            return time_part
        month = _MESSAGE_MONTHS[local.month - 1]
        if local.year == now.year:
            return "%d %s %s" % (local.day, month, time_part)
        return "%d %s %d %s" % (local.day, month, local.year, time_part)

    def _isChatMessage(self, item: dict) -> bool:
        return str((item or {}).get("kind") or "") != "task"

    def _chatMessages(self):
        return [
            item
            for item in (getattr(self, "_messages", []) or [])
            if self._isChatMessage(item)
        ]

    def _formatMessageHtml(self, item: dict) -> str:
        raw_author = str(item.get("author") or "Someone")
        author = html.escape(raw_author)
        body = html.escape(str(item.get("text") or "")).replace("\n", "<br>")
        when = html.escape(self._formatMessageTime(item.get("at") or ""))
        mine = raw_author.lower() == (self._githubLogin() or "").lower()
        pending = bool(item.get("pending"))
        name_color = TEXT_MUTED if pending else (ACCENT_ICE if mine else TEXT_SECONDARY)
        time_html = (
            ' <span style="color:%s;font-size:10px;">%s</span>' % (TEXT_MUTED, when)
            if when
            else ""
        )
        return (
            '<p style="margin:0 0 8px 0;">'
            '<span style="color:%s;font-weight:600;">%s</span>%s<br>'
            "<span>%s</span></p>"
        ) % (name_color, author, time_html, body)

    def _messagesScrollBar(self):
        view = getattr(self, "messagesView", None)
        if view is None or not _qt_widget_is_valid(view):
            return None
        try:
            bar = view.verticalScrollBar
            if callable(bar):
                bar = bar()
            return bar
        except (AttributeError, RuntimeError, TypeError, ValueError):
            return None

    def _messagesScrollMetrics(self):
        bar = self._messagesScrollBar()
        if bar is None:
            return None
        try:
            value = bar.value
            if callable(value):
                value = value()
            maximum = bar.maximum
            if callable(maximum):
                maximum = maximum()
            return int(value), int(maximum)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            return None

    def _messagesViewAtBottom(self) -> bool:
        metrics = self._messagesScrollMetrics()
        if metrics is None:
            return True
        value, maximum = metrics
        return maximum - value <= 12

    def _renderMessagesView(self, force_bottom: bool = False) -> None:
        view = getattr(self, "messagesView", None)
        if view is None or not _qt_widget_is_valid(view):
            return
        messages = self._chatMessages()
        if not messages:
            markup = '<span style="color:%s">%s</span>' % (
                TEXT_MUTED,
                html.escape(self._messagesEmptyText()),
            )
        else:
            markup = "".join(self._formatMessageHtml(item) for item in messages)
        # Polling must not rewrite identical HTML: that resets the scrollbar slightly.
        if markup == getattr(self, "_messagesViewHtml", None) and not force_bottom:
            return
        stay_at_bottom = bool(force_bottom) or self._messagesViewAtBottom()
        from_bottom = 0
        if not stay_at_bottom:
            metrics = self._messagesScrollMetrics()
            if metrics is not None:
                value, maximum = metrics
                from_bottom = max(0, maximum - value)
        self._messagesViewHtml = markup
        try:
            view.setHtml(markup)
        except (RuntimeError, TypeError, ValueError):
            return
        self._messagesScrollRestore = "end" if stay_at_bottom else ("from_bottom", from_bottom)
        qt.QTimer.singleShot(0, self._applyMessagesScrollRestore)

    def _applyMessagesScrollRestore(self) -> None:
        payload = getattr(self, "_messagesScrollRestore", None)
        self._messagesScrollRestore = None
        if payload is None:
            return
        if payload == "end":
            self._scrollMessagesToEnd()
            return
        if not isinstance(payload, (tuple, list)) or len(payload) != 2:
            return
        kind, from_bottom = payload
        if kind != "from_bottom":
            return
        bar = self._messagesScrollBar()
        if bar is None:
            return
        try:
            maximum = bar.maximum
            if callable(maximum):
                maximum = maximum()
            bar.setValue(max(0, int(maximum) - int(from_bottom)))
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass

    def _scrollMessagesToEnd(self) -> None:
        view = getattr(self, "messagesView", None)
        if view is None or not _qt_widget_is_valid(view):
            return
        try:
            view.moveCursor(qt.QTextCursor.End)
            view.ensureCursorVisible()
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass
        bar = self._messagesScrollBar()
        if bar is None:
            return
        try:
            maximum = bar.maximum
            if callable(maximum):
                maximum = maximum()
            bar.setValue(int(maximum))
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass

    def _mergePendingMessages(self, incoming: list) -> list:
        merged = list(incoming or [])
        seen = {item.get("id") for item in merged if item.get("id")}
        for item in getattr(self, "_messages", []) or []:
            if not item.get("pending"):
                continue
            mid = item.get("id")
            if mid and mid not in seen:
                merged.append(item)
        return merged

    def _stopMessageSendProcess(self) -> None:
        process = getattr(self, "_messageSendProcess", None)
        self._messageSendProcess = None
        if process is None:
            return
        try:
            if int(process.state()) != 0:
                process.kill()
            process.deleteLater()
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass

    def _stopMessageSend(self) -> None:
        self._sending_message = False
        self._messageSendQueue = []
        self._messageSendCurrent = None
        self._messageSendPhase = ""
        self._messageSendProject = ""
        self._messageSendAttempt = 0
        self._messageSendExisting = []
        self._messageSendTasks = []
        self._messageSendActivity = []
        self._messageSendReads = {}
        self._stopMessageSendProcess()

    def _storedMessage(self, message: dict) -> dict:
        stored = {
            "id": str(message.get("id") or ""),
            "author": str(message.get("author") or "Someone"),
            "text": str(message.get("text") or ""),
            "at": str(message.get("at") or ""),
        }
        kind = str(message.get("kind") or "").strip()
        if kind:
            stored["kind"] = kind
        return stored

    def _startMessageSendGet(self) -> None:
        project = getattr(self, "_messageSendProject", "") or ""
        if not project:
            self._failPendingMessage(
                getattr(self, "_messageSendCurrent", None) or {},
                "Could not send the message.",
            )
            return
        self._messageSendPhase = "get"
        self._startMessageSendProcess(project_messages_fetch_args(project))

    def _startMessageSendProcess(self, args: list) -> None:
        self._stopMessageSendProcess()
        gh = find_gh()
        if not gh:
            self._failPendingMessage(
                getattr(self, "_messageSendCurrent", None) or {},
                "Could not send the message.",
            )
            return
        parent = getattr(self, "messagesButton", None)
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
        fetch.connect("finished(int)", self._onMessageSendFinished)
        self._messageSendProcess = fetch
        fetch.start(gh, args)

    def _onMessageSendFinished(self, _code=0) -> None:
        process = getattr(self, "_messageSendProcess", None)
        self._messageSendProcess = None
        if not getattr(self, "_sending_message", False):
            if process is not None:
                try:
                    process.deleteLater()
                except (RuntimeError, ValueError):
                    pass
            return
        current = getattr(self, "_messageSendCurrent", None) or {}
        project = getattr(self, "_messageSendProject", "") or ""
        phase = getattr(self, "_messageSendPhase", "")
        stdout = self._qprocess_text(process) if process is not None else ""
        stderr = self._qprocess_text(process, standard_error=True) if process is not None else ""
        try:
            code = int(process.exitCode()) if process is not None else 1
        except (AttributeError, RuntimeError, TypeError, ValueError):
            code = 1
        if process is not None:
            try:
                process.deleteLater()
            except (RuntimeError, ValueError):
                pass
        if (
            str(current.get("kind") or "") not in ("reads", "presence")
            and project != self._currentProjectName()
        ):
            self._failPendingMessage(current, "Could not send the message.")
            return
        if phase == "get":
            try:
                existing, sha, tasks, activity, reads, presence = parse_project_messages_output(
                    stdout, stderr, code
                )
            except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
                self._failPendingMessage(current, str(error))
                return
            if str(current.get("kind") or "") == "presence":
                merged_presence = self._mergePresenceForPut(
                    presence, touch_stamp=str(current.get("at") or "")
                )
                self._messageSendExisting = existing
                self._messageSendTasks = tasks
                self._messageSendActivity = activity
                self._messageSendReads = reads
                self._messageSendPresence = merged_presence
                self._messageSendPhase = "put"
                self._startMessageSendProcess(
                    project_messages_put_args(
                        project,
                        existing,
                        sha,
                        tasks=tasks,
                        activity=activity,
                        reads=reads,
                        presence=merged_presence,
                    )
                )
                return
            if str(current.get("kind") or "") == "reads":
                me = (self._githubLogin() or "").strip().lower()
                merged_reads = dict(reads or {})
                entry = dict(merged_reads.get(me) or {})
                activity_stamp = str(current.get("activity_at") or "").strip()
                messages_stamp = str(current.get("messages_at") or "").strip()
                versions_stamp = str(current.get("versions_at") or "").strip()
                local = (getattr(self, "_reads_by_project", {}) or {}).get(project) or {}
                if str(local.get("activity_at") or "") > activity_stamp:
                    activity_stamp = str(local.get("activity_at") or "")
                if str(local.get("messages_at") or "") > messages_stamp:
                    messages_stamp = str(local.get("messages_at") or "")
                if str(local.get("versions_at") or "") > versions_stamp:
                    versions_stamp = str(local.get("versions_at") or "")
                if activity_stamp and activity_stamp > str(entry.get("activity_at") or ""):
                    entry["activity_at"] = activity_stamp
                if messages_stamp and messages_stamp > str(entry.get("messages_at") or ""):
                    entry["messages_at"] = messages_stamp
                if versions_stamp and versions_stamp > str(entry.get("versions_at") or ""):
                    entry["versions_at"] = versions_stamp
                ids = []
                seen_ids = set()
                for source in (
                    entry.get("activity_ids"),
                    current.get("activity_ids"),
                    local.get("activity_ids"),
                ):
                    if not isinstance(source, list):
                        continue
                    for aid in source:
                        text = str(aid or "").strip()
                        if not text or text in seen_ids:
                            continue
                        seen_ids.add(text)
                        ids.append(text)
                if ids:
                    entry["activity_ids"] = ids[-200:]
                if me and entry:
                    merged_reads[me] = entry
                merged_presence = self._mergePresenceForPut(presence)
                self._messageSendExisting = existing
                self._messageSendTasks = tasks
                self._messageSendActivity = activity
                self._messageSendReads = merged_reads
                self._messageSendPresence = merged_presence
                self._messageSendPhase = "put"
                self._startMessageSendProcess(
                    project_messages_put_args(
                        project,
                        existing,
                        sha,
                        tasks=tasks,
                        activity=activity,
                        reads=merged_reads,
                        presence=merged_presence,
                    )
                )
                return
            activity_only = str(current.get("kind") or "") == "activity"
            if activity_only:
                if any(item.get("id") == current.get("id") for item in (activity or [])):
                    self._messageSendTasks = tasks
                    self._messageSendActivity = activity
                    self._messageSendReads = reads
                    self._messageSendPresence = presence
                    self._confirmPendingMessage(current, existing)
                    return
            elif any(item.get("id") == current.get("id") for item in existing):
                self._messageSendTasks = tasks
                self._messageSendActivity = activity
                self._messageSendReads = reads
                self._messageSendPresence = presence
                self._confirmPendingMessage(current, existing)
                return
            try:
                if not activity_only:
                    tasks = self._tasksAfterMessageOp(current, tasks)
            except GitHubAuthError as error:
                self._failPendingMessage(current, str(error))
                return
            merged_activity = list(activity or [])
            extra = self._activityEventFromQueuedMessage(current)
            if extra and not any(
                str(item.get("id") or "") == extra.get("id") for item in merged_activity
            ):
                merged_activity.append(extra)
            merged_presence = self._mergePresenceForPut(presence)
            self._messageSendExisting = existing
            self._messageSendTasks = tasks
            self._messageSendActivity = merged_activity
            self._messageSendReads = reads
            self._messageSendPresence = merged_presence
            self._messageSendPhase = "put"
            if activity_only:
                payload = list(existing)
            else:
                payload = list(existing) + [self._storedMessage(current)]
            self._startMessageSendProcess(
                project_messages_put_args(
                    project,
                    payload,
                    sha,
                    tasks=tasks,
                    activity=merged_activity,
                    reads=reads,
                    presence=merged_presence,
                )
            )
            return
        if code == 0:
            existing = list(getattr(self, "_messageSendExisting", []) or [])
            kind = str(current.get("kind") or "")
            if kind not in ("activity", "reads", "presence"):
                stored = self._storedMessage(current)
                if not any(item.get("id") == stored.get("id") for item in existing):
                    existing.append(stored)
            self._confirmPendingMessage(current, existing)
            return
        if is_project_messages_conflict(stdout, stderr):
            attempt = int(getattr(self, "_messageSendAttempt", 0) or 0) + 1
            self._messageSendAttempt = attempt
            if attempt >= 4:
                self._failPendingMessage(current, "Could not send the message. Try again.")
                return
            self._startMessageSendGet()
            return
        self._failPendingMessage(current, "Could not send the message.")

    def _activityEventFromQueuedMessage(self, message: dict):
        if not isinstance(message, dict):
            return None
        if str(message.get("kind") or "") == "activity":
            kind = str(message.get("activity_kind") or "").strip()
            text = str(message.get("text") or "").strip()
            if not kind or not text:
                return None
            try:
                event = build_project_activity(
                    str(message.get("author") or self._githubLogin() or "Someone"),
                    kind,
                    text,
                )
            except (GitHubAuthError, OSError, RuntimeError, ValueError):
                return None
            if message.get("id"):
                event["id"] = str(message.get("id"))
            if message.get("at"):
                event["at"] = str(message.get("at"))
            return event
        op = str(message.get("task_op") or "").strip()
        if op not in ("assign", "update", "cancel", "submit", "accept", "decline"):
            return None
        author = str(message.get("author") or self._githubLogin() or "Someone")
        juniors = _task_juniors_label(message)
        if juniors == "no juniors":
            juniors = "a junior"
        if op == "assign":
            excerpt = _task_excerpt(message.get("description") or "")
            start = str(message.get("anchor_label") or "").strip()
            branch = str(message.get("branch_slug") or "").strip()
            if start and excerpt:
                text = "%s assigned %s to a task from %s: %s" % (
                    author,
                    juniors,
                    start,
                    excerpt,
                )
            elif start:
                text = "%s assigned %s to a task from %s." % (author, juniors, start)
            elif excerpt:
                text = "%s assigned %s to a task: %s" % (author, juniors, excerpt)
            else:
                text = "%s assigned %s to a task." % (author, juniors)
            if branch:
                text = "%s Branch %s." % (text.rstrip("."), branch)
        elif op == "update":
            excerpt = _task_excerpt(message.get("description") or "")
            text = (
                "%s updated the task for %s: %s" % (author, juniors, excerpt)
                if excerpt
                else "%s updated the task for %s." % (author, juniors)
            )
        elif op == "cancel":
            text = "%s cancelled the task for %s." % (author, juniors)
        elif op == "submit":
            excerpt = _task_excerpt(message.get("description") or "")
            branch = str(message.get("branch_slug") or "").strip()
            if excerpt and branch:
                text = "%s requested a review for task on branch %s: %s" % (
                    author,
                    branch,
                    excerpt,
                )
            elif branch:
                text = "%s requested a review on branch %s." % (author, branch)
            elif excerpt:
                text = "%s requested a review for task: %s" % (author, excerpt)
            else:
                text = "%s requested a review on their line." % author
        elif op == "decline":
            excerpt = _task_excerpt(message.get("description") or "")
            text = (
                "%s declined %s's review request for task: %s"
                % (author, juniors, excerpt)
                if excerpt
                else "%s declined %s's review request." % (author, juniors)
            )
        else:
            excerpt = _task_excerpt(message.get("description") or "")
            text = (
                "%s accepted %s's line onto main for task: %s" % (author, juniors, excerpt)
                if excerpt
                else "%s accepted %s's line onto main." % (author, juniors)
            )
        try:
            return build_project_activity(author, op, text)
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            return None

    def _confirmPendingMessage(self, message: dict, existing: list) -> None:
        self._sending_message = False
        self._messageSendCurrent = None
        self._messageSendPhase = ""
        kind = str((message or {}).get("kind") or "")
        presence = getattr(self, "_messageSendPresence", None)
        if presence is not None:
            self._project_presence = dict(presence or {})
            self._updateMessagesPresenceBanner()
        if kind not in ("reads", "presence"):
            self._applyProjectMessages(
                existing,
                getattr(self, "_messageSendTasks", None),
                getattr(self, "_messageSendActivity", None),
                getattr(self, "_messageSendReads", None),
                presence,
            )
        # Refresh local origin/project-info after any task write so offline Open
        # does not revive a stale 🔵 / status (Accept, Decline, Submit, …).
        if str((message or {}).get("task_op") or "").strip() in (
            "assign",
            "update",
            "submit",
            "accept",
            "decline",
            "cancel",
        ):
            self._scheduleLocalProjectInfoFetch()
        self._startNextQueuedSend()

    def _failPendingMessage(self, message: dict, error_text: str) -> None:
        kind = str((message or {}).get("kind") or "")
        if kind in ("reads", "presence"):
            if kind == "presence":
                # Allow a retry on the next poll window.
                self._presence_last_publish_mono = 0.0
            self._sending_message = False
            self._messageSendCurrent = None
            self._messageSendPhase = ""
            self._startNextQueuedSend()
            return
        mid = (message or {}).get("id")
        if mid and kind != "activity":
            self._messages = [
                item for item in (getattr(self, "_messages", []) or []) if item.get("id") != mid
            ]
            self._renderMessagesView()
        text = str((message or {}).get("text") or "")
        if (
            text
            and kind not in ("task", "activity")
            and _qt_widget_is_valid(getattr(self, "messagesInput", None))
        ):
            if not _qt_line_text(self.messagesInput):
                self.messagesInput.setText(text)
        self._appendFeed(str(error_text or "Could not send the message.").split("\n")[0], error=True)
        self._sending_message = False
        self._messageSendCurrent = None
        self._messageSendPhase = ""
        self._startNextQueuedSend()

    def _recordActivity(
        self,
        full_name: str,
        kind: str = "",
        text: str = "",
        event: dict | None = None,
    ) -> None:
        name = str(full_name or "").strip()
        if not name:
            return
        try:
            publish_project_activity(name, kind, text, event=event)
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            # Activity is secondary: never block Share / People / Join / review.
            return

    def _buildActivityEvent(self, kind: str, text: str):
        """Freeze activity id/timestamp now (before any slow UI or network)."""
        try:
            return build_project_activity(self._githubLogin() or "Someone", kind, text)
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            return None

    def _onSendMessage(self) -> None:
        if not self._connected or not self._hasSelectedProject():
            return
        text = _qt_line_text(self.messagesInput)
        if not text:
            return
        try:
            message = build_project_message(self._githubLogin(), text)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._appendFeed(str(error).split("\n")[0], error=True)
            return
        self.messagesInput.setText("")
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
        queue = list(getattr(self, "_messageSendQueue", []) or [])
        queue.append(message)
        self._messageSendQueue = queue
        if not getattr(self, "_sending_message", False):
            self._startNextQueuedSend()

    def _clearActivityFeed(self) -> None:
        feed = getattr(self, "feedTextEdit", None)
        if not _qt_widget_is_valid(feed):
            return
        try:
            feed.clear()
        except (RuntimeError, ValueError, TypeError):
            try:
                feed.setHtml("")
            except (RuntimeError, ValueError, TypeError):
                return

    def _appendFeed(self, message: str, error: bool = False, *, force: bool = False) -> None:
        # Unify technical offline/DNS errors into one readable feed line.
        # Throttle only background spam (force=False); each user click uses force=True.
        if error and looks_like_offline_error(message):
            message = offline_message().split("\n")[0]
            if not force:
                now = time.time()
                last = float(getattr(self, "_last_offline_feed_at", 0.0) or 0.0)
                if (now - last) < 8.0:
                    return
                self._last_offline_feed_at = now
        timestamp = datetime.now().strftime("%H:%M")
        prefix = "[ERROR]" if error else "[INFO]"
        line = f"[{timestamp}] {prefix} {message}"
        logging.info(line)
        feed = getattr(self, "feedTextEdit", None)
        if not _qt_widget_is_valid(feed):
            return
        color = FEED_COLOR_ERROR if error else FEED_COLOR_INFO
        markup = '<span style="color:%s">%s</span>' % (color, html.escape(line, quote=False))
        try:
            feed.append(markup)
            feed.moveCursor(qt.QTextCursor.End)
            feed.ensureCursorVisible()
        except (RuntimeError, ValueError):
            try:
                feed.insertHtml(markup + "<br>")
            except (RuntimeError, ValueError):
                logging.exception("Could not write to the activity feed")

