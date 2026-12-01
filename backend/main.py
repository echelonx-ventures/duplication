"""
FastAPI application for the Duplicate File Finder platform.

Zero hardcoded secrets. All config from .env via settings.py (cfg singleton).
Auth: bcrypt + DB-backed sessions (security/auth.py).
Scans: persistent SQLite storage (storage.py).
Rate limiting on auth endpoints (security/rate_limiter.py).
"""

import json
import logging
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.db import close_db, get_db, init_db
from backend.engine.detector import DuplicateDetector
from backend.engine.models import ScanResult
from backend.engine.remover import DuplicateRemover
from backend.scanner.cloud import CONNECTOR_MAP
from backend.scanner.local import LocalScanner
from backend.security.auth import authenticate, invalidate_token, init_auth, create_user, validate_token
from backend.security.rate_limiter import rate_limiter as get_rate_limiter
from backend.security.validator import sanitize_path, validate_scan_path, validate_file_name
from backend.settings import cfg
from backend.storage import ScanStorage, AppSetting, CloudCredential

# ---------------------------------------------------------------------------
# Logging (no secrets)
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO if not cfg.debug else logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("app")

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(title=cfg.app_name, version=cfg.app_version)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cfg.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# In-memory cache for scan progress (lightweight, not for persistence)
# ---------------------------------------------------------------------------
scan_progress_lock = threading.Lock()
scan_progress: Dict[str, Dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Startup / Shutdown
# ---------------------------------------------------------------------------
@app.on_event("startup")
def startup():
    """Initialize database, auth, and scan storage on startup."""
    try:
        init_db()
        init_auth()
        logger.info("Auth initialized (admin user ready).")
    except RuntimeError as exc:
        logger.error(f"Auth initialization failed: {exc}")

    logger.info(f"{cfg.app_name} v{cfg.app_version} — DB OK, listening on {cfg.app_host}:{cfg.app_port}")


@app.on_event("shutdown")
def shutdown():
    """Close the database connection pool."""
    close_db()
    logger.info("DB connections closed.")


# ---------------------------------------------------------------------------
# Middleware — rate limit on auth endpoints
# ---------------------------------------------------------------------------
@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    """Apply rate limiting to auth endpoints."""
    if request.url.path in ("/api/auth/login", "/api/auth/register"):
        client_ip = request.client.host if request.client else "unknown"
        limiter = get_rate_limiter()
        if not limiter.is_allowed(client_ip):
            remaining = limiter.get_remaining(client_ip)
            return JSONResponse(
                status_code=429,
                content={"error": "Too many requests. Try again later."},
                headers={"Retry-After": str(max(1, remaining))},
            )
    response = await call_next(request)
    return response


# ---------------------------------------------------------------------------
# Authentication routes
# ---------------------------------------------------------------------------
@app.post("/api/auth/register")
async def register(request: Request):
    """Register a new user."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    username = body.get("username", "")
    password = body.get("password", "")
    role = body.get("role", "user")

    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and password required")

    result = create_user(username, None, password)
    if result is not None:
        return {"message": "User registered successfully", "user_id": result}
    raise HTTPException(status_code=400, detail="Username already taken")


@app.post("/api/auth/login")
async def login(request: Request):
    """Authenticate and return a session token."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    username = body.get("username", "")
    password = body.get("password", "")

    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and password required")

    result = authenticate(username, password)
    if result:
        logger.info(f"Successful login: {username}")
        return {
            "message": "Login successful",
            "token": result["token"],
            "user": {
                "user_id": result["user_id"],
                "username": result["username"],
                "role": result["role"],
            }
        }
    raise HTTPException(status_code=401, detail="Invalid username or password")


@app.post("/api/auth/logout")
async def logout(request: Request):
    """Invalidate the current session token."""
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=400, detail="No token provided")
    token = auth_header.split(" ", 1)[1]

    result = invalidate_token(token)
    if result:
        logger.info("User logged out")
        return {"message": "Logged out successfully"}
    raise HTTPException(status_code=400, detail="Logout failed")


@app.get("/api/auth/me")
async def get_me(request: Request):
    """Return the authenticated user's info."""
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = auth_header.split(" ", 1)[1]

    result = validate_token(token)
    if result:
        return {
            "user_id": result["user_id"],
            "username": result["username"],
            "role": result["role"],
        }
    raise HTTPException(status_code=401, detail="Invalid or expired token")


# ---------------------------------------------------------------------------
# Scanning routes
# ---------------------------------------------------------------------------
_scan_storage = ScanStorage(str(Path(cfg.data_dir) / "scans.db"))


def _require_token(request: Request) -> Dict[str, Any]:
    """Validate auth header and return user dict; raises 401 on failure."""
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = auth_header.split(" ", 1)[1]
    result = validate_token(token)
    if not result:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return result


@app.post("/api/scan")
async def start_scan(request: Request):
    """Start a new scan (legacy endpoint)."""
    return await _start_scan_impl(request, scan_type="local", cloud_source=None)


@app.post("/api/scans/local")
async def start_local_scan(request: Request):
    """Start a new local scan."""
    return await _start_scan_impl(request, scan_type="local", cloud_source=None)


@app.post("/api/scans/cloud")
async def start_cloud_scan(request: Request):
    """Start a new cloud scan."""
    return await _start_scan_impl(request, scan_type="cloud", cloud_source=None)


async def _start_scan_impl(request: Request, scan_type: str, cloud_source: Optional[str]):
    """Implementation for starting scans."""
    user = _require_token(request)
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    paths = body.get("paths", [])
    if scan_type == "cloud":
        cloud_source = body.get("cloud_source", None)

    if not paths and scan_type == "local":
        raise HTTPException(status_code=400, detail="At least one path required for local scan")

    # Validate all paths
    validated_paths = []
    for p in paths:
        validated_paths.append(validate_scan_path(p))

    # Create scan record in DB
    scan_id = _scan_storage.create_scan(validated_paths, status="running")

    with scan_progress_lock:
        scan_progress[scan_id] = {
            "status": "running",
            "progress": 0,
            "message": "Starting scan..."
        }

    # Run scan in a background thread
    thread = threading.Thread(
        target=_run_scan,
        args=(scan_id, validated_paths, scan_type, cloud_source),
        daemon=True
    )
    thread.start()

    return {
        "scan_id": scan_id,
        "status": "running",
        "message": "Scan started successfully"
    }


def _run_scan(scan_id: str, paths: List[str], scan_type: str, cloud_source: Optional[str]):
    """Execute the scan in a background thread and store results in DB."""
    try:
        with scan_progress_lock:
            scan_progress[scan_id] = {"status": "running", "progress": 10, "message": "Scanning files..."}

        all_files = []

        if scan_type == "local":
            for path_str in paths:
                with scan_progress_lock:
                    scan_progress[scan_id] = {"status": "running", "progress": 20, "message": f"Scanning {path_str}..."}
                scanner = LocalScanner()
                files = scanner.scan(Path(path_str))
                all_files.extend(files)

        elif scan_type == "cloud" and cloud_source:
            with scan_progress_lock:
                scan_progress[scan_id] = {"status": "running", "progress": 20, "message": f"Scanning {cloud_source}..."}
            connector_cls = CONNECTOR_MAP.get(cloud_source)
            if connector_cls:
                connector = connector_cls()
                connector.validate_config()
                all_files = connector.list_files()

        if not all_files:
            _scan_storage.update_scan(
                scan_id, total_files=0, total_size=0,
                duplicate_count=0, wasted_space=0, status="complete"
            )
            with scan_progress_lock:
                scan_progress[scan_id] = {"status": "complete", "progress": 100, "message": "Scan complete (no files found)"}
            return

        with scan_progress_lock:
            scan_progress[scan_id] = {"status": "running", "progress": 40, "message": "Hashing files..."}

        # Detect duplicates
        with scan_progress_lock:
            scan_progress[scan_id] = {"status": "running", "progress": 60, "message": "Detecting duplicates..."}

        groups = DuplicateDetector().find_duplicates(all_files)

        # Calculate stats
        total_duplicates = 0
        wasted_space = 0
        for group in groups:
            if group.file_entries:
                file_size = group.file_entries[0].size
                wasted = file_size * (len(group.file_entries) - 1)
                total_duplicates += len(group.file_entries) - 1
                wasted_space += wasted
                group.wasted_space = wasted

        # Store in DB
        _scan_storage.update_scan(
            scan_id,
            total_files=len(all_files),
            total_size=sum(f.size for f in all_files),
            duplicate_count=total_duplicates,
            wasted_space=wasted_space,
            status="complete",
            duplicate_groups_json=json.dumps(
                [g.to_dict() for g in groups],
                default=str
            )
        )

        with scan_progress_lock:
            scan_progress[scan_id] = {
                "status": "complete",
                "progress": 100,
                "message": f"Found {len(groups)} duplicate groups"
            }

    except Exception as exc:
        logger.error(f"Scan error [{scan_id}]: {exc}")
        error_msg = str(exc)
        if "permission" in error_msg.lower() or "access" in error_msg.lower():
            error_msg = "Permission denied: some directories could not be accessed"
        elif "not found" in error_msg.lower():
            error_msg = "Some paths do not exist"

        _scan_storage.update_scan(
            scan_id, status="error", error_message=error_msg
        )
        with scan_progress_lock:
            scan_progress[scan_id] = {"status": "error", "progress": 0, "message": error_msg}


@app.get("/api/scan/{scan_id}")
def get_scan(scan_id: str, request: Request):
    """Get scan results by ID."""
    _require_token(request)
    validate_file_name(scan_id)

    scan = _scan_storage.get_scan(scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    return scan.to_dict()


@app.get("/api/scan/{scan_id}/progress")
def get_scan_progress(scan_id: str, request: Request):
    """Get real-time scan progress."""
    _require_token(request)
    validate_file_name(scan_id)

    with scan_progress_lock:
        progress = scan_progress.get(scan_id)

    if not progress:
        raise HTTPException(status_code=404, detail="Scan not found")

    return progress


@app.get("/api/scans")
def list_scans(request: Request):
    """List recent scans."""
    _require_token(request)
    scans = _scan_storage.list_scans(limit=20)
    return [s.to_dict() for s in scans]


@app.get("/api/scans/results")
def list_scan_results(request: Request):
    """List scan results (frontend-compatible endpoint)."""
    return list_scans(request)


@app.delete("/api/scan/{scan_id}")
def cancel_scan(scan_id: str, request: Request):
    """Cancel/delete a scan."""
    _require_token(request)
    validate_file_name(scan_id)

    deleted = _scan_storage.delete_scan(scan_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Scan not found")

    with scan_progress_lock:
        scan_progress.pop(scan_id, None)

    return {"message": "Scan deleted"}


@app.delete("/api/scans/results/{scan_id}")
def delete_scan_result(scan_id: str, request: Request):
    """Delete a scan result (frontend-compatible endpoint)."""
    return cancel_scan(scan_id, request)


@app.get("/api/scans/results/{scan_id}")
def get_scan_result(scan_id: str, request: Request):
    """Get scan results by ID (frontend-compatible endpoint)."""
    return get_scan(scan_id, request)


# ---------------------------------------------------------------------------
# File management routes
# ---------------------------------------------------------------------------
@app.post("/api/files/{scan_id}/select")
async def select_files(scan_id: str, request: Request):
    """Select duplicate files to remove (mark for deletion)."""
    _require_token(request)
    validate_file_name(scan_id)

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    file_ids = body.get("file_ids", [])
    if not file_ids:
        raise HTTPException(status_code=400, detail="No files selected")

    # Validate each file ID
    for fid in file_ids:
        if not isinstance(fid, str) or not fid.strip():
            raise HTTPException(status_code=400, detail="Invalid file ID")

    with scan_progress_lock:
        prog = scan_progress.get(scan_id, {})
        prog["selected_files"] = file_ids
        scan_progress[scan_id] = prog

    return {"message": f"{len(file_ids)} files selected for removal"}


@app.post("/api/files/{scan_id}/remove")
async def remove_files(scan_id: str, request: Request):
    """Remove selected duplicate files."""
    user = _require_token(request)
    validate_file_name(scan_id)

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    file_ids = body.get("file_ids", [])
    if not file_ids:
        raise HTTPException(status_code=400, detail="No files selected")

    scan = _scan_storage.get_scan(scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    # Map file IDs to paths from stored groups
    groups_data = []
    if scan.duplicate_groups_json:
        groups_data = json.loads(scan.duplicate_groups_json)

    file_map = {}
    for group in groups_data:
        for file_entry in group.get("files", []):
            file_map[file_entry.get("id", "")] = file_entry.get("path", "")

    results = {"success": 0, "failed": 0, "errors": []}
    for fid in file_ids:
        file_path = file_map.get(fid, "")
        if not file_path:
            results["failed"] += 1
            results["errors"].append(f"File {fid} not found")
            continue

        sanitized = sanitize_path(Path(file_path).name)
        try:
            from backend.engine.models import FileEntry as ModelFileEntry
            remover = DuplicateRemover()
            entry = ModelFileEntry(path=Path(file_path), name=file_path, size=0, hash='', parent='')
            result = remover.remove_file(entry)
            results["success"] += 1
            logger.info(f"Deleted file: {file_path}")
        except PermissionError:
            results["failed"] += 1
            results["errors"].append(f"Permission denied: {file_path}")
        except FileNotFoundError:
            results["failed"] += 1
            results["errors"].append(f"File not found: {file_path}")
        except Exception as exc:
            results["failed"] += 1
            results["errors"].append(f"Error deleting {file_path}: {exc}")

    return results


# ---------------------------------------------------------------------------
# Duplicate management routes (frontend-compatible)
# ---------------------------------------------------------------------------

@app.get("/api/scans/results/{scan_id}/duplicates")
def get_duplicate_groups(scan_id: str, request: Request):
    """Get duplicate groups for a scan."""
    _require_token(request)
    validate_file_name(scan_id)

    scan = _scan_storage.get_scan(scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    if not scan.duplicate_groups_json:
        return []

    try:
        groups_data = json.loads(scan.duplicate_groups_json)
        return groups_data
    except json.JSONDecodeError:
        return []


@app.post("/api/scans/results/{scan_id}/duplicates/{group_id}/preview")
async def preview_delete_group(scan_id: str, group_id: str, request: Request):
    """Preview what would be deleted for a group."""
    _require_token(request)
    validate_file_name(scan_id)
    validate_file_name(group_id)

    scan = _scan_storage.get_scan(scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    if not scan.duplicate_groups_json:
        raise HTTPException(status_code=404, detail="No duplicate groups found")

    try:
        groups_data = json.loads(scan.duplicate_groups_json)
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="Invalid scan data")

    # Find the group
    group_data = None
    for g in groups_data:
        if g.get("group_id") == group_id:
            group_data = g
            break

    if not group_data:
        raise HTTPException(status_code=404, detail="Group not found")

    # Reconstruct group for preview
    from backend.engine.models import DuplicateGroup, FileEntry
    group = DuplicateGroup()
    group.group_id = group_data.get("group_id", group_id)
    group.group_type = group_data.get("group_type", "content")

    for file_data in group_data.get("files", []):
        entry = FileEntry(
            id=file_data.get("id", ""),
            path=file_data.get("path", ""),
            name=file_data.get("name", ""),
            size=file_data.get("size", 0),
            mime_type=file_data.get("mime_type", ""),
            sha256=file_data.get("sha256", ""),
            created_time=file_data.get("created_time", ""),
            modified_time=file_data.get("modified_time", ""),
            source=file_data.get("source", "local"),
            metadata=file_data.get("metadata", {}),
            is_selected_for_delete=file_data.get("is_selected_for_delete", False),
        )
        group.add_entry(entry)

    remover = DuplicateRemover()
    preview = remover.preview_delete(group, keep_first=True)
    return preview


@app.delete("/api/scans/results/{scan_id}/duplicates/{group_id}")
async def remove_group(scan_id: str, group_id: str, request: Request):
    """Remove all duplicates in a group (keep first)."""
    _require_token(request)
    validate_file_name(scan_id)
    validate_file_name(group_id)

    scan = _scan_storage.get_scan(scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    if not scan.duplicate_groups_json:
        raise HTTPException(status_code=404, detail="No duplicate groups found")

    try:
        groups_data = json.loads(scan.duplicate_groups_json)
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="Invalid scan data")

    # Find the group
    group_data = None
    for g in groups_data:
        if g.get("group_id") == group_id:
            group_data = g
            break

    if not group_data:
        raise HTTPException(status_code=404, detail="Group not found")

    # Reconstruct group
    from backend.engine.models import DuplicateGroup, FileEntry
    group = DuplicateGroup()
    group.group_id = group_data.get("group_id", group_id)
    group.group_type = group_data.get("group_type", "content")

    for file_data in group_data.get("files", []):
        entry = FileEntry(
            id=file_data.get("id", ""),
            path=file_data.get("path", ""),
            name=file_data.get("name", ""),
            size=file_data.get("size", 0),
            mime_type=file_data.get("mime_type", ""),
            sha256=file_data.get("sha256", ""),
            created_time=file_data.get("created_time", ""),
            modified_time=file_data.get("modified_time", ""),
            source=file_data.get("source", "local"),
            metadata=file_data.get("metadata", {}),
            is_selected_for_delete=file_data.get("is_selected_for_delete", False),
        )
        group.add_entry(entry)

    remover = DuplicateRemover()
    results = remover.remove_group(group, keep_first=True)

    success_count = sum(1 for r in results if r.get("success"))
    return {
        "success": success_count,
        "total": len(results),
        "results": results,
        "space_freed": sum(r.get("size", 0) for r in results if r.get("success"))
    }


@app.post("/api/scans/results/{scan_id}/duplicates/{group_id}/remove-selected")
async def remove_selected_in_group(scan_id: str, group_id: str, request: Request):
    """Remove only selected files in a group."""
    _require_token(request)
    validate_file_name(scan_id)
    validate_file_name(group_id)

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    file_ids = body.get("file_ids", [])
    if not file_ids:
        raise HTTPException(status_code=400, detail="No files selected")

    scan = _scan_storage.get_scan(scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    if not scan.duplicate_groups_json:
        raise HTTPException(status_code=404, detail="No duplicate groups found")

    try:
        groups_data = json.loads(scan.duplicate_groups_json)
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="Invalid scan data")

    # Find the group
    group_data = None
    for g in groups_data:
        if g.get("group_id") == group_id:
            group_data = g
            break

    if not group_data:
        raise HTTPException(status_code=404, detail="Group not found")

    # Reconstruct group
    from backend.engine.models import DuplicateGroup, FileEntry
    group = DuplicateGroup()
    group.group_id = group_data.get("group_id", group_id)
    group.group_type = group_data.get("group_type", "content")

    # Mark selected files
    selected_set = set(file_ids)
    for file_data in group_data.get("files", []):
        entry = FileEntry(
            id=file_data.get("id", ""),
            path=file_data.get("path", ""),
            name=file_data.get("name", ""),
            size=file_data.get("size", 0),
            mime_type=file_data.get("mime_type", ""),
            sha256=file_data.get("sha256", ""),
            created_time=file_data.get("created_time", ""),
            modified_time=file_data.get("modified_time", ""),
            source=file_data.get("source", "local"),
            metadata=file_data.get("metadata", {}),
            is_selected_for_delete=file_data.get("id", "") in selected_set,
        )
        group.add_entry(entry)

    remover = DuplicateRemover()
    results = remover.remove_selected(group)

    success_count = sum(1 for r in results if r.get("success"))
    return {
        "success": success_count,
        "total": len(results),
        "results": results,
        "space_freed": sum(r.get("size", 0) for r in results if r.get("success"))
    }


# ---------------------------------------------------------------------------
# Search endpoint
# ---------------------------------------------------------------------------

@app.get("/api/search")
def search_files(request: Request, query: str = ""):
    """Search for files across all scans."""
    _require_token(request)
    if not query:
        return []

    # Search through all scans
    scans = _scan_storage.list_scans(limit=100)
    results = []

    for scan in scans:
        if scan.duplicate_groups_json:
            try:
                groups_data = json.loads(scan.duplicate_groups_json)
                for group in groups_data:
                    for file_data in group.get("files", []):
                        if query.lower() in file_data.get("name", "").lower() or \
                           query.lower() in file_data.get("path", "").lower():
                            results.append({
                                "scan_id": scan.scan_id,
                                "group_id": group.get("group_id"),
                                "file": file_data
                            })
            except json.JSONDecodeError:
                continue

    return results


# ---------------------------------------------------------------------------
# Settings & config routes (database-backed, admin-configurable)
# ---------------------------------------------------------------------------

# Default settings that can be overridden in DB
DEFAULT_SETTINGS = {
    "max_file_size_mb": "100",
    "scan_timeout": "3600",
    "hash_algorithm": "sha256",
    "log_level": "INFO",
    "exclude_patterns": "*.tmp,*.log,.DS_Store,Thumbs.db",
    "include_hidden": "false",
    "follow_symlinks": "false",
    "dedup_strategy": "content",  # content | name | both
    "max_scan_depth": "20",
    "max_scan_results": "10000",
}


def _get_effective_setting(key: str) -> str:
    """Get setting from DB, falling back to cfg, then defaults."""
    # Try database first
    setting = _scan_storage.get_setting(key)
    if setting:
        return setting.value
    # Fall back to cfg (from .env)
    if hasattr(cfg, key):
        return str(getattr(cfg, key))
    # Fall back to defaults
    return DEFAULT_SETTINGS.get(key, "")


@app.get("/api/settings")
def get_settings_endpoint(request: Request):
    """Get current configuration (safe values only)."""
    user = _require_token(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get all settings from DB
    db_settings = {s.key: s.value for s in _scan_storage.get_all_settings()}

    # Merge with defaults and cfg
    result = {}
    for key in DEFAULT_SETTINGS:
        result[key] = _get_effective_setting(key)

    # Add read-only info from cfg
    result["app_name"] = cfg.app_name
    result["app_version"] = cfg.app_version
    result["debug"] = cfg.debug

    # Include DB settings that aren't in defaults
    for key, value in db_settings.items():
        if key not in result:
            result[key] = value

    return result


@app.put("/api/settings")
async def update_settings(request: Request):
    """Update configuration settings (stored in database)."""
    user = _require_token(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    valid_keys = set(DEFAULT_SETTINGS.keys())

    changes = {}
    for key, value in body.items():
        if key in valid_keys:
            # Store in database
            _scan_storage.set_setting(key, str(value))
            changes[key] = value
        else:
            raise HTTPException(status_code=400, detail=f"Unknown setting: {key}")

    if not changes:
        return {"message": "No valid settings to update"}

    logger.info(f"Settings updated by {user['username']}: {list(changes.keys())}")
    return {"message": "Settings updated successfully", "changes": changes}


# ---------------------------------------------------------------------------
# Cloud Connector Management (admin-configurable)
# ---------------------------------------------------------------------------

@app.get("/api/cloud/connectors")
def list_cloud_connectors(request: Request):
    """List available cloud connector types."""
    return {
        "connectors": [
            {
                "id": "google_drive",
                "name": "Google Drive",
                "description": "Scan and deduplicate files in Google Drive",
                "fields": [
                    {"key": "credentials_path", "label": "Service Account JSON Path", "type": "file", "required": True},
                ]
            },
            {
                "id": "dropbox",
                "name": "Dropbox",
                "description": "Scan and deduplicate files in Dropbox",
                "fields": [
                    {"key": "access_token", "label": "Access Token", "type": "password", "required": True},
                ]
            },
            {
                "id": "onedrive",
                "name": "OneDrive / SharePoint",
                "description": "Scan and deduplicate files in OneDrive or SharePoint",
                "fields": [
                    {"key": "tenant_id", "label": "Tenant ID", "type": "text", "required": True},
                    {"key": "client_id", "label": "Client ID", "type": "text", "required": True},
                    {"key": "client_secret", "label": "Client Secret", "type": "password", "required": True},
                ]
            },
        ]
    }


@app.get("/api/cloud/credentials")
def list_cloud_credentials(request: Request):
    """List stored cloud credentials (secrets hidden)."""
    user = _require_token(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    creds = _scan_storage.list_cloud_credentials()
    return [
        {
            "id": c.id,
            "provider": c.provider,
            "name": c.name,
            "is_active": c.is_active,
            "created_at": c.created_at,
            "updated_at": c.updated_at,
        }
        for c in creds
    ]


@app.post("/api/cloud/credentials")
async def add_cloud_credential(request: Request):
    """Add or update cloud connector credentials."""
    user = _require_token(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    provider = body.get("provider", "").strip()
    name = body.get("name", "").strip()
    credentials = body.get("credentials", {})

    if not provider or not name:
        raise HTTPException(status_code=400, detail="Provider and name are required")

    if provider not in ["google_drive", "dropbox", "onedrive"]:
        raise HTTPException(status_code=400, detail=f"Unknown provider: {provider}")

    # Validate required fields per provider
    required = {
        "google_drive": ["credentials_path"],
        "dropbox": ["access_token"],
        "onedrive": ["tenant_id", "client_id", "client_secret"],
    }
    for field in required.get(provider, []):
        if not credentials.get(field):
            raise HTTPException(status_code=400, detail=f"Missing required field: {field}")

    cred = _scan_storage.add_cloud_credential(provider, name, credentials)
    logger.info(f"Cloud credential added by {user['username']}: {provider}/{name}")
    return {
        "message": "Credentials saved successfully",
        "credential": {
            "id": cred.id,
            "provider": cred.provider,
            "name": cred.name,
            "is_active": cred.is_active,
        }
    }


@app.delete("/api/cloud/credentials/{provider}/{name}")
def delete_cloud_credential(provider: str, name: str, request: Request):
    """Delete cloud connector credentials."""
    user = _require_token(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    deleted = _scan_storage.delete_cloud_credential(provider, name)
    if not deleted:
        raise HTTPException(status_code=404, detail="Credentials not found")

    logger.info(f"Cloud credential deleted by {user['username']}: {provider}/{name}")
    return {"message": "Credentials deleted successfully"}


@app.post("/api/cloud/credentials/{provider}/{name}/activate")
def activate_cloud_credential(provider: str, name: str, request: Request):
    """Activate/deactivate cloud credentials."""
    user = _require_token(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get active state from query param or body
    import urllib.parse
    query = urllib.parse.urlparse(str(request.url)).query
    params = urllib.parse.parse_qs(query)
    active = params.get("active", ["true"])[0].lower() == "true"

    updated = _scan_storage.set_cloud_credential_active(provider, name, active)
    if not updated:
        raise HTTPException(status_code=404, detail="Credentials not found")

    return {"message": f"Credentials {'activated' if active else 'deactivated'}"}


@app.post("/api/cloud/credentials/{provider}/{name}/test")
async def test_cloud_credential(provider: str, name: str, request: Request):
    """Test cloud connector credentials by attempting to connect."""
    user = _require_token(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    cred = _scan_storage.get_cloud_credential(provider, name)
    if not cred:
        raise HTTPException(status_code=404, detail="Credentials not found")

    try:
        credentials = json.loads(cred.credentials_json)
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="Invalid credential format")

    # Test connection
    connector_cls = CONNECTOR_MAP.get(provider)
    if not connector_cls:
        raise HTTPException(status_code=400, detail=f"Unknown provider: {provider}")

    connector = connector_cls()
    try:
        success = connector.connect(credentials)
        if success:
            return {"success": True, "message": "Connection successful"}
        else:
            return {"success": False, "message": "Connection failed - check credentials"}
    except Exception as e:
        logger.error(f"Cloud connection test failed: {e}")
        return {"success": False, "message": f"Connection error: {str(e)}"}


# ---------------------------------------------------------------------------
# Health & status
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "app": cfg.app_name,
        "version": cfg.app_version,
        "timestamp": int(time.time()),
    }


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------
@app.exception_handler(PermissionError)
async def permission_error_handler(request: Request, exc: PermissionError):
    return JSONResponse(
        status_code=403,
        content={"error": "Permission denied", "detail": str(exc)}
    )


@app.exception_handler(FileNotFoundError)
async def file_not_found_handler(request: Request, exc: FileNotFoundError):
    return JSONResponse(
        status_code=404,
        content={"error": "File not found", "detail": str(exc)}
    )


@app.exception_handler(OSError)
async def os_error_handler(request: Request, exc: OSError):
    return JSONResponse(
        status_code=500,
        content={"error": "System error", "detail": str(exc)}
    )
