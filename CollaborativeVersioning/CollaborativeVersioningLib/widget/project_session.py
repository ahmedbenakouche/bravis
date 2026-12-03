"""GitHub connect/session + create/open/delete project."""

from __future__ import annotations

class ProjectSessionMixin:
    def _disconnectProjectAssetSignals(self) -> None:
        for name in ("volumeSelector", "segmentationSelector"):
            selector = getattr(self, name, None)
            if selector is None:
                continue
            for handler in (
                getattr(self, "_onVolumeAssetChanged", None),
                getattr(self, "_onSegmentationAssetChanged", None),
            ):
                if handler is None:
                    continue
                try:
                    selector.disconnect("currentNodeChanged(vtkMRMLNode*)", handler)
                except (RuntimeError, ValueError, TypeError):
                    pass
            setattr(self, name, None)

    def _parkOpenProjectChatUi(self) -> None:
        """Hide messages + project activity notifs so they are not mistaken for the selection."""
        open_name = str(getattr(self, "_loaded_project_name", None) or "").strip()
        if not open_name:
            return
        stash = getattr(self, "_open_project_chat_stash", None)
        if not isinstance(stash, dict) or str(stash.get("project") or "").lower() != open_name.lower():
            self._open_project_chat_stash = {
                "project": open_name,
                "messages": list(getattr(self, "_messages", None) or []),
                "tasks": list(getattr(self, "_project_tasks", None) or []),
                "activity": list(getattr(self, "_project_activity", None) or []),
                "reads": dict(getattr(self, "_project_reads", None) or {}),
                "presence": dict(getattr(self, "_project_presence", None) or {}),
                "messages_unread": int(getattr(self, "_messages_unread", 0) or 0),
                "messages_project": str(getattr(self, "_messages_project", "") or ""),
                "notification_activity": list(
                    getattr(self, "_notification_activity", None) or []
                ),
            }
        self._stopMessagesPolling()
        self._messages = []
        self._project_tasks = []
        self._project_activity = []
        self._project_reads = {}
        self._project_presence = {}
        self._messages_unread = 0
        self._messages_project = ""
        self._notification_activity = []
        self._rebuildNotificationsDisplay()
        self._renderMessagesView()
        self._updateMessagesPresenceBanner()
        self._updateMessagesBadge()
        self._updateTaskButtonUi()
        self._setMessagesComposerEnabled(False)

    def _restoreParkedOpenProjectChatUi(self) -> None:
        """Put back parked messages / project activity when the open project is selected again."""
        open_name = str(getattr(self, "_loaded_project_name", None) or "").strip()
        stash = getattr(self, "_open_project_chat_stash", None)
        if not open_name or not isinstance(stash, dict):
            return
        if str(stash.get("project") or "").lower() != open_name.lower():
            return
        self._messages = list(stash.get("messages") or [])
        self._project_tasks = list(stash.get("tasks") or [])
        self._project_activity = list(stash.get("activity") or [])
        self._project_reads = dict(stash.get("reads") or {})
        self._project_presence = dict(stash.get("presence") or {})
        self._messages_unread = int(stash.get("messages_unread") or 0)
        self._messages_project = str(stash.get("messages_project") or open_name)
        self._notification_activity = list(stash.get("notification_activity") or [])
        self._open_project_chat_stash = None
        self._rebuildNotificationsDisplay()
        self._renderMessagesView()
        self._updateMessagesPresenceBanner()
        self._updateMessagesBadge()
        self._updateTaskButtonUi()

    def _githubLogin(self) -> str:
        session = getattr(self, "_github_session", None) or {}
        login = str(session.get("login") or "").strip()
        if login:
            return login
        # Avoid a fake identity in local mode (owner/senior checks use this).
        if getattr(self, "_local_mode", False) or not self._connected:
            return ""
        return "annotator"

    def _isCurrentProjectLocalOnly(self) -> bool:
        """True for Connected list entries marked (not shared) — local clone, not on GitHub."""
        repo = self._currentRemoteRepo()
        return bool(repo and (repo or {}).get("local_only"))

    def _hasWorkspaceSession(self) -> bool:
        """Online Connected or offline local mode (identity known)."""
        return bool(self._connected or getattr(self, "_local_mode", False))

    def _populateProjectCombo(self) -> None:
        blocked = self.projectCombo.signalsBlocked()
        self.projectCombo.blockSignals(True)
        previous = self._currentProjectName()
        self.projectCombo.clear()
        self.projectCombo.addItem(PROJECT_NONE_LABEL)
        self.projectCombo.setItemData(0, "")
        session = getattr(self, "_github_session", None) or {}
        restore_index = 0
        if self._hasWorkspaceSession():
            for repo in session.get("repos") or []:
                full_name = str((repo or {}).get("full_name") or "").strip()
                if not full_name:
                    continue
                # Suffix only when online-connected and project exists only locally.
                if self._connected and bool((repo or {}).get("local_only")):
                    label = "%s%s" % (full_name, PROJECT_NOT_ON_GITHUB_SUFFIX)
                else:
                    label = full_name
                self.projectCombo.addItem(label)
                index = _qt_combo_count(self.projectCombo) - 1
                self.projectCombo.setItemData(index, full_name)
                if previous and full_name == previous:
                    restore_index = index
        self.projectCombo.setCurrentIndex(restore_index)
        self.projectCombo.blockSignals(blocked)

    def _hasSelectedProject(self) -> bool:
        name = self._currentProjectName()
        return bool(name) and name != PROJECT_NONE_LABEL

    def _currentProjectName(self) -> str:
        combo = getattr(self, "projectCombo", None)
        if not _qt_widget_is_valid(combo):
            return ""
        try:
            index = int(combo.currentIndex())
        except (AttributeError, RuntimeError, TypeError, ValueError):
            index = -1
        if index >= 0:
            try:
                data = combo.itemData(index)
            except (AttributeError, RuntimeError, TypeError, ValueError):
                data = None
            if data is not None:
                name = str(data).strip()
                if name:
                    return name
        name = _qt_combo_text(combo)
        if name == PROJECT_NONE_LABEL:
            return ""
        if name.endswith(PROJECT_NOT_ON_GITHUB_SUFFIX):
            return name[: -len(PROJECT_NOT_ON_GITHUB_SUFFIX)].strip()
        # Legacy label from older builds.
        if name.endswith(" (not shared)"):
            return name[: -len(" (not shared)")].strip()
        return name

    def _applyLocalModeUi(self) -> None:
        """Unlock workspace UI without claiming a live GitHub online session."""
        self._stopNotificationsPolling()
        self._clearNotificationsDisplay()
        self._setNotificationsEnabled(False)
        self._stopMessagesPolling()
        self._setRightDockLocked(False)
        self._setActiveProjectSectionEnabled(True)
        # Messages / Tasks: show local snapshot; send / Assign stay blocked.
        self._setMessagesSectionEnabled(True)
        self._setMessagesComposerEnabled(False)
        self._updateCommitHistoryPanel()
        self._updateVersionActionButtons()
        self._updateRightDockAvailability()

    def _applyDisconnectedUi(self) -> None:
        self._stopNotificationsPolling()
        self._clearNotificationsDisplay()
        self._setNotificationsEnabled(False)
        self._stopMessagesPolling()
        self._resetMessagesState("")
        self._setMessagesSectionEnabled(False)
        self._setActiveProjectSectionEnabled(False)
        self._setRightDockLocked(True)
        self._updateCommitHistoryPanel()

    def _canOpenProject(self) -> bool:
        return bool(
            self._hasWorkspaceSession()
            and self._hasSelectedProject()
            and not self._projectDataIsLoaded()
        )

    def _canCreateProject(self) -> bool:
        return bool(self._connected and not self._createMissingAssets())

    def _isCurrentProjectOwner(self) -> bool:
        """Online owner (Delete / People Add). Local mode never counts as owner here."""
        repo = self._currentRemoteRepo()
        return bool(self._connected and repo and repo.get("role") == "owner")

    def _repoOwnerMatchesLogin(self) -> bool:
        """True when the project owner/ segment matches the session login (offline-safe)."""
        name = self._currentProjectName()
        login = (self._githubLogin() or "").strip()
        if not name or not login or "/" not in name:
            return False
        owner = name.split("/", 1)[0].strip()
        return bool(owner) and owner.lower() == login.lower()

    def _canDeleteProject(self) -> bool:
        """Local folder can always be removed on this machine; remote needs owner."""
        return bool(self._hasWorkspaceSession() and self._hasSelectedProject())

    def onProjectChanged(self, _index: int) -> None:
        if self._hasSelectedProject() and not self._hasWorkspaceSession():
            self._showConnectRequired("Connect with GitHub to open a remote project.")
            self.projectCombo.blockSignals(True)
            self._clearProjectSelection()
            self.projectCombo.blockSignals(False)
            return

        if self._hasSelectedProject():
            name = self._currentProjectName()
            if name == getattr(self, "_loaded_project_name", None):
                # Same as returning from None: keep history/version bundle in memory.
                self._server_pulled = True
            else:
                # Hide history UI only — do not wipe the open project's bundle,
                # or returning here would show an empty Version tree / table.
                self._server_pulled = False
            # Assets + messages/project notifs follow selection (park while away).
            self._syncAssetFieldsToProjectSelection()
            self._refreshUiState()
            self._appendFeed("Project selected: %s" % name)
            return

        # None selected: same as another project — park chat/notifs activity.
        self._server_pulled = False
        self._syncAssetFieldsToProjectSelection()
        self._refreshUiState()
        self._appendFeed("No project selected — Create a new project or wait for an invitation.")

    def _openOrUpdateProgress(self, title: str, label: str) -> None:
        """Reuse the open progress dialog when chaining plan Reset → MergeCompare."""
        if self._progressIsOpen():
            dialog = getattr(self, "_progressDialog", None)
            if dialog is not None:
                try:
                    dialog.setWindowTitle(str(title or ""))
                except (RuntimeError, ValueError, AttributeError):
                    pass
            self._updateProgress(label)
            return
        self._openProgress(title, label)

    def onConnect(self) -> None:
        if self._connected:
            self._promptDisconnect()
            return

        self.connectButton.setEnabled(False)
        self.connectionStatusLabel.text = "Connecting…"
        self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
        self._appendFeed("Connecting…")

        # Already in local mode: skip Continue/Switch — go straight to online check.
        if getattr(self, "_local_mode", False):
            login = str((self._github_session or {}).get("login") or "").strip()
            if not login:
                login = local_cli_login() or ""
            session = self._connectOnlineWithOfflineFallback(login)
            if session is None:
                return
            self.connectButton.setEnabled(True)
            self._applyGitHubSession(session)
            return

        # 1) Tools + local gh auth status only (works offline).
        # 2) If a CLI account exists → Continue / Switch / Cancel.
        # 3) Continue → gh api user + repo list (needs Internet).
        self._openProgress("GitHub", "Checking GitHub CLI…")
        try:
            self._updateProgress("Checking GitHub CLI…")
            ensure_tools()
            self._updateProgress("Reading local GitHub account…")
            existing_login = local_cli_login()
        except GitHubAuthError as error:
            self._connectFailed(error)
            return
        self._closeProgress()

        if existing_login:
            choice = self._promptExistingGitHubAccount(existing_login)
            if choice == "cancel":
                self.connectButton.setEnabled(True)
                self.connectionStatusLabel.text = "Not connected"
                self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
                self._appendFeed("Connection cancelled.")
                return
            if choice == "switch":
                session = self._switchGitHubAccount(existing_login)
                if session is None:
                    return
                self.connectButton.setEnabled(True)
                self._applyGitHubSession(session)
                return
            session = self._connectOnlineWithOfflineFallback(existing_login)
            if session is None:
                return
            self.connectButton.setEnabled(True)
            self._applyGitHubSession(session)
            return

        # No local CLI account → full web sign-in (needs Internet).
        session = self._signInThenConnect()
        if session is None:
            return
        self.connectButton.setEnabled(True)
        self._applyGitHubSession(session)

    def _promptExistingGitHubAccount(self, login: str) -> str:
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle("GitHub account")
        box.setText("This computer is already signed in to GitHub as %s." % login)
        box.setInformativeText(
            "Continue with this account, or switch to a different GitHub account?"
        )
        continue_btn = box.addButton("Continue", qt.QMessageBox.AcceptRole)
        switch_btn = box.addButton("Switch account", qt.QMessageBox.DestructiveRole)
        box.addButton("Cancel", qt.QMessageBox.RejectRole)
        box.setDefaultButton(continue_btn)
        box.exec_()
        clicked = box.clickedButton()
        if clicked == continue_btn:
            return "continue"
        if clicked == switch_btn:
            return "switch"
        return "cancel"

    def _promptOfflineLocalMode(self, login: str) -> str:
        """Cannot reach GitHub after Continue — Try again / Local mode / Cancel."""
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setIcon(qt.QMessageBox.Warning)
        box.setWindowTitle("Cannot reach GitHub")
        box.setText(offline_message())
        if login:
            box.setInformativeText(
                "Or work offline in local mode as %s "
                "(open and save projects already on this computer)."
                % login
            )
        else:
            box.setInformativeText(
                "Or work offline in local mode "
                "(open and save projects already on this computer)."
            )
        try_btn = box.addButton("Try again", qt.QMessageBox.AcceptRole)
        local_btn = box.addButton("Local mode", qt.QMessageBox.ActionRole)
        box.addButton("Cancel", qt.QMessageBox.RejectRole)
        box.setDefaultButton(try_btn)
        box.exec_()
        clicked = box.clickedButton()
        if clicked == try_btn:
            return "try_again"
        if clicked == local_btn:
            return "local"
        return "cancel"

    def _connectOnlineWithOfflineFallback(
        self, login: str, *, allow_signin: bool = True
    ) -> dict | None:
        """Online connect_session; on offline → Try again / Local mode / Cancel."""
        while True:
            self._openProgress("GitHub", "Connecting…")
            try:
                self._updateProgress("Checking GitHub account online…")
                session = connect_session()
                self._updateProgress("Connected")
            except GitHubNotSignedInError:
                self._closeProgress()
                if not allow_signin:
                    self._connectFailed(
                        "GitHub sign-in was not completed. "
                        "Click Connect with GitHub to try again."
                    )
                    return None
                session = self._signInThenConnect()
                if session is None:
                    return None
                return session
            except GitHubAuthError as error:
                self._closeProgress()
                if is_offline_error(error) or isinstance(error, GitHubOfflineError):
                    choice = self._promptOfflineLocalMode(login)
                    if choice == "try_again":
                        self._appendFeed("Trying GitHub again…")
                        continue
                    if choice == "local":
                        if not login:
                            self._connectFailed(
                                "Connect with GitHub first — no local account found."
                            )
                            return None
                        self._enterLocalMode(login)
                        return None
                    # Cancel: restore previous local-mode UI or plain Not connected.
                    self.connectButton.setEnabled(True)
                    if getattr(self, "_local_mode", False) and login:
                        self.connectionStatusLabel.text = (
                            "Not connected — %s (local mode)" % login
                        )
                        self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
                        self._appendFeed("Still in local mode as %s." % login)
                    else:
                        self.connectionStatusLabel.text = "Not connected"
                        self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
                        self._appendFeed("Connection cancelled.")
                    return None
                self._connectFailed(error)
                return None
            self._closeProgress()
            return session

    def _enterLocalMode(self, login: str) -> None:
        """Offline workspace: identity known, button stays Connect, local clones only."""
        user = str(login or "").strip()
        if not user:
            self._connectFailed("Connect with GitHub first — no local account found.")
            return
        self._closeProgress()
        self._local_mode = True
        self._connected = False
        self._local_project_people = []
        self._clearNotificationsDisplay()
        repos = []
        for full_name in list_local_project_full_names(user):
            repos.append(
                {
                    "full_name": full_name,
                    "private": True,
                    "can_push": True,
                    "role": "local",
                    "local_only": True,
                }
            )
        self._github_session = {"login": user, "repos": repos}
        self.connectButton.setEnabled(True)
        self.connectButton.setText("Connect with GitHub")
        self.connectionStatusLabel.text = "Not connected — %s (local mode)" % user
        self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
        self._populateProjectCombo()
        self._refreshUiState()
        self._appendFeed(
            "Local mode as %s — %d project(s) on this computer."
            % (user, len(repos))
        )

    def _switchGitHubAccount(self, login: str) -> dict | None:
        self._openProgress("GitHub", "Signing out of %s…" % login)
        try:
            self._updateProgress("Signing out of %s…" % login)
            logout_github_cli(login)
        except GitHubAuthError as error:
            self._connectFailed(error)
            return None
        self._closeProgress()
        self._appendFeed("Signed out of GitHub account %s." % login)
        return self._signInThenConnect()

    def _connectFailed(self, error) -> None:
        self._closeProgress()
        self.connectButton.setEnabled(True)
        if getattr(self, "_local_mode", False):
            login = str((self._github_session or {}).get("login") or "").strip()
            if login:
                self.connectionStatusLabel.text = (
                    "Not connected — %s (local mode)" % login
                )
                self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
                self._showGithubError(error, box=True)
                return
        self.connectionStatusLabel.text = "Not connected"
        self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
        self._showGithubError(error, box=True)

    def _showGithubError(self, error, *, box: bool = True) -> None:
        """Show a clinician-facing GitHub/Git error; unify offline / missing-project messages.

        User-triggered actions (Connect / Open / Share / …) always get feedback again on
        each click — no throttle. Background paths use ``box=False`` and may throttle feed.
        """
        text = user_facing_github_error(error)
        feed_line = text.split("\n")[0].strip() or "Something went wrong talking to GitHub."
        if is_offline_error(error) or isinstance(error, GitHubOfflineError):
            if box:
                slicer.util.warningDisplay(
                    offline_message(),
                    windowTitle="Cannot reach GitHub",
                )
            # force=True so a second Connect/Open/Share while offline still logs in the feed.
            self._appendFeed(feed_line, error=True, force=True)
            return
        if is_missing_project_error(error) or isinstance(error, GitHubMissingProjectError):
            if box:
                slicer.util.warningDisplay(
                    missing_project_message(),
                    windowTitle="Project unavailable",
                )
            self._appendFeed(feed_line, error=True, force=True)
            return
        if box:
            slicer.util.warningDisplay(text, windowTitle="GitHub")
        self._appendFeed(feed_line, error=True, force=True)

    def _showConnectRequired(self, message: str = "") -> None:
        """Button gated on live GitHub — box instead of feed (esp. local mode)."""
        text = str(message or "").strip() or "Connect with GitHub first."
        title = "Local mode" if getattr(self, "_local_mode", False) else "GitHub"
        try:
            slicer.util.warningDisplay(text, windowTitle=title)
        except TypeError:
            slicer.util.warningDisplay(text)

    def _signInThenConnect(self) -> dict | None:
        # Same instructions before and after opening the console; only the
        # primary button changes (Open sign-in window → I have signed in).
        sign_in_steps = (
            "A GitHub sign-in window will open. "
            "Complete these steps there:\n\n"
            "1. Choose Yes if asked to authenticate Git with your GitHub credentials.\n"
            "2. A one-time code is shown in that window (it is also copied to the clipboard).\n"
            "3. Press Enter to open the browser at github.com/login/device.\n"
            "4. If needed, sign in to your GitHub account in the browser "
            "(email and password, or your usual GitHub sign-in).\n"
            "5. Paste the one-time code in the browser and authorize GitHub.\n\n"
            "When that is done, click I have signed in."
        )
        # Show steps first so the sign-in console does not cover the instructions.
        prep = qt.QMessageBox(slicer.util.mainWindow())
        prep.setWindowTitle("GitHub sign-in")
        prep.setText(sign_in_steps)
        prep.setStandardButtons(qt.QMessageBox.Ok | qt.QMessageBox.Cancel)
        prep.button(qt.QMessageBox.Ok).setText("Open sign-in window")
        prep.setDefaultButton(qt.QMessageBox.Ok)
        if prep.exec_() != qt.QMessageBox.Ok:
            self.connectButton.setEnabled(True)
            self.connectionStatusLabel.text = "Not connected"
            self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
            self._appendFeed("GitHub sign-in cancelled.")
            return None

        try:
            open_login_window()
        except GitHubAuthError as error:
            self._connectFailed(error)
            return None
        self._appendFeed("GitHub sign-in window opened.")

        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle("GitHub sign-in")
        box.setText(sign_in_steps)
        box.setStandardButtons(qt.QMessageBox.Ok | qt.QMessageBox.Cancel)
        box.button(qt.QMessageBox.Ok).setText("I have signed in")
        box.setDefaultButton(qt.QMessageBox.Ok)
        if box.exec_() != qt.QMessageBox.Ok:
            self.connectButton.setEnabled(True)
            self.connectionStatusLabel.text = "Not connected"
            self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
            self._appendFeed("GitHub sign-in cancelled.")
            return None
        slicer.app.processEvents()
        login_hint = ""
        try:
            login_hint = local_cli_login() or ""
        except GitHubAuthError:
            login_hint = ""
        # Same online path + offline Try again / Local mode / Cancel.
        # allow_signin=False avoids looping back into this dialog.
        return self._connectOnlineWithOfflineFallback(login_hint, allow_signin=False)

    def _replaceSessionReposMerged(
        self, remote_repos: list | None, login: str | None = None
    ) -> list:
        """Set session repos = remote ∪ local clones (not shared). Never drop known local-only."""
        user = str(
            login
            or (getattr(self, "_github_session", None) or {}).get("login")
            or self._githubLogin()
            or ""
        ).strip()
        merged = merge_remote_and_local_repos(user, remote_repos or [])
        seen = {
            str((repo or {}).get("full_name") or "").strip().lower()
            for repo in merged
            if str((repo or {}).get("full_name") or "").strip()
        }
        # Keep prior (not shared) entries still on disk if the folder scan missed them.
        for old in (getattr(self, "_github_session", None) or {}).get("repos") or []:
            if not (old or {}).get("local_only"):
                continue
            full_name = str((old or {}).get("full_name") or "").strip()
            key = full_name.lower()
            if not full_name or key in seen:
                continue
            try:
                dest = local_project_dir(full_name, user or None)
                still_there = os.path.isdir(os.path.join(dest, ".git"))
            except (GitHubAuthError, OSError, TypeError, ValueError):
                still_there = False
            if not still_there:
                continue
            entry = dict(old)
            entry["local_only"] = True
            merged.append(entry)
            seen.add(key)
        merged.sort(key=lambda item: str((item or {}).get("full_name") or "").lower())
        previous = getattr(self, "_github_session", None) or {}
        self._github_session = {
            "login": user or previous.get("login") or "unknown",
            "repos": merged,
        }
        return merged

    def _applyGitHubSession(self, session: dict) -> None:
        self._closeProgress()
        login = session.get("login") or "unknown"
        # Merge GitHub-accessible repos with local clones; local-only → (not shared).
        merged = self._replaceSessionReposMerged(session.get("repos") or [], login)
        self._connected = True
        self._local_mode = False
        repo_count = len(merged)
        local_only = sum(1 for repo in merged if (repo or {}).get("local_only"))
        self.connectionStatusLabel.text = "Connected — %s" % login
        self.connectionStatusLabel.setStyleSheet(STATUS_OK)
        self.connectButton.setText("Disconnect")
        self._populateProjectCombo()
        self._refreshUiState()
        if local_only:
            self._appendFeed(
                "Connected as %s — %d project(s) "
                "(%d only on this computer, not on GitHub)."
                % (login, repo_count, local_only)
            )
        else:
            self._appendFeed(
                "Connected as %s — %d repository(ies) (owner or collaborator)."
                % (login, repo_count)
            )
        self._startNotificationsPolling()

    def _promptDisconnect(self) -> None:
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle("Disconnect")
        box.setText(
            "Sign out of GitHub?\n\n"
            + DISCONNECT_GITHUB_HELP
        )
        box.setStandardButtons(qt.QMessageBox.Ok | qt.QMessageBox.Cancel)
        box.button(qt.QMessageBox.Ok).setText("Sign out")
        box.setDefaultButton(qt.QMessageBox.Ok)
        if box.exec_() != qt.QMessageBox.Ok:
            return
        self._disconnectGitHub()

    def _disconnectGitHub(self) -> None:
        login = (self._github_session or {}).get("login") or ""
        self._openProgress("GitHub", "Signing out of GitHub…")
        try:
            # Scene only — project files stay on disk / GitHub.
            self._updateProgress("Unloading data from 3D Slicer…")
            self._unloadProjectSceneNodes()
            self._updateProgress("Signing out of GitHub…")
            logout_github_cli(login or None)
        except GitHubAuthError as error:
            self._closeProgress()
            self._showGithubError(error, box=True)
            return
        self._closeProgress()
        self._connected = False
        self._local_mode = False
        self._github_session = None
        self.connectButton.setText("Connect with GitHub")
        self.connectionStatusLabel.text = "Not connected"
        self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
        self._clearProjectSelection()
        self._populateProjectCombo()
        self._loaded_project_name = None
        self._local_project_path = None
        self._project_scene_node_ids = []
        self._server_pulled = False
        self._people_access_cache = {}
        self._local_project_people = []
        self._clearChangeFlags()
        try:
            self.removeObservers(self._onAssetDataModified)
        except Exception:
            pass
        self._refreshUiState()
        self._appendFeed("Disconnected and signed out of GitHub.")

    def _promptNewProjectConfig(self) -> dict | None:
        dialog = ProjectConfigDialog(slicer.util.mainWindow())
        if dialog.exec_() != qt.QDialog.Accepted:
            return None
        values = dialog.values()
        if not values["name"]:
            self._appendFeed("Project name is required.", error=True)
            return None
        return values

    def onCreateProject(self) -> None:
        try:
            if not self._connected:
                self._showConnectRequired()
                return
            missing = self._createMissingAssets()
            if missing:
                self._appendFeed("Create needs: %s." % ", ".join(missing), error=True)
                return
        except Exception as error:
            logging.exception("Create validation failed")
            self._appendFeed("Create needs: 3D Volume, Ontology map.", error=True)
            return
        volume_node = self.volumeSelector.currentNode()
        existing_seg = self.segmentationSelector.currentNode() if self.segmentationSelector else None
        name_error = self._segmentationOntologyNameError(existing_seg)
        if name_error:
            self._appendFeed(name_error, error=True)
            return
        config = self._promptNewProjectConfig()
        if config is None:
            return
        try:
            segmentation_node, created_empty = self._ensureSegmentationFromVolume(volume_node)
        except Exception as error:
            slicer.util.warningDisplay("Could not prepare the segmentation:\n%s" % error)
            self._appendFeed("Could not prepare the segmentation: %s" % error, error=True)
            return
        name_error = self._segmentationOntologyNameError(segmentation_node)
        if name_error:
            self._appendFeed(name_error, error=True)
            return
        self.createButton.setEnabled(False)
        self._appendFeed("Creating project « %s »…" % config["name"])
        self._openProgress("Create project", "Creating GitHub project…")
        created = None
        ontology_path = ""
        history = {}
        try:
            self._updateProgress("Creating GitHub project…")
            created = create_private_repository(config["name"], config["description"])
            local_path = created.get("local_path") or ""
            ontology_path = self._writeInitialProjectFiles(
                local_path,
                volume_node,
                segmentation_node,
                config["name"],
            )
            self._updateProgress("Publishing the first version…")
            commit_and_push(local_path, "Initial version")
            self._updateProgress("Preparing project info…")
            ensure_project_info_branch(created["full_name"])
            self._updateProgress("Refreshing project list…")
            history = read_project_history(local_path)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self.createButton.setEnabled(True)
            self._updateVersionActionButtons()
            self._showGithubError(error, box=True)
            return
        login = self._githubLogin()
        try:
            remote_repos = list_accessible_repos(login)
        except GitHubAuthError:
            remote_repos = [
                item
                for item in ((self._github_session or {}).get("repos") or [])
                if not (item or {}).get("local_only")
            ]
            if not any(item.get("full_name") == created["full_name"] for item in remote_repos):
                remote_repos.append(created)
        # Keep (not shared) locals — same merge as Connect / Accept invite.
        self._replaceSessionReposMerged(remote_repos, login)
        full_name = created["full_name"]
        local_path = created.get("local_path") or ""
        # Drop the previous project's Version tree — its clicks / timers must not
        # fire a Switch-version prompt against the new project.
        self._closeHistoryDialog()
        self.projectCombo.blockSignals(True)
        self._populateProjectCombo()
        restore = -1
        for index in range(_qt_combo_count(self.projectCombo)):
            try:
                data = self.projectCombo.itemData(index)
            except (AttributeError, RuntimeError, TypeError, ValueError):
                data = None
            if str(data or "").strip() == full_name:
                restore = index
                break
        if restore >= 0:
            self.projectCombo.setCurrentIndex(restore)
        self._loaded_project_name = full_name
        self._local_project_path = local_path
        self._server_pulled = True
        self.projectCombo.blockSignals(False)
        # Clear stale version id (e.g. main/2 of the source project) so history
        # table refresh does not try to checkout another tip with a Save prompt.
        self._suppress_history_selection_signal = True
        self._suppress_dirty += 1
        try:
            self._currentVersionId = None
            self._applyProjectHistoryBundle(history, follow_head=True)
            # Match Open-project naming in the scene; original files outside the project stay untouched.
            self._alignProjectAssetNodeNames(volume_node, segmentation_node, config["name"])
            self._rememberProjectSceneNodes(volume_node, segmentation_node)
            if ontology_path:
                self._setOntologyComboLoadedFilename(filename=ontology_path)
            self._clearChangeFlags()
            self._syncAssetDataObservers()
            self.createButton.setEnabled(True)
            self._closeProgress()
            self._refreshUiState()
        finally:
            self._suppress_dirty -= 1
            self._suppress_history_selection_signal = False
        self._clearChangeFlags()
        self._updateVersionActionButtons()
        self._armLoadSettle()
        self._appendFeed("Project created: %s (private, you are the owner)." % full_name)
        if created_empty:
            self._appendFeed("Empty segmentation created from the 3D volume (same dimensions).")
        if config["description"]:
            self._appendFeed("Description: %s" % config["description"])
        if local_path:
            self._appendFeed("Local folder: %s" % local_path)

    def _promptDeleteProjectChoice(self, full_name: str) -> str:
        """Return ``local``, ``remote_and_local``, or ``cancel``."""
        can_remote = self._canDeleteRemoteProject()
        local_only = self._isCurrentProjectLocalOnly()
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle("Delete project")
        box.setIcon(qt.QMessageBox.Warning)
        box.setText("Delete project %s?" % full_name)
        if can_remote:
            box.setInformativeText(
                "Choose what to remove. This cannot be undone.\n\n"
                "• This computer only — keeps the GitHub project.\n"
                "• GitHub and this computer — removes it for everyone.\n\n"
                "Project data loaded in 3D Slicer will be unloaded."
            )
            local_btn = box.addButton(
                "This computer only", qt.QMessageBox.AcceptRole
            )
            remote_btn = box.addButton(
                "GitHub and this computer", qt.QMessageBox.DestructiveRole
            )
            cancel_btn = box.addButton("Cancel", qt.QMessageBox.RejectRole)
            box.setDefaultButton(cancel_btn)
            box.exec_()
            clicked = box.clickedButton()
            if clicked == local_btn:
                return "local"
            if clicked == remote_btn:
                return "remote_and_local"
            return "cancel"
        if getattr(self, "_local_mode", False):
            box.setInformativeText(
                "Local mode — this removes the folder on this computer only.\n"
                "Connect with GitHub to delete a project on GitHub.\n\n"
                "Project data loaded in 3D Slicer will be unloaded."
            )
        elif local_only:
            box.setInformativeText(
                "This project is not on GitHub.\n\n"
                "The folder on this computer will be removed.\n"
                "Project data loaded in 3D Slicer will be unloaded."
            )
        else:
            box.setInformativeText(
                "Only the owner can delete this project on GitHub.\n\n"
                "This removes the folder on this computer only.\n"
                "The GitHub project is not deleted.\n\n"
                "Project data loaded in 3D Slicer will be unloaded."
            )
        box.setStandardButtons(qt.QMessageBox.Yes | qt.QMessageBox.No)
        box.setDefaultButton(qt.QMessageBox.No)
        if box.exec_() != qt.QMessageBox.Yes:
            return "cancel"
        return "local"

    def onDeleteProject(self) -> None:
        if not self._canDeleteProject():
            reason = self._deleteDisabledReason()
            if reason:
                self._showActionUnavailable(reason)
            return
        full_name = self._currentProjectName()
        choice = self._promptDeleteProjectChoice(full_name)
        if choice == "cancel":
            return
        delete_remote = choice == "remote_and_local"
        drop_list_entry = delete_remote or self._isCurrentProjectLocalOnly()
        local_path = self._resolveDeleteLocalPath(full_name)
        if not delete_remote and not local_path:
            try:
                slicer.util.warningDisplay(
                    "No local folder found for this project on this computer.",
                    windowTitle="Delete project",
                )
            except TypeError:
                slicer.util.warningDisplay(
                    "No local folder found for this project on this computer."
                )
            return
        self.deleteButton.setEnabled(False)
        if delete_remote:
            self._appendFeed("Deleting project %s on GitHub and this computer…" % full_name)
        else:
            self._appendFeed("Removing local copy of %s…" % full_name)
        self._openProgress("Delete project", "Deleting %s…" % full_name)
        if delete_remote:
            if not self._deleteRemoteProjectWithPermission(full_name):
                return
        try:
            if local_path:
                self._updateProgress("Removing the local folder…")
                remove_local_project_dir(local_path)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._updateVersionActionButtons()
            self._showGithubError(error, box=True)
            if delete_remote:
                # Remote already gone — still clear UI so the list matches GitHub.
                self._clearUiAfterProjectRemoved(
                    full_name, drop_list_entry=True
                )
                self._appendFeed(
                    "GitHub project deleted, but the local folder could not be removed.",
                    error=True,
                )
            return
        self._clearUiAfterProjectRemoved(full_name, drop_list_entry=drop_list_entry)
        if delete_remote:
            self._appendFeed("Project deleted on GitHub and this computer: %s" % full_name)
        else:
            self._appendFeed("Local copy removed: %s" % full_name)

    def onOpenProject(self) -> None:
        if not self._canOpenProject():
            reason = self._openDisabledReason()
            if reason:
                self._showActionUnavailable(reason)
            return
        full_name = self._currentProjectName()
        self.openButton.setEnabled(False)
        self._appendFeed("Opening project %s…" % full_name)
        # Show progress immediately — path/login checks below must not delay the box.
        self._openProgress("Open project", "Opening %s…" % full_name)
        try:
            # Already cloned → open local only (no silent fetch). Remote updates go via
            # notifications → Compare with shared. First time → clone.
            # Use session login (no network) + cheap .git check (no unpushed scan).
            login = str((self._github_session or {}).get("login") or "").strip()
            try:
                dest = local_project_dir(full_name, login or None)
                local_exists = os.path.isdir(os.path.join(dest, ".git"))
            except (GitHubAuthError, OSError, TypeError, ValueError):
                local_exists = False
            local_only = False
            for repo in (getattr(self, "_github_session", None) or {}).get("repos") or []:
                if (repo or {}).get("full_name") == full_name:
                    local_only = bool((repo or {}).get("local_only"))
                    break
            if (getattr(self, "_local_mode", False) or local_only) and not local_exists:
                self._closeProgress()
                self._updateVersionActionButtons()
                self._appendFeed(
                    "This project is not on this computer. "
                    "Connect with GitHub first to download it."
                    if not local_only
                    else "This project is not on GitHub and the local folder is missing.",
                    error=True,
                )
                return
            # (not shared) / offline local: open disk copy only — never clone/fetch.
            choice = "local" if (local_exists or local_only) else "update"
            if local_only:
                choice = "local"
            progress_label = (
                "Opening this computer's work…"
                if choice == "local"
                else "Opening %s…" % full_name
            )
            self._updateProgress(progress_label)
            # Drop previous project's scene nodes only (files stay on disk / GitHub).
            self._updateProgress("Unloading previous data from 3D Slicer…")
            self._unloadProjectSceneNodes()
            self._updateProgress(progress_label)
            local_path = open_or_update_local_project(full_name, mode=choice)
            # Reserve last progress step for history (e.g. 4/4 when vol+seg+ontology).
            loaded = self._loadOpenedProjectAssets(local_path, extra_progress_steps=1)
            bar = getattr(self, "_progressBar", None)
            total = 0
            try:
                if bar is not None:
                    total = int(bar.maximum() or 0)
            except (RuntimeError, TypeError, ValueError):
                total = 0
            if total > 0:
                self._setProgressStep(total, total, "Reading version history…")
            else:
                self._updateProgress("Reading version history…")
            history = read_project_history(local_path)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._updateVersionActionButtons()
            self._showGithubError(error, box=True)
            return
        unshared = self._historyHasUnsharedVersion(history)
        self._suppress_dirty += 1
        self._suppress_asset_ui_updates += 1
        try:
            self._loaded_project_name = full_name
            self._local_project_path = local_path
            self._server_pulled = True
            self._applyProjectHistoryBundle(history)
            self._rememberProjectSceneNodes(
                self._selectorCurrentNode("volumeSelector"),
                self._selectorCurrentNode("segmentationSelector"),
            )
            self._clearChangeFlags()
            self._unshared_version = unshared
            self._syncAssetDataObservers()
            # Always seed from local project-info first (same path as local mode /
            # not shared). Connected poll may refresh afterward if the network works.
            self._applyLocalProjectInfoSnapshot(
                local_path,
                full_name,
                disable_notifications=(
                    getattr(self, "_local_mode", False) and not self._connected
                ),
            )
            if self._connected and not local_only:
                try:
                    # Fresher role from GitHub only when people.json is readable.
                    # Missing/deleted remote → None → keep local snapshot (avoid fake Junior).
                    remote_access = remote_people_access_or_none(
                        full_name, self._githubLogin()
                    )
                    if remote_access is not None:
                        self._rememberPeopleAccess(full_name, remote_access)
                except (GitHubAuthError, OSError, RuntimeError, ValueError):
                    pass
        finally:
            self._suppress_asset_ui_updates -= 1
            self._suppress_dirty -= 1
        self._closeProgress()
        # Online Open of a real GitHub project: first Messages poll may show behind.
        if self._connected and not local_only:
            self._pending_versions_behind_hint = True
        self._refreshUiState()
        self._clearChangeFlags()
        self._unshared_version = unshared
        self._updateVersionActionButtons()
        self._armLoadSettle()
        # First clone fetched shared refs — mark versions sync current.
        if choice != "local" and full_name and self._connected and not local_only:
            self._persistReadCursor(
                full_name,
                versions_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            )
        self._appendFeed("Project opened: %s" % full_name)
        self._appendFeed("Opened this computer's copy.")
        if unshared:
            self._appendFeed("Some versions on this computer are not shared yet.")
        if loaded.get("volume"):
            self._appendFeed("Volume loaded: %s" % loaded["volume"])
        if loaded.get("segmentation"):
            self._appendFeed("Segmentation loaded: %s" % loaded["segmentation"])
        if loaded.get("ontology"):
            self._appendFeed("Ontology loaded: %s" % loaded["ontology"])
        if local_path:
            self._appendFeed("Local folder: %s" % local_path)
        count = len(history.get("commit_history") or [])
        if count:
            self._appendFeed("%d version(s) in history." % count)

