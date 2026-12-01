import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import {
  scanLocal as startLocalScan,
  scanCloud as startCloudScan,
  getScan,
  listScans,
  deleteScan,
  getScanResults,
  selectFilesForDelete,
  removeDuplicates,
  undoDeletion,
  searchFiles,
  logout,
  getProgress,
} from '../api';

export default function Dashboard() {
  const [tab, setTab] = useState('scan');
  const [scanResults, setScanResults] = useState([]);
  const [selectedScan, setSelectedScan] = useState(null);
  const [duplicates, setDuplicates] = useState([]);
  const [loading, setLoading] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState([]);

  // Scan config
  const [scanType, setScanType] = useState('local');
  const [scanPaths, setScanPaths] = useState('');
  const [cloudProvider, setCloudProvider] = useState('google_drive');
  const [cloudRoot, setCloudRoot] = useState('/');
  const [maxDepth, setMaxDepth] = useState(5);
  const [result, setResult] = useState('');
  const [error, setError] = useState('');

  // Progress polling
  const [activeScanId, setActiveScanId] = useState(null);
  const [progressData, setProgressData] = useState(null);

  useEffect(() => {
    loadScanResults();
  }, []);

  // Poll progress for active scan
  useEffect(() => {
    if (!activeScanId) return;
    const interval = setInterval(async () => {
      try {
        const progress = await getProgress(activeScanId);
        setProgressData(progress);
        if (progress.status === 'completed' || progress.status === 'error') {
          setActiveScanId(null);
          loadScanResults();
        }
      } catch {
        // ignore polling errors
      }
    }, 1000);
    return () => clearInterval(interval);
  }, [activeScanId]);

  async function loadScanResults() {
    try {
      const data = await listScans();
      setScanResults(data.results || []);
    } catch (err) {
      console.error(err);
    }
  }

  async function handleScan(e) {
    e.preventDefault();
    setLoading(true);
    setResult('');
    setError('');
    try {
      let data;
      if (scanType === 'local') {
        const paths = scanPaths.split(',').map((p) => p.trim()).filter(Boolean);
        if (!paths.length) {
          setError('Please enter at least one path');
          setLoading(false);
          return;
        }
        data = await startLocalScan({ scan_paths: paths, max_scan_depth: maxDepth });
      } else {
        data = await startCloudScan({
          provider: cloudProvider,
          root_path: cloudRoot,
          max_scan_depth: maxDepth,
        });
      }
      const sid = data.scan_id || data.id;
      setActiveScanId(sid);
      setResult(`Scan started: ${sid}`);
    } catch (err) {
      setError(err.message || 'Scan failed');
    } finally {
      setLoading(false);
    }
  }

  async function handleViewScan(scanId) {
    try {
      const scan = await getScan(scanId);
      setSelectedScan(scan);
      const dups = await getScanResults(scanId);
      setDuplicates(dups.groups || []);
      setTab('duplicates');
    } catch (err) {
      setError(err.message || 'Failed to load scan results');
    }
  }

  async function handleDeleteScan(scanId) {
    if (!confirm('Delete this scan result?')) return;
    try {
      await deleteScan(scanId);
      loadScanResults();
    } catch (err) {
      setError(err.message || 'Failed to delete scan');
    }
  }

  async function handleRemoveGroup(scanId, group) {
    if (!confirm('Remove all non-original files in this group?')) return;
    try {
      const nonOriginals = (group.files || []).filter((f) => !f.is_original);
      const fileIds = nonOriginals.map((f) => f.file_id || f.path);
      if (!fileIds.length) {
        setResult('No non-original files to remove');
        return;
      }
      await removeDuplicates(scanId, fileIds);
      setResult(`${fileIds.length} files removed`);
      handleViewScan(scanId);
    } catch (err) {
      setError(err.message || 'Removal failed');
    }
  }

  async function handleRemoveSelected(scanId, group, fileIds) {
    if (!confirm(`Remove ${fileIds.length} selected file(s)?`)) return;
    try {
      await removeDuplicates(scanId, fileIds);
      setResult(`${fileIds.length} files removed`);
      handleViewScan(scanId);
    } catch (err) {
      setError(err.message || 'Removal failed');
    }
  }

  async function handleUndo(scanId) {
    if (!confirm('Undo last deletion for this scan?')) return;
    try {
      await undoDeletion(scanId);
      setResult('Last deletion undone');
      loadScanResults();
    } catch (err) {
      setError(err.message || 'Undo failed');
    }
  }

  async function handleSearch(e) {
    e.preventDefault();
    setLoading(true);
    try {
      const data = await searchFiles(searchQuery);
      setSearchResults(data.results || data.files || []);
    } catch (err) {
      setError(err.message || 'Search failed');
    } finally {
      setLoading(false);
    }
  }

  function formatBytes(bytes) {
    if (!bytes) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let i = 0;
    let val = bytes;
    while (val >= 1024 && i < units.length - 1) { val /= 1024; i++; }
    return `${val.toFixed(val < 10 ? 2 : 1)} ${units[i]}`;
  }

  function formatStatus(status) {
    const map = { running: 'Running', completed: 'Complete', error: 'Error', not_started: 'Pending', failed: 'Failed' };
    return map[status] || status || 'Unknown';
  }

  const tabs = ['scan', 'results', 'duplicates', 'search'];

  return (
    <div className="min-h-screen" style={{ backgroundColor: 'var(--bg)', color: 'var(--text-h)' }}>
      {/* Header */}
      <header className="app-header">
        <h1>Duplication Finder</h1>
        <div className="header-nav">
          <Link to="/settings">Settings</Link>
          <Link to="/cloud">Cloud</Link>
          <button onClick={logout} className="logout">Sign Out</button>
        </div>
      </header>

      <div style={{ maxWidth: '72rem', margin: '0 auto', padding: '24px' }}>
        {/* Tabs */}
        <div className="tab-bar">
          {tabs.map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`tab-btn${tab === t ? ' active' : ''}`}
            >
              {t}
            </button>
          ))}
        </div>

        <div style={{ marginTop: '24px' }}>
          {result && <div className="alert alert-success">{result}</div>}
          {error && <div className="alert alert-error">{error}</div>}

          {/* Progress */}
          {activeScanId && progressData && (
            <div className="progress-container">
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '4px' }}>
                <span style={{ fontWeight: 500 }}>Scanning...</span>
                <span style={{ fontSize: '0.75rem' }}>{Math.round(progressData.progress || 0)}%</span>
              </div>
              <div className="progress-bar">
                <div className="progress-fill" style={{ width: `${progressData.progress || 0}%` }} />
              </div>
              <div style={{ fontSize: '0.75rem', marginTop: '4px', opacity: 0.8 }}>{progressData.message || 'Processing...'}</div>
            </div>
          )}

          {/* === SCAN TAB === */}
          {tab === 'scan' && (
            <div className="card" style={{ maxWidth: '36rem' }}>
              <div className="card-title">New Scan</div>
              <form onSubmit={handleScan}>
                <div className="form-group">
                  <label>Scan Type</label>
                  <select value={scanType} onChange={(e) => setScanType(e.target.value)}>
                    <option value="local">Local Files</option>
                    <option value="cloud">Cloud Storage</option>
                  </select>
                </div>

                {scanType === 'local' ? (
                  <div className="form-group">
                    <label>Paths (comma-separated)</label>
                    <input type="text" required value={scanPaths} onChange={(e) => setScanPaths(e.target.value)}
                      placeholder="/home/user/Documents,/data/photos" />
                  </div>
                ) : (
                  <>
                    <div className="form-group">
                      <label>Provider</label>
                      <select value={cloudProvider} onChange={(e) => setCloudProvider(e.target.value)}>
                        <option value="google_drive">Google Drive</option>
                        <option value="dropbox">Dropbox</option>
                        <option value="onedrive">OneDrive</option>
                      </select>
                    </div>
                    <div className="form-group">
                      <label>Root Path</label>
                      <input type="text" value={cloudRoot} onChange={(e) => setCloudRoot(e.target.value)} placeholder="/ or /Shared" />
                    </div>
                  </>
                )}

                <div className="form-group">
                  <label>Max Depth</label>
                  <input type="number" min={1} max={50} value={maxDepth}
                    onChange={(e) => setMaxDepth(parseInt(e.target.value) || 5)} />
                </div>

                <button type="submit" disabled={loading || !!activeScanId} className="btn-primary" style={{ width: '100%' }}>
                  {loading || activeScanId ? 'Scanning...' : 'Start Scan'}
                </button>
              </form>
            </div>
          )}

          {/* === RESULTS TAB === */}
          {tab === 'results' && (
            <div className="card">
              <div className="card-header">
                <div className="card-title" style={{ marginBottom: 0 }}>Scan History</div>
                <button onClick={loadScanResults} className="btn-secondary" style={{ fontSize: '0.8rem' }}>Refresh</button>
              </div>
              {scanResults.length === 0 ? (
                <p className="empty-state">No scans yet. Start a scan to find duplicates.</p>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                  {scanResults.map((s) => (
                    <div key={s.scan_id} className="scan-item">
                      <div className="scan-item-info">
                        <div className="scan-item-status">
                          {formatStatus(s.status)} — {s.type || 'local'}
                        </div>
                        <div className="scan-item-meta">
                          {s.created_at || 'N/A'}
                          {s.scan_paths && ` · ${s.scan_paths.join(', ')}`}
                        </div>
                        {s.duplicate_groups != null && (
                          <div className="scan-item-stats">
                            {s.duplicate_groups} duplicate groups · {s.wasted_space} wasted
                          </div>
                        )}
                      </div>
                      <div className="scan-item-actions">
                        <button onClick={() => handleViewScan(s.scan_id)} className="btn-primary" style={{ fontSize: '0.8rem' }}>
                          View
                        </button>
                        <button onClick={() => handleDeleteScan(s.scan_id)} className="btn-secondary btn-danger" style={{ fontSize: '0.8rem' }}>
                          Delete
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* === DUPLICATES TAB === */}
          {tab === 'duplicates' && (
            <div className="card">
              <div className="card-header">
                <div className="card-title" style={{ marginBottom: 0 }}>
                  Duplicates
                  {selectedScan && <span className="text-muted"> for scan {selectedScan.scan_id}</span>}
                </div>
                {selectedScan && (
                  <button onClick={() => handleUndo(selectedScan.scan_id)} className="btn-secondary" style={{ fontSize: '0.8rem', color: 'var(--amber)' }}>
                    Undo Last Deletion
                  </button>
                )}
              </div>

              {!selectedScan ? (
                <p className="empty-state">Select a scan from the Results tab to view its duplicates.</p>
              ) : duplicates.length === 0 ? (
                <p className="empty-state">No duplicate groups found.</p>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
                  {duplicates.map((group, idx) => (
                    <div key={group.group_id || idx} className="dup-group">
                      <div className="dup-group-header">
                        <div className="dup-group-title">
                          Group {idx + 1}
                          {group.file_count != null && <span className="text-muted"> ({group.file_count} files)</span>}
                        </div>
                        <button onClick={() => handleRemoveGroup(selectedScan.scan_id, group)} className="btn-secondary btn-danger" style={{ fontSize: '0.8rem' }}>
                          Remove Duplicates
                        </button>
                      </div>
                      {(group.files || []).map((file, fidx) => (
                        <div key={file.file_id || fidx} className="dup-file">
                          <input type="checkbox" id={`dup-f-${idx}-${fidx}`} />
                          <label htmlFor={`dup-f-${idx}-${fidx}`} className="dup-file-label">
                            {file.path || file.name || 'unknown'}
                            {file.is_original && <span className="badge-original">[original]</span>}
                            {file.size != null && <span className="text-muted"> {formatBytes(file.size)}</span>}
                            {file.sha256 && <span className="text-muted" style={{ fontFamily: 'monospace' }}>{file.sha256.slice(0, 12)}</span>}
                          </label>
                        </div>
                      ))}
                      <div style={{ marginTop: '8px', display: 'flex', gap: '8px' }}>
                        <button
                          onClick={() => {
                            const checked = [];
                            (group.files || []).forEach((f, fi) => {
                              const cb = document.getElementById(`dup-f-${idx}-${fi}`);
                              if (cb && cb.checked) {
                                const fid = f.file_id || f.path;
                                if (fid) checked.push(fid);
                              }
                            });
                            if (checked.length) handleRemoveSelected(selectedScan.scan_id, group, checked);
                          }}
                          className="btn-secondary" style={{ fontSize: '0.8rem' }}
                        >
                          Remove Selected
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* === SEARCH TAB === */}
          {tab === 'search' && (
            <div className="card">
              <div className="card-title">Search Files</div>
              <form onSubmit={handleSearch} style={{ display: 'flex', gap: '8px', marginBottom: '16px' }}>
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search by filename..."
                  style={{ flex: 1, padding: '8px 12px', border: '1px solid var(--border)', borderRadius: '8px', fontSize: '0.875rem', background: 'var(--card-bg)', color: 'var(--text-h)' }}
                />
                <button type="submit" disabled={loading} className="btn-primary">
                  Search
                </button>
              </form>

              {searchResults.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  {searchResults.map((f, i) => (
                    <div key={f.path || i} style={{ padding: '8px 0', borderBottom: '1px solid var(--border)', fontSize: '0.875rem' }}>
                      <div style={{ fontWeight: 500 }}>{f.path || f.name}</div>
                      <div className="text-muted">
                        {f.size != null && formatBytes(f.size)}
                        {f.sha256 && ` · ${f.sha256.slice(0, 12)}`}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
