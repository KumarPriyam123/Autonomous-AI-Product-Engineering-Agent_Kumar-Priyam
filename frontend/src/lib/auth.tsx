import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, tokenStore, type User } from './api'

interface AuthState {
  user: User | null
  permissions: string[]
  ready: boolean
  login: (email: string, password: string) => Promise<void>
  logout: () => void
  can: (permission: string) => boolean
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const [user, setUser] = useState<User | null>(null)
  const [permissions, setPermissions] = useState<string[]>([])
  const [ready, setReady] = useState(false)

  useEffect(() => {
    if (!tokenStore.get()) {
      setReady(true)
      return
    }
    api
      .me()
      .then((s) => {
        setUser(s.user)
        setPermissions(s.permissions)
      })
      .catch(() => tokenStore.clear())
      .finally(() => setReady(true))
  }, [])

  const login = useCallback(
    async (email: string, password: string) => {
      const s = await api.login(email, password)
      tokenStore.set(s.access_token)
      qc.clear()
      setUser(s.user)
      setPermissions(s.permissions)
    },
    [qc],
  )

  const logout = useCallback(() => {
    tokenStore.clear()
    qc.clear()
    setUser(null)
    setPermissions([])
  }, [qc])

  const value = useMemo<AuthState>(
    () => ({ user, permissions, ready, login, logout, can: (p) => permissions.includes(p) }),
    [user, permissions, ready, login, logout],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
