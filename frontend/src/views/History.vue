<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2 class="page-title">历史会话</h2>
        <div class="page-subtitle">所有对话与生成的用例记录</div>
      </div>
      <el-button type="danger" :disabled="!sessions.length" @click="onClearAll">
        <el-icon><Delete /></el-icon> 清空全部
      </el-button>
    </div>
    <div class="card">
      <el-table :data="sessions" v-loading="loading" stripe>
        <el-table-column label="标题" min-width="300">
          <template #default="{ row }">
            <el-icon><ChatLineSquare /></el-icon>
            <span style="margin-left:6px;">{{ row.title || '（未命名）' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="case_count" label="用例数" width="100" />
        <el-table-column label="更新时间" width="180">
          <template #default="{ row }">{{ formatTime(row.updated_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="open(row.id)">打开</el-button>
            <el-popconfirm title="确认删除？" @confirm="onDelete(row.id)">
              <template #reference>
                <el-button link type="danger">删除</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="还没有会话，去开一个新对话吧" />
        </template>
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ChatLineSquare, Delete } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { listSessions, deleteSession, deleteAllSessions } from '@/api/chat'
import { useChatStore } from '@/stores/chat'
import { formatTime } from '@/utils/format'

const router = useRouter()
const chat = useChatStore()
const sessions = ref([])
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    const data = await listSessions({ page: 1, page_size: 50 })
    sessions.value = data.items || []
  } finally {
    loading.value = false
  }
}

function open(id) { router.push(`/chat/${id}`) }

async function onDelete(id) {
  try {
    await deleteSession(id)
    ElMessage.success('已删除')
    await load()
  } catch (_) { /* */ }
}

async function onClearAll() {
  try {
    await ElMessageBox.confirm('确认清空所有会话？此操作不可恢复。', '清空全部', {
      type: 'warning',
      confirmButtonText: '确认清空',
      cancelButtonText: '取消',
    })
    await deleteAllSessions()
    ElMessage.success('已清空全部会话')
    await load()
  } catch (err) {
    if (err !== 'cancel') ElMessage.error('清空失败')
  }
}

onMounted(load)
</script>
