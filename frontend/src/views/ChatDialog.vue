<template>
  <div class="chat-dialog">
    <header class="chat-header">
      <div class="chat-title">
        <span class="title-text">{{ headerTitle }}</span>
        <span class="muted">· {{ messages.length }} 条消息</span>
      </div>
      <div class="chat-actions">
        <el-button link @click="exportMd" :disabled="!messages.length">
          <el-icon><Download /></el-icon><span>导出 MD</span>
        </el-button>
        <el-button link @click="exportExcel" :disabled="!allCases.length">
          <el-icon><Download /></el-icon><span>导出 Excel</span>
        </el-button>
      </div>
    </header>

    <main class="messages" ref="msgBox">
      <div v-if="!messages.length" class="welcome">
        <div class="welcome-card">
          <h2>👋 告诉我你想测什么</h2>
          <p class="muted">支持自然语言描述需求；如已上传知识库，我会自动检索相关片段。</p>
          <div class="suggestions">
            <div class="sug" @click="useSug('帮我设计登录功能的测试用例，重点关注验证码错误场景')">
              📝 设计登录功能测试用例
            </div>
            <div class="sug" @click="useSug('为支付接口设计异常测试用例')">
              💳 支付接口异常用例
            </div>
            <div class="sug" @click="useSug('生成注册流程的边界条件测试')">
              🧪 注册流程边界用例
            </div>
          </div>
        </div>
      </div>
      <MessageBubble v-for="m in messages" :key="m.id" :msg="m" />
      <div v-if="chat.loading" class="loading-bubble">
        <div class="loading-dots">
          <span /><span /><span />
        </div>
      </div>
    </main>

    <footer class="composer">
      <div class="composer-tools">
        <el-checkbox v-model="useKb">引用知识库</el-checkbox>
        <el-select
          v-model="selectedKbIds"
          multiple
          collapse-tags
          collapse-tags-tooltip
          :disabled="!useKb"
          placeholder="选择检索范围（默认全部）"
          size="small"
          style="width:240px"
          clearable
        >
          <el-option
            v-for="k in kbStore.kbs"
            :key="k.kb_id"
            :label="k.name"
            :value="k.kb_id"
          />
        </el-select>
        <el-checkbox v-model="useCode">引用代码</el-checkbox>
        <el-select
          v-model="selectedRepoId"
          :disabled="!useCode"
          placeholder="选择仓库"
          size="small"
          style="width:200px"
          clearable
        >
          <el-option
            v-for="r in repos"
            :key="r.id"
            :label="r.name"
            :value="r.id"
          />
        </el-select>
        <el-select v-model="granularity" size="small" style="width:120px">
          <el-option label="冒烟" value="smoke" />
          <el-option label="功能" value="functional" />
          <el-option label="边界" value="boundary" />
          <el-option label="全量" value="full" />
        </el-select>
      </div>
      <div class="composer-input">
        <el-input
          v-model="input"
          type="textarea"
          :rows="2"
          placeholder="输入你的需求描述，Enter 发送，Shift+Enter 换行"
          @keydown="onKey"
          :disabled="chat.loading"
        />
        <el-button
          v-if="chat.loading"
          type="danger"
          @click="onStop"
        >
          <el-icon><CircleClose /></el-icon> 停止
        </el-button>
        <el-button
          v-else
          type="primary"
          :disabled="!input.trim()"
          @click="send"
        >
          发送 <el-icon><Promotion /></el-icon>
        </el-button>
      </div>
    </footer>
  </div>
</template>

<script setup>
import { ref, computed, nextTick, watch, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Download, Promotion, CircleClose } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import MessageBubble from '@/components/MessageBubble.vue'
import { useChatStore } from '@/stores/chat'
import { useKbStore } from '@/stores/kb'
import { exportMD } from '@/api/chat'
import { listRepos } from '@/api/git'
import { exportCasesToExcel, downloadBlob } from '@/utils/export'

const route = useRoute()
const router = useRouter()
const chat = useChatStore()
const kbStore = useKbStore()
const input = ref('')
const useKb = ref(true)
const selectedKbIds = ref([])  // 空数组 = 全部 KB
const useCode = ref(false)
const selectedRepoId = ref('')
const repos = ref([])
const granularity = ref('full')
const msgBox = ref(null)

// 当 useCode 或 repo 变化时，更新 chat store 的 repo 上下文
watch([useCode, selectedRepoId], ([code, repoId]) => {
  if (code && repoId) {
    const repo = repos.value.find(r => r.id === repoId)
    chat.setRepoContext(repoId, repo?.name || repoId)
  } else {
    chat.clearRepoContext()
  }
})

// 初始化时如果有 repo 上下文（从 GitRepos 页面带过来的），自动启用
onMounted(async () => {
  if (!kbStore.kbs.length) {
    await kbStore.fetchKBs()
  }
  // 加载仓库列表
  try {
    const data = await listRepos()
    repos.value = data.items || []
  } catch (_) {}
  // 如果有已有的 repo 上下文，自动勾选并选中
  if (chat.repoContext) {
    useCode.value = true
    selectedRepoId.value = chat.repoContext.id
  }
})

const messages = computed(() => chat.messages)
const headerTitle = computed(() => {
  if (route.params.id === 'new' || !route.params.id) return '新对话'
  const s = chat.sessions.find((x) => x.id === route.params.id)
  return s?.title || `会话 ${String(route.params.id).slice(-8)}`
})

const allCases = computed(() => {
  const set = new Map()
  for (const m of messages.value) {
    for (const c of m.test_cases || []) {
      if (!set.has(c.id)) set.set(c.id, c)
    }
  }
  return [...set.values()]
})

function useSug(text) { input.value = text }

function onStop() {
  chat.abortStream()
}

async function send() {
  const text = input.value.trim()
  if (!text || chat.loading) return
  input.value = ''
  const isNew = route.params.id === 'new' || !route.params.id
  try {
    await chat.sendMessage(text, {
      useKb: useKb.value,
      kbIds: useKb.value ? selectedKbIds.value : [],
      granularity: granularity.value,
    })
    // 首次发送后跳转（session_id 由 SSE start 事件设置）
    if (isNew && chat.currentSessionId) {
      router.replace(`/chat/${chat.currentSessionId}`)
    } else {
      await chat.loadSessions()
    }
  } catch (_) { /* handled in store */ }
}

function onKey(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    send()
  }
}

function scrollBottom() {
  nextTick(() => {
    if (msgBox.value) msgBox.value.scrollTop = msgBox.value.scrollHeight
  })
}

async function exportMd() {
  if (!chat.currentSessionId) return
  try {
    const blob = await exportMD({
      session_id: chat.currentSessionId,
      include_citations: true,
      include_history: false,
    })
    downloadBlob(blob, `testcases_${chat.currentSessionId.slice(-8)}.md`)
    ElMessage.success('MD 已导出')
  } catch (_) { /* */ }
}

function exportExcel() {
  try {
    exportCasesToExcel(allCases.value, `testcases_${chat.currentSessionId?.slice(-8) || 'all'}.xlsx`)
  } catch (e) { ElMessage.warning(e.message) }
}

watch(() => route.params.id, async (id) => {
  await chat.loadSession(id)
  scrollBottom()
}, { immediate: false })

// 流式输出时自动滚动到底部
watch(() => chat.messages.length, () => {
  if (chat.streaming) scrollBottom()
})

onMounted(async () => {
  await chat.loadSession(route.params.id)
  scrollBottom()
})
</script>

<style scoped>
.chat-dialog { flex: 1; display: flex; flex-direction: column; background: #fafbfc; min-width: 0; min-height: 0; }
.chat-header {
  height: 52px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0 20px;
  background: #fff;
  border-bottom: 1px solid var(--tg-border);
  flex-shrink: 0;
}
.title-text { font-weight: 600; }
.messages {
  flex: 1;
  overflow-y: auto;
  padding: 24px 32px;
}
.welcome {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
}
.welcome-card {
  max-width: 480px;
  text-align: center;
  padding: 32px;
}
.welcome-card h2 { margin: 0 0 8px; }
.suggestions { margin-top: 24px; display: flex; flex-direction: column; gap: 8px; }
.sug {
  padding: 12px 16px;
  background: #fff;
  border: 1px solid var(--tg-border);
  border-radius: 8px;
  cursor: pointer;
  text-align: left;
  transition: all 0.2s;
}
.sug:hover { border-color: var(--tg-primary); background: #ecf5ff; }
.composer {
  background: #fff;
  border-top: 1px solid var(--tg-border);
  padding: 12px 20px 16px;
  flex-shrink: 0;
}
.composer-tools { display: flex; gap: 12px; margin-bottom: 8px; align-items: center; }
.composer-input { display: flex; gap: 8px; align-items: flex-end; }
.composer-input .el-textarea { flex: 1; }

/* Loading dots animation */
.loading-bubble {
  display: flex;
  padding: 12px 0;
}
.loading-dots {
  display: flex;
  gap: 6px;
  padding: 10px 16px;
  background: #fff;
  border-radius: 12px;
  border: 1px solid var(--tg-border);
}
.loading-dots span {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--tg-primary);
  animation: dot-bounce 1.4s infinite ease-in-out both;
}
.loading-dots span:nth-child(1) { animation-delay: -0.32s; }
.loading-dots span:nth-child(2) { animation-delay: -0.16s; }
.loading-dots span:nth-child(3) { animation-delay: 0s; }

@keyframes dot-bounce {
  0%, 80%, 100% { transform: scale(0.4); opacity: 0.4; }
  40% { transform: scale(1); opacity: 1; }
}

</style>
