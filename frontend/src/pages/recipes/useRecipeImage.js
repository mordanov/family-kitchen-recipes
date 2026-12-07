import { useEffect, useState } from 'react'

import { api } from '../../api'

export function useRecipeImage(path) {
  const [src, setSrc] = useState(path && !path.startsWith('/api/recipes/') ? path : '')

  useEffect(() => {
    let active = true
    let objectUrl

    if (!path) {
      setSrc('')
      return () => { active = false }
    }
    if (!path.startsWith('/api/recipes/')) {
      setSrc(path)
      return () => { active = false }
    }

    setSrc('')
    api.getRecipeAsset(path).then((blob) => {
      if (!active || !blob) return
      objectUrl = URL.createObjectURL(blob)
      setSrc(objectUrl)
    }).catch(() => {
      if (active) setSrc('')
    })

    return () => {
      active = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [path])

  return src
}
