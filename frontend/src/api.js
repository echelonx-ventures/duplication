const BASE = '/api';

function getToken() {
  return localStorage.getItem('token');
}

function authHeaders() {
  const token = getToken();
  return token ? { 'Authorization': `Bearer ${token}` } : {};
}

async function request(method, path, body) {
  const init = {
    method,
    headers: {
      'Content-Type': 'application/json',
      ...authHeaders(),
    },
  };
  if (body) {
    init.body = JSON.stringify(body);
  }
  const res = await fetch(BASE + path, init);
  if (res.status === 401) {
    localStorage.removeItem('token');
    window.location.href = '/login';
  }
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`);
  }
  return data;
}

// --- Auth ---

export async function login(username, password) {
  const data = await request('POST', '/auth/login', { username, password });
  localStorage.setItem('token', data.token);
  return data;
}

export async function logout() {
  await request('POST', '/auth/logout');
  localStorage.removeItem('token');
  window.location.href = '/login';
}

// --- Scans ---

export async function scanLocal(config) {
  return request('POST', '/scans/local', config);
}

export async function scanCloud(config) {
  return request('POST', '/scans/cloud', config);
}

export async function getScanResult(scan_id) {
  return request('GET', `/scan/${scan_id}`);
}

export async function getScan(scan_id) {
  return request('GET', `/scan/${scan_id}`);
}

export async function getProgress(scan_id) {
  return request('GET', `/scan/${scan_id}/progress`);
}

export async function listScans() {
  return request('GET', '/scans');
}

export async function deleteScan(scan_id) {
  return request('DELETE', `/scan/${scan_id}`);
}

export async function getScanResults(scan_id) {
  return request('GET', `/scans/results/${scan_id}`);
}

export async function selectFilesForDelete(scan_id, file_ids) {
  return request('POST', `/files/${scan_id}/select`, { file_ids });
}

export async function removeDuplicates(scan_id, file_ids) {
  return request('POST', `/files/${scan_id}/remove`, { file_ids });
}

export async function undoDeletion(scan_id) {
  return request('POST', `/scan/${scan_id}/undo`);
}

export async function deleteScanResult(scan_id) {
  return request('DELETE', `/scans/results/${scan_id}`);
}

export async function listScanResults() {
  return request('GET', '/scans/results');
}

// --- Duplicates ---

export async function getDuplicateGroups(scan_id) {
  return request('GET', `/scans/results/${scan_id}/duplicates`);
}

export async function previewDelete(scan_id, group_id) {
  return request('POST', `/scans/results/${scan_id}/duplicates/${group_id}/preview`);
}

export async function removeGroup(scan_id, group_id) {
  return request('DELETE', `/scans/results/${scan_id}/duplicates/${group_id}`);
}

export async function removeSelected(scan_id, group_id, file_ids) {
  return request('POST', `/scans/results/${scan_id}/duplicates/${group_id}/remove-selected`, { file_ids });
}

// --- Search ---

export async function searchFiles(query) {
  return request('GET', `/search?query=${encodeURIComponent(query)}`);
}

// --- Health ---

export async function healthCheck() {
  return request('GET', '/health');
}

// --- Settings ---

export async function getSettings() {
  return request('GET', '/settings');
}

export async function updateSettings(settings) {
  return request('PUT', '/settings', settings);
}

// --- Cloud Connectors ---

export async function listCloudConnectors() {
  return request('GET', '/cloud/connectors');
}

export async function listCloudCredentials() {
  return request('GET', '/cloud/credentials');
}

export async function addCloudCredential(provider, name, credentials) {
  return request('POST', '/cloud/credentials', { provider, name, credentials });
}

export async function deleteCloudCredential(provider, name) {
  return request('DELETE', `/cloud/credentials/${provider}/${name}`);
}

export async function activateCloudCredential(provider, name, active) {
  return request('POST', `/cloud/credentials/${provider}/${name}/activate?active=${active}`);
}

export async function testCloudCredential(provider, name) {
  return request('POST', `/cloud/credentials/${provider}/${name}/test`);
}
