"""UI shell, dock, selectors, progress, scene helpers."""

from __future__ import annotations

class UiShellMixin:
    def __init__(self, parent=None) -> None:
        ScriptedLoadableModuleWidget.__init__(self, parent)
        VTKObservationMixin.__init__(self)
        self.logic = None
        self._currentVersionId = None
        self._rightDock = None
        self._rightDockContainer = None
        self._server_pulled = False
        self._pending_versions_behind_hint = False
        # Étape 5: Compare-and-merge lanes not yet Applied — keeps Compare with shared.
        self._pending_plan_merge_lanes = []
        self._plan_merge_queue = []
        self._ontology_document = None
        self._ontology_preset_ids = [preset_id for preset_id, _label in preset_choices()]
        self._connected = False
        self._local_mode = False
        self._loaded_project_name = None
        self._local_project_path = None
        # MRML node IDs loaded for the open CV project (scene only — not project files).
        self._project_scene_node_ids = []
        self._ontology_server_combo_index = -1
        self._project_ontology_path = None
        self._project_ontology_document = None
        self._suppress_asset_ui_updates = 0
        self._suppress_history_selection_signal = False
        self._project_history_bundle = None
        self._github_session = None
        self._progressDialog = None
        self._progressLabel = None
        self._progressBar = None
        self._progressTimer = None
        self._pulsing_progress = False
        self._unsaved_changes = False
        self._dirty_segmentation = False
        self._dirty_ontology = False
        self._unshared_version = False
        self._suppress_dirty = 0
        self._ignore_data_modified = False
        self._dirty_settle_token = 0
        self._clean_volume_id = None
        self._clean_seg_id = None
        self._dataProbeWasCollapsed = None
        self._collecting_coverage = False
        self._anatomyCoverageTimer = None
        self._painted_ids_cache_key = None
        self._painted_ids_cache = set()
        self._people_access_cache = {}
        self._local_project_people = []
        self._notifications = []
        self._notification_invites = []
        self._notification_activity = []
        self._notificationsTimer = None
        self._refreshing_notifications = False
        self._notificationsProcess = None
        self._notificationFetchQueue = []
        self._notificationFetchResults = []
        self._notificationFetchAnnounce = False
        self._notificationFetchKind = ""
        self._notificationFetchProject = ""
        self._invite_read_ids = set()
        self._reads_by_project = {}
        self._project_reads = {}
        self._messageSendActivity = []
        self._messageSendReads = {}
        self._messageSendPresence = {}
        self._project_presence = {}
        self._presence_last_publish_mono = 0.0
        self._people_dialog_open = False
        self._task_dialog_open = False
        self._open_task_dialog = None
        self._task_anchor_picking = False
        self._task_anchor_pick_done = False
        self._notifications_popup_open = False
        self._ontology_graph_pending = False
        self._messages = []
        self._project_tasks = []
        self._project_activity = []
        self._messagesTimer = None
        self._refreshing_messages = False
        self._sending_message = False
        self._messages_unread = 0
        self._messages_project = ""
        self._messagesProcess = None
        self._messagesFetchProject = ""
        self._messageSendQueue = []
        self._messageSendProcess = None
        self._messageSendPhase = ""
        self._messageSendCurrent = None
        self._messageSendProject = ""
        self._messageSendAttempt = 0
        self._messageSendExisting = []
        self._messageSendTasks = []
        # Parked chat while combo is not on the open project (None / other).
        self._open_project_chat_stash = None

    def setup(self) -> None:
        try:
            self._setupUi()
        except Exception as error:
            import traceback
            import logging as _logging
            import slicer as _slicer

            _logging.error(
                "CollaborativeVersioning setup failed: %s", traceback.format_exc()
            )
            _slicer.util.errorDisplay("BRAVIS UI failed to load:\n%s" % error)
            raise

    def _setupUi(self) -> None:
        _bindIceClinicTheme()
        self._clearLayout()
        self.logic = CollaborativeVersioningLogic()
        self.logic.setWidget(self)
        self._buildLeftPanel()
        self._buildRightDock()
        self._connected = False
        self._local_mode = False
        self.connectionStatusLabel.text = "Not connected"
        self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
        self._applyDisconnectedUi()
        self.setupDeveloperSection()
        if getattr(self, "reloadCollapsibleButton", None) is not None:
            self.reloadCollapsibleButton.collapsed = True

    def _clearLayout(self) -> None:
        self._stopNotificationsPolling()
        self._stopMessagesPolling()
        self._disconnectProjectAssetSignals()
        while self.layout.count():
            item = self.layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _closeLogicDialogs(self) -> None:
        if not self.logic:
            return
        for attribute_name in ("dependencyDialog", "historyDialog"):
            dialog = getattr(self.logic, attribute_name, None)
            if dialog is not None:
                dialog.close()
                dialog.deleteLater()
                setattr(self.logic, attribute_name, None)
        self.logic._dependencyCanvas = None
        self.logic._historyCanvas = None

    def _buildLeftPanel(self) -> None:
        connexionButton = ctk.ctkCollapsibleButton()
        connexionButton.text = "Connection"
        connexionButton.collapsed = False
        self.connexionButton = connexionButton
        self.layout.addWidget(connexionButton)
        connexionLayout = qt.QVBoxLayout(connexionButton)
        connexionLayout.setSpacing(8)
        connexionLayout.setContentsMargins(8, 8, 8, 10)

        connectRow = qt.QWidget()
        connectRowLayout = qt.QVBoxLayout(connectRow)
        connectRowLayout.setContentsMargins(0, 0, 0, 0)
        connectRowLayout.setSpacing(6)
        connectButtons = qt.QWidget()
        connectButtonsLayout = qt.QHBoxLayout(connectButtons)
        connectButtonsLayout.setContentsMargins(0, 0, 0, 0)
        connectButtonsLayout.setSpacing(6)
        self.connectButton = qt.QPushButton("Connect with GitHub")
        self.connectButton.setStyleSheet(BTN_CONNECT)
        self.connectButton.setMinimumHeight(32)
        self.connectButton.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
        self.notificationsBell = qt.QPushButton()
        self.notificationsBell.setToolTip("Notifications")
        self.notificationsBell.setStyleSheet(BTN_NOTIFICATIONS)
        self.notificationsBell.setFixedSize(36, 32)
        self.notificationsBell.setIcon(qt.QIcon(notification_bell_url()))
        self.notificationsBell.setIconSize(qt.QSize(18, 18))
        self.notificationsBell.setEnabled(False)
        self.notificationsBadge = qt.QLabel(self.notificationsBell)
        self.notificationsBadge.setAlignment(qt.Qt.AlignCenter)
        self.notificationsBadge.setFixedSize(16, 16)
        self.notificationsBadge.move(20, 0)
        self.notificationsBadge.setStyleSheet(NOTIFICATIONS_BADGE_STYLE)
        try:
            self.notificationsBadge.setAttribute(qt.Qt.WA_TransparentForMouseEvents, True)
        except (AttributeError, TypeError, RuntimeError):
            pass
        self.notificationsBadge.hide()
        self.notificationsBehindBadge = qt.QLabel(self.notificationsBell)
        self.notificationsBehindBadge.setAlignment(qt.Qt.AlignCenter)
        self.notificationsBehindBadge.setFixedSize(16, 16)
        self.notificationsBehindBadge.move(20, 16)
        self.notificationsBehindBadge.setText("⚠")
        self.notificationsBehindBadge.setToolTip(
            "Local project is not aligned with the remote copy"
        )
        self.notificationsBehindBadge.setStyleSheet(
            "QLabel { background: transparent; color: #f59e0b; font-size: 13px; border: none; }"
        )
        try:
            self.notificationsBehindBadge.setAttribute(
                qt.Qt.WA_TransparentForMouseEvents, True
            )
        except (AttributeError, TypeError, RuntimeError):
            pass
        self.notificationsBehindBadge.hide()
        connectButtonsLayout.addWidget(self.connectButton, 1)
        connectButtonsLayout.addWidget(self.notificationsBell, 0)
        self.connectionStatusLabel = qt.QLabel("Not connected")
        self.connectionStatusLabel.setStyleSheet(STATUS_NEUTRAL)
        self.connectionStatusLabel.setWordWrap(True)
        connectRowLayout.addWidget(connectButtons)
        connectRowLayout.addWidget(self.connectionStatusLabel)
        connexionLayout.addWidget(connectRow)

        projectButton = ctk.ctkCollapsibleButton()
        projectButton.text = "Active project"
        projectButton.collapsed = False
        self.projectButton = projectButton
        self.layout.addWidget(projectButton)
        projectLayout = qt.QVBoxLayout(projectButton)
        projectLayout.setSpacing(10)

        sourceForm = qt.QFormLayout()
        sourceForm.setSpacing(8)
        sourceForm.setRowWrapPolicy(qt.QFormLayout.WrapAllRows)

        self.projectCombo = qt.QComboBox()
        self.projectCombo.setStyleSheet(FIELD_STYLE)
        self._makeComboShrinkable(self.projectCombo)
        self.projectCombo.addItem(PROJECT_NONE_LABEL)
        self.projectCombo.setCurrentIndex(0)
        sourceForm.addRow("Project:", self.projectCombo)
        projectLayout.addLayout(sourceForm)

        assetsForm = qt.QFormLayout()
        assetsForm.setSpacing(8)
        assetsForm.setRowWrapPolicy(qt.QFormLayout.WrapAllRows)

        self.volumeSelector = slicer.qMRMLNodeComboBox()
        self._configureDataNodeSelector(
            self.volumeSelector,
            ["vtkMRMLScalarVolumeNode"],
            none_enabled=True,
            hide_labelmaps=True,
        )
        assetsForm.addRow("3D Volume:", self.volumeSelector)

        self.segmentationSelector = slicer.qMRMLNodeComboBox()
        self._configureDataNodeSelector(
            self.segmentationSelector,
            ["vtkMRMLSegmentationNode", "vtkMRMLLabelMapVolumeNode"],
            none_enabled=True,
        )
        assetsForm.addRow("Segmentation:", self.segmentationSelector)

        ontologyPanel = qt.QWidget()
        ontologyRow = qt.QHBoxLayout(ontologyPanel)
        ontologyRow.setContentsMargins(0, 0, 0, 0)
        ontologyRow.setSpacing(4)

        self.ontologyPresetCombo = qt.QComboBox()
        self.ontologyPresetCombo.addItem(ONTOLOGY_COMBO_NONE_LABEL)
        for _preset_id, label in preset_choices():
            self.ontologyPresetCombo.addItem(label)
        self.ontologyPresetCombo.setStyleSheet(FIELD_STYLE)
        self._makeComboShrinkable(self.ontologyPresetCombo)
        self.ontologyPresetCombo.setCurrentIndex(ONTOLOGY_COMBO_NONE_INDEX)
        ontologyRow.addWidget(self.ontologyPresetCombo, 1)

        # One gear menu instead of four separate Help / Load / Edit / Export buttons.
        self.ontologyMenuButton = qt.QToolButton()
        self.ontologyMenuButton.setText("⚙")
        self.ontologyMenuButton.setToolTip("Ontology options")
        self.ontologyMenuButton.setPopupMode(qt.QToolButton.InstantPopup)
        self.ontologyMenuButton.setAutoRaise(True)
        self.ontologyMenuButton.setStyleSheet(
            "QToolButton { font-size: 14px; padding: 2px 6px; border: 1px solid palette(mid); "
            "border-radius: 4px; }"
            "QToolButton::menu-indicator { image: none; width: 0; }"
            "QToolButton:hover { border-color: %s; }" % (ACCENT_ICE or "#5b9fd4")
        )
        ontologyMenu = qt.QMenu(self.ontologyMenuButton)
        self.ontologyHelpAction = ontologyMenu.addAction("Help…")
        self.ontologyLoadAction = ontologyMenu.addAction("Load JSON…")
        self.ontologyEditAction = ontologyMenu.addAction("Edit…")
        self.ontologyExportAction = ontologyMenu.addAction("Export JSON…")
        self.ontologyMenuButton.setMenu(ontologyMenu)
        ontologyRow.addWidget(self.ontologyMenuButton, 0)

        assetsForm.addRow("Ontology map (JSON):", ontologyPanel)
        projectLayout.addLayout(assetsForm)

        actionsRow = qt.QHBoxLayout()
        actionsRow.setSpacing(6)
        actionsRow.setContentsMargins(0, 0, 0, 0)
        leftCol = qt.QVBoxLayout()
        leftCol.setSpacing(6)
        leftCol.setContentsMargins(0, 0, 0, 0)
        rightCol = qt.QVBoxLayout()
        rightCol.setSpacing(6)
        rightCol.setContentsMargins(0, 0, 0, 0)
        self.createButton = qt.QPushButton("Create")
        self.peopleButton = qt.QPushButton("People")
        self.deleteButton = qt.QPushButton("Delete")
        self.openButton = qt.QPushButton("Open")
        self.saveVersionButton = qt.QPushButton("Save")
        self.shareButton = qt.QPushButton("Share")
        self.createButton.setStyleSheet(BTN_CREATE)
        self.peopleButton.setStyleSheet(BTN_PEOPLE)
        self.deleteButton.setStyleSheet(BTN_DELETE)
        self.openButton.setStyleSheet(BTN_PULL)
        self.saveVersionButton.setStyleSheet(BTN_SAVE_VERSION)
        self.shareButton.setStyleSheet(BTN_PUSH)
        self.createButton.setToolTip("Create a new project")
        self.peopleButton.setToolTip("See who is on this project")
        self.deleteButton.setToolTip("Delete this project (owner only)")
        self.openButton.setToolTip("Open a selected project that is not loaded yet")
        self.saveVersionButton.setToolTip(
            "Save a version locally (on main or another branch)"
        )
        self.shareButton.setToolTip(
            "Publish the current branch to the shared project"
        )
        for btn in (self.createButton, self.peopleButton, self.deleteButton):
            btn.setEnabled(False)
            btn.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
            leftCol.addWidget(btn)
        for btn in (self.openButton, self.saveVersionButton, self.shareButton):
            btn.setEnabled(False)
            btn.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
            rightCol.addWidget(btn)
        actionsRow.addLayout(leftCol, 1)
        actionsRow.addLayout(rightCol, 1)
        projectLayout.addLayout(actionsRow)

        # Compare mode replaces Active project in the left panel (hidden until Compare).
        self.compareButton = ctk.ctkCollapsibleButton()
        self.compareButton.text = "Compare and Merge"
        self.compareButton.collapsed = False
        self.compareButton.setVisible(False)
        self.layout.addWidget(self.compareButton)
        compareLayout = qt.QVBoxLayout(self.compareButton)
        compareLayout.setSpacing(8)
        compareLayout.setContentsMargins(8, 8, 8, 10)
        self.comparePanel = MergeCompare.MergeComparePanel()
        self.comparePanel.prevButton.clicked.connect(self._mergeComparePrev)
        self.comparePanel.nextButton.clicked.connect(self._mergeCompareNext)
        self.comparePanel.showAllCheck.toggled.connect(self._mergeCompareSetShowAll)
        self.comparePanel.show3dCheck.toggled.connect(self._mergeCompareSetShow3d)
        self.comparePanel.showCubeDiffsCheck.toggled.connect(
            self._mergeCompareSetShowCubeDiffs
        )
        self.comparePanel.autoSelectCheck.toggled.connect(
            self._mergeCompareSetAutoSelect
        )
        self.comparePanel.applyMergeButton.clicked.connect(self._mergeCompareApply)
        self.comparePanel.quitButton.clicked.connect(self._exitMergeCompare)
        self.comparePanel.segmentList.currentRowChanged.connect(
            self._mergeCompareListRowChanged
        )
        compareLayout.addWidget(self.comparePanel)

        self._buildMessagesSection()

        self.layout.addStretch(1)

        self.connectButton.connect("clicked()", self.onConnect)
        self.notificationsBell.connect("clicked()", self._onNotificationsBellClicked)
        self.projectCombo.connect("currentIndexChanged(int)", self.onProjectChanged)
        self.ontologyPresetCombo.connect("currentIndexChanged(int)", self.onOntologyPresetChanged)
        self.ontologyHelpAction.connect("triggered()", self.onOntologyJsonHelp)
        self.ontologyLoadAction.connect("triggered()", self.onLoadOntologyJson)
        self.ontologyEditAction.connect("triggered()", self.onEditOntology)
        self.ontologyExportAction.connect("triggered()", self.onExportOntologyJson)
        self.createButton.connect("clicked()", self.onCreateProject)
        self.openButton.connect("clicked()", self.onOpenProject)
        self.saveVersionButton.connect("clicked()", self.onSaveVersion)
        self.shareButton.connect("clicked()", self.onShare)
        self.peopleButton.connect("clicked()", self.onPeople)
        self.deleteButton.connect("clicked()", self.onDeleteProject)
        self.messagesSend.connect("clicked()", self._onSendMessage)
        self.messagesInput.connect("returnPressed()", self._onSendMessage)
        self.messagesTaskButton.connect("clicked()", self.onOpenTask)
        self.volumeSelector.connect("currentNodeChanged(vtkMRMLNode*)", self._onVolumeAssetChanged)
        self.segmentationSelector.connect("currentNodeChanged(vtkMRMLNode*)", self._onSegmentationAssetChanged)

    def _configureDataNodeSelector(self, selector, node_types, none_enabled=False, hide_labelmaps=False) -> None:
        """Existing scene nodes only (no create/delete entries). Default selection is None."""
        selector.setMRMLScene(slicer.mrmlScene)
        selector.nodeTypes = node_types
        selector.addEnabled = False
        selector.removeEnabled = False
        selector.editEnabled = False
        selector.renameEnabled = False
        selector.noneEnabled = none_enabled
        if hide_labelmaps and hasattr(selector, "hideChildNodeTypes"):
            # Hide segmentation labelmaps only. Do not use addAttribute("LabelMap"):
            # that filter hides every volume that does not have the attribute set.
            selector.hideChildNodeTypes = ["vtkMRMLLabelMapVolumeNode"]
        if hasattr(selector, "selectNodeUponCreation"):
            selector.selectNodeUponCreation = False
        if none_enabled and hasattr(selector, "noneDisplay"):
            selector.noneDisplay = PROJECT_NONE_LABEL
        selector.setStyleSheet(FIELD_STYLE)
        self._makeComboShrinkable(selector)
        selector.setCurrentNode(None)

    def _makeComboShrinkable(self, widget) -> None:
        """Stop long item names from locking the left panel width."""
        widget.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Fixed)
        if hasattr(widget, "setSizeAdjustPolicy"):
            widget.setSizeAdjustPolicy(qt.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        if hasattr(widget, "setMinimumContentsLength"):
            widget.setMinimumContentsLength(6)

    def _projectFileStem(self, project_name: str) -> str:
        return "".join(
            c if c.isalnum() or c in "-_" else "_" for c in (project_name or "project")
        ).strip("_") or "project"

    def _alignProjectAssetNodeNames(self, volume_node, segmentation_node, project_name: str) -> None:
        """Rename MRML nodes to match project file stems (scene only — never renames disk sources)."""
        stem = self._projectFileStem(project_name)
        volume_name = "%s_volume" % stem
        segmentation_name = "%s_segmentation" % stem
        try:
            if volume_node is not None and hasattr(volume_node, "SetName"):
                if str(volume_node.GetName() or "") != volume_name:
                    volume_node.SetName(volume_name)
            if segmentation_node is not None and hasattr(segmentation_node, "SetName"):
                if str(segmentation_node.GetName() or "") != segmentation_name:
                    segmentation_node.SetName(segmentation_name)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            logging.exception("Could not align project asset node names")

    def _rightDockUiAlive(self) -> bool:
        return (
            _qt_widget_is_valid(getattr(self, "_rightDock", None))
            and _qt_widget_is_valid(getattr(self, "btnDependencyGraph", None))
            and _qt_widget_is_valid(getattr(self, "btnHistoryGraph", None))
        )

    def _teardownRightDock(self) -> None:
        table = getattr(self, "historyTableWidget", None)
        if table is not None:
            try:
                table.disconnect("itemSelectionChanged()", self.onHistorySelectionChanged)
            except (RuntimeError, ValueError, TypeError):
                pass
        for button, slot in (
            (getattr(self, "btnDependencyGraph", None), self.onOpenDependencyGraph),
            (getattr(self, "btnHistoryGraph", None), self.onOpenHistoryGraph),
        ):
            if button is None:
                continue
            try:
                button.disconnect("clicked()", slot)
            except (RuntimeError, ValueError, TypeError):
                pass
        self.btnDependencyGraph = None
        self.btnHistoryGraph = None
        self.feedTextEdit = None
        self.feedClearButton = None
        self.historyTableWidget = None
        self.historyPlaceholder = None
        self._dockLockBanner = None
        self._dockGraphsTitle = None
        self._dockHistoryTitle = None
        self._dockActivityTitle = None
        self._dockSeparator = None
        self._rightDockContainer = None

    def _blockProjectAssetSignals(self, blocked: bool) -> None:
        for name in ("volumeSelector", "segmentationSelector"):
            selector = getattr(self, name, None)
            if _qt_widget_is_valid(selector):
                selector.blockSignals(blocked)

    def _refreshProjectAssetUi(self) -> None:
        if not self._hasWorkspaceSession() or self._suppress_asset_ui_updates > 0:
            return
        if not _qt_widget_is_valid(getattr(self, "openButton", None)):
            return
        self._updateVersionActionButtons()
        self._updateRightDockAvailability()

    def _hideLoadedProjectAssetFields(self) -> None:
        """Clear asset selectors only — keep scene nodes + ontology stash for restore."""
        self._suppress_dirty += 1
        self._suppress_asset_ui_updates += 1
        self._blockProjectAssetSignals(True)
        try:
            if _qt_widget_is_valid(getattr(self, "volumeSelector", None)):
                self.volumeSelector.setCurrentNode(None)
            if _qt_widget_is_valid(getattr(self, "segmentationSelector", None)):
                self.segmentationSelector.setCurrentNode(None)
            # Working ontology for UI only; keep _project_ontology_* for the open project.
            self._ontology_document = None
            if self.logic and getattr(self.logic, "_dependencyCanvas", None):
                self.logic._dependencyCanvas.set_specs(
                    [],
                    graph_title="Ontology",
                    graph_description="Open the selected project to load assets.",
                    painted_ids=[],
                )
            # Drop the open-project ontology row from the combo so it cannot be
            # re-selected while browsing another project — stash path/doc stays.
            combo = getattr(self, "ontologyPresetCombo", None)
            idx = int(getattr(self, "_ontology_server_combo_index", -1) or -1)
            if _qt_widget_is_valid(combo) and idx >= 0:
                combo.blockSignals(True)
                try:
                    if idx < _qt_combo_count(combo):
                        combo.removeItem(idx)
                    self._ontology_server_combo_index = -1
                finally:
                    combo.blockSignals(False)
            self._setOntologyComboNone()
        finally:
            self._blockProjectAssetSignals(False)
            self._suppress_asset_ui_updates -= 1
            self._suppress_dirty -= 1

    def _restoreLoadedProjectAssetFields(self) -> None:
        """Put back volume / segmentation / ontology for the project still in the scene."""
        self._suppress_dirty += 1
        self._suppress_asset_ui_updates += 1
        self._blockProjectAssetSignals(True)
        try:
            scene = slicer.mrmlScene
            volume_node = None
            segmentation_node = None
            for node_id in list(getattr(self, "_project_scene_node_ids", None) or []):
                try:
                    node = scene.GetNodeByID(node_id) if node_id else None
                except (AttributeError, RuntimeError, TypeError, ValueError):
                    node = None
                if node is None:
                    continue
                try:
                    class_name = str(node.GetClassName() or "")
                except (AttributeError, RuntimeError, TypeError, ValueError):
                    class_name = ""
                if "Segmentation" in class_name or "LabelMap" in class_name:
                    segmentation_node = node
                else:
                    volume_node = node
            if _qt_widget_is_valid(getattr(self, "volumeSelector", None)):
                self.volumeSelector.setCurrentNode(volume_node)
            if _qt_widget_is_valid(getattr(self, "segmentationSelector", None)):
                self.segmentationSelector.setCurrentNode(segmentation_node)
            document = getattr(self, "_project_ontology_document", None)
            path = getattr(self, "_project_ontology_path", None)
            if document is None and path and os.path.isfile(path):
                try:
                    document = load_ontology_file(path)
                    self._project_ontology_document = document
                except (OSError, ValueError):
                    document = None
            if path and getattr(self, "_ontology_server_combo_index", -1) < 0:
                self._setOntologyComboLoadedFilename(
                    document=document, filename=path
                )
            elif getattr(self, "_ontology_server_combo_index", -1) >= 0:
                combo = getattr(self, "ontologyPresetCombo", None)
                if _qt_widget_is_valid(combo):
                    combo.blockSignals(True)
                    try:
                        combo.setCurrentIndex(self._ontology_server_combo_index)
                    finally:
                        combo.blockSignals(False)
            if document is not None:
                self._ontology_document = document
                self._applyOntologyGraph(document)
                self._updateRightDockAvailability()
            else:
                self._ontology_document = None
        finally:
            self._blockProjectAssetSignals(False)
            self._suppress_asset_ui_updates -= 1
            self._suppress_dirty -= 1

    def _syncAssetFieldsToProjectSelection(self) -> None:
        """Selectors + chat follow the combo; restored only for the open project."""
        loaded = str(getattr(self, "_loaded_project_name", None) or "").strip()
        if not loaded:
            return
        selected = self._currentProjectName() if self._hasSelectedProject() else ""
        if selected and selected.lower() == loaded.lower():
            self._restoreLoadedProjectAssetFields()
            self._restoreParkedOpenProjectChatUi()
        else:
            self._hideLoadedProjectAssetFields()
            self._parkOpenProjectChatUi()

    def _rememberProjectSceneNodes(self, volume_node=None, segmentation_node=None) -> None:
        """Track which scene nodes belong to the open CV project (for later unload).

        Order is segmentation then volume so unload can drop the seg first.
        """
        ids = []
        seen = set()
        for node in (segmentation_node, volume_node):
            if node is None or not hasattr(node, "GetID"):
                continue
            try:
                node_id = str(node.GetID() or "").strip()
            except (AttributeError, RuntimeError, TypeError, ValueError):
                continue
            if not node_id or node_id in seen:
                continue
            seen.add(node_id)
            ids.append(node_id)
        self._project_scene_node_ids = ids

    def _projectSceneNodesToUnload(self) -> list:
        """MRML nodes from the open project only — never unrelated Slicer data.

        Segmentation is listed before volume.
        """
        scene = slicer.mrmlScene
        nodes = []
        seen = set()

        def _append(node) -> None:
            if node is None:
                return
            try:
                current_id = str(node.GetID() or "")
            except (AttributeError, RuntimeError, TypeError, ValueError):
                return
            if current_id and current_id not in seen:
                seen.add(current_id)
                nodes.append(node)

        for node_id in list(getattr(self, "_project_scene_node_ids", None) or []):
            try:
                node = scene.GetNodeByID(node_id) if node_id else None
            except (AttributeError, RuntimeError, TypeError, ValueError):
                node = None
            _append(node)
        # Fallback if IDs were not tracked (e.g. session started before this feature).
        if not nodes and (
            getattr(self, "_loaded_project_name", None)
            or getattr(self, "_local_project_path", None)
        ):
            for selector_name in ("segmentationSelector", "volumeSelector"):
                _append(self._selectorCurrentNode(selector_name))
        # Prefer segmentation before volume even if stored order was wrong.
        def _unload_rank(node) -> int:
            try:
                class_name = str(node.GetClassName() or "")
            except (AttributeError, RuntimeError, TypeError, ValueError):
                class_name = ""
            if "Segmentation" in class_name:
                return 0
            if "LabelMap" in class_name:
                return 1
            return 2

        nodes.sort(key=_unload_rank)
        return nodes

    def _unloadProjectSceneNodes(self) -> int:
        """Remove open-project data from the Slicer scene only (segmentation, then volume).

        Local/remote project files on disk or GitHub are left untouched.
        Returns how many nodes were removed.
        """
        nodes = self._projectSceneNodesToUnload()
        self._suppress_dirty += 1
        self._suppress_asset_ui_updates += 1
        self._blockProjectAssetSignals(True)
        removed = 0
        try:
            if _qt_widget_is_valid(getattr(self, "segmentationSelector", None)):
                self.segmentationSelector.setCurrentNode(None)
            if _qt_widget_is_valid(getattr(self, "volumeSelector", None)):
                self.volumeSelector.setCurrentNode(None)
            scene = slicer.mrmlScene
            for node in nodes:
                try:
                    scene.RemoveNode(node)
                    removed += 1
                    slicer.app.processEvents()
                except (AttributeError, RuntimeError, TypeError, ValueError):
                    logging.exception("Could not unload a project scene node")
            self._project_scene_node_ids = []
            self._clearOntologyDocument()
            self._removeServerOntologyComboEntry()
            self._setOntologyComboNone()
        finally:
            self._blockProjectAssetSignals(False)
            self._suppress_asset_ui_updates -= 1
            self._suppress_dirty -= 1
        return removed

    def _setProjectAssetFieldsEnabled(self, enabled: bool) -> None:
        self.volumeSelector.setEnabled(enabled)
        self.segmentationSelector.setEnabled(enabled)
        self.ontologyPresetCombo.setEnabled(enabled)
        menu_btn = getattr(self, "ontologyMenuButton", None)
        if menu_btn is not None:
            menu_btn.setEnabled(True)
        # Help stays available; Load / Edit / Export follow the project section.
        help_action = getattr(self, "ontologyHelpAction", None)
        if help_action is not None:
            help_action.setEnabled(True)
        for name in ("ontologyLoadAction", "ontologyEditAction", "ontologyExportAction"):
            action = getattr(self, name, None)
            if action is not None:
                action.setEnabled(bool(enabled))

    def _buildRightDock(self) -> None:
        mainWin = slicer.util.mainWindow()
        self._teardownRightDock()
        for oldDock in mainWin.findChildren(qt.QDockWidget, "CollaborativeVersioning_RightDock"):
            mainWin.removeDockWidget(oldDock)
            oldDock.deleteLater()
        self._rightDock = None

        self._rightDock = qt.QDockWidget("BRAVIS — Collaborative mode", mainWin)
        self._rightDock.setObjectName("CollaborativeVersioning_RightDock")
        self._rightDock.setAllowedAreas(qt.Qt.RightDockWidgetArea)
        self._rightDock.setStyleSheet(DOCK_STYLE)

        container = qt.QWidget()
        self._rightDockContainer = container
        container.setStyleSheet(DOCK_STYLE)
        layout = qt.QVBoxLayout(container)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        self._dockLockBanner = qt.QLabel("Locked — connect to the server first.")
        self._dockLockBanner.setWordWrap(True)
        self._dockLockBanner.setStyleSheet(DOCK_LOCK_BANNER_STYLE)
        self._dockLockBanner.setVisible(False)
        layout.addWidget(self._dockLockBanner)

        self._dockGraphsTitle = qt.QLabel("VISUAL EXPLORATION")
        self._dockGraphsTitle.setStyleSheet(SECTION_TITLE_STYLE)
        layout.addWidget(self._dockGraphsTitle)

        self.btnDependencyGraph = qt.QPushButton("View anatomy tree")
        self.btnDependencyGraph.setStyleSheet(BTN_DEPENDENCY)
        layout.addWidget(self.btnDependencyGraph)

        self.btnHistoryGraph = qt.QPushButton("View version tree")
        self.btnHistoryGraph.setStyleSheet(BTN_HISTORY)
        layout.addWidget(self.btnHistoryGraph)

        self._dockHistoryTitle = qt.QLabel("VERSION HISTORY")
        self._dockHistoryTitle.setStyleSheet(SECTION_TITLE_STYLE)
        layout.addWidget(self._dockHistoryTitle)

        self.checkedOutLabel = qt.QLabel("")
        self.checkedOutLabel.setWordWrap(True)
        self.checkedOutLabel.setStyleSheet(CHECKED_OUT_LABEL_STYLE)
        self.checkedOutLabel.setVisible(False)
        layout.addWidget(self.checkedOutLabel)

        self.historyPlaceholder = qt.QLabel(
            "Version history appears after you create or open a project."
        )
        self.historyPlaceholder.setWordWrap(True)
        self.historyPlaceholder.setStyleSheet(PLACEHOLDER_STYLE)
        layout.addWidget(self.historyPlaceholder)

        self.historyTableWidget = qt.QTableWidget()
        self.historyTableWidget.setColumnCount(4)
        self.historyTableWidget.setHorizontalHeaderLabels(["Version", "Date", "Author", "Message"])
        self.historyTableWidget.setAlternatingRowColors(True)
        self.historyTableWidget.setSelectionBehavior(qt.QAbstractItemView.SelectRows)
        self.historyTableWidget.setSelectionMode(qt.QAbstractItemView.SingleSelection)
        self.historyTableWidget.setEditTriggers(qt.QAbstractItemView.NoEditTriggers)
        self.historyTableWidget.setStyleSheet(TABLE_STYLE)
        self.historyTableWidget.verticalHeader().setVisible(False)
        self.historyTableWidget.horizontalHeader().setStretchLastSection(True)
        self.historyTableWidget.setMinimumHeight(130)
        self.historyTableWidget.setMaximumHeight(180)
        self.historyTableWidget.setVisible(False)
        layout.addWidget(self.historyTableWidget)

        separator = qt.QFrame()
        separator.setFrameShape(qt.QFrame.HLine)
        separator.setFrameShadow(qt.QFrame.Plain)
        separator.setStyleSheet(SEPARATOR_STYLE)
        self._dockSeparator = separator
        layout.addWidget(separator)

        self._dockActivityTitle = qt.QLabel("LIVE ACTIVITY FEED")
        self._dockActivityTitle.setStyleSheet(SECTION_TITLE_STYLE)
        self._dockFeedHeader = qt.QWidget()
        feedHeaderLayout = qt.QHBoxLayout(self._dockFeedHeader)
        feedHeaderLayout.setContentsMargins(0, 0, 0, 0)
        feedHeaderLayout.setSpacing(6)
        feedHeaderLayout.addWidget(self._dockActivityTitle, 1)
        self.feedClearButton = qt.QPushButton("Clear")
        self.feedClearButton.setToolTip("Clear the activity feed")
        self.feedClearButton.setStyleSheet(BTN_SECONDARY + " font-size: 9px; padding: 2px 8px;")
        self.feedClearButton.setSizePolicy(qt.QSizePolicy.Fixed, qt.QSizePolicy.Fixed)
        feedHeaderLayout.addWidget(self.feedClearButton, 0)
        layout.addWidget(self._dockFeedHeader)

        self.feedTextEdit = qt.QTextEdit()
        self.feedTextEdit.setReadOnly(True)
        self.feedTextEdit.setStyleSheet(FEED_STYLE)
        layout.addWidget(self.feedTextEdit, 1)

        self._rightDock.setWidget(container)
        mainWin.addDockWidget(qt.Qt.RightDockWidgetArea, self._rightDock)

        self.btnDependencyGraph.connect("clicked()", self.onOpenDependencyGraph)
        self.btnHistoryGraph.connect("clicked()", self.onOpenHistoryGraph)
        self.historyTableWidget.connect("itemSelectionChanged()", self.onHistorySelectionChanged)
        self.feedClearButton.connect("clicked()", self._clearActivityFeed)
        self._setRightDockLocked(True)

    def _applyDockGraphButtonsLocked(self) -> None:
        for button in (
            getattr(self, "btnDependencyGraph", None),
            getattr(self, "btnHistoryGraph", None),
        ):
            if _qt_widget_is_valid(button):
                button.setStyleSheet(DOCK_BTN_LOCKED_STYLE)
                button.setEnabled(False)

    def _styleDockGraphButton(self, button, enabled: bool, active_style: str) -> None:
        if not _qt_widget_is_valid(button):
            return
        try:
            button.setEnabled(enabled)
            button.setStyleSheet(active_style if enabled else DOCK_BTN_LOCKED_STYLE)
            button.update()
        except (RuntimeError, ValueError):
            pass

    def _shaAndLaneForVersion(self, version_id: str) -> tuple[str, str]:
        vid = str(version_id or "").strip()
        if not vid:
            return "", "main"
        bundle = getattr(self, "_project_history_bundle", None) or {}
        sha = str((bundle.get("sha_by_id") or {}).get(vid) or "").strip()
        lane = "main"
        for spec in bundle.get("version_specs") or []:
            if str((spec or {}).get("id") or "") == vid:
                lane = str((spec or {}).get("branch") or "main") or "main"
                break
        return sha, lane

    def _currentRemoteRepo(self) -> dict | None:
        if not self._hasSelectedProject():
            return None
        session = getattr(self, "_github_session", None) or {}
        name = self._currentProjectName()
        for repo in session.get("repos") or []:
            if repo.get("full_name") == name:
                return repo
        return None

    def _projectUsesLocalInfoOnly(self) -> bool:
        """No remote project-info poll: offline local mode, or Connected (not shared) project."""
        if getattr(self, "_local_mode", False) and not self._connected:
            return True
        return self._isCurrentProjectLocalOnly()

    def _refreshUiState(self) -> None:
        if self._connected:
            self._setNotificationsEnabled(True)
            self._setRightDockLocked(False)
            self._setActiveProjectSectionEnabled(True)
            self._setMessagesSectionEnabled(True)
            self._syncMessagesPolling()
            self._updateCommitHistoryPanel()
            self._updateVersionActionButtons()
            # Keep Version tree / Anatomy buttons in sync when selection leaves the open project.
            self._updateRightDockAvailability()
            return
        if getattr(self, "_local_mode", False):
            self._applyLocalModeUi()
            return
        self._applyDisconnectedUi()

    def _setRightDockLocked(self, locked: bool) -> None:
        if getattr(self, "_dockLockBanner", None):
            self._dockLockBanner.setVisible(locked)
        if getattr(self, "_rightDock", None):
            self._rightDock.setStyleSheet(DOCK_WIDGET_LOCKED_STYLE if locked else "")
        if getattr(self, "_rightDockContainer", None):
            self._rightDockContainer.setStyleSheet(DOCK_LOCKED_STYLE if locked else DOCK_STYLE)
        if getattr(self, "_dockSeparator", None):
            self._dockSeparator.setStyleSheet(
                "background-color: #282828; max-height: 1px; border: none;"
                if locked
                else SEPARATOR_STYLE
            )
        title_style = SECTION_TITLE_LOCKED_STYLE if locked else SECTION_TITLE_STYLE
        for title in (
            getattr(self, "_dockGraphsTitle", None),
            getattr(self, "_dockHistoryTitle", None),
            getattr(self, "_dockActivityTitle", None),
        ):
            if title is not None:
                title.setStyleSheet(title_style)
        if getattr(self, "historyPlaceholder", None):
            self.historyPlaceholder.setStyleSheet(
                PLACEHOLDER_LOCKED_STYLE if locked else PLACEHOLDER_STYLE
            )
        if locked:
            self._applyDockGraphButtonsLocked()
            if getattr(self, "feedTextEdit", None):
                self.feedTextEdit.setEnabled(False)
                self.feedTextEdit.setStyleSheet(FEED_LOCKED_STYLE)
            if getattr(self, "feedClearButton", None):
                self.feedClearButton.setEnabled(False)
            if getattr(self, "historyTableWidget", None):
                self.historyTableWidget.setEnabled(False)
                self.historyTableWidget.setStyleSheet(TABLE_LOCKED_STYLE)
            return
        if getattr(self, "feedTextEdit", None):
            self.feedTextEdit.setStyleSheet(FEED_STYLE)
        if getattr(self, "feedClearButton", None):
            self.feedClearButton.setEnabled(True)
        if getattr(self, "historyTableWidget", None):
            self.historyTableWidget.setEnabled(True)
            self.historyTableWidget.setStyleSheet(TABLE_STYLE)
        self._updateRightDockAvailability()

    def _setActiveProjectSectionEnabled(self, enabled: bool) -> None:
        if getattr(self, "projectButton", None):
            self.projectButton.setEnabled(enabled)
        for widget_name in (
            "projectCombo",
            "volumeSelector",
            "segmentationSelector",
            "ontologyPresetCombo",
            "ontologyMenuButton",
            "createButton",
            "openButton",
            "saveVersionButton",
            "shareButton",
            "peopleButton",
            "deleteButton",
        ):
            widget = getattr(self, widget_name, None)
            if widget is not None:
                widget.setEnabled(enabled)
        if not enabled:
            # Gear stays clickable for Help; other ontology actions stay off.
            menu_btn = getattr(self, "ontologyMenuButton", None)
            if menu_btn is not None:
                menu_btn.setEnabled(True)
            self._setProjectAssetFieldsEnabled(False)
            return
        self._setProjectAssetFieldsEnabled(True)
        self._updateVersionActionButtons()

    def _updateRightDockAvailability(self) -> None:
        if not self._hasWorkspaceSession() or self._suppress_asset_ui_updates > 0:
            return
        if not self._rightDockUiAlive():
            return
        dependency_ok = self._canOpenDependencyGraph()
        version_tree_ok = self._canOpenVersionTree()
        self._styleDockGraphButton(self.btnDependencyGraph, dependency_ok, BTN_DEPENDENCY)
        self._styleDockGraphButton(self.btnHistoryGraph, version_tree_ok, BTN_HISTORY)
        _safe_qt_call(getattr(self, "feedTextEdit", None), "setEnabled", True)
        _safe_qt_call(getattr(self, "feedClearButton", None), "setEnabled", True)
        feed = getattr(self, "feedTextEdit", None)
        if _qt_widget_is_valid(feed):
            try:
                feed.setStyleSheet(FEED_STYLE)
            except (RuntimeError, ValueError):
                pass

    def _hasVolume(self) -> bool:
        selector = getattr(self, "volumeSelector", None)
        if selector is None or not _qt_widget_is_valid(selector):
            return False
        try:
            node = selector.currentNode()
        except (RuntimeError, ValueError):
            return False
        if node is None:
            return False
        try:
            node_id = node.GetID()
        except (RuntimeError, ValueError):
            return False
        if not node_id:
            return False
        scene = slicer.mrmlScene
        if scene is None:
            return True
        try:
            return scene.GetNodeByID(node_id) is not None
        except (RuntimeError, ValueError):
            return True

    def _onVolumeAssetChanged(self, *_args) -> None:
        self._onProjectAssetSelectorChanged("volume")

    def _onSegmentationAssetChanged(self, *_args) -> None:
        self._onProjectAssetSelectorChanged("segmentation")

    def _onProjectAssetSelectorChanged(self, kind: str) -> None:
        if not self._hasWorkspaceSession() or self._suppress_asset_ui_updates > 0:
            return
        if not _qt_widget_is_valid(getattr(self, "openButton", None)):
            return
        self._syncAssetDataObservers()
        selector_name = "volumeSelector" if kind == "volume" else "segmentationSelector"
        node = self._selectorCurrentNode(selector_name)
        if node is not None:
            clean_id = (
                getattr(self, "_clean_volume_id", None)
                if kind == "volume"
                else getattr(self, "_clean_seg_id", None)
            )
            if self._nodeStableId(node) != clean_id:
                self._markAssetDirty(kind)
        if kind == "segmentation":
            self._scheduleAnatomyTreeCoverageRefresh()
        qt.QTimer.singleShot(0, self._refreshProjectAssetUi)

    def _projectDataIsLoaded(self) -> bool:
        return bool(
            self._hasWorkspaceSession()
            and self._hasSelectedProject()
            and self._server_pulled
            and getattr(self, "_loaded_project_name", None) == self._currentProjectName()
        )

    def _selectorCurrentNode(self, selector_name: str):
        selector = getattr(self, selector_name, None)
        if selector is None or not _qt_widget_is_valid(selector):
            return None
        try:
            return selector.currentNode()
        except (RuntimeError, ValueError):
            return None

    def _nodeStableId(self, node) -> str | None:
        if node is None:
            return None
        getter = getattr(node, "GetID", None)
        if not callable(getter):
            return None
        try:
            return getter() or None
        except (RuntimeError, ValueError):
            return None

    def _markSceneClean(self) -> None:
        self._clearDirtyAssets()
        volume = self._selectorCurrentNode("volumeSelector")
        segmentation = self._selectorCurrentNode("segmentationSelector")
        self._clean_volume_id = self._nodeStableId(volume)
        self._clean_seg_id = self._nodeStableId(segmentation)
        self._painted_ids_cache_key = None
        self._painted_ids_cache = set()

    def _armLoadSettle(self) -> None:
        """Ignore Slicer display/load events so they are not treated as edits."""
        self._ignore_data_modified = True
        self._dirty_settle_token = getattr(self, "_dirty_settle_token", 0) + 1
        token = self._dirty_settle_token
        self._markSceneClean()
        def _finish(expected=token):
            if getattr(self, "_dirty_settle_token", 0) != expected:
                return
            self._markSceneClean()
            self._ignore_data_modified = False
            self._updateVersionActionButtons()
            self._refreshAnatomyTreeCoverage()
        qt.QTimer.singleShot(1200, _finish)

    def _clearChangeFlags(self) -> None:
        self._clearDirtyAssets()
        self._unshared_version = False

    def _syncAssetDataObservers(self) -> None:
        try:
            self.removeObservers(self._onAssetDataModified)
        except Exception:
            pass
        self._observeAssetNode("volumeSelector")
        self._observeAssetNode("segmentationSelector")

    def _observeAssetNode(self, selector_name: str) -> None:
        node = self._selectorCurrentNode(selector_name)
        if node is None:
            return
        command = getattr(vtk, "vtkCommand", None)
        modified = getattr(command, "ModifiedEvent", None) if command is not None else None
        if modified is not None:
            self.addObserver(node, modified, self._onAssetDataModified)
        if not node.IsA("vtkMRMLSegmentationNode"):
            return
        segmentation = node.GetSegmentation()
        if segmentation is None:
            return
        seg_cls = getattr(slicer, "vtkSegmentation", None)
        event_names = (
            "SegmentAdded",
            "SegmentRemoved",
            "SegmentModified",
            "RepresentationModified",
        )
        for event_name in event_names:
            event = getattr(seg_cls, event_name, None) if seg_cls is not None else None
            if event is not None:
                self.addObserver(segmentation, event, self._onAssetDataModified)

    def _callerAssetKind(self, caller) -> str | None:
        if caller is None:
            return None
        volume = self._selectorCurrentNode("volumeSelector")
        segmentation = self._selectorCurrentNode("segmentationSelector")
        caller_id = None
        try:
            getter = getattr(caller, "GetID", None)
            if callable(getter):
                caller_id = getter()
        except (RuntimeError, ValueError, AttributeError):
            caller_id = None
        if caller_id:
            if volume is not None and self._nodeStableId(volume) == caller_id:
                return "volume"
            if segmentation is not None and self._nodeStableId(segmentation) == caller_id:
                return "segmentation"
        try:
            if segmentation is not None and caller == segmentation.GetSegmentation():
                return "segmentation"
        except (RuntimeError, AttributeError):
            pass
        class_name = ""
        try:
            class_name = str(caller.GetClassName() if hasattr(caller, "GetClassName") else "")
        except (RuntimeError, AttributeError):
            class_name = ""
        if "Volume" in class_name:
            return "volume"
        if "Segmentation" in class_name:
            return "segmentation"
        return None

    def _onAssetDataModified(self, caller=None, event=None) -> None:
        if self._collecting_coverage:
            return
        # Switch/Open inject fires SegmentRemoved/Added per segment; skip all side work.
        if getattr(self, "_suppress_dirty", 0):
            return
        if getattr(self, "_suppress_asset_ui_updates", 0):
            return
        if getattr(self, "_ignore_data_modified", False):
            return
        kind = self._callerAssetKind(caller)
        if kind:
            self._markAssetDirty(kind)
        else:
            self._markAssetDirty("segmentation")
        if kind != "volume":
            self._scheduleAnatomyTreeCoverageRefresh()

    def _openDisabledReason(self) -> str:
        if not self._hasWorkspaceSession():
            return "Connect with GitHub first."
        if not self._hasSelectedProject():
            return "Select a project first."
        if self._projectDataIsLoaded():
            return "This project is already open."
        return ""

    def _createMissingAssets(self) -> list:
        missing = []
        if not self._hasVolume():
            missing.append("3D Volume")
        if not self._ontologyReadyForCreate():
            missing.append("Ontology map")
        return missing

    def _createDisabledReason(self) -> str:
        if not self._connected:
            return "Connect with GitHub first."
        missing = self._createMissingAssets()
        if missing:
            return "Create needs: %s." % ", ".join(missing)
        return ""

    def _hasSeniorProjectAccess(self) -> bool:
        """Senior/owner rights for write-locks / Save rules (works from local snapshot)."""
        if self._isCurrentProjectOwner() or self._repoOwnerMatchesLogin():
            return True
        full_name = self._currentProjectName()
        if not full_name:
            return False
        cache = getattr(self, "_people_access_cache", {}) or {}
        return cache.get(full_name.lower()) == PEOPLE_ACCESS_SENIOR

    def _canDeleteRemoteProject(self) -> bool:
        """GitHub delete: Connected owner of a project that is on GitHub."""
        if not self._connected or not self._isCurrentProjectOwner():
            return False
        if self._isCurrentProjectLocalOnly():
            return False
        return True

    def _deleteDisabledReason(self) -> str:
        if not self._hasWorkspaceSession():
            return "Connect with GitHub first."
        if not self._hasSelectedProject():
            return "Select a project first."
        return ""

    def _clearProjectSelection(self) -> None:
        self.projectCombo.blockSignals(True)
        none_index = self.projectCombo.findText(PROJECT_NONE_LABEL)
        self.projectCombo.setCurrentIndex(none_index if none_index >= 0 else 0)
        self.projectCombo.blockSignals(False)

    def enter(self) -> None:
        if getattr(self, "volumeSelector", None):
            self.volumeSelector.setMRMLScene(slicer.mrmlScene)
        if getattr(self, "segmentationSelector", None):
            self.segmentationSelector.setMRMLScene(slicer.mrmlScene)
        self._collapseDataProbe()

    def exit(self) -> None:
        self._restoreDataProbe()

    def _dataProbeWidget(self):
        mw = slicer.util.mainWindow()
        if mw is None:
            return None
        try:
            return slicer.util.findChild(mw, "DataProbeCollapsibleWidget")
        except (IndexError, LookupError, RuntimeError, AttributeError):
            return mw.findChild("QWidget", "DataProbeCollapsibleWidget")

    def _collapseDataProbe(self) -> None:
        data_probe = self._dataProbeWidget()
        if data_probe is None or not hasattr(data_probe, "collapsed"):
            return
        if self._dataProbeWasCollapsed is None:
            self._dataProbeWasCollapsed = bool(data_probe.collapsed)
        data_probe.collapsed = True

    def _restoreDataProbe(self) -> None:
        data_probe = self._dataProbeWidget()
        if data_probe is None or not hasattr(data_probe, "collapsed"):
            self._dataProbeWasCollapsed = None
            return
        if self._dataProbeWasCollapsed is not None:
            data_probe.collapsed = self._dataProbeWasCollapsed
        self._dataProbeWasCollapsed = None

    def cleanup(self) -> None:
        self._stopNotificationsPolling()
        self._stopMessagesPolling()
        self._stopMessageSend()
        self._restoreDataProbe()
        self._closeProgress()
        self._closeLogicDialogs()
        self._disconnectProjectAssetSignals()
        self._teardownRightDock()
        if self._rightDock and slicer.util.mainWindow():
            slicer.util.mainWindow().removeDockWidget(self._rightDock)
            self._rightDock.deleteLater()
        self._rightDock = None
        self.removeObservers()

    def _progressIsOpen(self) -> bool:
        return getattr(self, "_progressDialog", None) is not None

    def _openProgress(self, title: str, label: str) -> None:
        self._closeProgress()
        dialog = qt.QDialog(slicer.util.mainWindow())
        dialog.setWindowTitle(title)
        dialog.setModal(True)
        dialog.setWindowModality(qt.Qt.ApplicationModal)
        dialog.setWindowFlags(qt.Qt.Dialog | qt.Qt.CustomizeWindowHint | qt.Qt.WindowTitleHint)
        layout = qt.QVBoxLayout(dialog)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        text = qt.QLabel(label)
        text.setWordWrap(True)
        bar = qt.QProgressBar()
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        bar.setMinimumWidth(280)
        layout.addWidget(text)
        layout.addWidget(bar)
        dialog.resize(340, 90)
        dialog.show()
        slicer.app.processEvents()
        self._progressDialog = dialog
        self._progressLabel = text
        self._progressBar = bar
        set_wait_callback(self._pulseProgress)
        timer = qt.QTimer(dialog)
        timer.setInterval(50)
        timer.connect("timeout()", self._pulseProgress)
        timer.start()
        self._progressTimer = timer

    def _pulseProgress(self) -> None:
        if getattr(self, "_pulsing_progress", False):
            return
        self._pulsing_progress = True
        try:
            bar = getattr(self, "_progressBar", None)
            if bar is not None:
                try:
                    bar.repaint()
                except (RuntimeError, ValueError):
                    pass
            slicer.app.processEvents()
        finally:
            self._pulsing_progress = False

    def _setProgressStep(self, step: int, total: int, label: str) -> None:
        bar = getattr(self, "_progressBar", None)
        if bar is not None:
            try:
                bar.setRange(0, max(1, total))
                bar.setValue(max(0, min(step, total)))
            except (RuntimeError, ValueError):
                pass
        self._updateProgress(label)

    def _updateProgress(self, label: str) -> None:
        widget = getattr(self, "_progressLabel", None)
        if widget is None:
            return
        try:
            widget.setText(label)
        except (RuntimeError, ValueError):
            return
        self._flushProgress()

    def _flushProgress(self) -> None:
        """Paint the dialog now, before a blocking C++ load freezes the UI thread."""
        dialog = getattr(self, "_progressDialog", None)
        label = getattr(self, "_progressLabel", None)
        bar = getattr(self, "_progressBar", None)
        for widget in (label, bar, dialog):
            if widget is None:
                continue
            try:
                widget.update()
                widget.repaint()
            except (RuntimeError, ValueError):
                pass
        try:
            qt.QCoreApplication.sendPostedEvents()
        except (AttributeError, RuntimeError, TypeError):
            pass
        self._pulseProgress()
        try:
            slicer.app.processEvents(qt.QEventLoop.ExcludeUserInputEvents, 80)
        except (AttributeError, TypeError, RuntimeError):
            self._pulseProgress()

    def _pauseProgressPulse(self) -> None:
        set_wait_callback(None)
        timer = getattr(self, "_progressTimer", None)
        if timer is None:
            return
        try:
            timer.stop()
        except (RuntimeError, ValueError):
            pass

    def _closeProgress(self) -> None:
        set_wait_callback(None)
        timer = getattr(self, "_progressTimer", None)
        self._progressTimer = None
        if timer is not None:
            try:
                timer.stop()
                timer.deleteLater()
            except (RuntimeError, ValueError):
                pass
        self._progressLabel = None
        self._progressBar = None
        dialog = getattr(self, "_progressDialog", None)
        self._progressDialog = None
        if dialog is not None:
            try:
                dialog.hide()
                dialog.close()
                dialog.deleteLater()
            except (RuntimeError, ValueError):
                pass
        slicer.app.processEvents()
        self._flushPendingOntologyGraph()

    def _showActionUnavailable(self, reason: str) -> None:
        """Disabled-button click: Connect → box; other reasons → feed."""
        text = str(reason or "").strip()
        if not text:
            return
        if text.startswith("Connect with GitHub"):
            self._showConnectRequired(text)
            return
        self._appendFeed(text, error=True)

    def _ensureSegmentationFromVolume(self, volume_node):
        current = self.segmentationSelector.currentNode() if self.segmentationSelector else None
        if current is not None:
            return current, False
        logic = slicer.modules.volumes.logic()
        empty_name = "%s_segmentation" % (volume_node.GetName() if volume_node else "Segmentation")
        labelmap = logic.CreateAndAddLabelVolume(slicer.mrmlScene, volume_node, empty_name)
        if labelmap is None:
            raise RuntimeError("Could not create an empty segmentation from the 3D volume.")
        self._blockProjectAssetSignals(True)
        try:
            self.segmentationSelector.setCurrentNode(labelmap)
        finally:
            self._blockProjectAssetSignals(False)
        return labelmap, True

    def _saveNodeAsNifti(self, manager: DataManager, node, folder: str, filename: str) -> str:
        """Save a volume/labelmap node as NIfTI (not used for segmentations — see cubes)."""
        path = os.path.join(folder, filename)
        manager.save_volume(node, path)
        return path

    def _savedProjectFileStem(self, folder: str) -> str:
        files = DataManager().discover_project_files(folder)
        volume_path = files.get("volume")
        if volume_path:
            base = DataManager._basename_without_extension(volume_path)
            suffix = "_volume"
            if base.lower().endswith(suffix):
                return base[: -len(suffix)] or "project"
            return base or "project"
        full_name = self._currentProjectName() or "project"
        repo = full_name.partition("/")[2] or full_name
        return self._projectFileStem(repo)

    def _saveSegmentationAsCubes(
        self,
        manager: DataManager,
        segmentation_node,
        folder: str,
        stem: str,
        reference_volume=None,
    ) -> dict:
        """Export labels → xxHash cubes + manifest; remove legacy root segmentation NIfTI."""
        if segmentation_node is None:
            raise RuntimeError("Segmentation is missing.")
        class_name = segmentation_node.GetClassName() if segmentation_node else ""
        if "Segmentation" not in class_name:
            # Scalar/labelmap node: store directly.
            return manager.save_segmentation_cubes(folder, segmentation_node, stem)
        labelmap = slicer.mrmlScene.AddNewNodeByClass(
            "vtkMRMLLabelMapVolumeNode",
            "%s_labelmap" % segmentation_node.GetName(),
        )
        try:
            exported = self._exportSegmentationPreservingLabels(
                segmentation_node,
                labelmap,
                reference_volume,
            )
            if not exported:
                raise RuntimeError(
                    "Could not save the segmentation with ontology IDs from segment names."
                )
            return manager.save_segmentation_cubes(folder, labelmap, stem)
        finally:
            slicer.mrmlScene.RemoveNode(labelmap)

    def _writeInitialProjectFiles(self, folder: str, volume_node, segmentation_node, project_name: str) -> str:
        ontology_path, _cube_stats = self._writeProjectFiles(
            folder,
            volume_node,
            segmentation_node,
            self._projectFileStem(project_name),
        )
        return ontology_path

    def _joinIncomingInvitation(self, invitation: dict) -> None:
        full_name = invitation.get("full_name") or ""
        self._openProgress("Join project", "Joining %s…" % full_name)
        try:
            self._updateProgress("Joining %s…" % full_name)
            accept_project_invitation(invitation.get("id"))
            self._updateProgress("Refreshing project list…")
            session = connect_session()
            login = str(session.get("login") or self._githubLogin() or "").strip()
            # Same merge as Connect (+ keep prior not-shared still on disk).
            self._replaceSessionReposMerged(session.get("repos") or [], login)
            # Rebuild list; keep the currently selected project (do not auto-switch).
            self._populateProjectCombo()
            self._refreshUiState()
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._appendFeed(str(error).split("\n")[0], error=True)
            return
        me = self._githubLogin() or "Someone"
        try:
            access = people_access_for(full_name, me)
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            access = PEOPLE_ACCESS_JUNIOR
        # Always refresh session cache (Senior→Junior re-invite must not keep old role).
        self._rememberPeopleAccess(full_name, access)
        role_label = "Senior" if access == PEOPLE_ACCESS_SENIOR else "Junior"
        self._updateProgress("Recording activity…")
        self._recordActivity(
            full_name,
            "join",
            "%s joined the project as %s." % (me, role_label),
        )
        loaded = str(getattr(self, "_loaded_project_name", None) or "").strip()
        if full_name and loaded and full_name.lower() == loaded.lower():
            # Project already open: padlocks / Save / Share / Tasks follow the new role.
            self._updateProgress("Updating the project…")
            self._refreshUiState()
            self._updateCommitHistoryPanel()
            self._updateVersionActionButtons()
            self._updateTaskButtonUi()
            feed_msg = (
                "Joined %s as %s — role updated for the open project."
                % (full_name, role_label)
            )
        else:
            feed_msg = "Joined %s. Open it when you are ready." % full_name
        self._closeProgress()
        self._appendFeed(feed_msg)

    def _versionsSyncCursor(self, full_name: str = "") -> str:
        project = str(full_name or "").strip() or (
            self._currentProjectName() if self._hasSelectedProject() else ""
        )
        return str(self._projectReadEntry(project).get("versions_at") or "")

    def _isVersionsSyncRelevant(self, item: dict) -> bool:
        if str((item or {}).get("kind") or "") != "activity":
            return False
        return str((item or {}).get("activity_kind") or "").strip().lower() in (
            _VERSIONS_SYNC_ACTIVITY_KINDS
        )

    def _projectVersionsBehind(self) -> bool:
        return bool(self._laggingVersionNotificationKeys())

    def _newestVersionsSyncStamp(self) -> str:
        newest = ""
        for item in getattr(self, "_notification_activity", []) or []:
            if not self._isVersionsSyncRelevant(item):
                continue
            stamp = str(item.get("at") or "").strip()
            if stamp > newest:
                newest = stamp
        if newest:
            return newest
        for event in getattr(self, "_project_activity", []) or []:
            kind = str((event or {}).get("kind") or "").strip().lower()
            if kind not in _VERSIONS_SYNC_ACTIVITY_KINDS:
                continue
            stamp = str((event or {}).get("at") or "").strip()
            if stamp > newest:
                newest = stamp
        return newest

    def _qprocess_text(self, process, standard_error: bool = False) -> str:
        try:
            data = process.readAllStandardError() if standard_error else process.readAllStandardOutput()
        except (AttributeError, RuntimeError, TypeError):
            return ""
        try:
            return bytes(data).decode("utf-8", "replace")
        except (TypeError, ValueError, UnicodeDecodeError):
            try:
                return str(data.data(), "utf-8", "replace")
            except (AttributeError, TypeError, ValueError):
                return str(data or "")

    def _startNextQueuedSend(self) -> None:
        if getattr(self, "_sending_message", False):
            return
        queue = list(getattr(self, "_messageSendQueue", []) or [])
        if not queue:
            return
        message = queue.pop(0)
        self._messageSendQueue = queue
        self._messageSendCurrent = message
        kind = str(message.get("kind") or "")
        if kind in ("reads", "presence"):
            self._messageSendProject = str(message.get("full_name") or "").strip()
        else:
            self._messageSendProject = self._currentProjectName()
        self._messageSendAttempt = 0
        self._messageSendExisting = []
        self._messageSendTasks = list(getattr(self, "_project_tasks", []) or [])
        self._messageSendActivity = list(getattr(self, "_project_activity", []) or [])
        self._messageSendReads = {}
        self._messageSendPresence = dict(getattr(self, "_project_presence", {}) or {})
        self._sending_message = True
        self._startMessageSendGet()

    def _scheduleLocalProjectInfoFetch(self) -> None:
        """Best-effort ``git fetch origin project-info`` (not on the 1s poll)."""
        if not self._connected or getattr(self, "_local_mode", False):
            return
        if self._isCurrentProjectLocalOnly():
            return
        path = str(getattr(self, "_local_project_path", None) or "").strip()
        if not path or not os.path.isdir(os.path.join(path, ".git")):
            return
        if getattr(self, "_project_info_fetch_pending", False):
            return
        self._project_info_fetch_pending = True
        qt.QTimer.singleShot(
            0, lambda p=path: self._runLocalProjectInfoFetch(p)
        )

    def _runLocalProjectInfoFetch(self, repo_dir: str) -> None:
        try:
            fetch_local_project_info(repo_dir)
        except (GitHubAuthError, OSError, RuntimeError, ValueError, TypeError):
            pass
        finally:
            self._project_info_fetch_pending = False

    def _currentNamedBranchSlug(self) -> str:
        local_path = getattr(self, "_local_project_path", None) or ""
        if not local_path:
            return ""
        try:
            return current_review_branch_slug(local_path) or ""
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            return ""

    def _tipVersionIdForLane(self, lane: str) -> str:
        """Highest …/N (or …/start) id for this branch in the current history bundle."""
        want = normalize_lane_path(lane) or str(lane or "").strip().lower()
        if not want:
            return ""
        want_key = want.lower()
        best_id = ""
        best_rank = -1
        for spec in (
            (getattr(self, "_project_history_bundle", None) or {}).get("version_specs")
            or []
        ):
            branch = str((spec or {}).get("branch") or "").strip()
            got = normalize_lane_path(branch) or branch.lower()
            if got.lower() != want_key:
                continue
            vid = str((spec or {}).get("id") or "").strip()
            if not vid:
                continue
            suffix = vid.rsplit("/", 1)[-1]
            if suffix == "start":
                rank = 0
            else:
                try:
                    rank = int(suffix)
                except ValueError:
                    rank = 0
            if rank >= best_rank:
                best_rank = rank
                best_id = vid
        return best_id

    def _isDiyMergeLane(self, lane: str) -> bool:
        """Named branch with no active task — senior can Merge (checkout-independent)."""
        raw = str(lane or "").strip().lower()
        if not raw or raw == "main":
            return False
        key = normalize_lane_path(lane) or raw
        if not key or self._isMainHistoryLane(key):
            return False
        return self._activeTaskForBranchSlug(key) is None

    def _laneAlreadyIntegrated(self, lane: str) -> bool:
        """True after Accept/DIY→main or nested→parent — hide Merge again."""
        local_path = str(getattr(self, "_local_project_path", None) or "").strip()
        if is_nested_lane_path(lane):
            if not local_path:
                return False
            try:
                return bool(review_lane_tip_integrated_into_parent(local_path, lane))
            except (GitHubAuthError, OSError, RuntimeError, TypeError, ValueError):
                return False
        if self._laneHasAcceptedTask(lane):
            return True
        if not local_path:
            return False
        try:
            return bool(review_lane_tip_integrated_into_main(local_path, lane))
        except (GitHubAuthError, OSError, RuntimeError, TypeError, ValueError):
            return False

    def _currentVersionIsLaneStart(self) -> bool:
        """True when the checked-out Version-tree node is a …/start stub."""
        version_id = str(getattr(self, "_currentVersionId", None) or "").strip()
        if not version_id:
            return False
        bundle = getattr(self, "_project_history_bundle", None) or {}
        for spec in bundle.get("version_specs") or []:
            if str((spec or {}).get("id") or "").strip() != version_id:
                continue
            return bool((spec or {}).get("lane_start"))
        return False

    def _canOfferNestedMerge(self, lane: str) -> bool:
        """Who may Merge a depth≥2 tip onto its parent (DIY senior; task senior/junior)."""
        if not is_nested_lane_path(lane):
            return False
        if self._canAssignTask():
            return True
        task = self._activeTaskForBranchSlug(lane)
        if task is None:
            return False
        me = (self._githubLogin() or "").strip().lower()
        if not me:
            return False
        juniors = {name.lower() for name in _task_junior_logins(task)}
        return me in juniors

    def _nestedParentAlreadyMergedUp(self, lane: str) -> bool:
        """True when parent tip is already merged upward — hide Merge on children."""
        local_path = str(getattr(self, "_local_project_path", None) or "").strip()
        if not local_path or not is_nested_lane_path(lane):
            return False
        try:
            return bool(review_parent_lane_already_merged_upward(local_path, lane))
        except (GitHubAuthError, OSError, RuntimeError, TypeError, ValueError):
            return False

    def _isTipVersionOfLane(self, version_id: str, lane: str) -> bool:
        tip = self._tipVersionIdForLane(lane)
        return bool(tip) and tip == str(version_id or "").strip()

    def _withDeleteAction(self, payload: dict, spec) -> dict:
        out = dict(payload or {})
        # Delete is exclusive — never next to Request review / Accept / Decline / Merge.
        if (
            out.get("submit")
            or out.get("accept")
            or out.get("decline")
            or out.get("merge")
        ):
            return out
        if self._canDeleteLocalUnsharedVersion(spec):
            out["delete"] = True
            out["delete_note"] = (
                "Delete removes this version only on this computer. "
                "It works for any saved local version that is not shared yet "
                "(dashed border). Shared versions cannot be deleted."
            )
        return out

    def _mergeNestedIntoParent(self, lane: str = "") -> None:
        """Merge a depth≥2 shared tip onto its parent lane (DIY-style Checking)."""
        slug = normalize_lane_path(lane) or ""
        parent = parent_lane_slug(slug)
        if not slug or not parent:
            self._appendFeed("This branch has no parent to merge into.", error=True)
            return
        if not self._canOfferNestedMerge(slug):
            self._appendFeed(
                "You can merge this sub-branch only if you own the task or are a senior.",
                error=True,
            )
            return
        if self._laneAlreadyIntegrated(slug):
            self._appendFeed(
                "This sub-branch is already on %s — nothing to Merge." % parent,
                error=True,
            )
            return
        if self._nestedParentAlreadyMergedUp(slug):
            self._appendFeed(
                "Branch %s is already merged upward — nothing to Merge "
                "into it from this sub-branch." % parent,
                error=True,
            )
            return
        if not self._askMergeChoice(slug, parent):
            return
        self._startMergeCompare(source_lane=slug, target_lane=parent)

    def _resolveDeleteLocalPath(self, full_name: str) -> str:
        """Folder for the *selected* project name — not whatever is currently open."""
        name = str(full_name or "").strip()
        if not name:
            return ""
        loaded = str(getattr(self, "_loaded_project_name", None) or "").strip()
        path = str(getattr(self, "_local_project_path", None) or "").strip()
        if (
            loaded
            and loaded.lower() == name.lower()
            and path
            and os.path.isdir(path)
        ):
            return path
        try:
            login = self._githubLogin() or None
            dest = local_project_dir(name, login)
        except (GitHubAuthError, OSError, TypeError, ValueError):
            return ""
        return dest if dest and os.path.isdir(dest) else ""

    def _deleteRemoteProjectWithPermission(self, full_name: str) -> bool:
        """Delete GitHub repo only. Returns False if cancelled or failed."""
        if has_delete_repo_scope() is False:
            if not self._authorizeDeletePermission():
                return False
        try:
            self._updateProgress("Deleting the GitHub project…")
            delete_remote_owned_repository(full_name)
            return True
        except GitHubMissingDeletePermissionError:
            self._closeProgress()
            if not self._authorizeDeletePermission():
                self._updateVersionActionButtons()
                return False
            self._openProgress("Delete project", "Deleting %s…" % full_name)
            try:
                self._updateProgress("Deleting the GitHub project…")
                delete_remote_owned_repository(full_name)
                return True
            except GitHubAuthError as error:
                self._closeProgress()
                self._updateVersionActionButtons()
                self._showGithubError(error, box=True)
                return False
        except GitHubAuthError as error:
            self._closeProgress()
            self._updateVersionActionButtons()
            self._showGithubError(error, box=True)
            return False

    def _clearUiAfterProjectRemoved(self, full_name: str, *, drop_list_entry: bool) -> None:
        name = str(full_name or "").strip()
        if drop_list_entry and self._github_session is not None and name:
            repos = list((self._github_session or {}).get("repos") or [])
            self._github_session["repos"] = [
                item for item in repos if item.get("full_name") != name
            ]
        loaded = str(getattr(self, "_loaded_project_name", None) or "").strip()
        deleting_open = bool(
            name and loaded and name.lower() == loaded.lower()
        )
        if deleting_open:
            self._currentVersionId = None
            self._server_pulled = False
            self._updateProgress("Unloading data from 3D Slicer…")
            self._unloadProjectSceneNodes()
            self._loaded_project_name = None
            self._local_project_path = None
            self._project_scene_node_ids = []
            self._clearChangeFlags()
            try:
                self.removeObservers(self._onAssetDataModified)
            except Exception:
                pass
        self._closeProgress()
        if not deleting_open and loaded:
            # Combo still shows the deleted name — point it at the open project
            # so _populateProjectCombo restores that selection.
            self.projectCombo.blockSignals(True)
            try:
                for index in range(_qt_combo_count(self.projectCombo)):
                    try:
                        data = str(self.projectCombo.itemData(index) or "").strip()
                    except (AttributeError, RuntimeError, TypeError, ValueError):
                        data = ""
                    if data.lower() == loaded.lower():
                        self.projectCombo.setCurrentIndex(index)
                        break
            finally:
                self.projectCombo.blockSignals(False)
            self._populateProjectCombo()
        else:
            self._populateProjectCombo()
            self._clearProjectSelection()
        self._refreshUiState()

    def _authorizeDeletePermission(self) -> bool:
        try:
            open_delete_permission_window()
        except GitHubAuthError as error:
            self._showGithubError(error, box=True)
            self._updateVersionActionButtons()
            return False
        self._appendFeed("GitHub permission window opened.")
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle("GitHub permission")
        box.setText(
            "GitHub needs an extra permission to delete a project.\n\n"
            "A window opened. Complete these steps there:\n\n"
            "1. Choose Yes if asked to authenticate Git with your GitHub credentials.\n"
            "2. A one-time code is shown in that window (it is also copied to the clipboard).\n"
            "3. Press Enter to open the browser.\n"
            "4. In the browser, authorize the extra permission.\n\n"
            "When that is done, click I have authorized."
        )
        box.setStandardButtons(qt.QMessageBox.Ok | qt.QMessageBox.Cancel)
        box.button(qt.QMessageBox.Ok).setText("I have authorized")
        box.setDefaultButton(qt.QMessageBox.Ok)
        if box.exec_() != qt.QMessageBox.Ok:
            self._appendFeed("Delete cancelled — extra GitHub permission was not granted.")
            self._updateVersionActionButtons()
            return False
        slicer.app.processEvents()
        if has_delete_repo_scope() is False:
            slicer.util.warningDisplay(
                "GitHub did not grant the extra permission.\n\n"
                "Click Delete to try again."
            )
            self._appendFeed("GitHub did not grant the extra delete permission.", error=True)
            self._updateVersionActionButtons()
            return False
        return True

    def _juniorWriteLockApplies(self) -> bool:
        """Seniors are unrestricted; everyone else follows task write-lock rules."""
        if not self._projectDataIsLoaded():
            return False
        # Use snapshot/online senior rights — not Assign (Assign needs Connected).
        if self._hasSeniorProjectAccess():
            return False
        return True

    def _juniorMayWriteLane(self, lane: str) -> bool:
        """True when junior write locks allow this lane (task root or under it)."""
        allowed = self._writableTaskLaneSlugs()
        if allowed is None:
            return True
        path = normalize_lane_path(lane).lower() or str(lane or "").strip().lower()
        if not path or self._isMainHistoryLane(path):
            return False
        for root in allowed:
            base = str(root or "").strip().lower()
            if not base:
                continue
            if path == base or path.startswith(base + "/"):
                return True
        return False

    def _isVersionWriteLocked(self, version_id: str) -> bool:
        if self._writableTaskLaneSlugs() is None:
            return False
        lane = (self._historyLaneForVersion(version_id) or "main").strip()
        return not self._juniorMayWriteLane(lane)

    def _isCurrentVersionWriteLocked(self) -> bool:
        return self._isVersionWriteLocked(
            str(getattr(self, "_currentVersionId", None) or "")
        )

    def _writeLockedVersionIds(self) -> set:
        if self._writableTaskLaneSlugs() is None:
            return set()
        locked = set()
        for spec in (
            (getattr(self, "_project_history_bundle", None) or {}).get("version_specs")
            or []
        ):
            vid = str((spec or {}).get("id") or "").strip()
            if not vid:
                continue
            branch = str((spec or {}).get("branch") or "main").strip() or "main"
            if not self._juniorMayWriteLane(branch):
                locked.add(vid)
        return locked

    def _writeLockBlockedReason(self, action: str = "Save") -> str:
        verb = str(action or "Save").strip() or "Save"
        if self._hasActiveTaskAsJunior():
            return (
                "%s is blocked here (🔒 view only). "
                "Switch to your task branch to %s."
                % (verb, verb.lower())
            )
        return (
            "%s is blocked (🔒 view only). "
            "Ask a senior to Assign you a task first."
            % verb
        )

    def _warnIfWriteLocked(self, action: str = "Save") -> bool:
        """If current version is write-locked, show a box and return True."""
        if not self._isCurrentVersionWriteLocked():
            return False
        message = self._writeLockBlockedReason(action)
        try:
            slicer.util.warningDisplay(message, windowTitle="View only")
        except TypeError:
            slicer.util.warningDisplay(message)
        self._appendFeed(message, error=True)
        return True

    def _applyLocalProjectInfoSnapshot(
        self,
        local_path: str,
        full_name: str,
        *,
        disable_notifications: bool = True,
    ) -> None:
        """One-shot read of local project-info (messages, tasks, people). No API.

        Used for every Open. Sets ``_messages_project`` so a following Connected
        poll sync does not wipe this seed when the network fails.
        """
        login = str((self._github_session or {}).get("login") or self._githubLogin() or "").strip()
        try:
            info = read_local_project_info(local_path or "", full_name, login)
        except (GitHubAuthError, OSError, RuntimeError, ValueError, TypeError):
            info = {
                "ref": "",
                "messages": [],
                "tasks": [],
                "activity": [],
                "reads": {},
                "presence": {},
                "people": [],
                "my_access": PEOPLE_ACCESS_JUNIOR,
            }
        self._local_project_people = list(info.get("people") or [])
        access = str(info.get("my_access") or PEOPLE_ACCESS_JUNIOR)
        try:
            self._rememberPeopleAccess(full_name, access)
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            pass
        # Mark active before apply so _syncMessagesPolling won't reset this seed.
        self._messages_project = str(full_name or "").strip()
        self._applyProjectMessages(
            list(info.get("messages") or []),
            tasks=list(info.get("tasks") or []),
            activity=list(info.get("activity") or []),
            reads=info.get("reads") or {},
            presence=dict(info.get("presence") or {}),
            refresh_ui=True,
            announce_activity=False,
        )
        if disable_notifications:
            # Full offline local mode: bell off.
            self._notification_invites = []
            self._notification_activity = []
            self._clearNotificationsDisplay()
            self._setNotificationsEnabled(False)
        elif self._projectUsesLocalInfoOnly():
            # Connected (not shared): keep invite notifs; no project activity in bell.
            self._notification_activity = []
            self._rebuildNotificationsDisplay()
        if info.get("ref"):
            self._appendFeed(
                "Loaded project info from this computer "
                "(messages, tasks, people)."
            )
        else:
            self._appendFeed(
                "No local project-info snapshot yet — "
                "role defaults applied; Connect with GitHub to refresh."
            )

    def _reusableVolumeNode(self, volume_path: str | None):
        current = self._selectorCurrentNode("volumeSelector")
        if current is None:
            return None
        if not volume_path:
            return current
        expected = DataManager()._basename_without_extension(volume_path)
        try:
            name = current.GetName()
        except (RuntimeError, ValueError, AttributeError):
            return None
        if name == expected:
            return current
        return None

    def _loadOpenedProjectAssets(
        self,
        folder: str,
        volume_folder: str | None = None,
        *,
        extra_progress_steps: int = 0,
    ) -> dict[str, str]:
        manager = DataManager()
        from_snapshot = volume_folder is not None
        files = manager.discover_project_files(folder)
        volume_path = files.get("volume")
        # Same folder was already scanned — only look elsewhere if volume is missing there.
        if (
            not volume_path
            and volume_folder
            and os.path.normpath(volume_folder) != os.path.normpath(folder)
        ):
            volume_path = manager.discover_project_files(volume_folder).get("volume")
        volume_node = self._reusableVolumeNode(volume_path)
        if volume_node is None and not volume_path:
            raise RuntimeError("This project has no 3D volume to open.")
        load_volume = volume_node is None
        # Prefer .cv_seg cubes when present; else legacy root *_segmentation.nii.gz.
        use_cubes = bool(files.get("segmentation_store"))
        has_segmentation = use_cubes or bool(files.get("segmentation"))
        # Open can reserve +1 for « Reading version history… » after assets.
        steps = (
            (1 if load_volume else 0)
            + (1 if has_segmentation else 0)
            + 1
            + max(0, int(extra_progress_steps or 0))
        )
        if load_volume:
            self._setProgressStep(1, steps, "Loading 3D volume…")
        elif has_segmentation:
            self._setProgressStep(1, steps, "Loading segmentation…")
        else:
            self._setProgressStep(1, steps, "Loading ontology map…")
        ontology_path, ontology_document = self._firstValidOntology(files.get("ontologies") or [])
        if ontology_document is None:
            raise RuntimeError("This project has no ontology map to open.")
        step = 0
        names_to_replace = set()
        current_seg = self._selectorCurrentNode("segmentationSelector")
        # Legacy NIfTI path if any; cube store is materialized later (needs progress step).
        legacy_segmentation_path = files.get("segmentation") if not use_cubes else None
        can_inject = bool(
            from_snapshot
            and (use_cubes or legacy_segmentation_path)
            and current_seg is not None
            and hasattr(current_seg, "IsA")
            and current_seg.IsA("vtkMRMLSegmentationNode")
        )
        if load_volume:
            names_to_replace.add(manager._basename_without_extension(volume_path))
        if legacy_segmentation_path and not can_inject:
            names_to_replace.add(manager._basename_without_extension(legacy_segmentation_path))
        elif use_cubes and not can_inject:
            names_to_replace.add(
                manager._basename_without_extension(
                    "%s_segmentation.nii.gz" % self._savedProjectFileStem(folder)
                )
            )
        manager.remove_scene_nodes_by_names(names_to_replace)
        before_ids = self._sceneDataNodeIds()
        if load_volume:
            step += 1
            self._setProgressStep(step, steps, "Loading 3D volume…")
            volume_node = manager.load_volume(volume_path, isolate=False)
        keep_ids = set()
        if volume_node is not None:
            keep_ids.add(volume_node.GetID())
        segmentation_node = None
        if has_segmentation:
            step += 1
            self._setProgressStep(step, steps, "Loading segmentation…")
            self._suppress_dirty += 1
            self._suppress_asset_ui_updates += 1
            try:
                if use_cubes:
                    # Cubes → labelmap RAM → segments (no cache NIfTI).
                    stem = self._savedProjectFileStem(folder)
                    if can_inject:
                        ok, cube_timings = manager.inject_segmentation_from_cubes(
                            current_seg,
                            folder,
                        )
                        if ok:
                            segmentation_node = current_seg
                        else:
                            # Inject already tried RemoveAll fallback on the same node.
                            # Recreating a NEW segmentation node is much slower — last resort.
                            inj_err = str((cube_timings or {}).get("_inject_error") or "").strip()
                            self._appendFeed(
                                "Cube inject failed on existing node%s"
                                % ((" (%s)" % inj_err) if inj_err else ""),
                                error=True,
                            )
                            names_to_replace = {
                                manager._basename_without_extension(
                                    "%s_segmentation.nii.gz" % stem
                                )
                            }
                            manager.remove_scene_nodes_by_names(names_to_replace)
                            segmentation_node, _cube_timings = (
                                manager.load_segmentation_from_cubes(folder, stem)
                            )
                            self._appendFeed("Fell back to new segmentation node (slow path).")
                    else:
                        segmentation_node, _cube_timings = (
                            manager.load_segmentation_from_cubes(folder, stem)
                        )
                else:
                    segmentation_path = legacy_segmentation_path
                    if can_inject and manager.inject_segmentation_from_file(
                        current_seg,
                        segmentation_path,
                        isolate=False,
                    ):
                        segmentation_node = current_seg
                    else:
                        if can_inject:
                            names_to_replace = {
                                manager._basename_without_extension(segmentation_path)
                            }
                            manager.remove_scene_nodes_by_names(names_to_replace)
                        # Load directly from the project file (no cv_load_ temp copy).
                        segmentation_node = manager.load_segmentation(
                            segmentation_path,
                            isolate=False,
                        )
            finally:
                self._suppress_asset_ui_updates -= 1
                self._suppress_dirty -= 1
            if segmentation_node is not None:
                keep_ids.add(segmentation_node.GetID())
        step += 1
        self._setProgressStep(step, steps, "Loading ontology map…")
        self._pauseProgressPulse()
        self._removeUnexpectedLoadedNodes(before_ids, keep_ids)
        self._blockProjectAssetSignals(True)
        self._suppress_dirty += 1
        self._suppress_asset_ui_updates += 1
        try:
            self.volumeSelector.setCurrentNode(volume_node)
            self.segmentationSelector.setCurrentNode(segmentation_node)
            self._applyOntologyDocument(ontology_document)
            self._setOntologyComboLoadedFilename(document=ontology_document, filename=ontology_path)
            self._blockProjectAssetSignals(False)
        finally:
            self._blockProjectAssetSignals(False)
            self._suppress_asset_ui_updates -= 1
            self._suppress_dirty -= 1
        try:
            if not (from_snapshot and not load_volume and segmentation_node is current_seg):
                manager.present_in_slice_views(volume_node, segmentation_node)
        except Exception:
            logging.exception("Could not show the opened project in the slice views")
        loaded = {
            "volume": volume_node.GetName() if volume_node else "",
            "ontology": ontology_document.get("name") or os.path.basename(ontology_path),
        }
        if segmentation_node is not None:
            loaded["segmentation"] = segmentation_node.GetName()
        return loaded

    def _sceneDataNodeIds(self) -> set[str]:
        ids = set()
        scene = slicer.mrmlScene
        for class_name in (
            "vtkMRMLScalarVolumeNode",
            "vtkMRMLLabelMapVolumeNode",
            "vtkMRMLSegmentationNode",
        ):
            for index in range(scene.GetNumberOfNodesByClass(class_name)):
                node = scene.GetNthNodeByClass(index, class_name)
                if node is not None:
                    ids.add(node.GetID())
        return ids

    def _removeUnexpectedLoadedNodes(self, before_ids: set[str], keep_ids: set[str]) -> None:
        scene = slicer.mrmlScene
        for class_name in (
            "vtkMRMLScalarVolumeNode",
            "vtkMRMLLabelMapVolumeNode",
            "vtkMRMLSegmentationNode",
        ):
            for index in range(scene.GetNumberOfNodesByClass(class_name) - 1, -1, -1):
                node = scene.GetNthNodeByClass(index, class_name)
                if node is None:
                    continue
                node_id = node.GetID()
                if node_id in keep_ids or node_id in before_ids:
                    continue
                scene.RemoveNode(node)

    def _selectedVersionId(self) -> str | None:
        selected_items = self.historyTableWidget.selectedItems()
        if not selected_items:
            return None
        row = selected_items[0].row()
        id_item = self.historyTableWidget.item(row, 0)
        if not id_item:
            return None
        version_id = id_item.data(qt.Qt.UserRole)
        if version_id:
            return self._normalizeHistoryVersionId(version_id)
        return self._normalizeHistoryVersionId(id_item.text() if id_item else "") or None

