"""Workspace / GitHub constants for BRAVIS.

Loaded into CollaborativeVersioningLib.github_auth shared namespace.
"""

GITHUB_HOST = "github.com"

WORKSPACE_FOLDER_NAME = "CollaborativeVersioning"

_wait_callback = None

_LANE_NEST_GIT_SEP = "+"

_UI_SYNC_CAPS_FILE = ".cv_ui_sync_caps.json"

PEOPLE_ACCESS_SENIOR = "senior"

PEOPLE_ACCESS_JUNIOR = "junior"

_MESSAGES_PATH = ".collaborative-versioning/messages.json"

_PROJECT_INFO_BRANCH = "project-info"

PRESENCE_ONLINE_SECONDS = 150

PRESENCE_PUBLISH_INTERVAL_SECONDS = 60

_MESSAGE_MAX_LEN = 2000

_TASK_TITLE_MAX_LEN = 200

_ACTIVITY_MAX = 100

_ACTIVITY_READ_IDS_MAX = 200

_ACTIVITY_KINDS = frozenset(
    (
        "join",
        "assign",
        "update",
        "cancel",
        "submit",
        "accept",
        "decline",
        "share",
        "people_add",
        "people_remove",
        # Legacy voluntary ops (ignored for new events; kept so old activity can load).
        "propose",
        "claim",
    )
)

