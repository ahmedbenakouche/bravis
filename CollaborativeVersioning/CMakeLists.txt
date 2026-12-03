#-----------------------------------------------------------------------------
set(MODULE_NAME CollaborativeVersioning)

#-----------------------------------------------------------------------------
set(MODULE_PYTHON_SCRIPTS
  ${MODULE_NAME}.py
  CollaborativeVersioningLib/__init__.py
  CollaborativeVersioningLib/DataManager.py
  CollaborativeVersioningLib/GitHubAuth.py
  CollaborativeVersioningLib/github_auth/__init__.py
  CollaborativeVersioningLib/github_auth/constants.py
  CollaborativeVersioningLib/github_auth/errors.py
  CollaborativeVersioningLib/github_auth/git_runtime.py
  CollaborativeVersioningLib/github_auth/lanes.py
  CollaborativeVersioningLib/github_auth/repos.py
  CollaborativeVersioningLib/github_auth/share.py
  CollaborativeVersioningLib/github_auth/history.py
  CollaborativeVersioningLib/github_auth/collaboration.py
  CollaborativeVersioningLib/OntologyLoader.py
  CollaborativeVersioningLib/GraphCanvas.py
  CollaborativeVersioningLib/UiStyles.py
  CollaborativeVersioningLib/ModuleConstants.py
  CollaborativeVersioningLib/QtHelpers.py
  CollaborativeVersioningLib/Helpers.py
  CollaborativeVersioningLib/Dialogs.py
  CollaborativeVersioningLib/MergeCompare.py
  CollaborativeVersioningLib/SegmentationCubes.py
  CollaborativeVersioningLib/Widget.py
  CollaborativeVersioningLib/widget/__init__.py
  CollaborativeVersioningLib/widget/widget_core.py
  CollaborativeVersioningLib/widget/ui_shell.py
  CollaborativeVersioningLib/widget/ontology_assets.py
  CollaborativeVersioningLib/widget/project_session.py
  CollaborativeVersioningLib/widget/versions_share.py
  CollaborativeVersioningLib/widget/compare_merge.py
  CollaborativeVersioningLib/widget/people_notifications.py
  CollaborativeVersioningLib/widget/tasks_review.py
  CollaborativeVersioningLib/widget/messages_activity.py
  CollaborativeVersioningLib/Logic.py
  CollaborativeVersioningLib/VersionControlClient.py
  )

set(MODULE_PYTHON_RESOURCES
  CollaborativeVersioningLib/down-arrow.svg
  CollaborativeVersioningLib/down-arrow-light.svg
  CollaborativeVersioningLib/notification-bell.svg
  CollaborativeVersioningLib/notification-bell-light.svg
  CollaborativeVersioningLib/ontologies/Allen_Mouse_Brain_Atlas.json
  CollaborativeVersioningLib/ontologies/Allen_Human_Brain_Atlas.json
  )

#-----------------------------------------------------------------------------
slicerMacroBuildScriptedModule(
  NAME ${MODULE_NAME}
  SCRIPTS ${MODULE_PYTHON_SCRIPTS}
  RESOURCES ${MODULE_PYTHON_RESOURCES}
  WITH_GENERIC_TESTS
  )

#-----------------------------------------------------------------------------
if(BUILD_TESTING)

  slicer_add_python_unittest(SCRIPT ${MODULE_NAME}.py)

  add_subdirectory(Testing)
endif()
