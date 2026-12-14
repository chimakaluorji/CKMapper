// Access token lives in memory only. The refresh token is an httpOnly cookie
// set by the backend, so no token is ever readable from JS storage (XSS-safe).
let accessToken = null

export const setAccessToken = (t) => { accessToken = t }
export const getAccessToken = () => accessToken

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

async function send(path, { method, body, headers }) {
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData
  try {
    return await fetch(`/api${path}`, {
      method,
      credentials: 'include',
      headers: {
        ...(body && !isForm ? { 'Content-Type': 'application/json' } : {}),
        ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        ...headers,
      },
      body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
    })
  } catch {
    throw new ApiError('Cannot reach the CKMapper backend. Is the backend window running?', 0)
  }
}

// Get a fresh access token from the refresh cookie. Returns true on success.
export async function refreshAccessToken() {
  try {
    const res = await fetch('/api/auth/refresh', { method: 'POST', credentials: 'include' })
    if (!res.ok) return false
    accessToken = (await res.json()).access_token
    return true
  } catch {
    return false
  }
}

// Download a file the API returns (needs the Authorization header, so a plain link would not work).
export async function downloadFile(path, filename) {
  let res = await send(path, { method: 'GET', headers: {} })
  if (res.status === 401 && (await refreshAccessToken())) res = await send(path, { method: 'GET', headers: {} })
  if (!res.ok) throw new ApiError(`Download failed (${res.status})`, res.status)
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

// body: plain object (sent as JSON) or FormData (multipart, for file uploads)
export async function api(path, { method = 'GET', body, headers = {} } = {}) {
  let res = await send(path, { method, body, headers })
  // Access tokens are short-lived: on 401 try the refresh cookie once, then repeat the request.
  if (res.status === 401 && !path.startsWith('/auth/') && (await refreshAccessToken())) {
    res = await send(path, { method, body, headers })
  }
  if (res.status === 204) return null
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const detail = Array.isArray(data?.detail) ? data.detail.map((d) => d.msg).join('; ') : data?.detail
    throw new ApiError(detail || `Request failed (${res.status})`, res.status)
  }
  return data
}
