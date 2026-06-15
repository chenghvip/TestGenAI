<template>
  <div class="kb-page">
    <div class="kb-header">
      <div>
        <h2 class="page-title">知识库管理</h2>
        <div class="page-subtitle">管理多个知识库；为不同业务/产品分别沉淀文档与切片策略</div>
      </div>
    </div>

    <div class="kb-layout">
      <!-- 左侧：KB 列表 -->
      <aside class="kb-sidebar card">
        <div class="kb-side-header">
          <span class="kb-side-title">知识库</span>
          <el-button type="primary" link @click="openCreateKB">
            <el-icon><Plus /></el-icon><span>新建</span>
          </el-button>
        </div>
        <div class="kb-list" v-loading="kb.kbsLoading">
          <div
            v-for="k in kb.kbs"
            :key="k.kb_id"
            :class="['kb-item', { active: kb.currentKbId === k.kb_id }]"
            @click="kb.selectKB(k.kb_id)"
          >
            <div class="kb-item-main">
              <el-icon><Files /></el-icon>
              <div class="kb-meta">
                <div class="kb-name" :title="k.name">{{ k.name }}</div>
                <div class="kb-stats muted">
                  {{ k.doc_count || 0 }} 文档 · {{ k.chunk_count || 0 }} 分块
                </div>
              </div>
            </div>
            <el-dropdown
              v-if="k.kb_id !== 'kb_default'"
              trigger="click"
              @command="(c) => onKBCmd(c, k)"
              @click.stop
            >
              <el-icon class="more" @click.stop><MoreFilled /></el-icon>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="rename">重命名</el-dropdown-item>
                  <el-dropdown-item command="delete" divided>删除</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
            <el-tag v-else size="small" type="info" class="default-tag">默认</el-tag>
          </div>
          <el-empty v-if="!kb.kbs.length && !kb.kbsLoading" description="还没有知识库" :image-size="60" />
        </div>
      </aside>

      <!-- 右侧：选中 KB 的文档列表 -->
      <main class="kb-main">
        <div v-if="!kb.currentKb" class="empty-hint card">
          <el-empty description="从左侧选择一个知识库查看文档" :image-size="100" />
        </div>
        <template v-else>
          <div class="kb-main-header">
            <div>
              <h3 class="kb-main-title">{{ kb.currentKb.name }}</h3>
              <div class="muted">
                {{ kb.currentKb.description || '暂无描述' }}
              </div>
            </div>
            <el-button type="primary" @click="uploaderVisible = true">
              <el-icon><Upload /></el-icon><span>上传文档</span>
            </el-button>
          </div>

          <!-- 过滤器 -->
          <div class="card filters mt-12">
            <el-select
              v-model="kb.filters.status"
              placeholder="状态"
              clearable
              @change="kb.fetchList()"
              style="width:140px"
            >
              <el-option label="处理中" value="processing" />
              <el-option label="就绪" value="ready" />
              <el-option label="失败" value="failed" />
            </el-select>
            <el-input
              v-model="kb.filters.keyword"
              placeholder="按文件名搜索"
              clearable
              @keyup.enter="kb.fetchList()"
              style="width:240px"
            />
            <el-button @click="kb.fetchList()">搜索</el-button>
          </div>

          <!-- 列表 -->
          <div class="card mt-12">
            <el-table :data="kb.docs" v-loading="kb.loading" stripe>
              <el-table-column label="文档名" min-width="240">
                <template #default="{ row }">
                  <el-icon style="vertical-align: middle;"><Document /></el-icon>
                  <span style="margin-left:6px;">{{ row.filename }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="file_type" label="类型" width="80" />
              <el-table-column label="大小" width="100">
                <template #default="{ row }">{{ formatBytes(row.file_size) }}</template>
              </el-table-column>
              <el-table-column prop="chunk_count" label="分块" width="80" />
              <el-table-column label="切片参数" width="140">
                <template #default="{ row }">
                  <span class="muted" v-if="!row.chunk_size && !row.chunk_overlap">默认</span>
                  <span v-else>{{ row.chunk_size || '-' }} / {{ row.chunk_overlap || '-' }}</span>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="100">
                <template #default="{ row }">
                  <el-tag :type="statusType(row.status)" size="small">
                    <el-icon v-if="row.status==='processing'" class="rotating"><Loading /></el-icon>
                    {{ statusLabel(row.status) }}
                  </el-tag>
                  <el-tooltip v-if="row.status==='failed' && row.error_message" :content="row.error_message">
                    <el-icon style="margin-left:4px;color:#f56c6c;"><Warning /></el-icon>
                  </el-tooltip>
                </template>
              </el-table-column>
              <el-table-column label="上传时间" width="160">
                <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
              </el-table-column>
              <el-table-column label="操作" width="260" fixed="right">
                <template #default="{ row }">
                  <el-button link type="primary" @click="openDetail(row.doc_id)">详情</el-button>
                  <el-button link type="primary" @click="openSearch(row)">试检索</el-button>
                  <el-popconfirm
                    v-if="row.status==='failed'"
                    title="确认重试该文档？(将使用原文件重新入库)"
                    @confirm="onRetry(row.doc_id)"
                  >
                    <template #reference>
                      <el-button link type="warning">重试</el-button>
                    </template>
                  </el-popconfirm>
                  <el-popconfirm title="确认删除？" @confirm="onDelete(row.doc_id)">
                    <template #reference>
                      <el-button link type="danger">删除</el-button>
                    </template>
                  </el-popconfirm>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-if="!kb.docs.length && !kb.loading" description="该知识库下还没有文档" :image-size="80" />
          </div>
        </template>
      </main>
    </div>

    <!-- 上传对话框 -->
    <el-dialog v-model="uploaderVisible" title="上传文档" width="560px" :close-on-click-modal="false">
      <KnowledgeUploader
        @uploaded="onUploaded"
        @cancel="uploaderVisible = false"
      />
    </el-dialog>

    <!-- 新建 KB 对话框 -->
    <el-dialog v-model="createVisible" title="新建知识库" width="480px">
      <el-form :model="createForm" label-width="80px">
        <el-form-item label="名称" required>
          <el-input v-model="createForm.name" placeholder="如：产品PRD、技术规范" maxlength="100" show-word-limit />
        </el-form-item>
        <el-form-item label="描述">
          <el-input
            v-model="createForm.description"
            type="textarea"
            :rows="3"
            placeholder="可选，描述该知识库的用途"
            maxlength="500"
            show-word-limit
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="onCreateKB">创建</el-button>
      </template>
    </el-dialog>

    <!-- 重命名 KB 对话框 -->
    <el-dialog v-model="renameVisible" title="重命名知识库" width="480px">
      <el-form label-width="80px">
        <el-form-item label="新名称" required>
          <el-input v-model="renameForm.name" maxlength="100" show-word-limit />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="renameForm.description" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="renameVisible = false">取消</el-button>
        <el-button type="primary" @click="onRenameKB">保存</el-button>
      </template>
    </el-dialog>

    <!-- 详情对话框 -->
    <el-dialog v-model="detailVisible" title="文档详情" width="720px">
      <div v-if="detail" class="detail">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="文档ID">{{ detail.doc_id }}</el-descriptions-item>
          <el-descriptions-item label="所属知识库">{{ detail.kb_id }}</el-descriptions-item>
          <el-descriptions-item label="文件名">{{ detail.filename }}</el-descriptions-item>
          <el-descriptions-item label="类型">{{ detail.file_type }}</el-descriptions-item>
          <el-descriptions-item label="大小">{{ formatBytes(detail.file_size) }}</el-descriptions-item>
          <el-descriptions-item label="分块数">{{ detail.chunk_count }}</el-descriptions-item>
          <el-descriptions-item label="切片参数">
            {{ detail.chunk_size || '默认' }} / {{ detail.chunk_overlap || '默认' }}
          </el-descriptions-item>
          <el-descriptions-item label="状态">{{ statusLabel(detail.status) }}</el-descriptions-item>
          <el-descriptions-item label="上传时间" :span="2">{{ formatTime(detail.created_at) }}</el-descriptions-item>
        </el-descriptions>
        <h4>原文预览（前 500 字）</h4>
        <div class="text-preview">{{ detail.text_preview }}</div>
        <h4 v-if="detail.chunks_preview?.length">分块预览</h4>
        <div v-for="c in detail.chunks_preview" :key="c.chunk_idx" class="chunk">
          <div class="chunk-hdr">#{{ c.chunk_idx }}</div>
          <div class="chunk-body">{{ c.text }}</div>
        </div>
      </div>
    </el-dialog>

    <!-- 试检索对话框 -->
    <el-dialog v-model="searchVisible" :title="`试检索 — ${searchDoc?.filename || ''}`" width="720px">
      <el-input v-model="searchQuery" placeholder="输入查询语句" @keyup.enter="doSearch" />
      <el-button type="primary" @click="doSearch" :loading="searching" style="margin-top:8px">检索</el-button>
      <div v-if="searchResults" class="search-results">
        <div v-for="m in searchResults" :key="m.chunk_id" class="result">
          <div class="hdr">
            <span>#{{ m.chunk_idx }}</span>
            <span class="score">score {{ (m.score * 100).toFixed(1) }}%</span>
          </div>
          <div class="text">{{ m.text }}</div>
        </div>
        <el-empty v-if="!searchResults.length" description="无匹配结果" />
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import {
  Plus,
  Files,
  MoreFilled,
  Upload,
  Document,
  Loading,
  Warning,
} from '@element-plus/icons-vue'
import KnowledgeUploader from '@/components/KnowledgeUploader.vue'
import { useKbStore } from '@/stores/kb'
import { getDoc } from '@/api/knowledge'
import { formatBytes, formatTime, statusType, statusLabel } from '@/utils/format'
import { ElMessage, ElMessageBox } from 'element-plus'

const kb = useKbStore()
const uploaderVisible = ref(false)
const detailVisible = ref(false)
const detail = ref(null)
const searchVisible = ref(false)
const searchDoc = ref(null)
const searchQuery = ref('')
const searchResults = ref(null)
const searching = ref(false)

// KB 管理对话框
const createVisible = ref(false)
const createForm = ref({ name: '', description: '' })
const creating = ref(false)
const renameVisible = ref(false)
const renameForm = ref({ id: '', name: '', description: '' })

onMounted(async () => {
  await kb.fetchKBs()
  // 默认选中第一个 KB
  if (kb.kbs.length && !kb.currentKbId) {
    kb.selectKB(kb.kbs[0].kb_id)
  }
})

// 上传成功回调
async function onUploaded(resp) {
  uploaderVisible.value = false
  ElMessage.success(`上传成功：${resp.filename}`)
  // 轮询状态
  kb.pollStatus(resp.doc_id, (d) => {
    const idx = kb.docs.findIndex((x) => x.doc_id === d.doc_id)
    if (idx >= 0) {
      kb.docs[idx].status = d.status
      kb.docs[idx].chunk_count = d.chunk_count
    }
  }).then((d) => {
    if (d.status === 'ready') {
      ElMessage.success(`入库完成：${d.chunk_count} chunks`)
    } else {
      ElMessage.warning(`入库失败：${d.error_message || 'unknown'}`)
    }
    kb.fetchList()
    // 刷新 KB 计数
    kb.fetchKBs()
  }).catch((e) => ElMessage.error(e.message))
}

async function openDetail(docId) {
  try {
    detail.value = await getDoc(docId)
    detailVisible.value = true
  } catch (e) { /* toast handled by axios */ }
}

async function onDelete(docId) {
  try {
    await kb.removeDoc(docId)
    ElMessage.success('已删除')
  } catch (_) { /* */ }
}

async function onRetry(docId) {
  const msg = ElMessage({ message: '重试中...', type: 'info', duration: 0 })
  try {
    await kb.retryDoc(docId)
    // 轮询直到 ready/failed
    const final = await kb.pollStatus(
      docId,
      (data) => {
        // 同步列表里该行的状态
        const i = kb.docs.findIndex((d) => d.doc_id === docId)
        if (i >= 0) kb.docs[i] = { ...kb.docs[i], ...data }
      },
      180000,
    )
    msg.close()
    if (final.status === 'ready') {
      ElMessage.success(`重试成功，已生成 ${final.chunk_count} 个分块`)
      // 同步刷新当前 KB 详情
      if (currentKbId.value) await kb.fetchList(1, 50)
    } else {
      ElMessage.error(`重试仍失败：${final.error_message || '未知错误'}`)
    }
  } catch (e) {
    msg.close()
    // axios 拦截器已 toast
  }
}

function openSearch(row) {
  searchDoc.value = row
  searchQuery.value = ''
  searchResults.value = null
  searchVisible.value = true
}

async function doSearch() {
  if (!searchQuery.value.trim()) return
  searching.value = true
  try {
    const r = await kb.searchKB(searchQuery.value, 5, searchDoc.value.doc_id)
    searchResults.value = r.matches || []
  } finally {
    searching.value = false
  }
}

// ===== KB 管理 =====

function openCreateKB() {
  createForm.value = { name: '', description: '' }
  createVisible.value = true
}

async function onCreateKB() {
  if (!createForm.value.name.trim()) {
    ElMessage.warning('请输入名称')
    return
  }
  creating.value = true
  try {
    const newKB = await kb.createKB({
      name: createForm.value.name.trim(),
      description: createForm.value.description.trim() || null,
    })
    ElMessage.success(`已创建：${newKB.name}`)
    createVisible.value = false
    kb.selectKB(newKB.kb_id)
  } catch (_) { /* */ }
  finally {
    creating.value = false
  }
}

async function onKBCmd(cmd, k) {
  if (cmd === 'rename') {
    renameForm.value = { id: k.kb_id, name: k.name, description: k.description || '' }
    renameVisible.value = true
  } else if (cmd === 'delete') {
    try {
      await ElMessageBox.confirm(
        `确认删除知识库「${k.name}」？${k.doc_count ? '该知识库下有 ' + k.doc_count + ' 个文档，将被一起删除（需 force）。' : ''}`,
        '危险操作',
        { type: 'warning' },
      )
    } catch (_) { return }
    // 先看是否有文档
    if (k.doc_count > 0) {
      try {
        await ElMessageBox.confirm(
          `知识库「${k.name}」包含 ${k.doc_count} 个文档，是否级联删除？`,
          '级联删除',
          { type: 'error', confirmButtonText: '级联删除' },
        )
      } catch (_) { return }
    }
    try {
      const r = await kb.removeKB(k.kb_id, k.doc_count > 0)
      ElMessage.success(`已删除（移除 ${r.docs_removed} 个文档）`)
    } catch (_) { /* */ }
  }
}

async function onRenameKB() {
  if (!renameForm.value.name.trim()) {
    ElMessage.warning('名称不能为空')
    return
  }
  try {
    await kb.updateKB(renameForm.value.id, {
      name: renameForm.value.name.trim(),
      description: renameForm.value.description.trim() || null,
    })
    ElMessage.success('已保存')
    renameVisible.value = false
  } catch (_) { /* */ }
}
</script>

<style scoped>
.kb-page { display: flex; flex-direction: column; height: 100%; }
.kb-header { display: flex; justify-content: space-between; align-items: flex-end; }
.kb-layout {
  display: flex;
  gap: 12px;
  flex: 1;
  margin-top: 12px;
  min-height: 0;
}
.kb-sidebar {
  width: 280px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  padding: 0;
  overflow: hidden;
}
.kb-side-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 14px;
  border-bottom: 1px solid var(--tg-border);
}
.kb-side-title { font-weight: 600; font-size: 14px; }
.kb-list { flex: 1; overflow-y: auto; padding: 8px; }
.kb-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 12px;
  border-radius: 6px;
  cursor: pointer;
  margin-bottom: 4px;
  transition: background 0.15s;
}
.kb-item:hover { background: #f5f7fa; }
.kb-item.active { background: #ecf5ff; color: #409eff; }
.kb-item-main { display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; }
.kb-meta { min-width: 0; flex: 1; }
.kb-name { font-size: 14px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kb-stats { font-size: 11px; margin-top: 2px; }
.more { color: #c0c4cc; padding: 2px; }
.more:hover { color: #409eff; }
.default-tag { flex-shrink: 0; }

.kb-main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.empty-hint { display: flex; align-items: center; justify-content: center; flex: 1; }
.kb-main-header {
  display: flex; justify-content: space-between; align-items: flex-end;
  padding: 4px 4px 12px;
}
.kb-main-title { margin: 0 0 4px; font-size: 18px; font-weight: 600; }
.filters { display: flex; gap: 12px; align-items: center; }
.mt-12 { margin-top: 12px; }

.detail h4 { margin: 16px 0 8px; font-size: 14px; }
.text-preview {
  background: #fafafa; padding: 12px; border-radius: 6px;
  white-space: pre-wrap; max-height: 200px; overflow: auto;
  font-size: 12px; line-height: 1.6;
}
.chunk { border: 1px solid var(--tg-border); border-radius: 6px; margin-top: 8px; }
.chunk-hdr { padding: 4px 10px; background: #fafafa; font-size: 12px; color: var(--tg-text-secondary); border-bottom: 1px solid var(--tg-border); }
.chunk-body { padding: 8px 10px; font-size: 13px; line-height: 1.6; }
.search-results { margin-top: 16px; max-height: 50vh; overflow: auto; }
.result { padding: 10px; border: 1px solid var(--tg-border); border-radius: 6px; margin-bottom: 8px; }
.result .hdr { display: flex; justify-content: space-between; font-size: 12px; color: var(--tg-text-secondary); margin-bottom: 4px; }
.result .score { color: var(--tg-success); }
.result .text { font-size: 13px; line-height: 1.6; white-space: pre-wrap; }
.rotating { animation: rot 1s linear infinite; }
@keyframes rot { to { transform: rotate(360deg); } }
</style>
