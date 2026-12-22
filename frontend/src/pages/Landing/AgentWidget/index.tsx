import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import {
  AgentError, answerAgentConsent, endAgentAvatar, getAgentStatus, startAgentAvatar, startAgentSession, streamAgentMessage,
  type AgentStatus,
} from '../../../api/publicAgent'
import { connectAvatar, preloadAvatar, type Avatar, type AvatarClosed, type Speech } from './avatar'
import './agentWidget.css'

/**
 * The AI assistant on the landing page. Opening it starts the Anam video avatar,
 * which speaks every answer as it is written and listens when the visitor talks.
 * Typing ends the video and carries on in text; "Talk to <name>" starts it again.
 * Shown only when the backend says the assistant is switched on.
 */
const POP_AFTER_MS = 15_000
const VIDEO_ID = 'lp-agent-video'
// Asked by the avatar when the visitor stays quiet; then the video pauses itself.
const OPENING_QUESTIONS = [
  'What brings you to MedRad today? I can explain service requests, inspections, rentals, sales or billing.',
  'Are you looking at MedRad for your own team, or did you get an invoice or quotation link from a company that uses it?',
]
const QUIET_PAUSES_MS = [8_000, 15_000, 20_000]

type From = 'agent' | 'visitor' | 'note'
interface Line { id: number; from: From; text: string; spoken?: boolean }
type Video = 'off' | 'starting' | 'on'

/** Roughly how long the avatar takes to say this, so a quiet pause starts after it finishes. */
const speakingMs = (text: string) => (text.split(/\s+/).length / 2.6) * 1000

export default function AgentWidget() {
  const [status, setStatus] = useState<AgentStatus | null>(null)
  const [open, setOpen] = useState(false)
  const [lines, setLines] = useState<Line[]>([])
  const [input, setInput] = useState('')
  // waiting: dots until the first words arrive; writing: the answer is still coming.
  const [busy, setBusy] = useState<false | 'waiting' | 'writing'>(false)
  const [popped, setPopped] = useState(false)
  const [consent, setConsent] = useState<string | null>(null)
  const [video, setVideo] = useState<Video>('off')
  const [mic, setMic] = useState<'on' | 'off' | 'none'>('none')

  const session = useRef<{ id: string; name: string } | null>(null)
  const avatar = useRef<Avatar | null>(null)
  // The video connection now showing; marked done when it ends, so it ends only once.
  const connection = useRef({ done: true })
  const latest = useRef(0)
  const lineId = useRef(0)
  const quiet = useRef<{ timer?: number; step: number }>({ step: 0 })
  const logRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const sendRef = useRef<(text: string, spoken: boolean) => void>(() => undefined)
  // The visitor typed while the video was on: don't start it again by itself.
  const prefersText = useRef(false)
  // The spoken message whose answer is still coming: if the visitor speaks again before it ends,
  // it was one sentence said with a pause, so both parts are asked as one.
  const inFlight = useRef<{ text: string; ids: number[]; stop: AbortController } | null>(null)

  const name = status?.name || 'Assistant'
  const add = useCallback((from: From, text: string, spoken = false) => {
    lineId.current += 1
    const id = lineId.current
    setLines((current) => [...current, { id, from, text, spoken }])
    return id
  }, [])
  const extend = useCallback((id: number, text: string) => {
    setLines((current) => current.map((line) => (line.id === id ? { ...line, text: line.text + text } : line)))
  }, [])

  // ---------------------------------------------------------------- appear
  useEffect(() => {
    let cancelled = false
    getAgentStatus().then((value) => { if (!cancelled && value.enabled) setStatus(value) }).catch(() => undefined)
    return () => { cancelled = true }
  }, [])

  // After a while the launcher pops to say hello, and the video SDK loads so opening is quicker.
  useEffect(() => {
    if (!status) return
    const timer = window.setTimeout(() => {
      setPopped(true)
      if (status.video) void preloadAvatar()
    }, POP_AFTER_MS)
    return () => window.clearTimeout(timer)
  }, [status])

  useEffect(() => { logRef.current?.scrollTo({ top: logRef.current.scrollHeight }) }, [lines, consent, busy])

  const ensureSession = useCallback(async () => {
    if (!session.current) {
      const started = await startAgentSession()
      session.current = { id: started.session_id, name: started.name }
    }
    return session.current.id
  }, [])

  // ---------------------------------------------------------------- video
  const clearQuiet = useCallback(() => {
    window.clearTimeout(quiet.current.timer)
    quiet.current.step = 0
  }, [])

  const stopVideo = useCallback(async (closingPage = false) => {
    clearQuiet()
    connection.current.done = true
    const current = avatar.current
    avatar.current = null
    setVideo('off')
    setMic('none')
    if (current) await current.stop().catch(() => undefined)
    if (session.current) endAgentAvatar(session.current.id, closingPage)
  }, [clearQuiet])

  const say = useCallback((text: string) => {
    avatar.current?.speak(text)
  }, [])

  /** After the avatar speaks: if the visitor stays quiet, ask an opening question, twice, then pause. */
  const waitForVisitor = useCallback((lastSaid: string) => {
    window.clearTimeout(quiet.current.timer)
    if (!avatar.current) return
    const step = quiet.current.step
    quiet.current.timer = window.setTimeout(() => {
      if (!avatar.current) return
      if (step < OPENING_QUESTIONS.length) {
        const question = OPENING_QUESTIONS[step]
        quiet.current.step = step + 1
        add('agent', question)
        say(question)
        waitForVisitor(question)
      } else {
        add('note', `I'll pause the video for now. Type here any time, or press Talk to ${name} to start again.`)
        void stopVideo()
      }
    }, speakingMs(lastSaid) + QUIET_PAUSES_MS[step])
  }, [add, say, stopVideo, name])

  const startVideo = useCallback(async (withMic = true) => {
    if (!connection.current.done) return
    const mine = { done: false }
    connection.current = mine
    setVideo('starting')
    try {
      const sessionId = await ensureSession()
      const { session_token: token } = await startAgentAvatar(sessionId)
      const connected = await connectAvatar(token, VIDEO_ID, withMic, {
        onReady: (ready) => {
          if (mine.done) return
          avatar.current = ready
          setVideo('on')
          if (withMic) setMic(ready.setMic(true) ? 'on' : 'off')
          const hello = `Hi, I'm ${session.current?.name || name}, MedRad's AI assistant. What would you like to know about MedRad?`
          add('agent', hello)
          say(hello)
          clearQuiet()
          waitForVisitor(hello)
        },
        onClosed: (why: AvatarClosed) => {
          if (mine.done) return
          void stopVideo()
          if (why === 'mic-denied') {
            add('note', 'The microphone is blocked, so the video will listen to typing only.')
            window.setTimeout(() => void startVideoRef.current(false), 0)
          } else if (why === 'failed') {
            add('note', "The video couldn't connect. You can keep chatting here.")
          } else {
            add('note', `The video chat has ended. You can keep typing, or press Talk to ${name} to start again.`)
          }
        },
        onHeard: (text) => sendRef.current(text, true),
        onSpeechStarted: clearQuiet,
      })
      if (mine.done) {
        // Ended (by typing or closing) while it was still connecting.
        await connected.stop().catch(() => undefined)
        if (session.current) endAgentAvatar(session.current.id)
      }
    } catch (error) {
      if (session.current) endAgentAvatar(session.current.id)
      if (mine.done) return
      mine.done = true
      avatar.current = null
      setVideo('off')
      add('note', error instanceof AgentError ? error.message : "The video couldn't start. You can keep chatting here.")
    }
  }, [ensureSession, add, say, name, clearQuiet, waitForVisitor, stopVideo])
  const startVideoRef = useRef(startVideo)
  startVideoRef.current = startVideo

  useEffect(() => {
    const leaving = () => { if (avatar.current) void stopVideo(true) }
    window.addEventListener('pagehide', leaving)
    return () => window.removeEventListener('pagehide', leaving)
  }, [stopVideo])

  // ---------------------------------------------------------------- chat
  const send = useCallback(async (raw: string, spoken: boolean) => {
    let text = raw.trim()
    if (!text) return
    const earlier = spoken ? inFlight.current : null
    if (earlier) {
      // Cancelled before it finished, so the backend keeps nothing of it; its lines leave the chat.
      earlier.stop.abort()
      setLines((current) => current.filter((line) => !earlier.ids.includes(line.id)))
      text = `${earlier.text} ${text}`
    }
    inFlight.current = null
    clearQuiet()
    latest.current += 1
    const mine = latest.current
    const turn = { text, ids: [add('visitor', text, spoken)], stop: new AbortController() }
    if (spoken) inFlight.current = turn
    setBusy('waiting')
    let answerId = 0
    let answer = ''
    let speech: Speech | null = null
    // Each piece shows at once and goes to the avatar's voice while the rest is still being written.
    const onText = (piece: string) => {
      if (!answerId) {
        answerId = add('agent', '')
        turn.ids.push(answerId)
        if (mine === latest.current) setBusy('writing')
        // A newer question has been asked meanwhile: show this answer, but don't speak over it.
        if (mine === latest.current && avatar.current) speech = avatar.current.talk()
      }
      answer += piece
      extend(answerId, piece)
      if (mine === latest.current) speech?.add(piece)
    }
    try {
      await ensureSession()
      let done
      try {
        done = await streamAgentMessage(session.current!.id, text, spoken, onText, turn.stop.signal)
      } catch (error) {
        if (!(error instanceof AgentError && error.status === 404)) throw error
        // The chat expired: start a new one and ask again.
        session.current = null
        await ensureSession()
        done = await streamAgentMessage(session.current!.id, text, spoken, onText, turn.stop.signal)
      }
      if (done.consent) setConsent(done.consent.wording)
    } catch (error) {
      if (!turn.stop.signal.aborted) add('note', error instanceof AgentError ? error.message : 'The assistant is not available right now.')
    } finally {
      if (inFlight.current === turn) inFlight.current = null
      ;(speech as Speech | null)?.end()
      if (mine === latest.current) {
        setBusy(false)
        if (answer && avatar.current) waitForVisitor(answer)
      }
    }
  }, [add, extend, clearQuiet, ensureSession, waitForVisitor])
  sendRef.current = (text, spoken) => void send(text, spoken)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (busy || !input.trim()) return
    if (video !== 'off') {
      // Typing means text: the video ends so it doesn't keep talking or using minutes.
      prefersText.current = true
      void stopVideo()
      add('note', `Video ended so you can type. Press Talk to ${name} to talk again.`)
    }
    void send(input, false)
    setInput('')
  }

  const answerConsent = async (answer: 'yes' | 'no') => {
    if (!session.current) return
    setConsent(null)
    add('visitor', answer === 'yes' ? 'Yes, contact me' : 'No thanks')
    try {
      const reply = await answerAgentConsent(session.current.id, answer)
      add('agent', reply.answer)
      if (avatar.current) { say(reply.answer); waitForVisitor(reply.answer) }
    } catch (error) {
      add('note', error instanceof AgentError ? error.message : 'That did not go through. Please try again.')
    }
  }

  const openPanel = () => {
    setOpen(true)
    setPopped(false)
    if (status?.video && !prefersText.current) void startVideo()
    else if (!lines.length) add('agent', `Hi, I'm ${name}, MedRad's AI assistant. What would you like to know about MedRad?`)
    window.setTimeout(() => inputRef.current?.focus(), 50)
  }

  const talkAgain = () => {
    prefersText.current = false
    void startVideo()
  }

  const closePanel = () => {
    setOpen(false)
    void stopVideo()
  }

  const toggleMic = () => {
    if (!avatar.current || mic === 'none') return
    setMic(avatar.current.setMic(mic !== 'on') ? 'on' : 'off')
  }

  const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') closePanel() }

  if (!status) return null

  return (
    <div className="lp-agent">
      {!open && popped && (
        <div className="lp-agent__teaser">
          <button type="button" className="lp-agent__teaser-text" onClick={openPanel}>
            Hi, I'm {name}. Ask me anything about MedRad.
          </button>
          <button type="button" className="lp-agent__icon lp-agent__teaser-close" onClick={() => setPopped(false)} aria-label="Hide this message"><CloseIcon /></button>
        </div>
      )}
      {!open && (
        <button type="button" className={`lp-agent__launcher${popped ? ' is-pop' : ''}`} onClick={openPanel} aria-label={`Chat with ${name}, MedRad's AI assistant`}>
          <ChatIcon /><span>Ask {name}</span>
        </button>
      )}
      {open && (
        <section className="lp-agent__panel" role="dialog" aria-label={`${name}, MedRad's AI assistant`} onKeyDown={onKey}>
          <header className="lp-agent__head">
            <div className="lp-agent__who">
              <strong>{name}</strong>
              <span className="lp-agent__tag">AI Assistant</span>
            </div>
            {status.video && (video === 'off'
              ? <button type="button" className="lp-agent__talk" onClick={talkAgain}><VideoIcon />Talk to {name}</button>
              : <button type="button" className="lp-agent__talk lp-agent__talk--end" onClick={() => void stopVideo()}>End video</button>)}
            <button type="button" className="lp-agent__icon" onClick={closePanel} aria-label="Close the assistant"><CloseIcon /></button>
          </header>

          {video !== 'off' && (
            <div className="lp-agent__stage">
              <video id={VIDEO_ID} autoPlay playsInline />
              {video === 'starting' && <div className="lp-agent__connecting" role="status">Connecting the video…</div>}
              {mic !== 'none' && (
                <button type="button" className={`lp-agent__mic${mic === 'on' ? ' is-on' : ''}`} onClick={toggleMic}
                  aria-pressed={mic === 'on'} aria-label={mic === 'on' ? 'Turn the microphone off' : 'Turn the microphone on'}>
                  {mic === 'on' ? <MicIcon /> : <MicOffIcon />}<span>{mic === 'on' ? 'Listening' : 'Mic off'}</span>
                </button>
              )}
            </div>
          )}

          <div className="lp-agent__log" ref={logRef} aria-live="polite">
            {lines.map((line) => (
              <p key={line.id} className={`lp-agent__line lp-agent__line--${line.from}`}>
                {line.spoken && <span className="lp-agent__said">You said: </span>}{line.text}
              </p>
            ))}
            {busy === 'waiting' && <p className="lp-agent__line lp-agent__line--agent lp-agent__typing" aria-label={`${name} is answering`}><i /><i /><i /></p>}
            {consent && (
              <div className="lp-agent__consent">
                <p>{consent}</p>
                <div>
                  <button type="button" className="lp-agent__yes" onClick={() => void answerConsent('yes')}>Yes, contact me</button>
                  <button type="button" className="lp-agent__no" onClick={() => void answerConsent('no')}>No thanks</button>
                </div>
              </div>
            )}
          </div>

          <form className="lp-agent__form" onSubmit={submit}>
            <input ref={inputRef} value={input} onChange={(e) => { setInput(e.target.value); clearQuiet() }} maxLength={1000}
              placeholder="Ask about MedRad" aria-label="Your message" autoComplete="off" />
            <button type="submit" className="lp-agent__send" disabled={!!busy || !input.trim()} aria-label="Send"><SendIcon /></button>
          </form>
        </section>
      )}
    </div>
  )
}

const svg = { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const, 'aria-hidden': true }
const ChatIcon = () => <svg {...svg}><path d="M5 18.5 3.5 21V6a2 2 0 0 1 2-2h13a2 2 0 0 1 2 2v10.5a2 2 0 0 1-2 2Z" /><path d="M8 9.5h8M8 13h5" /></svg>
const VideoIcon = () => <svg {...svg}><rect x="3" y="6" width="13" height="12" rx="2" /><path d="m16 10.5 5-3v9l-5-3" /></svg>
const CloseIcon = () => <svg {...svg}><path d="M6 6l12 12M18 6 6 18" /></svg>
const SendIcon = () => <svg {...svg}><path d="M4 12h15M13 6l6 6-6 6" /></svg>
const MicIcon = () => <svg {...svg}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" /></svg>
const MicOffIcon = () => <svg {...svg}><path d="M15 10V6a3 3 0 0 0-5.7-1.3M9 9v2a3 3 0 0 0 4.9 2.3M5.5 11a6.5 6.5 0 0 0 10.6 5M18.5 11a6.4 6.4 0 0 1-.4 2.2M12 17.5V21M4 4l16 16" /></svg>
