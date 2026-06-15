<template>
  <div class="citation-list">
    <div class="hdr" @click="dialogVisible = true">
      <el-icon><Document /></el-icon>
      <span>{{ headerLabel }}</span>
      <el-icon class="expand-btn"><ZoomIn /></el-icon>
    </div>

    <el-dialog
      v-model="dialogVisible"
      :title="dialogTitle"
      width="720px"
      top="8vh"
      :close-on-click-modal="true"
      destroy-on-close
    >
      <div class="dialog-body">
        <div v-for="c in citations" :key="c.chunk_id || c.file_path" class="item">
          <div class="item-hdr">
            <span class="src">
              <template v-if="c.source === 'code'">
                <el-icon><EditPen /></el-icon> {{ c.file_path }}
                <span v-if="c.symbol" class="symbol"> :{{ c.symbol }}</span>
                <span class="lang-tag">{{ c.language }}</span>
              </template>
              <template v-else>
                📄 {{ c.filename }}
              </template>
            </span>
            <span class="score">相似度 {{ (c.score * 100).toFixed(1) }}%</span>
          </div>
          <div v-if="c.source === 'code' && c.start_line" class="loc">
            行 {{ c.start_line }}-{{ c.end_line }} · {{ c.chunk_type }}
          </div>
          <div class="snippet">{{ c.text }}</div>
        </div>
        <el-empty v-if="!citations.length" description="无引用内容" :image-size="60" />
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { Document, ZoomIn, EditPen } from '@element-plus/icons-vue'

const props = defineProps({
  citations: { type: Array, default: () => [] },
})

const dialogVisible = ref(false)

const codeCount = computed(() => props.citations.filter(c => c.source === 'code').length)
const kbCount = computed(() => props.citations.length - codeCount.value)

const headerLabel = computed(() => {
  const total = props.citations.length
  if (!total) return '引用 0 个片段'
  if (codeCount.value > 0 && kbCount.value > 0) {
    return `引用了 ${kbCount.value} 个知识库片段 和 ${codeCount.value} 个代码片段`
  }
  if (codeCount.value > 0) {
    return `引用了 ${codeCount.value} 个代码片段`
  }
  return `引用了 ${kbCount.value} 个知识库片段`
})

const dialogTitle = computed(() => {
  if (codeCount.value > 0 && kbCount.value > 0) return '引用片段详情'
  if (codeCount.value > 0) return '引用代码片段'
  return '引用知识库片段'
})
</script>

<style scoped>
.citation-list { background: #fafafa; border: 1px solid var(--tg-border); border-radius: 6px; }
.hdr {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  font-size: 12px;
  color: var(--tg-text-secondary);
  cursor: pointer;
  user-select: none;
  transition: background 0.15s;
}
.hdr:hover { background: #f0f2f5; }
.expand-btn { margin-left: auto; font-size: 14px; color: var(--tg-primary); }
.dialog-body {
  max-height: 60vh;
  overflow-y: auto;
  padding-right: 4px;
}
.item { padding: 10px 0; border-top: 1px dashed var(--tg-border); }
.item:first-child { border-top: 0; }
.item-hdr { display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 6px; }
.src { color: var(--tg-primary); font-weight: 500; }
.score { color: var(--tg-success); }
.snippet { font-size: 13px; line-height: 1.6; color: var(--tg-text); white-space: pre-wrap; }
</style>
