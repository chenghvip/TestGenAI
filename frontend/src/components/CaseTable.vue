<template>
  <div class="case-table-wrap">
    <!-- 工具栏 -->
    <div class="toolbar">
      <span class="toolbar-title">测试用例（{{ cases.length }}）</span>
      <el-button size="small" type="primary" @click="exportAll" :disabled="!cases.length">
        <el-icon><Download /></el-icon><span>导出全部</span>
      </el-button>
    </div>

    <el-table
      :data="paginatedCases"
      border
      size="small"
      class="case-table"
      :max-height="420"
      :cell-style="{ padding: '4px 6px' }"
    >
      <el-table-column type="index" label="#" width="44" />
      <el-table-column prop="module" label="模块" width="90" show-overflow-tooltip />
      <el-table-column prop="title" label="标题" min-width="140" show-overflow-tooltip />
      <el-table-column prop="priority" label="优先级" width="74">
        <template #default="{ row }">
          <el-tag :type="prioType(row.priority)" size="small" effect="plain">{{ row.priority }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="type" label="类型" width="72" />
      <el-table-column prop="steps" label="步骤" min-width="200">
        <template #default="{ row }">
          <span class="steps-inline">{{ joinSteps(row.steps) }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="expected" label="预期" min-width="140" show-overflow-tooltip>
        <template #default="{ row }">
          <span class="cell-ellipsis">{{ row.expected }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="100" fixed="right">
        <template #default="{ row }">
          <div class="action-btns">
            <el-button link type="primary" size="small" @click="exportSingle(row)">
              导出
            </el-button>
            <el-button link type="danger" size="small" @click="handleDelete(row)">
              删除
            </el-button>
          </div>
        </template>
      </el-table-column>
    </el-table>

    <!-- 分页 -->
    <div class="pagination-wrap" v-if="cases.length > pageSize">
      <el-pagination
        v-model:current-page="pageNum"
        v-model:page-size="pageSize"
        :page-sizes="[5, 10, 20, 50]"
        :total="cases.length"
        layout="sizes, prev, pager, next"
        small
        background
      />
    </div>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { Download } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { exportCasesToExcel } from '@/utils/export'

const props = defineProps({ cases: { type: Array, default: () => [] } })
const emit = defineEmits(['delete'])

const pageNum = ref(1)
const pageSize = ref(10)

const paginatedCases = computed(() => {
  const start = (pageNum.value - 1) * pageSize.value
  return props.cases.slice(start, start + pageSize.value)
})

function prioType(p) {
  return { P0: 'danger', P1: 'warning', P2: '', P3: 'info' }[p] || ''
}
function joinSteps(steps) {
  return Array.isArray(steps) ? steps.join(' → ') : (steps || '')
}

function exportSingle(row) {
  if (!row) return
  exportCasesToExcel([row], `testcase_${row.id || 'single'}.xlsx`)
  ElMessage.success('已导出')
}

function handleDelete(row) {
  if (!row) return
  ElMessageBox.confirm('确认删除该测试用例？', '提示', {
    type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消',
  }).then(() => {
    emit('delete', row)
  }).catch(() => {})
}

function exportAll() {
  if (!props.cases.length) return
  exportCasesToExcel(props.cases, `testcases_all.xlsx`)
  ElMessage.success(`已导出 ${props.cases.length} 个用例`)
}
</script>

<style scoped>
.case-table-wrap { border-radius: 6px; overflow: hidden; }
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 0 10px;
}
.toolbar-title { font-size: 14px; font-weight: 600; color: var(--tg-text); }
.case-table { border-radius: 6px; overflow: hidden; }
.steps-inline {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-size: 12px;
  line-height: 1.4;
  word-break: break-all;
}
.cell-ellipsis {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
}
.pagination-wrap {
  display: flex;
  justify-content: flex-end;
  padding: 12px 0 4px;
}
.action-btns {
  display: flex;
  gap: 2px;
  white-space: nowrap;
}
.action-btns .el-button { padding: 0 4px; }
</style>
