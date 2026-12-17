import apiClient from './client'

/**
 * The AI assistant on the public website. No sign-in: plain fetch, so the app's
 * session handling (auth header, sign-out on 401) never touches a visitor.
 */
const base = () => `${(apiClient.defaults.baseURL || '').replace(/\/$/, '')}/public-agent`

export class AgentError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

const post = async <T>(path: string, body: object = {}): Promise<T> => {
  const response = await fetch(`${base()}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : 'The assistant is not available right now.'
    throw new AgentError(detail, response.status)
  }
  return data as T
}

export interface AgentStatus { enabled: boolean; video: boolean; name: string }
export interface AgentReply { answer: string; section?: string; consent?: { wording: string } | null }

export const getAgentStatus = async (): Promise<AgentStatus> => {
  const response = await fetch(`${base()}/status`)
  if (!response.ok) return { enabled: false, video: false, name: '' }
  return response.json()
}

export const startAgentSession = () => post<{ session_id: string; name: string; video: boolean }>('/session')
export const sendAgentMessage = (sessionId: string, message: string, spoken: boolean) =>
  post<AgentReply>('/chat', { session_id: sessionId, message, spoken })
export const answerAgentConsent = (sessionId: string, answer: 'yes' | 'no') =>
  post<{ answer: string }>('/consent', { session_id: sessionId, answer })
export const startAgentAvatar = (sessionId: string) =>
  post<{ session_token: string; max_seconds: number }>('/avatar/start', { session_id: sessionId })

/** Gives back unused video minutes. On page close a beacon is the only request that still goes out. */
export const endAgentAvatar = (sessionId: string, closingPage = false) => {
  const body = JSON.stringify({ session_id: sessionId })
  if (closingPage && navigator.sendBeacon) {
    navigator.sendBeacon(`${base()}/avatar/end`, new Blob([body], { type: 'application/json' }))
    return
  }
  void post('/avatar/end', { session_id: sessionId }).catch(() => undefined)
}
