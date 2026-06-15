import request from './request'

const BASE = import.meta.env.VITE_API_BASE || '/api'

export const sendMessage = (payload) => request.post('/chat', payload)
export const listSessions = (params) => request.get('/chat/sessions', { params })
export const getSession = (sid) => request.get(`/chat/sessions/${sid}`)
export const deleteSession = (sid) => request.delete(`/chat/sessions/${sid}`)
export const deleteAllSessions = () => request.delete('/chat/sessions')
export const renameSession = (sid, title) => request.patch(`/chat/sessions/${sid}`, { title })
export const exportMD = (payload) =>
  request.post('/export/md', payload, { responseType: 'blob' })

/**
 * 流式对话：通过 POST /api/chat/stream 建立 SSE 连接。
 *
 * @param {object} payload - 请求体
 * @param {(event: object) => void} onEvent - 每次收到 SSE 事件的回调
 * @param {(error: Error) => void} onError - 出错回调
 * @returns {Promise<void>}
 */
export async function sendMessageStream(payload, onEvent, onError, externalSignal) {
  const controller = new AbortController()

  // 外部中止信号联动
  if (externalSignal) {
    const onAbort = () => controller.abort()
    if (externalSignal.aborted) {
      controller.abort()
    } else {
      externalSignal.addEventListener('abort', onAbort, { once: true })
    }
  }

  try {
    const response = await fetch(`${BASE}/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify(payload),
      signal: controller.signal,
    })

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`)
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let finished = false

    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || '' // keep incomplete line

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          const data = line.slice(6).trim()
          if (data === '[DONE]') return
          try {
            const event = JSON.parse(data)
            onEvent(event)
            // 收到 done 事件后立即中止，防止模型继续推送重复 token
            if (event.type === 'done') {
              finished = true
              controller.abort()
              return
            }
          } catch {
            // skip malformed JSON lines
          }
        }
      }
    }
  } catch (err) {
    // 用户主动中止时不走 onError 流程，直接静默结束
    if (err.name === 'AbortError' || err.name === 'TypeError') return
    onError?.(err)
  }
}
