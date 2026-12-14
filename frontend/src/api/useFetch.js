import { useCallback, useEffect, useState } from 'react'
import { api } from './client.js'

// GET helper with loading / error state. Pass path=null to skip fetching.
export function useFetch(path) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(Boolean(path))

  const load = useCallback(() => {
    if (!path) { setData(null); setLoading(false); return Promise.resolve() }
    setLoading(true)
    setError('')
    return api(path)
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }, [path])

  useEffect(() => { load() }, [load])
  return { data, error, loading, reload: load }
}
