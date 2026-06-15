<template>
  <div :class="['bubble', `bubble-${msg.role}`]">
    <div class="avatar">
      <el-icon v-if="msg.role === 'user'" :size="18"><User /></el-icon>
      <el-icon v-else :size="18"><MagicStick /></el-icon>
    </div>
    <div class="content">
      <div class="role-label">
        {{ msg.role === 'user' ? '我' : 'AI 助手' }}
        <span class="time">{{ formatTime(msg.created_at) }}</span>
      </div>

      <!-- 文本 -->
      <div v-if="msg.content" class="text markdown-body" v-html="renderedContent"></div>

      <!-- 引用 → 弹窗 -->
      <CitationList v-if="hasCitations" :citations="citations" class="mt-8" />

      <!-- 用例 → 弹窗触发 -->
      <div v-if="hasCases" class="case-trigger mt-8" @click="caseDialogVisible = true">
        <el-icon><List /></el-icon>
        <span>共生成 <strong>{{ cases.length }}</strong> 个测试用例</span>
        <el-icon class="view-icon"><ZoomIn /></el-icon>
      </div>

      <el-dialog
        v-model="caseDialogVisible"
        title="测试用例详情"
        width="960px"
        top="4vh"
        :close-on-click-modal="true"
        destroy-on-close
      >
        <CaseTable :cases="cases" @delete="handleDeleteCase" />
      </el-dialog>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { User, MagicStick, List, ZoomIn } from '@element-plus/icons-vue'
import CaseTable from './CaseTable.vue'
import CitationList from './CitationList.vue'
import { renderMarkdown } from '@/utils/markdown'
import { formatTime } from '@/utils/format'

const props = defineProps({
  msg: { type: Object, required: true },
})

const renderedContent = computed(() => renderMarkdown(props.msg.content || ''))
const hasCitations = computed(() => Array.isArray(props.msg.citations) && props.msg.citations.length > 0)
const citations = computed(() => props.msg.citations || [])
const hasCases = computed(() => Array.isArray(props.msg.test_cases) && props.msg.test_cases.length > 0)
const cases = computed(() => props.msg.test_cases || [])

const caseDialogVisible = ref(false)

function handleDeleteCase(row) {
  if (!Array.isArray(props.msg.test_cases)) return
  const idx = props.msg.test_cases.indexOf(row)
  if (idx !== -1) {
    props.msg.test_cases.splice(idx, 1)
  }
}
</script>

<style scoped>
.bubble { display: flex; gap: 12px; margin-bottom: 20px; }
.bubble-user { flex-direction: row-reverse; }
.bubble-user .content { background: #ecf5ff; }
.bubble-assistant .content { background: #fff; border: 1px solid var(--tg-border); }
.avatar {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  background: linear-gradient(135deg, #409eff, #67c23a);
  flex-shrink: 0;
}
.bubble-user .avatar { background: linear-gradient(135deg, #909399, #606266); }
.content {
  max-width: 80%;
  padding: 12px 16px;
  border-radius: 10px;
  word-break: break-word;
}
.role-label {
  font-size: 12px;
  color: var(--tg-text-secondary);
  margin-bottom: 4px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.time { font-size: 11px; color: #c0c4cc; }
.text { font-size: 14px; line-height: 1.6; }
.mt-8 { margin-top: 8px; }

/* 测试用例触发条 */
.case-trigger {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  font-size: 13px;
  color: var(--tg-primary);
  background: #ecf5ff;
  border: 1px solid #d9ecff;
  border-radius: 6px;
  cursor: pointer;
  user-select: none;
  transition: background 0.15s;
}
.case-trigger:hover { background: #d9ecff; }
.case-trigger strong { font-weight: 700; }
.view-icon { margin-left: auto; font-size: 14px; }
</style>
