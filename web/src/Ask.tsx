import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'

import { askKaizen, getAllowance, IS_DEMO } from './api/client'
import type { Allowance, AskAnswer } from './api/client'

const EXAMPLES = [
  'What should I buy?',
  'Which laptops have the best ratings?',
  'Which headphones are getting more popular?',
]

function allowanceText(allowance: Allowance): string {
  if (!allowance.free_available) return 'No free questions left for now. Add your own OpenAI key to keep asking.'
  return `Free allowance used: ${Math.round(allowance.free_used * 100)}%`
}

export default function Ask({ user }: { user: string }) {
  const [question, setQuestion] = useState('')
  const [key, setKey] = useState('') // kept in memory only: closing or reloading the tab forgets it
  const [allowance, setAllowance] = useState<Allowance | null>(null)
  const [answer, setAnswer] = useState<(AskAnswer & { question: string }) | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  function refreshAllowance() {
    return getAllowance()
      .then(setAllowance)
      .catch(() => setAllowance(null)) // only a hint; asking still works or explains itself
  }

  useEffect(() => {
    if (!IS_DEMO) void refreshAllowance()
  }, [])

  async function submit(event: FormEvent) {
    event.preventDefault()
    const asked = question.trim()
    setBusy(true)
    setError('')
    setAnswer(null)
    try {
      setAnswer({ ...(await askKaizen(asked, user || null, key.trim())), question: asked })
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.')
    }
    setBusy(false)
    if (!IS_DEMO) void refreshAllowance()
  }

  return (
    <div className="ask">
      <article>
        <h2>Ask Kaizen</h2>
        <form onSubmit={submit}>
          <label htmlFor="question">Your question</label>
          <textarea
            id="question"
            rows={3}
            minLength={3}
            maxLength={500}
            required
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
          />
          <div className="examples">
            {EXAMPLES.map((example) => (
              <button key={example} type="button" onClick={() => setQuestion(example)}>
                {example}
              </button>
            ))}
          </div>
          {!IS_DEMO && (
            <>
              <label htmlFor="key">Your OpenAI key (optional)</label>
              <input
                id="key"
                type="password"
                autoComplete="off"
                spellCheck={false}
                aria-describedby="key-help"
                value={key}
                onChange={(e) => setKey(e.target.value)}
              />
              <p id="key-help" className="muted">
                With a key, you pay OpenAI for your own questions. Kaizen uses it only to answer you and never saves it.
              </p>
            </>
          )}
          <div className="ask-row">
            <button type="submit" className="primary" disabled={busy}>
              {busy ? 'Asking…' : 'Ask'}
            </button>
            {allowance && !key && <span className="muted">{allowanceText(allowance)}</span>}
          </div>
        </form>
      </article>

      <div aria-live="polite">
        {busy && <p>Checking the data. This can take a few seconds.</p>}
        {error && <p role="alert">{error}</p>}
        {answer && (
          <article>
            <h2>{answer.question}</h2>
            <p className="answer">{answer.answer}</p>
            {answer.sources.length > 0 && (
              <p className="muted">Checked against: {answer.sources.join('; ')}</p>
            )}
            {key && <p className="muted">{`Estimated cost to your key: $${answer.cost_usd.toFixed(4)}`}</p>}
          </article>
        )}
      </div>
      <p className="muted">
        {IS_DEMO
          ? 'This online demo has prepared answers to the example questions. No AI is called and nothing you type is sent.'
          : "Questions are sent to OpenAI to be answered, so leave out personal details. Kaizen doesn't save them."}{' '}
        Answers are advice, not a verdict.
      </p>
    </div>
  )
}
