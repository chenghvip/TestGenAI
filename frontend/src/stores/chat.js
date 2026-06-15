import { defineStore } from 'pinia'
import { ref } from 'vue'

export const useChatStore = defineStore('chat', () => {
  const sessions = ref([])
  const currentSessionId = ref(null)
  const messages = ref([])
  const loading = ref(false)
  const streaming = ref(false)
  let abortController = null

  // 代码仓库上下文（智能对话引用代码用）
  const repoContext = ref(null)  // { id, name } | null

  function setRepoContext(id, name) {
    repoContext.value = { id, name }
  }

  function clearRepoContext() {
    repoContext.value = null
  }

  function abortStream() {
    if (abortController) {
      abortController.abort()
      abortController = null
    }
    // 立即重置状态，防止 UI 卡住（abort 后 reader 可能不会抛异常）
    loading.value = false
    streaming.value = false
  }

  async function loadSessions() {
    const data = await (await import('@/api/chat')).listSessions({ page: 1, page_size: 50 })
    sessions.value = data.items || []
  }

  async function loadSession(id) {
    if (!id || id === 'new') {
      messages.value = []
      currentSessionId.value = null
      return
    }
    const data = await (await import('@/api/chat')).getSession(id)
    currentSessionId.value = data.id
    messages.value = data.messages || []
  }

  async function sendMessage(text, opts = {}) {
    const { sendMessageStream } = await import('@/api/chat')

    loading.value = true
    streaming.value = true

    // Placeholder user message
    const userMsg = {
      id: `temp_user_${Date.now()}`,
      role: 'user',
      content: text,
      created_at: new Date().toISOString(),
    }
    messages.value = [...messages.value, userMsg]

    // Placeholder assistant message
    const asstMsg = {
      id: `temp_asst_${Date.now()}`,
      role: 'assistant',
      content: '',
      test_cases: null,
      citations: null,
      created_at: new Date().toISOString(),
    }
    messages.value = [...messages.value, asstMsg]

    return new Promise((resolve, reject) => {
      abortController = new AbortController()
      const payload = {
        session_id: currentSessionId.value || undefined,
        message: text,
        use_kb: opts.useKb !== false,
        kb_ids: Array.isArray(opts.kbIds) ? opts.kbIds : undefined,
        granularity: opts.granularity || 'full',
      }
      // 如果有代码仓库上下文，传入 repo_id
      if (repoContext.value) {
        payload.repo_id = repoContext.value.id
      }
      sendMessageStream(payload,
        (event) => {
          if (event.type === 'start') {
            currentSessionId.value = event.session_id
          } else if (event.type === 'token') {
            // 追加到尾部 assistant 消息
            const last = messages.value[messages.value.length - 1]
            if (last && last.role === 'assistant') {
              last.content += event.content
              // trigger reactivity by replacing the array
              messages.value = [...messages.value]
            }
            } else if (event.type === 'done') {
            // 完成：更新最后一个 assistant 消息
            const last = messages.value[messages.value.length - 1]
            if (last && last.role === 'assistant') {
              last.content = event.reply || last.content
              last.test_cases = event.test_cases || null
              // 合并 KB + code citations（与后端持久化逻辑一致）
              const merged = [...(event.citations || [])]
              if (event.code_citations) {
                merged.push(...event.code_citations)
              }
              last.citations = merged.length ? merged : null
              messages.value = [...messages.value]
            }
            loading.value = false
            streaming.value = false
            resolve()
          }
        },
        (err) => {
          // 出错或被中止：标记 assistant 消息
          const last = messages.value[messages.value.length - 1]
          if (last && last.role === 'assistant' && !last.content) {
            last.content = '已中止生成。'
            messages.value = [...messages.value]
          }
          loading.value = false
          streaming.value = false
          reject(err)
        },
        abortController.signal,
      )
    })
  }

  async function removeSession(id) {
    await (await import('@/api/chat')).deleteSession(id)
    sessions.value = sessions.value.filter((s) => s.id !== id)
    if (currentSessionId.value === id) {
      currentSessionId.value = null
      messages.value = []
    }
  }

  async function rename(id, title) {
    await (await import('@/api/chat')).renameSession(id, title)
    const s = sessions.value.find((x) => x.id === id)
    if (s) s.title = title
  }

  return {
    sessions,
    currentSessionId,
    messages,
    loading,
    streaming,
    repoContext,
    loadSessions,
    loadSession,
    sendMessage,
    abortStream,
    removeSession,
    rename,
    setRepoContext,
    clearRepoContext,
  }
})
