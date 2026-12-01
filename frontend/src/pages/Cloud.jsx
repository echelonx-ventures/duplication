import { useState, useEffect } from 'react';
import {
  listCloudConnectors,
  listCloudCredentials,
  addCloudCredential,
  deleteCloudCredential,
  activateCloudCredential,
  testCloudCredential,
} from '../api';

const PROVIDER_LABELS = {
  google_drive: 'Google Drive',
  dropbox: 'Dropbox',
  onedrive: 'OneDrive',
};

const PROVIDER_FIELDS = {
  google_drive: [
    { key: 'client_id', label: 'Client ID', type: 'text' },
    { key: 'client_secret', label: 'Client Secret', type: 'password' },
    { key: 'refresh_token', label: 'Refresh Token', type: 'password' },
    { key: 'token_uri', label: 'Token URI', type: 'text', default: 'https://oauth2.googleapis.com/token' },
  ],
  dropbox: [
    { key: 'app_key', label: 'App Key', type: 'text' },
    { key: 'app_secret', label: 'App Secret', type: 'password' },
    { key: 'access_token', label: 'Access Token', type: 'password' },
  ],
  onedrive: [
    { key: 'client_id', label: 'Client ID', type: 'text' },
    { key: 'client_secret', label: 'Client Secret', type: 'password' },
    { key: 'refresh_token', label: 'Refresh Token', type: 'password' },
    { key: 'tenant_id', label: 'Tenant ID', type: 'text' },
  ],
};

export default function CloudPage() {
  const [credentials, setCredentials] = useState([]);
  const [connectors, setConnectors] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [testing, setTesting] = useState(null);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  // Form state
  const [provider, setProvider] = useState('google_drive');
  const [connName, setConnName] = useState('');
  const [connFields, setConnFields] = useState({});

  useEffect(() => {
    loadData();
  }, []);

  async function loadData() {
    try {
      const [creds, conns] = await Promise.all([
        listCloudCredentials().catch(() => []),
        listCloudConnectors().catch(() => []),
      ]);
      setCredentials(creds);
      setConnectors(conns);
    } catch (err) {
      setError(err.message || 'Failed to load cloud data');
    } finally {
      setLoading(false);
    }
  }

  function resetForm() {
    setShowForm(false);
    setProvider('google_drive');
    setConnName('');
    setConnFields({});
    setMessage('');
    setError('');
  }

  function handleFieldChange(key, value) {
    setConnFields((prev) => ({ ...prev, [key]: value }));
  }

  async function handleAdd(e) {
    e.preventDefault();
    if (!connName.trim()) {
      setError('Connection name is required');
      return;
    }
    try {
      await addCloudCredential(provider, connName, connFields);
      setMessage('Credential added successfully');
      resetForm();
      await loadData();
    } catch (err) {
      setError(err.message || 'Failed to add credential');
    }
  }

  async function handleDelete(providerName, name) {
    if (!confirm(`Delete "${name}" (${PROVIDER_LABELS[providerName] || providerName})?`)) return;
    try {
      await deleteCloudCredential(providerName, name);
      setMessage('Credential deleted');
      await loadData();
    } catch (err) {
      setError(err.message || 'Failed to delete credential');
    }
  }

  async function handleActivate(providerName, name, active) {
    try {
      await activateCloudCredential(providerName, name, active);
      await loadData();
    } catch (err) {
      setError(err.message || 'Failed to update status');
    }
  }

  async function handleTest(providerName, name) {
    setTesting(`${providerName}/${name}`);
    try {
      const result = await testCloudCredential(providerName, name);
      setMessage(`Test successful: ${JSON.stringify(result)}`);
    } catch (err) {
      setError(err.message || 'Test failed — check credentials');
    } finally {
      setTesting(null);
    }
  }

  if (loading) return <div className="loading">Loading cloud configuration...</div>;

  const fields = PROVIDER_FIELDS[provider] || [];

  return (
    <div className="cloud-page">
      <div className="header">
        <h1>Cloud Storage</h1>
        <p>Configure connections to cloud storage providers. Credentials are stored securely in the database.</p>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {message && <div className="alert alert-success">{message}</div>}

      {/* Available connectors info */}
      <section>
        <h2>Available Providers</h2>
        <div className="provider-list">
          {(connectors.length ? connectors : [{ provider: 'google_drive', name: 'Google Drive' }, { provider: 'dropbox', name: 'Dropbox' }, { provider: 'onedrive', name: 'OneDrive' }]).map((c) => (
            <div key={c.provider} className="provider-card">
              <h3>{PROVIDER_LABELS[c.provider] || c.name}</h3>
              <p>Supports file scanning, duplicate detection, and removal</p>
            </div>
          ))}
        </div>
      </section>

      {/* Add new connection */}
      <section>
        <h2>
          Connections
          <button className="btn-primary" onClick={() => setShowForm(!showForm)}>
            {showForm ? 'Cancel' : '+ Add Connection'}
          </button>
        </h2>

        {showForm && (
          <form onSubmit={handleAdd} className="add-form">
            <div className="form-group">
              <label htmlFor="connProvider">Provider</label>
              <select id="connProvider" value={provider} onChange={(e) => { setProvider(e.target.value); setConnFields({}); }}>
                <option value="google_drive">Google Drive</option>
                <option value="dropbox">Dropbox</option>
                <option value="onedrive">OneDrive</option>
              </select>
            </div>
            <div className="form-group">
              <label htmlFor="connName">Connection Name</label>
              <input type="text" id="connName" value={connName} onChange={(e) => setConnName(e.target.value)} placeholder="e.g. My Work Drive" />
            </div>
            {fields.map((f) => (
              <div className="form-group" key={f.key}>
                <label htmlFor={`field_${f.key}`}>{f.label}</label>
                <input type={f.type} id={`field_${f.key}`} value={connFields[f.key] || f.default || ''} onChange={(e) => handleFieldChange(f.key, e.target.value)} placeholder={f.default || `Enter ${f.label}`} />
              </div>
            ))}
            <div className="form-actions">
              <button type="submit" className="btn-primary">Add Connection</button>
              <button type="button" className="btn-secondary" onClick={resetForm}>Cancel</button>
            </div>
          </form>
        )}

        {!showForm && (
          <div className="credential-list">
            {credentials.length === 0 ? (
              <p className="empty-state">No cloud connections configured yet.</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Provider</th>
                    <th>Name</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {credentials.map((c) => (
                    <tr key={`${c.provider}/${c.name}`}>
                      <td>{PROVIDER_LABELS[c.provider] || c.provider}</td>
                      <td>{c.name}</td>
                      <td>
                        <span className={`status-${c.active ? 'active' : 'inactive'}`}>
                          {c.active ? 'Active' : 'Inactive'}
                        </span>
                      </td>
                      <td className="actions">
                        <button className="btn-small" onClick={() => handleActivate(c.provider, c.name, !c.active)}>
                          {c.active ? 'Disable' : 'Enable'}
                        </button>
                        <button className="btn-small" onClick={() => handleTest(c.provider, c.name)} disabled={!!testing}>
                          {testing === `${c.provider}/${c.name}` ? 'Testing...' : 'Test'}
                        </button>
                        <button className="btn-small btn-danger" onClick={() => handleDelete(c.provider, c.name)}>
                          Delete
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </section>

      <section className="help-section">
        <h2>How to get credentials</h2>
        <div className="help-content">
          <h3>Google Drive</h3>
          <ol>
            <li>Go to Google Cloud Console &rarr; Create project &rarr; Enable Google Drive API</li>
            <li>Create OAuth 2.0 credentials (Client ID + Secret)</li>
            <li>Run the OAuth flow once to get a refresh token, or use the OAuth redirect</li>
          </ol>
          <h3>Dropbox</h3>
          <ol>
            <li>Go to Dropbox App Console &rarr; Create app (Full/Dropbox API)</li>
            <li>Copy App Key and App Secret</li>
            <li>Generate an access token from the "Generated access token" section</li>
          </ol>
          <h3>OneDrive</h3>
          <ol>
            <li>Go to Azure Portal &rarr; Register an application</li>
            <li>Enable Microsoft Graph permissions: Files.ReadWrite.All</li>
            <li>Get Client ID, create a Client Secret, note Tenant ID</li>
            <li>Run OAuth flow to get a refresh token</li>
          </ol>
        </div>
      </section>
    </div>
  );
}
