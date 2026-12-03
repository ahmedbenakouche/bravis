"""Compare with shared + Compare and merge flows."""

from __future__ import annotations

class CompareMergeMixin:
    def _askMergeChoice(self, source: str, target: str) -> bool:
        """Merge dialog: Compare and Merge / Cancel. Returns True to open the layout."""
        src = str(source or "").strip() or "?"
        dst = str(target or "").strip() or "?"
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle("Merge")
        box.setIcon(qt.QMessageBox.Question)
        box.setText("Merge branch %s onto %s?" % (src, dst))
        box.setInformativeText(
            "Opens a side-by-side view of both versions so you can review "
            "the differences, pick what to keep, then apply the merge onto %s."
            % dst
        )
        compare_btn = box.addButton("Compare and Merge", qt.QMessageBox.AcceptRole)
        box.addButton("Cancel", qt.QMessageBox.RejectRole)
        box.setDefaultButton(compare_btn)
        box.exec_()
        return box.clickedButton() == compare_btn

    def _askAcceptChoice(self, source: str, target: str = "main") -> bool:
        """Accept dialog: Compare and Merge / Cancel (no wholesale Accept)."""
        src = str(source or "").strip() or "?"
        dst = str(target or "").strip() or "main"
        if self._isMainHistoryLane(dst):
            dst = "main"
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle("Accept and Merge")
        box.setIcon(qt.QMessageBox.Question)
        box.setText("Accept branch %s onto %s?" % (src, dst))
        box.setInformativeText(
            "Opens a side-by-side view so you can review the differences, "
            "pick what to keep from the review, then apply onto %s.\n\n"
            "Applying closes the review request and marks the task accepted."
            % dst
        )
        compare_btn = box.addButton("Compare and Merge", qt.QMessageBox.AcceptRole)
        box.addButton("Cancel", qt.QMessageBox.RejectRole)
        box.setDefaultButton(compare_btn)
        box.exec_()
        return box.clickedButton() == compare_btn

    def _compareNodeStem(self, version_id: str) -> str:
        raw = str(version_id or "version").strip() or "version"
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in raw)
        return "CVCompare_%s" % safe

    def _removeCompareSegmentationNodes(self) -> None:
        scene = slicer.mrmlScene
        for index in range(scene.GetNumberOfNodesByClass("vtkMRMLSegmentationNode") - 1, -1, -1):
            node = scene.GetNthNodeByClass(index, "vtkMRMLSegmentationNode")
            if node is None:
                continue
            name = str(node.GetName() or "")
            if name.startswith("CVCompare_"):
                scene.RemoveNode(node)

    def _loadCompareSegmentationAtVersion(self, version_id: str):
        """Checkout tip files briefly and build a new CVCompare_* segmentation node."""
        local_path = str(getattr(self, "_local_project_path", None) or "").strip()
        sha, lane = self._shaAndLaneForVersion(version_id)
        if not local_path or not sha:
            raise RuntimeError("Could not resolve %s." % self._versionDisplayTag(version_id))
        return self._loadCompareSegmentationAtSha(sha, lane, version_id)

    def _loadCompareSegmentationAtSha(self, sha: str, lane: str, stem_key: str):
        """Checkout ``sha`` briefly and build a new CVCompare_* segmentation node."""
        local_path = str(getattr(self, "_local_project_path", None) or "").strip()
        tip = str(sha or "").strip()
        branch = str(lane or "").strip() or "main"
        if not local_path or not tip:
            raise RuntimeError("Could not resolve compare tip.")
        # Detached: Compare must never rewrite cv-review/* tips via branch -f.
        checkout_local_version(local_path, tip, branch, attach_branch=False)
        manager = DataManager()
        files = manager.discover_project_files(local_path)
        stem = self._compareNodeStem(stem_key)
        # Drop a leftover node with the same compare name before recreating.
        manager.remove_scene_nodes_by_names({"%s_segmentation" % stem})
        if files.get("segmentation_store"):
            node, _timings = manager.load_segmentation_from_cubes(local_path, stem=stem)
            return node
        seg_path = files.get("segmentation")
        if seg_path:
            node = manager.load_segmentation(seg_path, isolate=False)
            if node is not None:
                node.SetName("%s_segmentation" % stem)
            return node
        raise RuntimeError("No segmentation at %s." % (stem_key or tip[:8]))

    def _startMergeCompare(self, source_lane: str, target_lane: str) -> None:
        """Load target+source tips into temp nodes, show 2-row linked compare layout."""
        if getattr(self, "_merge_compare_session", None):
            self._appendFeed("Compare is already open — quit it first.", error=True)
            return
        local_path = str(getattr(self, "_local_project_path", None) or "").strip()
        if not local_path or not os.path.isdir(os.path.join(local_path, ".git")):
            self._appendFeed("Open the project first.", error=True)
            return
        if not self._projectDataIsLoaded():
            self._appendFeed("Open the project first.", error=True)
            return

        # Close Version tree immediately so Compare owns the screen.
        self._closeHistoryDialog()

        source_lane = normalize_lane_path(source_lane) or str(source_lane or "").strip()
        target_lane = normalize_lane_path(target_lane) or str(target_lane or "").strip() or "main"
        if self._isMainHistoryLane(target_lane):
            target_lane = "main"
        source_vid = self._tipVersionIdForLane(source_lane)
        target_vid = self._tipVersionIdForLane(target_lane)
        if not source_vid or not target_vid:
            self._appendFeed(
                "Could not find tips to compare (%s vs %s)."
                % (source_lane or "?", target_lane or "?"),
                error=True,
            )
            return
        source_label = self._versionDisplayTag(source_vid)
        target_label = self._versionDisplayTag(target_vid)
        restore_vid = str(getattr(self, "_currentVersionId", None) or "").strip()
        restore_sha, restore_lane = self._shaAndLaneForVersion(restore_vid)
        if not restore_sha:
            restore_sha = ""
            restore_lane = restore_lane or "main"
        volume_node = self._selectorCurrentNode("volumeSelector")
        work_seg = self._selectorCurrentNode("segmentationSelector")
        reuse_target = bool(work_seg is not None and restore_vid and restore_vid == target_vid)
        reuse_source = bool(work_seg is not None and restore_vid and restore_vid == source_vid)
        target_node = work_seg if reuse_target else None
        source_node = work_seg if reuse_source else None
        target_manifest = None
        source_manifest = None
        need_checkout_restore = False
        previous_layout = None
        compare_ok = False
        cube_overlay = None

        # Hide overlays first. Do NOT pauseRender for the whole load — that leaves
        # black views (1st open) or a stale framebuffer with an old segment (2nd open).
        # Compare slice singletons persist in Slicer across layout switches: reset them.
        MergeCompare.hide_all_scene_segmentations()
        MergeCompare.reset_compare_slice_views()
        self._openProgress("Compare and Merge", "Opening comparison views…")
        try:
            previous_layout = MergeCompare.apply_compare_layout(target_label, source_label)
            MergeCompare.assign_volume_only(volume_node)
            try:
                slicer.app.processEvents()
            except Exception:
                pass

            if reuse_target:
                target_manifest = SegmentationCubes.try_load_manifest(local_path)
            else:
                target_node = self._loadCompareSegmentationAtVersion(target_vid)
                target_manifest = SegmentationCubes.try_load_manifest(local_path)
                MergeCompare.hide_all_scene_segmentations()
                need_checkout_restore = True

            if reuse_source:
                source_node = work_seg
                if reuse_target and target_vid == source_vid:
                    source_manifest = target_manifest
                elif not reuse_target:
                    # Disk is still at target tip — brief checkout to read source manifest.
                    src_sha, src_lane = self._shaAndLaneForVersion(source_vid)
                    if src_sha:
                        checkout_local_version(
                            local_path, src_sha, src_lane, attach_branch=False
                        )
                        need_checkout_restore = True
                    source_manifest = SegmentationCubes.try_load_manifest(local_path)
                else:
                    source_manifest = SegmentationCubes.try_load_manifest(local_path)
            else:
                source_node = self._loadCompareSegmentationAtVersion(source_vid)
                source_manifest = SegmentationCubes.try_load_manifest(local_path)
                MergeCompare.hide_all_scene_segmentations()
                need_checkout_restore = True

            if need_checkout_restore and restore_sha:
                checkout_local_version(local_path, restore_sha, restore_lane)
            MergeCompare.hide_all_scene_segmentations()
            # Keep volume visible; strips any load-time overlay flash.
            MergeCompare.assign_volume_only(volume_node)
            try:
                slicer.app.processEvents()
            except Exception:
                pass
            if target_node is None or source_node is None:
                raise RuntimeError("Could not load both segmentations for compare.")

            rows = MergeCompare.segment_presence_rows(
                target_node, source_node, target_label, source_label
            )
            names = [str(row.get("name") or "") for row in rows]
            panel = getattr(self, "comparePanel", None)
            show_cube_diffs = True
            if panel is not None:
                panel.reset_controls()
                panel.set_version_labels(target_label, source_label)
                panel.set_segments(rows)
                show_cube_diffs = bool(panel.showCubeDiffsCheck.isChecked())
            cube_overlay = MergeCompare.CubeDiffOverlay()
            cube_count = cube_overlay.configure(
                target_manifest, source_manifest, volume_node
            )
            cube_rows = list(cube_overlay.cubes)
            cube_choices: dict[str, str] = {}
            self._merge_compare_session = {
                "source_lane": source_lane,
                "target_lane": target_lane,
                "target_node_id": target_node.GetID(),
                "source_node_id": source_node.GetID(),
                "work_seg_id": work_seg.GetID() if work_seg is not None else "",
                "volume_id": volume_node.GetID() if volume_node is not None else "",
                "segment_names": names,
                "segment_index": 0,
                "show_3d": False,
                "show_all": False,
                "cube_overlay": cube_overlay,
                "cube_diff_count": cube_count,
                "cube_rows": cube_rows,
                "cube_choices": cube_choices,
                "target_manifest": target_manifest,
                "source_manifest": source_manifest,
                "previous_layout": previous_layout,
                "panel": panel,
            }
            # Bind views while still hidden (no full-seg flash), then focus one label.
            MergeCompare.assign_volume_and_segmentations(
                volume_node, target_node, source_node, show_3d=False, reveal=False
            )
            if names:
                self._mergeCompareFocusIndex(0)
            else:
                MergeCompare.assign_volume_only(volume_node)
            cube_overlay.start(
                enabled=show_cube_diffs,
                click_callback=self._mergeCompareCubeClicked,
            )
            self._setCompareModeUi(True)
            compare_ok = True
        except Exception as error:
            try:
                if restore_sha and need_checkout_restore:
                    checkout_local_version(local_path, restore_sha, restore_lane)
            except Exception:
                pass
            if cube_overlay is not None:
                try:
                    cube_overlay.stop()
                except Exception:
                    pass
            self._removeCompareSegmentationNodes()
            MergeCompare.hide_all_scene_segmentations()
            MergeCompare.reset_compare_slice_views()
            self._merge_compare_session = None
            self._setCompareModeUi(False)
            if previous_layout is not None:
                MergeCompare.restore_layout(previous_layout)
                MergeCompare.set_linked_2d(False)
                MergeCompare.set_linked_3d(False)
                try:
                    if work_seg is not None:
                        MergeCompare.show_all_segments(work_seg)
                    DataManager().present_in_slice_views(volume_node, work_seg)
                except Exception:
                    pass
            self._showGithubError(error, box=True)
        finally:
            self._closeProgress()

        if not compare_ok:
            return
        self._appendFeed("Compare: %s (top) vs %s (bottom)." % (target_label, source_label))
        cube_n = int((getattr(self, "_merge_compare_session", None) or {}).get("cube_diff_count") or 0)
        if cube_n > 0:
            self._appendFeed("Cube diffs: %d changed cube(s)." % cube_n)
        elif target_manifest is None and source_manifest is None:
            self._appendFeed("Cube diffs: no manifests (legacy segmentation?).")
        else:
            self._appendFeed("Cube diffs: none (identical cube hashes).")

    def _blockIfMergeCompare(self, action: str = "This action") -> bool:
        """True when Compare is open — refuse Save / Switch / Version tree."""
        if not getattr(self, "_merge_compare_session", None):
            return False
        self._appendFeed(
            "Quit Compare first before %s."
            % (str(action or "continuing").strip().lower() or "continuing"),
            error=True,
        )
        return True

    def _setCompareModeUi(self, active: bool) -> None:
        """Left: only Compare and Merge. Right: only Activity feed."""
        active = bool(active)
        compare = getattr(self, "compareButton", None)
        left_normal = (
            getattr(self, "connexionButton", None),
            getattr(self, "projectButton", None),
            getattr(self, "messagesTaskButton", None),
            getattr(self, "messagesButton", None),
            getattr(self, "messagesBody", None),
        )
        if active:
            for widget in left_normal:
                if _qt_widget_is_valid(widget):
                    widget.setVisible(False)
            messages_btn = getattr(self, "messagesButton", None)
            if _qt_widget_is_valid(messages_btn):
                try:
                    messages_btn.blockSignals(True)
                    messages_btn.setChecked(False)
                    messages_btn.blockSignals(False)
                except Exception:
                    pass
            if _qt_widget_is_valid(compare):
                compare.setVisible(True)
                try:
                    compare.collapsed = False
                except Exception:
                    pass
        else:
            if _qt_widget_is_valid(compare):
                compare.setVisible(False)
            for widget in left_normal:
                if widget is getattr(self, "messagesBody", None):
                    continue  # stay collapsed until user opens Messages
                if _qt_widget_is_valid(widget):
                    widget.setVisible(True)

        # Right dock exploration + history (Activity feed stays visible).
        hide_on_compare = (
            getattr(self, "_dockGraphsTitle", None),
            getattr(self, "btnDependencyGraph", None),
            getattr(self, "btnHistoryGraph", None),
            getattr(self, "_dockHistoryTitle", None),
            getattr(self, "checkedOutLabel", None),
            getattr(self, "historyPlaceholder", None),
            getattr(self, "historyTableWidget", None),
            getattr(self, "_dockSeparator", None),
        )
        if active:
            for widget in hide_on_compare:
                if _qt_widget_is_valid(widget):
                    widget.setVisible(False)
            return
        for widget in (
            getattr(self, "_dockGraphsTitle", None),
            getattr(self, "btnDependencyGraph", None),
            getattr(self, "btnHistoryGraph", None),
            getattr(self, "_dockHistoryTitle", None),
            getattr(self, "_dockSeparator", None),
        ):
            if _qt_widget_is_valid(widget):
                widget.setVisible(True)
        try:
            self._updateCommitHistoryPanel()
        except Exception:
            pass

    def _mergeCompareNodes(self):
        session = getattr(self, "_merge_compare_session", None) or {}
        target = slicer.mrmlScene.GetNodeByID(session.get("target_node_id") or "")
        source = slicer.mrmlScene.GetNodeByID(session.get("source_node_id") or "")
        return target, source

    def _mergeCompareFocusIndex(self, index: int) -> None:
        session = getattr(self, "_merge_compare_session", None)
        if not session:
            return
        names = list(session.get("segment_names") or [])
        if not names:
            return
        index = max(0, min(int(index), len(names) - 1))
        session["segment_index"] = index
        panel = session.get("panel")
        if panel is not None:
            try:
                panel.set_current_index(index)
            except Exception:
                pass
        name = names[index]
        target, source = self._mergeCompareNodes()
        # Overview mode: keep all segments / true colors; only move list highlight.
        if not bool(session.get("show_all")):
            show_3d = bool(session.get("show_3d"))
            MergeCompare.focus_segment_name(
                target,
                name,
                show_3d=show_3d,
                override_color=MergeCompare.COMPARE_COLOR_TARGET,
            )
            MergeCompare.focus_segment_name(
                source,
                name,
                show_3d=show_3d,
                override_color=MergeCompare.COMPARE_COLOR_SOURCE,
            )
        # Jump 2D slices to this segment (same as scrolling the cut manually).
        ras = MergeCompare.segment_center_ras(
            target, name
        ) or MergeCompare.segment_center_ras(source, name)
        if ras is not None:
            MergeCompare.jump_compare_slices_to_ras(ras)

    def _mergeCompareListRowChanged(self, row: int) -> None:
        panel = getattr(self, "comparePanel", None)
        if panel is not None and getattr(panel, "_suppress_list", False):
            return
        if row < 0:
            return
        self._mergeCompareFocusIndex(int(row))

    def _mergeCompareSetShowAll(self, checked: bool = False) -> None:
        session = getattr(self, "_merge_compare_session", None)
        if not session:
            return
        session["show_all"] = bool(checked)
        target, source = self._mergeCompareNodes()
        show_3d = bool(session.get("show_3d"))
        if checked:
            MergeCompare.show_all_segments_both(target, source, show_3d=show_3d)
            return
        names = list(session.get("segment_names") or [])
        if names:
            self._mergeCompareFocusIndex(int(session.get("segment_index") or 0))
        else:
            MergeCompare.clear_segment_color_overrides(target)
            MergeCompare.clear_segment_color_overrides(source)

    def _mergeCompareSetShowCubeDiffs(self, checked: bool = False) -> None:
        session = getattr(self, "_merge_compare_session", None)
        if not session:
            return
        overlay = session.get("cube_overlay")
        if overlay is not None:
            try:
                overlay.set_enabled(bool(checked))
            except Exception:
                logging.exception("Could not toggle cube-diff overlay")

    def _mergeCompareSetAutoSelect(self, checked: bool = False) -> None:
        """Check: fill empty↔filled choices. Uncheck: leave cyan as-is."""
        if not checked:
            return
        session = getattr(self, "_merge_compare_session", None)
        if not session:
            return
        target_manifest = session.get("target_manifest")
        source_manifest = session.get("source_manifest")
        choices = dict(session.get("cube_choices") or {})
        auto_n = 0
        conflict_n = 0
        for cube in list(session.get("cube_rows") or []):
            key = str((cube or {}).get("key") or "").strip()
            if not key:
                continue
            side = MergeCompare.auto_choice_for_cube(
                target_manifest, source_manifest, key
            )
            if side in ("upper", "lower"):
                choices[key] = side
                auto_n += 1
            else:
                conflict_n += 1
        session["cube_choices"] = choices
        overlay = session.get("cube_overlay")
        if overlay is not None:
            try:
                overlay.set_choices(choices)
            except Exception:
                logging.exception("Could not highlight auto-selected cubes")
        total = len(list(session.get("cube_rows") or []))
        chosen = sum(
            1
            for v in choices.values()
            if str(v or "").strip().lower() in ("upper", "lower")
        )
        self._appendFeed(
            "Auto-select: %d clear change(s), %d conflict(s) left (%d/%d chosen)."
            % (auto_n, conflict_n, chosen, total)
        )

    def _mergeCompareCubeClicked(self, key: str, side: str) -> None:
        """Click side to choose; re-click same side to clear. Cyan only on that side."""
        session = getattr(self, "_merge_compare_session", None)
        if not session:
            return
        key = str(key or "").strip()
        side = str(side or "").strip().lower()
        choose = "upper" if side == "upper" else "lower" if side == "lower" else ""
        if not key or not choose:
            return
        choices = dict(session.get("cube_choices") or {})
        previous = str(choices.get(key) or "").strip().lower()
        if previous == choose:
            choices.pop(key, None)
            action = "cleared"
        else:
            choices[key] = choose
            action = "keep %s" % choose
        session["cube_choices"] = choices
        overlay = session.get("cube_overlay")
        if overlay is not None:
            try:
                overlay.set_choices(choices)
            except Exception:
                logging.exception("Could not highlight chosen cubes")
        total = len(list(session.get("cube_rows") or []))
        chosen = sum(
            1
            for v in choices.values()
            if str(v or "").strip().lower() in ("upper", "lower")
        )
        self._appendFeed("Cube %s → %s (%d/%d)." % (key, action, chosen, total))

    def _mergeCompareApply(self) -> None:
        session = getattr(self, "_merge_compare_session", None)
        if not session:
            return
        cubes = list(session.get("cube_rows") or [])
        choices = dict(session.get("cube_choices") or {})
        if not cubes:
            self._appendFeed("No changed cubes to merge.", error=True)
            return
        missing = [
            str(c.get("key") or "")
            for c in cubes
            if str(choices.get(str(c.get("key") or "")) or "").strip().lower()
            not in ("upper", "lower")
        ]
        if missing:
            self._appendFeed(
                "Apply merge: %d cube(s) still unchosen — click upper/lower 2D views."
                % len(missing),
                error=True,
            )
            return
        merged = MergeCompare.build_merged_manifest(
            session.get("target_manifest"),
            session.get("source_manifest"),
            choices,
        )
        if merged is None:
            self._appendFeed("Apply merge: could not build merged manifest.", error=True)
            return
        source_lane = str(session.get("source_lane") or "").strip()
        target_lane = str(session.get("target_lane") or "").strip() or "main"
        tip_conflict = bool(session.get("tip_conflict"))
        conflict_lane = str(session.get("conflict_lane") or source_lane).strip()
        if self._isMainHistoryLane(target_lane):
            target_lane = "main"
        if not source_lane:
            self._appendFeed("Apply merge: missing source branch.", error=True)
            return
        local_path = str(getattr(self, "_local_project_path", None) or "").strip()
        if not local_path or not os.path.isdir(os.path.join(local_path, ".git")):
            self._appendFeed("Open the project first.", error=True)
            return
        upper_n = sum(1 for v in choices.values() if v == "upper")
        lower_n = sum(1 for v in choices.values() if v == "lower")
        full_name = self._currentProjectName() or ""
        pr_number = None
        if (not tip_conflict) and target_lane == "main" and full_name:
            try:
                req = find_open_review_request_for_branch(full_name, source_lane)
            except Exception:
                req = None
            if isinstance(req, dict):
                pr_number = req.get("number")
        me = (self._githubLogin() or "").strip()
        # Leave Compare before checkouts so temp segs/layout are gone.
        # tip-conflict Apply: suppress Quit→queue offer (we advance after success).
        self._plan_merge_advancing = True
        try:
            self._exitMergeCompare(feed_message=None)
        finally:
            self._plan_merge_advancing = False
        self._openProgress("Merge", "Applying cube merge…")
        try:
            if tip_conflict:
                self._updateProgress(
                    "Writing merged cubes on %s…" % (conflict_lane or source_lane)
                )
                merge_cube_manifest_resolving_tip_conflict(
                    local_path,
                    conflict_lane or source_lane,
                    merged,
                )
                # Do NOT capture_remote_sync_caps here — that would ack every
                # origin tip (e.g. paint main/6 shared while main is still pending).
            else:
                local_freeze = copy.deepcopy(
                    getattr(self, "_project_history_bundle", None)
                )
                ensure_can_share_with_shared(
                    local_path, local_history=local_freeze, action="merge"
                )
                self._updateProgress("Writing merged cubes onto %s…" % target_lane)
                merge_cube_manifest_onto_lane(
                    local_path,
                    source_lane,
                    target_lane,
                    merged,
                    full_name=full_name,
                    pr_number=pr_number,
                )
                save_remote_sync_caps(local_path, capture_remote_sync_caps(local_path))
            self._updateProgress("Updating version history…")
            history = read_project_history(local_path)
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._showGithubError(error, box=True)
            if tip_conflict:
                # Keep pending; offer next / cancel for the rest of the queue.
                self._offerNextPlanMergeCompare()
            return
        # Keep progress open through UI rebuild + activity (same freeze as Share).
        unshared = self._historyHasUnsharedVersion(history)
        self._updateProgress("Updating the Version tree…")
        self._suppress_dirty += 1
        self._suppress_asset_ui_updates += 1
        version_id = None
        try:
            # Tip-conflict: land on the merged unshared tip of the conflict lane
            # (dotted node) — do not restore the pre-Compare version (that could
            # move main back onto an abandoned local tip after Reset).
            # Accept merge: follow HEAD tip as before.
            if tip_conflict:
                self._applyProjectHistoryBundle(history, follow_head=False)
                version_id = self._tipVersionIdForLane(
                    conflict_lane or source_lane
                ) or history.get("head_id")
            else:
                version_id = self._applyProjectHistoryBundle(
                    history, follow_head=True
                )
            if version_id:
                self._currentVersionId = version_id
                sha, lane = self._shaAndLaneForVersion(version_id)
                if sha:
                    self._updateProgress(
                        "Loading %s…" % self._versionDisplayTag(version_id)
                    )
                    checkout_local_version(local_path, sha, lane)
                    self._loadOpenedProjectAssets(
                        local_path, volume_folder=local_path
                    )
                    self._rememberProjectSceneNodes(
                        self._selectorCurrentNode("volumeSelector"),
                        self._selectorCurrentNode("segmentationSelector"),
                    )
            self._clearChangeFlags()
            self._unshared_version = unshared
            self._syncAssetDataObservers()
        finally:
            self._suppress_asset_ui_updates -= 1
            self._suppress_dirty -= 1
        self._refreshUiState()
        self._clearChangeFlags()
        self._unshared_version = unshared
        if version_id:
            self._currentVersionId = version_id
            self._selectHistoryRowForVersion(version_id)
        self._updateVersionActionButtons()
        self._armLoadSettle()
        self._updateActiveVersionIndicators()
        self._updateTaskButtonUi()
        # Tip-conflict Apply is local-only (no Share / no remote activity notify).
        if not tip_conflict:
            self._updateProgress("Recording activity…")
            if target_lane == "main":
                task = self._activeTaskForBranchSlug(source_lane)
                if task is not None and str(task.get("status") or "") != "accepted":
                    self._markTaskAccepted(task)
                else:
                    self._recordActivity(
                        full_name,
                        "accept",
                        "%s merged cubes from %s onto main."
                        % (me or "Someone", source_lane),
                    )
            else:
                self._recordActivity(
                    full_name,
                    "accept",
                    "%s merged cubes from %s onto %s."
                    % (me or "Someone", source_lane, target_lane),
                )
        self._closeProgress()
        applied_lane = conflict_lane or target_lane
        self._appendFeed(
            "Applied cube merge: %d cube(s) (%d upper, %d lower) onto %s%s."
            % (
                len(cubes),
                upper_n,
                lower_n,
                applied_lane,
                " (local only — Share when ready)" if tip_conflict else "",
            )
        )
        self._refreshOpenVersionTreeIfNeeded()
        if tip_conflict:
            # Freeze caps to the rebuilt tree only (scrub accidental absorbs of
            # still-pending conflict lanes from a prior full capture).
            try:
                save_remote_sync_caps(
                    local_path,
                    derive_remote_sync_caps_from_history(local_path, history),
                )
            except (GitHubAuthError, OSError, RuntimeError, TypeError, ValueError):
                pass
            self._markPlanMergeLaneApplied(conflict_lane or source_lane)
            if not self._planMergeComparePending():
                # Only when the whole plan is done — a partial Apply must not
                # ack versions_at while other tip conflicts remain untreated.
                self._clearPendingPlanMergeLanes()
                project = full_name or self._currentProjectName()
                stamp = self._newestVersionsSyncStamp() or time.strftime(
                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
                )
                if project and stamp:
                    self._persistReadCursor(project, versions_at=stamp)
            self._offerNextPlanMergeCompare()

    def _mergeCompareSetShow3d(self, checked: bool = False) -> None:
        session = getattr(self, "_merge_compare_session", None)
        if not session:
            return
        session["show_3d"] = bool(checked)
        target, source = self._mergeCompareNodes()
        if bool(session.get("show_all")):
            MergeCompare.show_all_segments_both(target, source, show_3d=bool(checked))
            return
        MergeCompare.set_segmentations_show_3d(target, source, bool(checked))
        # Re-apply current segment so 3D visibility matches Prev/Next focus.
        names = list(session.get("segment_names") or [])
        if names:
            self._mergeCompareFocusIndex(int(session.get("segment_index") or 0))

    def _mergeComparePrev(self) -> None:
        session = getattr(self, "_merge_compare_session", None)
        if not session:
            return
        names = list(session.get("segment_names") or [])
        if not names:
            return
        index = int(session.get("segment_index") or 0) - 1
        if index < 0:
            index = len(names) - 1
        self._mergeCompareFocusIndex(index)

    def _mergeCompareNext(self) -> None:
        session = getattr(self, "_merge_compare_session", None)
        if not session:
            return
        names = list(session.get("segment_names") or [])
        if not names:
            return
        index = int(session.get("segment_index") or 0) + 1
        if index >= len(names):
            index = 0
        self._mergeCompareFocusIndex(index)

    def _exitMergeCompare(self, *, feed_message: str | None = "Quit Compare.") -> None:
        session = getattr(self, "_merge_compare_session", None)
        if not session:
            return
        tip_conflict = bool(session.get("tip_conflict"))
        conflict_lane = str(session.get("conflict_lane") or "").strip()
        # Prevent re-entry while we tear down.
        self._merge_compare_session = None
        self._openProgress("Compare and Merge", "Leaving Compare and Merge…")
        try:
            overlay = session.get("cube_overlay")
            if overlay is not None:
                try:
                    overlay.stop()
                except Exception:
                    logging.exception("Could not stop cube-diff overlay")
            panel = session.get("panel") or getattr(self, "comparePanel", None)
            if panel is not None:
                try:
                    panel.reset_controls()
                except Exception:
                    pass
            self._setCompareModeUi(False)
            # Clear green/red overrides on reused work seg before dropping temp nodes.
            for node_id in (
                session.get("target_node_id"),
                session.get("source_node_id"),
                session.get("work_seg_id"),
            ):
                node = slicer.mrmlScene.GetNodeByID(str(node_id or ""))
                if node is not None:
                    MergeCompare.clear_segment_color_overrides(node)
            # Drop temp segs and wipe compare singletons before leaving the layout
            # (those slice nodes are reused next Compare and otherwise keep old overlays).
            self._removeCompareSegmentationNodes()
            MergeCompare.hide_all_scene_segmentations()
            MergeCompare.reset_compare_slice_views()
            MergeCompare.restore_layout(session.get("previous_layout"))
            MergeCompare.set_linked_2d(False)
            MergeCompare.set_linked_3d(False)
            work_seg = slicer.mrmlScene.GetNodeByID(session.get("work_seg_id") or "")
            volume = slicer.mrmlScene.GetNodeByID(session.get("volume_id") or "")
            if work_seg is None:
                work_seg = self._selectorCurrentNode("segmentationSelector")
            if volume is None:
                volume = self._selectorCurrentNode("volumeSelector")
            if work_seg is not None:
                try:
                    MergeCompare.show_all_segments(work_seg)
                    display = work_seg.GetDisplayNode()
                    if display is not None:
                        display.SetVisibility(True)
                        # Empty ViewNodeIDs = show in ALL views (including dormant compare
                        # slices). Clear then let present_in_slice_views reattach defaults.
                        try:
                            display.RemoveAllViewNodeIDs()
                        except Exception:
                            pass
                except Exception:
                    pass
            try:
                DataManager().present_in_slice_views(volume, work_seg)
            except Exception:
                logging.exception("Could not restore slice views after Compare")
            if feed_message:
                self._appendFeed(str(feed_message))
        finally:
            self._closeProgress()
        # Étape 5 queue: Quit without Apply → keep pending flag, offer next.
        if (
            tip_conflict
            and feed_message is not None
            and not getattr(self, "_plan_merge_advancing", False)
        ):
            self._skipPlanMergeLaneInQueue(conflict_lane)
            self._offerNextPlanMergeCompare()

    def _startNextPlanMergeCompare(self) -> None:
        """Open MergeCompare for the next queued tip-conflict lane."""
        queue = list(getattr(self, "_plan_merge_queue", None) or [])
        if not queue:
            self._closeProgress()
            if self._planMergeComparePending():
                self._appendFeed(
                    "Compare and merge still pending: %s."
                    % ", ".join(getattr(self, "_pending_plan_merge_lanes", None) or [])
                )
            else:
                self._appendFeed("Compare and merge plan finished.")
            self._updateNotificationsBadge()
            return
        lane = queue[0]
        self._startTipConflictMergeCompare(lane)

    def _offerNextPlanMergeCompare(self) -> None:
        """After Apply/Quit: Compare next or Cancel remaining."""
        queue = list(getattr(self, "_plan_merge_queue", None) or [])
        pending = list(getattr(self, "_pending_plan_merge_lanes", None) or [])
        if not queue:
            if pending:
                self._appendFeed(
                    "Stopped — still pending Compare and merge: %s."
                    % ", ".join(pending)
                )
            else:
                self._clearPendingPlanMergeLanes()
                self._appendFeed("Compare and merge plan finished.")
            self._updateNotificationsBadge()
            return
        next_lane = queue[0]
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle("Compare and merge")
        box.setIcon(qt.QMessageBox.Question)
        box.setText("Continue Compare and merge?")
        box.setInformativeText(
            "Next branch: %s\n"
            "Still pending Apply: %s"
            % (next_lane, ", ".join(pending) if pending else "(none)")
        )
        next_btn = box.addButton("Compare next", qt.QMessageBox.AcceptRole)
        cancel_btn = box.addButton("Cancel remaining", qt.QMessageBox.RejectRole)
        box.setDefaultButton(next_btn)
        box.exec_()
        if box.clickedButton() == next_btn:
            self._startNextPlanMergeCompare()
            return
        # Cancel remaining: clear run queue; keep pending flag for the bell.
        self._plan_merge_queue = []
        # Re-freeze caps to the Version tree so untreated pending lanes do not
        # keep showing shared tips as if already Validated.
        local_path = str(getattr(self, "_local_project_path", None) or "").strip()
        bundle = getattr(self, "_project_history_bundle", None)
        if local_path and bundle:
            try:
                save_remote_sync_caps(
                    local_path,
                    derive_remote_sync_caps_from_history(local_path, bundle),
                )
            except (GitHubAuthError, OSError, RuntimeError, TypeError, ValueError):
                pass
        self._appendFeed(
            "Cancelled remaining Compare and merge — still pending: %s."
            % (", ".join(pending) if pending else "(none)")
        )
        self._updateNotificationsBadge()
        _ = cancel_btn

    def _startTipConflictMergeCompare(self, lane: str) -> None:
        """Compare shared tip (upper) vs local tip (lower) on the same conflicted lane."""
        if getattr(self, "_merge_compare_session", None):
            self._closeProgress()
            self._appendFeed("Compare is already open — quit it first.", error=True)
            return
        local_path = str(getattr(self, "_local_project_path", None) or "").strip()
        if not local_path or not os.path.isdir(os.path.join(local_path, ".git")):
            self._closeProgress()
            self._appendFeed("Open the project first.", error=True)
            return
        if not self._projectDataIsLoaded():
            self._closeProgress()
            self._appendFeed("Open the project first.", error=True)
            return
        self._closeHistoryDialog()
        display = normalize_lane_path(lane) or str(lane or "").strip()
        if self._isMainHistoryLane(display):
            display = "main"
        if not display:
            self._closeProgress()
            self._appendFeed("Could not find the conflicted branch.", error=True)
            return
        self._openOrUpdateProgress(
            "Compare and Merge", "Reading tips for %s…" % display
        )
        try:
            fetch_remote_updates(local_path)
        except (GitHubAuthError, OSError, RuntimeError, ValueError):
            pass
        local_tip, shared_tip = lane_local_and_origin_tips(local_path, display)
        if not local_tip or not shared_tip:
            self._closeProgress()
            self._appendFeed(
                "Could not find local/shared tips for %s." % display,
                error=True,
            )
            return
        if local_tip == shared_tip:
            self._appendFeed(
                "Branch %s already matches shared — skipping." % display
            )
            self._markPlanMergeLaneApplied(display)
            self._startNextPlanMergeCompare()
            return

        target_label = "%s (shared)" % display
        source_label = "%s (local)" % display
        restore_vid = str(getattr(self, "_currentVersionId", None) or "").strip()
        restore_sha, restore_lane = self._shaAndLaneForVersion(restore_vid)
        if not restore_sha:
            restore_sha = ""
            restore_lane = restore_lane or "main"
        volume_node = self._selectorCurrentNode("volumeSelector")
        work_seg = self._selectorCurrentNode("segmentationSelector")
        target_node = None
        source_node = None
        target_manifest = None
        source_manifest = None
        need_checkout_restore = False
        previous_layout = None
        compare_ok = False
        cube_overlay = None

        MergeCompare.hide_all_scene_segmentations()
        MergeCompare.reset_compare_slice_views()
        self._openOrUpdateProgress(
            "Compare and Merge", "Opening comparison views…"
        )
        try:
            previous_layout = MergeCompare.apply_compare_layout(
                target_label, source_label
            )
            MergeCompare.assign_volume_only(volume_node)
            try:
                slicer.app.processEvents()
            except Exception:
                pass

            target_node = self._loadCompareSegmentationAtSha(
                shared_tip, display, "%s_shared" % display
            )
            target_manifest = SegmentationCubes.try_load_manifest(local_path)
            MergeCompare.hide_all_scene_segmentations()
            need_checkout_restore = True

            source_node = self._loadCompareSegmentationAtSha(
                local_tip, display, "%s_local" % display
            )
            source_manifest = SegmentationCubes.try_load_manifest(local_path)
            MergeCompare.hide_all_scene_segmentations()

            if need_checkout_restore and restore_sha:
                checkout_local_version(local_path, restore_sha, restore_lane)
            MergeCompare.hide_all_scene_segmentations()
            MergeCompare.assign_volume_only(volume_node)
            try:
                slicer.app.processEvents()
            except Exception:
                pass
            if target_node is None or source_node is None:
                raise RuntimeError("Could not load both segmentations for compare.")

            rows = MergeCompare.segment_presence_rows(
                target_node, source_node, target_label, source_label
            )
            names = [str(row.get("name") or "") for row in rows]
            panel = getattr(self, "comparePanel", None)
            show_cube_diffs = True
            if panel is not None:
                panel.reset_controls()
                panel.set_version_labels(target_label, source_label)
                panel.set_segments(rows)
                show_cube_diffs = bool(panel.showCubeDiffsCheck.isChecked())
            cube_overlay = MergeCompare.CubeDiffOverlay()
            cube_count = cube_overlay.configure(
                target_manifest, source_manifest, volume_node
            )
            cube_rows = list(cube_overlay.cubes)
            cube_choices: dict[str, str] = {}
            self._merge_compare_session = {
                "tip_conflict": True,
                "conflict_lane": display,
                "source_lane": display,
                "target_lane": display,
                "local_tip_sha": local_tip,
                "shared_tip_sha": shared_tip,
                "target_node_id": target_node.GetID(),
                "source_node_id": source_node.GetID(),
                "work_seg_id": work_seg.GetID() if work_seg is not None else "",
                "volume_id": volume_node.GetID() if volume_node is not None else "",
                "segment_names": names,
                "segment_index": 0,
                "show_3d": False,
                "show_all": False,
                "cube_overlay": cube_overlay,
                "cube_diff_count": cube_count,
                "cube_rows": cube_rows,
                "cube_choices": cube_choices,
                "target_manifest": target_manifest,
                "source_manifest": source_manifest,
                "previous_layout": previous_layout,
                "panel": panel,
            }
            MergeCompare.assign_volume_and_segmentations(
                volume_node, target_node, source_node, show_3d=False, reveal=False
            )
            if names:
                self._mergeCompareFocusIndex(0)
            else:
                MergeCompare.assign_volume_only(volume_node)
            cube_overlay.start(
                enabled=show_cube_diffs,
                click_callback=self._mergeCompareCubeClicked,
            )
            self._setCompareModeUi(True)
            compare_ok = True
        except Exception as error:
            try:
                if restore_sha and need_checkout_restore:
                    checkout_local_version(local_path, restore_sha, restore_lane)
            except Exception:
                pass
            if cube_overlay is not None:
                try:
                    cube_overlay.stop()
                except Exception:
                    pass
            self._removeCompareSegmentationNodes()
            MergeCompare.hide_all_scene_segmentations()
            MergeCompare.reset_compare_slice_views()
            self._merge_compare_session = None
            self._setCompareModeUi(False)
            if previous_layout is not None:
                MergeCompare.restore_layout(previous_layout)
                MergeCompare.set_linked_2d(False)
                MergeCompare.set_linked_3d(False)
                try:
                    if work_seg is not None:
                        MergeCompare.show_all_segments(work_seg)
                    DataManager().present_in_slice_views(volume_node, work_seg)
                except Exception:
                    pass
            self._showGithubError(error, box=True)
        finally:
            self._closeProgress()

        if not compare_ok:
            return
        self._appendFeed(
            "Compare tip conflict on %s: shared (top) vs local (bottom)."
            % display
        )
        cube_n = int(
            (getattr(self, "_merge_compare_session", None) or {}).get(
                "cube_diff_count"
            )
            or 0
        )
        if cube_n > 0:
            self._appendFeed("Cube diffs: %d changed cube(s)." % cube_n)
        elif target_manifest is None and source_manifest is None:
            self._appendFeed("Cube diffs: no manifests (legacy segmentation?).")
        else:
            self._appendFeed("Cube diffs: none (identical cube hashes).")

    def _planMergeComparePending(self) -> bool:
        """True while planned Compare-and-merge lanes are not all Applied yet."""
        return bool(getattr(self, "_pending_plan_merge_lanes", None) or [])

    def _sortPlanMergeLanes(self, lanes) -> list:
        """Parent lanes before nested children, then name."""
        ordered = []
        seen = set()
        for name in lanes or ():
            label = str(name).strip()
            key = label.lower()
            if not label or key in seen:
                continue
            ordered.append(label)
            seen.add(key)
        ordered.sort(key=lambda item: (str(item).count("/"), str(item).lower()))
        return ordered

    def _setPendingPlanMergeLanes(self, lanes) -> None:
        pending = self._sortPlanMergeLanes(lanes)
        self._pending_plan_merge_lanes = list(pending)
        self._plan_merge_queue = list(pending)
        self._updateNotificationsBadge()

    def _clearPendingPlanMergeLanes(self) -> None:
        self._pending_plan_merge_lanes = []
        self._plan_merge_queue = []
        self._updateNotificationsBadge()

    def _markPlanMergeLaneApplied(self, lane: str) -> None:
        key = str(lane or "").strip().lower()
        if not key:
            return
        self._pending_plan_merge_lanes = [
            name
            for name in (getattr(self, "_pending_plan_merge_lanes", None) or [])
            if str(name).strip().lower() != key
        ]
        self._plan_merge_queue = [
            name
            for name in (getattr(self, "_plan_merge_queue", None) or [])
            if str(name).strip().lower() != key
        ]
        self._updateNotificationsBadge()

    def _skipPlanMergeLaneInQueue(self, lane: str) -> None:
        """Quit without Apply: keep pending flag, advance the run queue."""
        key = str(lane or "").strip().lower()
        if not key:
            return
        self._plan_merge_queue = [
            name
            for name in (getattr(self, "_plan_merge_queue", None) or [])
            if str(name).strip().lower() != key
        ]

    def _openCompareWithShared(self) -> None:
        """Fetch for compare only — does not refresh the Version tree until Validate."""
        if not self._hasSelectedProject():
            self._appendFeed("Select a project first.", error=True)
            return
        if self._projectUsesLocalInfoOnly():
            if getattr(self, "_local_mode", False):
                self._showConnectRequired()
            else:
                self._showActionUnavailable(
                    "This project is not on GitHub — "
                    "Compare with shared is unavailable."
                )
            return
        local_path = getattr(self, "_local_project_path", None) or ""
        if not local_path or not getattr(self, "_server_pulled", False):
            self._appendFeed("Open the project first.", error=True)
            return
        # Freeze Version tree UI *and* use that exact state as Compare → Local.
        saved_bundle = copy.deepcopy(getattr(self, "_project_history_bundle", None))
        saved_version_id = getattr(self, "_currentVersionId", None)
        saved_unshared = bool(getattr(self, "_unshared_version", False))
        local_snapshot = saved_bundle
        peek_caps = None
        self._openProgress("Compare with shared", "Reading the shared project…")
        try:
            if not local_snapshot or not (
                local_snapshot.get("version_specs") or local_snapshot.get("sha_by_id")
            ):
                self._updateProgress("Snapshotting local versions…")
                local_snapshot = read_project_history(local_path)
                if saved_bundle is None:
                    saved_bundle = copy.deepcopy(local_snapshot)
            # Isolate freeze from Compare internals (shallow copies must not mutate UI).
            local_snapshot = copy.deepcopy(local_snapshot)
            self._updateProgress("Reading the shared project…")
            fetch_remote_updates(local_path)
            # Caps from the freeze *after* fetch so tip walks see full commit graphs,
            # but still only acknowledge SHAs already on the Version tree (no absorb).
            peek_caps = derive_remote_sync_caps_from_history(local_path, local_snapshot)
            save_remote_sync_caps(local_path, peek_caps)
            self._updateProgress("Building version graphs…")
            # Local = frozen Version tree; Remote = origin/* after fetch; diff = SHA Δ.
            compare = read_compare_project_histories(
                local_path,
                local_history=local_snapshot,
                remote_tips_synced=True,
            )
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._closeProgress()
            self._showGithubError(error, box=True)
            return
        self._closeProgress()
        # Quit/Cancel remaining left a pending-merge flag for the bell. If this
        # Compare sees no tip conflict anymore, drop it (aligned / local-ahead
        # only must not keep "behind").
        if not bool((compare or {}).get("conflict")):
            self._clearPendingPlanMergeLanes()
        # Re-assert frozen UI (fetch must never rewrite the Version tree panel).
        self._project_history_bundle = saved_bundle
        self._currentVersionId = saved_version_id
        self._unshared_version = saved_unshared
        self._updateCommitHistoryPanel()
        self._updateVersionActionButtons()

        dialog = CompareWithSharedDialog(slicer.util.mainWindow(), compare)
        accepted = dialog.exec_() == qt.QDialog.Accepted
        action = str(getattr(dialog, "action", "") or "") if accepted else ""
        if action == CompareWithSharedDialog.ACTION_UPDATE:
            self._clearPendingPlanMergeLanes()
            self._applySharedVersionsUpdate(local_path, fetched=True)
            return
        conflict_lanes = list(getattr(dialog, "_conflict_lanes", None) or [])
        if not conflict_lanes:
            conflict_lanes = list((compare or {}).get("conflict_lanes") or [])
        reset_lanes = list(getattr(dialog, "_reset_lanes", None) or [])
        if not reset_lanes:
            reset_lanes = list((compare or {}).get("reset_lanes") or conflict_lanes)
        if action == CompareWithSharedDialog.ACTION_RESET:
            # Full Reset all (no merge queue after) clears pending merges.
            if self._resetToSharedVersions(local_path, reset_lanes or conflict_lanes):
                self._clearPendingPlanMergeLanes()
            return
        if action == CompareWithSharedDialog.ACTION_MERGE:
            # Étape 4+5: Reset/shared-ahead/obsolete, then MergeCompare queue.
            lane_plan = dict(getattr(dialog, "lane_plan", None) or {})
            plan_reset = [
                str(name).strip()
                for name, choice in lane_plan.items()
                if str(choice).strip().lower() == "reset" and str(name).strip()
            ]
            shared_ahead = list(getattr(dialog, "_shared_ahead_lanes", None) or [])
            if not shared_ahead:
                shared_ahead = list((compare or {}).get("shared_ahead_lanes") or [])
            obsolete = list(getattr(dialog, "_obsolete_merged_lanes", None) or [])
            if not obsolete:
                obsolete = list((compare or {}).get("obsolete_merged_lanes") or [])
            apply_lanes = []
            seen_apply = set()
            for name in (
                plan_reset
                + [str(item).strip() for item in shared_ahead if str(item).strip()]
                + [str(item).strip() for item in obsolete if str(item).strip()]
            ):
                key = name.lower()
                if key in seen_apply:
                    continue
                apply_lanes.append(name)
                seen_apply.add(key)
            remaining_merge = self._sortPlanMergeLanes(
                [
                    str(name).strip()
                    for name, choice in lane_plan.items()
                    if str(choice).strip().lower() == "merge" and str(name).strip()
                ]
            )
            if apply_lanes:
                # Keep progress open when MergeCompare follows (no gap between phases).
                if not self._resetToSharedVersions(
                    local_path,
                    apply_lanes,
                    remaining_merge_lanes=remaining_merge,
                    keep_progress_open=bool(remaining_merge),
                ):
                    return
            if remaining_merge:
                self._setPendingPlanMergeLanes(remaining_merge)
                self._appendFeed(
                    "Compare and merge pending: %s."
                    % ", ".join(remaining_merge)
                )
                self._openOrUpdateProgress(
                    "Compare and Merge", "Opening comparison views…"
                )
                self._startNextPlanMergeCompare()
            return
        # Cancel / Close / no Validate action: keep frozen tree + peek caps.
        if peek_caps is not None:
            save_remote_sync_caps(local_path, peek_caps)
        self._project_history_bundle = saved_bundle
        self._currentVersionId = saved_version_id
        self._unshared_version = saved_unshared
        self._updateCommitHistoryPanel()
        self._updateVersionActionButtons()
        self._updateNotificationsBadge()

    def _markTaskAccepted(self, task: dict) -> None:
        juniors = _task_junior_logins(task)
        description = str(
            (task or {}).get("submitted_description")
            or (task or {}).get("description")
            or ""
        ).strip()
        excerpt = _task_excerpt(description)
        body = (
            "accepted this task: %s" % excerpt if excerpt else "accepted this task."
        )
        try:
            message = build_project_message(self._githubLogin(), body, kind="task")
        except (GitHubAuthError, OSError, RuntimeError, ValueError) as error:
            self._appendFeed(str(error).split("\n")[0], error=True)
            return
        message["task_op"] = "accept"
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

