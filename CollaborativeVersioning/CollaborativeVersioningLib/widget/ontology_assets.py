"""Ontology map + anatomy coverage helpers."""

from __future__ import annotations

class OntologyAssetsMixin:
    def _clearOntologyDocument(self) -> None:
        self._ontology_document = None
        if self.logic and self.logic._dependencyCanvas:
            self.logic._dependencyCanvas.set_specs(
                [],
                graph_title="Ontology",
                graph_description="No ontology loaded.",
                painted_ids=[],
            )
        self._updateRightDockAvailability()
        self._markAssetDirty("ontology")
        self._updateVersionActionButtons()

    def _setOntologyComboNone(self) -> None:
        self.ontologyPresetCombo.blockSignals(True)
        self.ontologyPresetCombo.setCurrentIndex(ONTOLOGY_COMBO_NONE_INDEX)
        self.ontologyPresetCombo.blockSignals(False)

    def _removeServerOntologyComboEntry(self) -> None:
        combo = self.ontologyPresetCombo
        if self._ontology_server_combo_index < 0:
            self._project_ontology_path = None
            self._project_ontology_document = None
            return
        combo.blockSignals(True)
        if 0 <= self._ontology_server_combo_index < _qt_combo_count(combo):
            combo.removeItem(self._ontology_server_combo_index)
        self._ontology_server_combo_index = -1
        self._project_ontology_path = None
        self._project_ontology_document = None
        combo.blockSignals(False)

    def _ontologyComboLabelFromPath(self, path: str) -> str:
        name = os.path.basename(path or "")
        if name.lower().endswith(".json"):
            name = name[:-5]
        return name or "ontology"

    def _setOntologyComboLoadedFilename(self, document=None, filename=None) -> None:
        if filename:
            self._project_ontology_path = filename
            label = self._ontologyComboLabelFromPath(filename)
        elif document:
            label = self._ontologyComboLabelFromPath(document.get("source_path") or "ontology.json")
        else:
            return
        if document is not None:
            self._project_ontology_document = document
        elif self._ontology_document is not None:
            self._project_ontology_document = self._ontology_document
        combo = self.ontologyPresetCombo
        combo.blockSignals(True)
        if 0 <= self._ontology_server_combo_index < _qt_combo_count(combo):
            combo.setItemText(self._ontology_server_combo_index, label)
            combo.setCurrentIndex(self._ontology_server_combo_index)
        else:
            combo.addItem(label)
            self._ontology_server_combo_index = _qt_combo_count(combo) - 1
            combo.setCurrentIndex(self._ontology_server_combo_index)
        combo.blockSignals(False)

    def _restoreProjectOntology(self, notify=False) -> None:
        document = getattr(self, "_project_ontology_document", None)
        path = getattr(self, "_project_ontology_path", None)
        if document is None and path and os.path.isfile(path):
            try:
                document = load_ontology_file(path)
                self._project_ontology_document = document
            except (OSError, ValueError) as error:
                if notify:
                    self._appendFeed("Ontology error: %s" % error, error=True)
                return
        if document is None:
            return
        self._applyOntologyDocument(document)

    def _canOpenDependencyGraph(self) -> bool:
        if not self._hasWorkspaceSession():
            return False
        if not self._ontology_document:
            return False
        if self._hasSelectedProject():
            return self._server_pulled
        return True

    def _ontologyReadyForCreate(self) -> bool:
        combo = getattr(self, "ontologyPresetCombo", None)
        if combo is None or not _qt_widget_is_valid(combo):
            return False
        try:
            if _qt_combo_index(combo) <= ONTOLOGY_COMBO_NONE_INDEX:
                return False
            text = str(combo.currentText or "").strip()
            return bool(text) and text != ONTOLOGY_COMBO_NONE_LABEL
        except (RuntimeError, ValueError, AttributeError, TypeError):
            return False

    def _ensureOntologyFromCombo(self) -> None:
        """Load the selected preset if the combo shows one but the document was not applied."""
        if self._ontology_document is not None:
            return
        combo = getattr(self, "ontologyPresetCombo", None)
        if combo is None:
            return
        index = _qt_combo_index(combo)
        if index <= ONTOLOGY_COMBO_NONE_INDEX:
            return
        if index == self._ontology_server_combo_index:
            self._restoreProjectOntology(notify=False)
            return
        preset_index = index - 1
        if preset_index < 0 or preset_index >= len(self._ontology_preset_ids):
            return
        try:
            document = load_preset(self._ontology_preset_ids[preset_index])
        except (OSError, ValueError):
            return
        self._applyOntologyDocument(document)

    def _applyOntologyDocument(self, document) -> None:
        self._ontology_document = document
        combo = getattr(self, "ontologyPresetCombo", None)
        if (
            combo is not None
            and self._ontology_server_combo_index >= 0
            and _qt_combo_index(combo) == self._ontology_server_combo_index
        ):
            self._project_ontology_document = document
        progress = getattr(self, "_progressDialog", None)
        if progress is not None and _qt_widget_is_valid(progress):
            self._ontology_graph_pending = True
        else:
            self._applyOntologyGraph(document)
            self._updateRightDockAvailability()
        self._markAssetDirty("ontology")
        self._updateVersionActionButtons()

    def _applyOntologyGraph(self, document) -> None:
        if not document or not self.logic:
            return
        canvas = getattr(self.logic, "_dependencyCanvas", None)
        if canvas is None or not _qt_widget_is_valid(canvas):
            self.logic._dependencyCanvas = None
            return
        try:
            self._painted_ids_cache_key = None
            canvas.set_specs(
                document_to_graph_specs(document),
                graph_title=document.get("name"),
                painted_ids=self._collectPaintedOntologyIds(),
                preserve_expansion=True,
            )
            self._scheduleAnatomyTreeCoverageRefresh()
        except (RuntimeError, ValueError):
            self.logic._dependencyCanvas = None

    def _flushPendingOntologyGraph(self) -> None:
        if not getattr(self, "_ontology_graph_pending", False):
            return
        self._ontology_graph_pending = False
        self._applyOntologyGraph(getattr(self, "_ontology_document", None))
        self._updateRightDockAvailability()

    def getOntologyGraphPayload(self):
        if not self._hasWorkspaceSession():
            return {
                "specs": [],
                "title": "Ontology",
                "description": "Connect with GitHub to begin.",
            }
        if self._hasSelectedProject() and not self._server_pulled:
            return {
                "specs": [],
                "title": "Ontology",
                "description": "Anatomy tree is not available — Open a project first.",
            }
        if not self._ontology_document:
            return {
                "specs": [],
                "title": "Ontology",
                "description": "No ontology loaded — choose a preset or load JSON.",
            }
        document = self._ontology_document
        return {
            "specs": document_to_graph_specs(document),
            "title": document.get("name", "Ontology"),
            "description": "",
        }

    def onOntologyPresetChanged(self, index: int) -> None:
        try:
            if index == ONTOLOGY_COMBO_NONE_INDEX:
                self._clearOntologyDocument()
                return
            if index == self._ontology_server_combo_index:
                self._restoreProjectOntology(notify=True)
                return
            preset_index = index - 1
            if preset_index < 0 or preset_index >= len(self._ontology_preset_ids):
                return
            preset_id = self._ontology_preset_ids[preset_index]
            try:
                document = load_preset(preset_id)
            except (OSError, ValueError) as error:
                self._appendFeed("Ontology preset error: %s" % error, error=True)
                return
            self._applyOntologyDocument(document)
        finally:
            qt.QTimer.singleShot(0, self._refreshProjectAssetUi)

    def onOntologyJsonHelp(self) -> None:
        dialog = OntologyJsonHelpDialog(slicer.util.mainWindow())
        dialog.exec_()

    def onLoadOntologyJson(self) -> None:
        path = qt.QFileDialog.getOpenFileName(
            None,
            "Load ontology JSON",
            os.path.expanduser("~"),
            ONTOLOGY_JSON_FILE_FILTER,
        )
        if isinstance(path, tuple):
            path = path[0]
        if not path:
            return
        try:
            document = load_ontology_file(path)
        except (OSError, ValueError) as error:
            self._appendFeed("Invalid ontology JSON: %s" % error, error=True)
            return
        self._applyOntologyDocument(document)
        self._setOntologyComboLoadedFilename(document=document)
        self._appendFeed("Ontology imported: %s (%d node(s))" % (document["name"], len(document["nodes"])))

    def onEditOntology(self) -> None:
        self._ensureOntologyFromCombo()
        if not self._ontology_document:
            self._appendFeed("No ontology loaded — choose a preset or load JSON first.", error=True)
            return
        try:
            dialog = OntologyEditorDialog(self._ontology_document, slicer.util.mainWindow())
            if dialog.exec_() != qt.QDialog.Accepted:
                return
            self._applyOntologyDocument(dialog.result_document())
            self._appendFeed("Ontology edited: %s (UI)" % self._ontology_document["name"])
        except Exception as exc:
            logging.exception("Ontology editor failed")
            self._appendFeed("Ontology editor failed: %s" % exc, error=True)

    def onExportOntologyJson(self) -> None:
        if not self._ontology_document:
            self._appendFeed("No ontology to export.", error=True)
            return
        default_name = (self._ontology_document.get("name") or "ontology").replace(" ", "_") + ".json"
        path = qt.QFileDialog.getSaveFileName(
            None,
            "Export ontology JSON",
            os.path.join(os.path.expanduser("~"), default_name),
            ONTOLOGY_JSON_FILE_FILTER,
        )
        if isinstance(path, tuple):
            path = path[0]
        if not path:
            return
        try:
            save_ontology_file(self._ontology_document, path)
        except OSError as error:
            self._appendFeed("Export failed: %s" % error, error=True)
            return
        self._appendFeed("Ontology exported: %s" % path)

    def _labelValueFromSegmentName(self, name: str) -> int:
        """Ontology ID from the required name Segment_ID (example: Segment_64)."""
        match = re.search(r"(?i)^segment_(\d+)$", (name or "").strip())
        if not match:
            return 0
        return int(match.group(1))

    def _isAnatomyTreeOpen(self) -> bool:
        canvas = getattr(self.logic, "_dependencyCanvas", None) if self.logic else None
        return _qt_widget_is_valid(canvas)

    def _scheduleAnatomyTreeCoverageRefresh(self) -> None:
        if not self._isAnatomyTreeOpen():
            return
        timer = getattr(self, "_anatomyCoverageTimer", None)
        if timer is None:
            parent = getattr(self, "btnDependencyGraph", None)
            timer = qt.QTimer(parent) if parent is not None else qt.QTimer()
            timer.setSingleShot(True)
            timer.setInterval(400)
            timer.connect("timeout()", self._refreshAnatomyTreeCoverage)
            self._anatomyCoverageTimer = timer
        timer.start()
        later = getattr(self, "_anatomyCoverageRetryTimer", None)
        if later is None:
            parent = getattr(self, "btnDependencyGraph", None)
            later = qt.QTimer(parent) if parent is not None else qt.QTimer()
            later.setSingleShot(True)
            later.setInterval(1400)
            later.connect("timeout()", self._refreshAnatomyTreeCoverage)
            self._anatomyCoverageRetryTimer = later
        later.start()

    def _refreshAnatomyTreeCoverage(self) -> None:
        if not self._isAnatomyTreeOpen():
            return
        canvas = self.logic._dependencyCanvas
        setter = getattr(canvas, "set_painted_ids", None)
        if not callable(setter):
            return
        self._painted_ids_cache_key = None
        setter(self._collectPaintedOntologyIds())

    def _collectPaintedOntologyIds(self) -> set:
        """Ontology IDs that have a Segment_ID in the current segmentation."""
        selector = getattr(self, "segmentationSelector", None)
        if selector is None or not _qt_widget_is_valid(selector):
            return set()
        try:
            node = selector.currentNode()
        except (RuntimeError, ValueError):
            return set()
        if node is None:
            return set()
        cache_key = self._paintedIdsCacheKey(node)
        if cache_key is not None and cache_key == getattr(self, "_painted_ids_cache_key", None):
            return set(self._painted_ids_cache)
        self._collecting_coverage = True
        segment_count = 0
        try:
            class_name = node.GetClassName() if hasattr(node, "GetClassName") else ""
            if "Segmentation" in class_name:
                painted, segment_count = self._paintedIdsFromSegmentation(node)
            else:
                painted = set()
        except Exception:
            logging.exception("Could not read ontology IDs from the segmentation")
            painted = set()
        finally:
            self._collecting_coverage = False
        if painted or segment_count == 0:
            self._painted_ids_cache_key = cache_key
            self._painted_ids_cache = set(painted)
        else:
            self._painted_ids_cache_key = None
            self._painted_ids_cache = set()
        return painted

    def _paintedIdsFromSegmentation(self, segmentation_node) -> tuple[set, int]:
        segmentation = segmentation_node.GetSegmentation()
        if segmentation is None:
            return set(), 0
        painted = set()
        count = int(segmentation.GetNumberOfSegments())
        for index in range(count):
            segment_id = segmentation.GetNthSegmentID(index)
            segment = segmentation.GetSegment(segment_id)
            if segment is None:
                continue
            name = segment.GetName() if hasattr(segment, "GetName") else ""
            value = self._ontologyIdFromSegment(segment, name)
            if value > 0:
                painted.add(str(value))
        return painted, count

    def _ontologyIdFromSegment(self, segment, name: str) -> int:
        value = self._labelValueFromSegmentName(name)
        if value > 0:
            return value
        getter = getattr(segment, "GetLabelValue", None)
        if callable(getter):
            try:
                value = int(getter() or 0)
                if value > 0:
                    return value
            except Exception:
                pass
        match = re.search(r"(?i)(?:segment_|label_)?(\d+)$", (name or "").strip())
        if match:
            return int(match.group(1))
        return 0

    def _paintedIdsCacheKey(self, node):
        try:
            node_id = node.GetID()
            mtime = int(node.GetMTime())
        except (RuntimeError, ValueError, AttributeError):
            return None
        extra = 0
        try:
            if node.IsA("vtkMRMLSegmentationNode"):
                segmentation = node.GetSegmentation()
                if segmentation is not None:
                    extra = int(segmentation.GetMTime())
        except (RuntimeError, ValueError, AttributeError):
            extra = 0
        return (node_id, mtime, extra)

    def _invalidSegmentNameHint(self, name: str) -> str:
        stripped = (name or "").strip()
        if stripped.isdigit():
            return "%s (rename to Segment_%s)" % (stripped, stripped)
        return stripped or "(unnamed)"

    def _segmentationOntologyNameError(self, node) -> str:
        """Return a feed-safe error if segment names are not Segment_ID. Empty if OK."""
        if node is None:
            return ""
        class_name = node.GetClassName() if hasattr(node, "GetClassName") else ""
        if "Segmentation" not in class_name:
            return ""
        _ids, _labels, error = self._collectSegmentationOntologyIds(node)
        return error

    def _collectSegmentationOntologyIds(self, segmentation_node):
        segmentation = segmentation_node.GetSegmentation()
        count = int(segmentation.GetNumberOfSegments())
        ids_array = vtk.vtkStringArray()
        label_values = vtk.vtkIntArray()
        label_values.SetNumberOfValues(count)
        used = {}
        invalid = []
        duplicates = []
        for index in range(count):
            segment_id = segmentation.GetNthSegmentID(index)
            ids_array.InsertNextValue(segment_id)
            segment = segmentation.GetSegment(segment_id)
            name = segment.GetName() if segment is not None else ""
            value = self._labelValueFromSegmentName(name)
            if value <= 0:
                invalid.append(self._invalidSegmentNameHint(name))
                continue
            if value in used:
                duplicates.append("%s and %s (ID %d)" % (used[value], name, value))
                continue
            used[value] = name
            label_values.SetValue(index, value)
            setter = getattr(segment, "SetLabelValue", None)
            if callable(setter):
                setter(value)
        if invalid or duplicates:
            parts = []
            if invalid:
                parts.append(
                    "Name each segment Segment_ID (example: Segment_64). Invalid: "
                    + ", ".join(invalid)
                )
            if duplicates:
                parts.append("Duplicate ontology IDs: " + "; ".join(duplicates))
            return ids_array, label_values, " ".join(parts)
        return ids_array, label_values, ""

    def _segmentationLabelValues(self, segmentation_node):
        ids_array, label_values, error = self._collectSegmentationOntologyIds(segmentation_node)
        if error:
            raise ValueError(error)
        return ids_array, label_values

    def _exportSegmentationPreservingLabels(self, segmentation_node, labelmap, reference_volume=None) -> bool:
        ids_array, label_values = self._segmentationLabelValues(segmentation_node)
        extent_mode = slicer.vtkSegmentation.EXTENT_UNION_OF_EFFECTIVE_SEGMENTS
        merged = slicer.vtkOrientedImageData()
        exported = slicer.vtkSlicerSegmentationsModuleLogic.GenerateMergedLabelmapInReferenceGeometry(
            segmentation_node,
            reference_volume,
            ids_array,
            extent_mode,
            merged,
            label_values,
        )
        if exported:
            return bool(
                slicer.vtkSlicerSegmentationsModuleLogic.CreateLabelmapVolumeFromOrientedImageData(
                    merged, labelmap
                )
            )
        color_table = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLColorTableNode")
        try:
            max_label = 0
            for index in range(label_values.GetNumberOfValues()):
                max_label = max(max_label, int(label_values.GetValue(index)))
            color_table.SetTypeToUser()
            color_table.SetNumberOfColors(max_label + 1)
            if hasattr(color_table, "SetNamesInitialisedOn"):
                color_table.SetNamesInitialisedOn()
            segmentation = segmentation_node.GetSegmentation()
            for index in range(ids_array.GetNumberOfValues()):
                segment = segmentation.GetSegment(ids_array.GetValue(index))
                value = int(label_values.GetValue(index))
                color = segment.GetColor() if segment is not None else (0.5, 0.5, 0.5)
                name = segment.GetName() if segment is not None else "Segment_%d" % value
                color_table.SetColor(
                    value,
                    name,
                    float(color[0]),
                    float(color[1]),
                    float(color[2]),
                    1.0,
                )
            return bool(
                slicer.vtkSlicerSegmentationsModuleLogic.ExportSegmentsToLabelmapNode(
                    segmentation_node,
                    [],
                    labelmap,
                    reference_volume,
                    extent_mode,
                    color_table,
                )
            )
        finally:
            slicer.mrmlScene.RemoveNode(color_table)

    def _firstValidOntology(self, paths: list[str]):
        for path in paths:
            try:
                return path, load_ontology_file(path)
            except (OSError, ValueError):
                continue
        return None, None

    def onOpenDependencyGraph(self) -> None:
        if not self._canOpenDependencyGraph():
            self._appendFeed(
                self.getOntologyGraphPayload()["description"],
                error=True,
            )
            return
        self.logic.openDependencyGraph()

