import { useEffect, useState } from 'react'

import { getDemoUsers, getRecommendations } from './api/client'
import type { DemoUser, Recommendations } from './api/client'
import PickCard from './PickCard'

type Props = { user: string; onUserChange: (id: string) => void }

export default function Home({ user, onUserChange }: Props) {
  const [users, setUsers] = useState<DemoUser[]>([])
  const [recs, setRecs] = useState<Recommendations | null>(null)
  const [error, setError] = useState('')

  // Runs once, when the page opens.
  useEffect(() => {
    getDemoUsers()
      .then((list) => {
        setUsers(list)
        onUserChange(list[0]?.id ?? '')
      })
      .catch((e: Error) => setError(e.message))
  }, [onUserChange])

  // Runs again every time `user` changes.
  useEffect(() => {
    if (!user) return
    let ignore = false // becomes true when another shopper is chosen, so a late answer is dropped
    getRecommendations(user)
      .then((r) => {
        if (!ignore) setRecs(r)
      })
      .catch((e: Error) => {
        if (!ignore) setError(e.message)
      })
    return () => {
      ignore = true
    }
  }, [user])

  function chooseUser(id: string) {
    setError('')
    setRecs(null)
    onUserChange(id)
  }

  return (
    <>
      <label className="shopper">
        Shopping as{' '}
        <select value={user} onChange={(e) => chooseUser(e.target.value)}>
          {users.map((u) => (
            <option key={u.id} value={u.id}>
              {u.label}
            </option>
          ))}
        </select>
      </label>

      {error && <p role="alert">Something went wrong: {error}</p>}
      {!error && !recs && <p role="status">Loading…</p>}
      {recs && (
        <div className="picks">
          {recs.picks.map((p) => (
            <PickCard key={p.product_id} pick={p} asOf={recs.as_of} percentageShown={recs.percentage_shown} />
          ))}
        </div>
      )}
      {recs && <p className="muted">Labels are advice based on reviews, not on your budget. The decision is yours.</p>}
      {recs?.percentage_shown && (
        <p className="muted">Match % is the estimated chance of buying within 90 days, based on reviews, not actual purchases.</p>
      )}
    </>
  )
}
