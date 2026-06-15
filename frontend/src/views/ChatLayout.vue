<template>
  <div class="chat-layout">
    <div class="chat-body">
      <aside class="chat-sidebar">
        <div class="sidebar-header">
          <el-button type="primary" link @click="newChat">
            <el-icon><Plus /></el-icon><span>新对话</span>
          </el-button>
          <el-tooltip content="刷新会话列表">
            <el-button link @click="chat.loadSessions()"><el-icon><Refresh /></el-icon></el-button>
          </el-tooltip>
        </div>
        <div class="session-list">
          <div
            v-for="s in chat.sessions"
            :key="s.id"
            :class="['session-item', { active: chat.currentSessionId === s.id }]"
            @click="$router.push(`/chat/${s.id}`)"
          >
            <el-icon><ChatLineSquare /></el-icon>
            <div class="meta">
              <div class="title">{{ s.title || '新会话' }}</div>
              <div class="muted">{{ formatTime(s.updated_at) }} · {{ s.case_count }} 用例</div>
            </div>
            <el-dropdown trigger="click" @command="(c) => onCmd(c, s)">
              <el-icon class="more" @click.stop><MoreFilled /></el-icon>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="rename">重命名</el-dropdown-item>
                  <el-dropdown-item command="delete" divided>删除</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
          <el-empty v-if="!chat.sessions.length" description="还没有对话" :image-size="60" />
        </div>
      </aside>
      <main class="chat-main">
        <router-view />
      </main>
    </div>
  </div>
</template>

<script setup>
import { onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Plus, Refresh, ChatLineSquare, MoreFilled } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useChatStore } from '@/stores/chat'
import { formatTime } from '@/utils/format'

const chat = useChatStore()
const route = useRoute()
const router = useRouter()

async function newChat() {
  await router.push('/chat/new')
}

async function onCmd(cmd, s) {
  if (cmd === 'delete') {
    try {
      await ElMessageBox.confirm('确认删除此会话？', '提示', { type: 'warning' })
      await chat.removeSession(s.id)
      ElMessage.success('已删除')
      if (route.params.id === s.id) await router.push('/chat/new')
    } catch (_) { /* cancel */ }
  } else if (cmd === 'rename') {
    try {
      const { value } = await ElMessageBox.prompt('新标题', '重命名', { inputValue: s.title || '' })
      if (value?.trim()) {
        await chat.rename(s.id, value.trim())
        ElMessage.success('已重命名')
      }
    } catch (_) { /* cancel */ }
  }
}

onMounted(() => chat.loadSessions())
</script>

<style scoped>
.chat-layout { height: 100%; display: flex; flex-direction: column; }
.chat-body { flex: 1; display: flex; overflow: hidden; }
.chat-sidebar {
  width: 280px;
  background: #fff;
  border-right: 1px solid var(--tg-border);
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
}
.sidebar-header {
  padding: 12px 16px;
  border-bottom: 1px solid var(--tg-border);
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.session-list { flex: 1; overflow-y: auto; padding: 8px; }
.session-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 6px;
  cursor: pointer;
  margin-bottom: 4px;
  position: relative;
}
.session-item:hover { background: #f5f7fa; }
.session-item.active { background: #ecf5ff; }
.session-item .meta { flex: 1; min-width: 0; }
.session-item .title {
  font-size: 14px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.session-item .muted { font-size: 11px; }
.session-item .more { color: #c0c4cc; opacity: 0; }
.session-item:hover .more { opacity: 1; }
.chat-main { flex: 1; overflow: hidden; display: flex; flex-direction: column; }
</style>
