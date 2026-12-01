# Cloud connectors package
from .base import CloudConnector
from .google_drive import GoogleDriveConnector
from .dropbox import DropboxConnector
from .onedrive import OneDriveConnector

CONNECTOR_MAP = {
    "google_drive": GoogleDriveConnector,
    "dropbox": DropboxConnector,
    "onedrive": OneDriveConnector,
}

__all__ = [
    "CloudConnector",
    "GoogleDriveConnector",
    "DropboxConnector",
    "OneDriveConnector",
    "CONNECTOR_MAP",
]
