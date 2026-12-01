import { useState, useEffect } from 'react';
import { getSettings, updateSettings } from '../api';

const DEFAULT_SCAN_PATHS = '';
const DEFAULT_EXCLUDE_DIRS = '.git,node_modules,.DS_Store,.cache,temp,tmp';
const DEFAULT_FILE_TYPES = 'jpg,jpeg,png,gif,bmp,mp4,mov,mp3,avi,pdf,doc,docx,xls,xlsx';

export default function Settings() {
  const [settings, setSettings] = useState(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const [scanPaths, setScanPaths] = useState(DEFAULT_SCAN_PATHS);
  const [excludeDirs, setExcludeDirs] = useState(DEFAULT_EXCLUDE_DIRS);
  const [fileTypes, setFileTypes] = useState(DEFAULT_FILE_TYPES);
  const [minFileSize, setMinFileSize] = useState(0);
  const [maxScanDepth, setMaxScanDepth] = useState(10);
  const [excludeHidden, setExcludeHidden] = useState(true);
  const [scanConcurrentFiles, setScanConcurrentFiles] = useState(10);

  useEffect(() => {
    loadSettings();
  }, []);

  async function loadSettings() {
    try {
      const data = await getSettings();
      setSettings(data);
      setScanPaths(data.scan_paths || DEFAULT_SCAN_PATHS);
      setExcludeDirs(data.exclude_dirs || DEFAULT_EXCLUDE_DIRS);
      setFileTypes(data.file_types || DEFAULT_FILE_TYPES);
      setMinFileSize(data.min_file_size ?? 0);
      setMaxScanDepth(data.max_scan_depth ?? 10);
      setExcludeHidden(data.exclude_hidden ?? true);
      setScanConcurrentFiles(data.scan_concurrent_files ?? 10);
    } catch (err) {
      setError(err.message || 'Failed to load settings');
    }
  }

  async function handleSave(e) {
    e.preventDefault();
    setSaving(true);
    setMessage('');
    setError('');
    try {
      await updateSettings({
        scan_paths: scanPaths,
        exclude_dirs: excludeDirs,
        file_types: fileTypes,
        min_file_size: parseInt(minFileSize, 10) || 0,
        max_scan_depth: parseInt(maxScanDepth, 10) || 10,
        exclude_hidden: excludeHidden,
        scan_concurrent_files: parseInt(scanConcurrentFiles, 10) || 10,
      });
      setMessage('Settings saved successfully');
    } catch (err) {
      setError(err.message || 'Failed to save settings');
    } finally {
      setSaving(false);
    }
  }

  if (!settings) return <div className="loading">Loading settings...</div>;

  return (
    <div className="settings-page">
      <div className="header">
        <h1>Settings</h1>
        <p>Configure scan paths, file types, and application behavior. All settings are stored in the database — no environment variables needed.</p>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {message && <div className="alert alert-success">{message}</div>}

      <form onSubmit={handleSave}>
        <fieldset>
          <legend>Scan Configuration</legend>

          <div className="form-group">
            <label htmlFor="scanPaths">
              Scan Paths
              <small>One absolute path per line. Leave empty to use default (/ or C:\).</small>
            </label>
            <textarea
              id="scanPaths"
              rows={4}
              value={scanPaths}
              onChange={(e) => setScanPaths(e.target.value)}
              placeholder="/home/user/Photos&#10;/home/user/Documents"
            />
          </div>

          <div className="form-group">
            <label htmlFor="excludeDirs">
              Exclude Directories
              <small>Comma-separated list of directory names to skip.</small>
            </label>
            <input
              type="text"
              id="excludeDirs"
              value={excludeDirs}
              onChange={(e) => setExcludeDirs(e.target.value)}
            />
          </div>

          <div className="form-group">
            <label htmlFor="fileTypes">
              File Types
              <small>Comma-separated list of file extensions to scan. Leave empty for all types.</small>
            </label>
            <input
              type="text"
              id="fileTypes"
              value={fileTypes}
              onChange={(e) => setFileTypes(e.target.value)}
            />
          </div>

          <div className="form-row">
            <div className="form-group">
              <label htmlFor="minFileSize">Min File Size (bytes)</label>
              <input
                type="number"
                id="minFileSize"
                min={0}
                value={minFileSize}
                onChange={(e) => setMinFileSize(e.target.value)}
              />
            </div>
            <div className="form-group">
              <label htmlFor="maxScanDepth">Max Scan Depth</label>
              <input
                type="number"
                id="maxScanDepth"
                min={1}
                max={50}
                value={maxScanDepth}
                onChange={(e) => setMaxScanDepth(e.target.value)}
              />
            </div>
            <div className="form-group">
              <label htmlFor="concurrentFiles">Concurrent Files</label>
              <input
                type="number"
                id="concurrentFiles"
                min={1}
                max={100}
                value={scanConcurrentFiles}
                onChange={(e) => setScanConcurrentFiles(e.target.value)}
              />
            </div>
          </div>

          <div className="form-group">
            <label>
              <input
                type="checkbox"
                checked={excludeHidden}
                onChange={(e) => setExcludeHidden(e.target.checked)}
              />
              Exclude hidden files and directories
            </label>
          </div>
        </fieldset>

        <fieldset>
          <legend>Application Info</legend>
          <div className="info-grid">
            <div><strong>App:</strong> {settings.app_name} v{settings.app_version}</div>
            <div><strong>Debug:</strong> {settings.debug ? 'Yes' : 'No'}</div>
          </div>
        </fieldset>

        <div className="form-actions">
          <button type="submit" disabled={saving} className="btn-primary">
            {saving ? 'Saving...' : 'Save Settings'}
          </button>
          <button type="button" className="btn-secondary" onClick={loadSettings}>
            Reset
          </button>
        </div>
      </form>
    </div>
  );
}
