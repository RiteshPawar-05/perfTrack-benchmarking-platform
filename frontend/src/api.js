const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'
const TOKEN_STORAGE_KEY = 'perftrack_session_token'

let onUnauthorizedCallback = null

export function setUnauthorizedHandler(handler) {
  onUnauthorizedCallback = handler
}

export function getStoredToken() {
  return sessionStorage.getItem(TOKEN_STORAGE_KEY)
}

export function setStoredToken(token) {
  if (token) {
    sessionStorage.setItem(TOKEN_STORAGE_KEY, token)
  } else {
    sessionStorage.removeItem(TOKEN_STORAGE_KEY)
  }
}

async function parseErrorMessage(response, fallback) {
  try {
    const data = await response.json()
    return data.detail || data.message || fallback
  } catch {
    return fallback
  }
}

async function authFetch(path, options = {}) {
  const token = getStoredToken()
  const headers = new Headers(options.headers || {})

  if (token) {
    headers.set('Authorization', `Bearer ${token}`)
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
    credentials: 'include',
  })

  if (response.status === 401) {
    setStoredToken(null)
    if (typeof onUnauthorizedCallback === 'function') {
      onUnauthorizedCallback()
    }
  }

  return response
}

export async function getApiStatus() {
  const response = await fetch(`${API_BASE_URL}/api/health`)

  if (!response.ok) {
    throw new Error('Could not connect to the perfTrack API')
  }

  return response.json()
}

export async function registerDeveloper(payload) {
  const response = await fetch(`${API_BASE_URL}/api/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify(payload),
  })

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Could not create account'))
  }

  const data = await response.json()
  setStoredToken(data.access_token)
  return data
}

export async function loginDeveloper(payload) {
  const response = await fetch(`${API_BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify(payload),
  })

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Invalid credentials'))
  }

  const data = await response.json()
  setStoredToken(data.access_token)
  return data
}

export async function getCurrentSessionUser() {
  const response = await authFetch('/api/auth/me')

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Session is not active'))
  }

  return response.json()
}

export async function logoutDeveloper() {
  try {
    await authFetch('/api/auth/logout', { method: 'POST' })
  } finally {
    setStoredToken(null)
  }
}

export async function getProjects() {
  const response = await authFetch('/api/projects')

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Could not load projects'))
  }

  const data = await response.json()
  return data.projects
}

export async function createProject(projectData) {
  const response = await authFetch('/api/projects', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(projectData),
  })

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Could not create project'))
  }

  return response.json()
}

export async function getVersions(projectId) {
  const response = await authFetch(`/api/projects/${projectId}/versions`)

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Could not load project versions'))
  }

  const data = await response.json()
  return data.versions
}

export async function createVersion(projectId, versionName) {
  const response = await authFetch(`/api/projects/${projectId}/versions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      version_name: versionName,
    }),
  })

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Could not create project version'))
  }

  return response.json()
}

export async function uploadVersionArchive(versionId, file) {
  const formData = new FormData()
  formData.append('file', file)

  const response = await authFetch(`/api/versions/${versionId}/upload`, {
    method: 'POST',
    body: formData,
  })

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Could not upload ZIP archive'))
  }

  return response.json()
}

export async function createBenchmarkRun(runData) {
  const response = await authFetch('/api/benchmark-runs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(runData),
  })

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Could not create benchmark run'))
  }

  return response.json()
}

export async function getBenchmarkRuns() {
  const response = await authFetch('/api/benchmark-runs')

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Could not load benchmark runs'))
  }

  const data = await response.json()
  return data.runs
}

export async function getBenchmarkRunResults(runId) {
  const response = await authFetch(`/api/benchmark-runs/${runId}/results`)

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Could not load benchmark results'))
  }

  return response.json()
}

export async function getAnalytics() {
  const response = await authFetch('/api/analytics')

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Failed to fetch analytics'))
  }

  const data = await response.json()
  return data.analytics
}
