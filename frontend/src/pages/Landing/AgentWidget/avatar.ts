/**
 * The Anam video avatar: face and voice only. Our own agent writes every answer;
 * Anam speaks it, and turns the visitor's speech into text for our agent.
 * The SDK is loaded only when a visitor presses "Talk to me".
 */
export type AvatarClosed = 'ended' | 'mic-denied' | 'failed'

export interface AvatarHandlers {
  /** The face is on screen and can speak. */
  onReady: (avatar: Avatar) => void
  onClosed: (why: AvatarClosed) => void
  /** The visitor finished saying something; Anam's transcript of it. */
  onHeard: (text: string) => void
  /** The visitor started talking (Anam stops the avatar speaking by itself). */
  onSpeechStarted: () => void
}

export interface Avatar {
  speak: (text: string) => Promise<void>
  setMic: (on: boolean) => boolean
  stop: () => Promise<void>
}

export async function connectAvatar(token: string, videoId: string, withMic: boolean, on: AvatarHandlers): Promise<Avatar> {
  const { createClient, AnamEvent, ConnectionClosedCode } = await import('@anam-ai/js-sdk')
  const client = createClient(token, withMic ? {} : { disableInputAudio: true })
  const heard = new Set<string>()
  const avatar: Avatar = {
    speak: async (text) => {
      // A talk stream (not talk()) so the visitor can interrupt it by speaking.
      const stream = client.createTalkMessageStream()
      await stream.streamMessageChunk(text, true)
    },
    setMic: (wanted) => !(wanted ? client.unmuteInputAudio() : client.muteInputAudio()).isMuted,
    stop: () => client.stopStreaming(),
  }

  // Listeners first: events sent while connecting are otherwise missed.
  client.addListener(AnamEvent.VIDEO_PLAY_STARTED, () => on.onReady(avatar))
  client.addListener(AnamEvent.CONNECTION_CLOSED, (reason) => on.onClosed(
    reason === ConnectionClosedCode.NORMAL ? 'ended'
      : reason === ConnectionClosedCode.MICROPHONE_PERMISSION_DENIED ? 'mic-denied' : 'failed',
  ))
  client.addListener(AnamEvent.USER_SPEECH_STARTED, on.onSpeechStarted)
  client.addListener(AnamEvent.MESSAGE_HISTORY_UPDATED, (messages) => {
    const last = messages[messages.length - 1]
    const text = last?.role === 'user' ? last.content.trim() : ''
    const key = last?.id || `${messages.length}:${text}`
    if (text && !heard.has(key)) {
      heard.add(key)
      on.onHeard(text)
    }
  })
  // The microphone opens once the face is on screen, not while connecting.
  if (withMic) client.muteInputAudio()
  try {
    await client.streamToVideoElement(videoId)
  } catch (error) {
    await client.stopStreaming().catch(() => undefined)
    throw error
  }
  return avatar
}
