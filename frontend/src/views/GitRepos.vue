<template>
  <div class="git-page">
    <div class="git-header">
      <div>
        <h2 class="page-title">代码仓库管理</h2>
        <div class="page-subtitle">配置 Git 仓库，自动拉取代码变更，构建代码知识库</div>
      </div>
      <el-button type="primary" @click="openCreate">
        <el-icon><Plus /></el-icon><span>添加仓库</span>
      </el-button>
    </div>

    <div class="git-layout">
      <!-- 左侧：仓库列表 -->
      <aside class="git-sidebar card">
        <div class="git-side-header">
          <span class="git-side-title">仓库列表</span>
          <el-tooltip content="刷新列表">
            <el-button link @click="loadRepos"><el-icon><Refresh /></el-icon></el-button>
          </el-tooltip>
        </div>
        <div class="git-list" v-loading="loading">
          <div
            v-for="r in repos"
            :key="r.id"
            :class="['git-item', { active: currentId === r.id }]"
            @click="selectRepo(r)"
          >
            <div class="git-item-main">
              <el-icon><Folder /></el-icon>
              <div class="git-meta">
                <div class="git-name" :title="r.name">{{ r.name }}</div>
                <div class="git-stats muted">
                  {{ r.branch }} · {{ r.last_commit ? r.last_commit.slice(0, 7) : '未拉取' }}
                </div>
              </div>
            </div>
            <el-dropdown trigger="click" @command="(c) => onCmd(c, r)">
              <el-icon class="more" @click.stop><MoreFilled /></el-icon>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="edit">编辑</el-dropdown-item>
                  <el-dropdown-item command="delete" divided>删除</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
          <el-empty v-if="!repos.length && !loading" description="还没有仓库" :image-size="60" />
        </div>
      </aside>

      <!-- 右侧：详情操作区 -->
      <main class="git-main">
        <!-- 未选中 -->
        <div v-if="!currentRepo" class="empty-hint card">
          <el-empty description="从左侧选择一个仓库，或添加一个新仓库" :image-size="100" />
        </div>

        <!-- 已选中 -->
        <template v-else>
          <!-- 基本信息 -->
          <div class="git-detail card">
            <div class="git-detail-header">
              <div>
                <h3 class="git-detail-title">{{ currentRepo.name }}</h3>
                <div class="muted git-url">{{ currentRepo.url }}</div>
              </div>
              <div class="git-detail-actions">
                <el-tag size="small" type="info">{{ currentRepo.branch }}</el-tag>
                <el-tag v-if="currentRepo.last_commit" size="small" type="success" style="margin-left:6px">
                  {{ currentRepo.last_commit.slice(0, 7) }}
                </el-tag>
              </div>
            </div>

            <!-- 操作按钮 -->
            <div class="git-actions">
              <el-button type="primary" @click="onClone" :loading="actionLoading.clone">
                <el-icon><Download /></el-icon>
                {{ currentRepo.local_path ? '重新克隆' : '克隆' }}
              </el-button>
              <el-button @click="onPull" :loading="actionLoading.pull" :disabled="!currentRepo.local_path">
                <el-icon><Refresh /></el-icon>拉取更新
              </el-button>
              <el-button @click="onIndex" :loading="actionLoading.index" :disabled="!currentRepo.local_path">
                <el-icon><Collection /></el-icon>构建索引
              </el-button>
              <el-button @click="onDiff" :disabled="!currentRepo.local_path">
                <el-icon><Document /></el-icon>查看变更
              </el-button>
            </div>

            <!-- 拉取结果 -->
            <div v-if="pullResult" class="pull-result">
              <el-alert
                :title="pullResult.changed ? `发现 ${pullResult.diff.total_files} 个文件变更` : '已是最新代码'"
                :type="pullResult.changed ? 'warning' : 'success'"
                :closable="true"
                show-icon
                @close="pullResult = null"
              >
                <template #default>
                  <div v-if="pullResult.changed" class="pull-stats">
                    <span>前端: {{ pullResult.diff.frontend_files }} 文件</span>
                    <span>后端: {{ pullResult.diff.backend_files }} 文件</span>
                    <span>类型: {{ pullResult.diff.change_type }}</span>
                  </div>
                </template>
              </el-alert>
            </div>

            <!-- 索引状态 -->
            <div v-if="indexStats" class="index-result">
              <el-alert
                title="索引构建完成"
                type="success"
                :closable="true"
                show-icon
                @close="indexStats = null"
              >
                <template #default>
                  <div class="pull-stats">
                    <span>文件: {{ indexStats.files }}</span>
                    <span>分块: {{ indexStats.chunks }}</span>
                    <span>嵌入: {{ indexStats.embedded }}</span>
                  </div>
                </template>
              </el-alert>
            </div>
          </div>

          <!-- Diff 展示 -->
          <div v-if="diffData" class="git-diff card">
            <div class="diff-header">
              <h3>代码变更 ({{ diffData.from_commit.slice(0, 7) }} → {{ diffData.to_commit.slice(0, 7) }})</h3>
              <el-tag size="small" type="warning">{{ diffData.change_type }}</el-tag>
            </div>

            <el-tabs v-model="diffTab">
              <el-tab-pane label="全部变更" name="all" v-if="diffData.all_files && diffData.all_files.length">
                <div class="diff-file" v-for="f in diffData.all_files" :key="f.path">
                  <div class="diff-file-header">
                    <el-tag size="small" :type="changeTypeColor(f.change_type)">{{ f.change_type }}</el-tag>
                    <span class="diff-path">{{ f.path }}</span>
                  </div>
                  <pre class="diff-code">{{ f.diff_text }}</pre>
                </div>
              </el-tab-pane>
              <el-tab-pane label="前端变更" name="frontend" v-if="diffData.frontend_files.length">
                <div class="diff-file" v-for="f in diffData.frontend_files" :key="f.path">
                  <div class="diff-file-header">
                    <el-tag size="small" :type="changeTypeColor(f.change_type)">{{ f.change_type }}</el-tag>
                    <span class="diff-path">{{ f.path }}</span>
                  </div>
                  <pre class="diff-code">{{ f.diff_text }}</pre>
                </div>
              </el-tab-pane>
              <el-tab-pane label="后端变更" name="backend" v-if="diffData.backend_files.length">
                <div class="diff-file" v-for="f in diffData.backend_files" :key="f.path">
                  <div class="diff-file-header">
                    <el-tag size="small" :type="changeTypeColor(f.change_type)">{{ f.change_type }}</el-tag>
                    <span class="diff-path">{{ f.path }}</span>
                  </div>
                  <pre class="diff-code">{{ f.diff_text }}</pre>
                </div>
              </el-tab-pane>
            </el-tabs>

            <el-empty v-if="!diffData.all_files || !diffData.all_files.length" description="暂无变更" :image-size="60" />
          </div>
        </template>
      </main>
    </div>

    <!-- 添加/编辑对话框 -->
    <el-dialog v-model="dialogVisible" :title="editingRepo ? '编辑仓库' : '添加仓库'" width="560px">
      <el-form :model="form" label-width="80px" :rules="formRules" ref="formRef">
        <el-form-item label="名称" prop="name">
          <el-input v-model="form.name" placeholder="如：backend、frontend" />
        </el-form-item>
        <el-form-item label="Git URL" prop="url">
          <el-input v-model="form.url" placeholder="https://github.com/user/repo.git" />
        </el-form-item>
        <el-form-item label="分支" prop="branch">
          <el-input v-model="form.branch" placeholder="main" />
        </el-form-item>
        <el-form-item label="用户名" prop="username">
          <el-input v-model="form.username" placeholder="可选，私有仓库需要" />
        </el-form-item>
        <el-form-item label="密码/Token" prop="password">
          <el-input v-model="form.password" type="password" placeholder="可选，私有仓库需要" show-password />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submitForm" :loading="submitting">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted, reactive } from 'vue'
import { Plus, Refresh, Folder, MoreFilled, Download, Collection, Document } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import * as gitApi from '@/api/git'
import { useChatStore } from '@/stores/chat'

const repos = ref([])
const currentId = ref(null)
const currentRepo = ref(null)
const loading = ref(false)
const dialogVisible = ref(false)
const editingRepo = ref(null)
const submitting = ref(false)
const formRef = ref(null)
const pullResult = ref(null)
const indexStats = ref(null)
const diffData = ref(null)
const diffTab = ref('frontend')
const lastPullCommit = ref('')  // 拉取后保存旧 commit hash，供查看变更使用

const actionLoading = reactive({ clone: false, pull: false, index: false })

const chatStore = useChatStore()
const form = reactive({ name: '', url: '', branch: 'main', username: '', password: '' })
const formRules = {
  name: [{ required: true, message: '请输入名称', trigger: 'blur' }],
  url: [{ required: true, message: '请输入 Git URL', trigger: 'blur' }],
}

async function loadRepos() {
  loading.value = true
  try {
    const data = await gitApi.listRepos()
    repos.value = data.items || []
  } finally {
    loading.value = false
  }
}

function selectRepo(r) {
  currentId.value = r.id
  currentRepo.value = r
  pullResult.value = null
  indexStats.value = null
  diffData.value = null
  lastPullCommit.value = ''
}

function openCreate() {
  editingRepo.value = null
  Object.assign(form, { name: '', url: '', branch: 'main', username: '', password: '' })
  dialogVisible.value = true
}

function onCmd(cmd, r) {
  if (cmd === 'delete') {
    ElMessageBox.confirm(`确认删除仓库「${r.name}」？本地克隆和索引也会被清除。`, '删除仓库', { type: 'warning' })
      .then(async () => {
        await gitApi.deleteRepo(r.id)
        ElMessage.success('已删除')
        await loadRepos()
        if (currentId.value === r.id) { currentId.value = null; currentRepo.value = null }
      }).catch(() => {})
  } else if (cmd === 'edit') {
    editingRepo.value = r
    Object.assign(form, { name: r.name, url: r.url, branch: r.branch, username: r.username || '', password: r.password || '' })
    dialogVisible.value = true
  }
}

async function submitForm() {
  try { await formRef.value.validate() } catch { return }
  submitting.value = true
  try {
    if (editingRepo.value) {
      await gitApi.updateRepo(editingRepo.value.id, form)
      ElMessage.success('已更新')
    } else {
      await gitApi.createRepo(form)
      ElMessage.success('已添加')
    }
    dialogVisible.value = false
    await loadRepos()
  } catch (e) {
    ElMessage.error(e.message || '操作失败')
  } finally {
    submitting.value = false
  }
}

async function onClone() {
  actionLoading.clone = true
  try {
    const res = await gitApi.cloneRepo(currentRepo.value.id)
    ElMessage.success('克隆成功')
    await loadRepos()
    selectRepoById(currentRepo.value.id)
  } catch (e) {
    ElMessage.error(e.message || '克隆失败')
  } finally {
    actionLoading.clone = false
  }
}

async function onPull() {
  actionLoading.pull = true
  try {
    const res = await gitApi.pullRepo(currentRepo.value.id)
    pullResult.value = res
    if (res.changed) {
      ElMessage.warning(`发现 ${res.diff.total_files} 个文件变更`)
      // 保存代码仓库上下文，供智能对话引用
      chatStore.setRepoContext(currentRepo.value.id, currentRepo.value.name)
    } else {
      ElMessage.success('已是最新代码')
    }
    await loadRepos()
    selectRepoById(currentRepo.value.id)
    // selectRepoById → selectRepo 会清空 lastPullCommit，必须在后面重新设置
    if (res.changed) {
      lastPullCommit.value = res.old_commit
    }
  } catch (e) {
    ElMessage.error(e.message || '拉取失败')
  } finally {
    actionLoading.pull = false
  }
}

async function onIndex() {
  actionLoading.index = true
  try {
    const res = await gitApi.indexRepo(currentRepo.value.id)
    indexStats.value = res.stats
    ElMessage.success(`索引完成: ${res.stats.chunks} 个分块`)
  } catch (e) {
    ElMessage.error(e.message || '索引失败')
  } finally {
    actionLoading.index = false
  }
}

async function onDiff() {
  try {
    const params = {}
    if (lastPullCommit.value) {
      params.from_commit = lastPullCommit.value
    }
    const res = await gitApi.getDiff(currentRepo.value.id, params)
    diffData.value = res
    if (res.all_files && res.all_files.length) diffTab.value = 'all'
    else if (res.frontend_files.length) diffTab.value = 'frontend'
    else if (res.backend_files.length) diffTab.value = 'backend'
  } catch (e) {
    ElMessage.error(e.message || '获取 diff 失败')
  }
}

function selectRepoById(id) {
  const r = repos.value.find(x => x.id === id)
  if (r) selectRepo(r)
}

function changeTypeColor(t) {
  return { 'A': 'success', 'M': 'warning', 'D': 'danger', 'R': 'info' }[t] || 'info'
}

onMounted(() => { loadRepos() })
</script>

<style scoped>
.git-page { padding: 24px; max-width: 1600px; margin: 0 auto; }
.git-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.git-layout { display: flex; gap: 16px; min-height: 600px; }

.git-sidebar { width: 280px; flex-shrink: 0; display: flex; flex-direction: column; }
.git-side-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.git-side-title { font-weight: 600; font-size: 14px; }
.git-list { flex: 1; overflow-y: auto; }

.git-item { display: flex; align-items: center; padding: 10px 12px; border-radius: 6px; cursor: pointer; transition: all 0.15s; margin-bottom: 2px; }
.git-item:hover { background: #f0f2f5; }
.git-item.active { background: #ecf5ff; border: 1px solid #c6e2ff; }
.git-item-main { display: flex; align-items: center; gap: 10px; flex: 1; min-width: 0; }
.git-name { font-weight: 500; font-size: 14px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.git-stats { font-size: 12px; }
.more { color: var(--tg-text-secondary); cursor: pointer; }

.git-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 16px; }
.git-detail { }
.git-detail-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; }
.git-detail-title { font-size: 18px; font-weight: 600; margin: 0; }
.git-url { font-size: 12px; word-break: break-all; margin-top: 4px; }
.git-detail-actions { display: flex; align-items: center; flex-shrink: 0; }

.git-actions { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }
.git-actions .el-button { }

.pull-result, .index-result { margin-bottom: 16px; }
.pull-stats { display: flex; gap: 16px; font-size: 13px; color: var(--tg-text-secondary); margin-top: 4px; }

.git-diff { flex: 1; overflow: auto; }
.diff-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.diff-header h3 { margin: 0; font-size: 15px; font-weight: 600; }

.diff-file { margin-bottom: 12px; border: 1px solid var(--tg-border); border-radius: 6px; overflow: hidden; }
.diff-file-header { display: flex; align-items: center; gap: 8px; padding: 8px 12px; background: #f8f9fa; border-bottom: 1px solid var(--tg-border); }
.diff-path { font-family: monospace; font-size: 13px; color: var(--tg-text); }
.diff-code { margin: 0; padding: 12px; font-family: monospace; font-size: 12px; line-height: 1.6; background: #fafafa; max-height: 300px; overflow: auto; white-space: pre-wrap; word-break: break-all; }

.empty-hint { display: flex; align-items: center; justify-content: center; min-height: 400px; }
</style>
