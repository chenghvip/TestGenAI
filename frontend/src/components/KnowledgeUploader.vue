<template>
  <div class="uploader">
    <!-- KB 选择 -->
    <div class="form-row">
      <label class="form-label">目标知识库</label>
      <el-select v-model="kbId" placeholder="选择目标知识库" style="width: 100%">
        <el-option
          v-for="k in kbStore.kbs"
          :key="k.kb_id"
          :label="k.name"
          :value="k.kb_id"
        />
      </el-select>
    </div>

    <!-- 切片参数（可折叠） -->
    <el-collapse v-model="advOpen" class="form-row">
      <el-collapse-item title="高级：自定义切片参数" name="adv">
        <!-- 第一级：Parent 切片 -->
        <div class="section-label">第一级（Parent 切片 — 粗切，作为 LLM 上下文）</div>
        <div class="chunk-form">
          <div class="chunk-item">
            <label>切片大小</label>
            <el-input-number
              v-model="chunkSize"
              :min="100"
              :max="4000"
              :step="100"
              controls-position="right"
              style="width: 100%"
            />
            <div class="hint">字符数，范围 100–4000；默认 500</div>
          </div>
          <div class="chunk-item">
            <label>切片重叠</label>
            <el-input-number
              v-model="chunkOverlap"
              :min="0"
              :max="Math.max(0, (chunkSize || 500) - 1)"
              :step="10"
              controls-position="right"
              style="width: 100%"
            />
            <div class="hint">字符数，必须 &lt; 切片大小；默认 50</div>
          </div>
        </div>
        <!-- 第二级：Child 切片 -->
        <div class="section-label" style="margin-top: 12px">
          第二级（Child 切片 — 细切，用于 Embedding 检索，填 0=不启用）
        </div>
        <div class="chunk-form">
          <div class="chunk-item">
            <label>子切片大小</label>
            <el-input-number
              v-model="childChunkSize"
              :min="0"
              :max="2000"
              :step="50"
              controls-position="right"
              style="width: 100%"
            />
            <div class="hint">字符数，0=禁用两级切片，50–2000 启用</div>
          </div>
          <div class="chunk-item">
            <label>子切片重叠</label>
            <el-input-number
              v-model="childChunkOverlap"
              :min="0"
              :max="Math.max(0, (childChunkSize || 200) - 1)"
              :step="10"
              controls-position="right"
              style="width: 100%"
            />
            <div class="hint">字符数，仅两级切片启用时生效</div>
          </div>
        </div>
      </el-collapse-item>
    </el-collapse>

    <!-- 文件拖拽 -->
    <el-upload
      drag
      :auto-upload="false"
      :show-file-list="false"
      accept=".pdf,.docx,.txt,.md"
      :on-change="onPick"
      class="form-row"
    >
      <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
      <div class="el-upload__text">拖拽文件到此处或<em>点击选择</em></div>
      <template #tip>
        <div class="el-upload__tip">支持 PDF / DOCX / TXT / MD，单文件 ≤ 20MB</div>
      </template>
    </el-upload>

    <div v-if="file" class="picked">
      <el-icon><Document /></el-icon>
      <span>{{ file.name }}</span>
      <span class="muted">{{ (file.size / 1024).toFixed(1) }} KB</span>
    </div>

    <div v-if="progress > 0 && progress < 100" class="progress">
      <el-progress :percentage="progress" />
    </div>

    <div class="actions">
      <el-button @click="$emit('cancel')">取消</el-button>
      <el-button type="primary" :loading="uploading" :disabled="!file || !kbId" @click="doUpload">
        开始上传
      </el-button>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, watch } from 'vue'
import { UploadFilled, Document } from '@element-plus/icons-vue'
import { useKbStore } from '@/stores/kb'

const emit = defineEmits(['uploaded', 'cancel'])
const kbStore = useKbStore()

const kbId = ref(null)
const chunkSize = ref(500)       // 默认 500 字符（与后端 settings.CHUNK_SIZE 一致）
const chunkOverlap = ref(50)     // 默认 50 字符
const childChunkSize = ref(0)    // 0=禁用两级切片；>0 启用
const childChunkOverlap = ref(20)
const advOpen = ref([])  // 折叠状态（默认收起）
const file = ref(null)
const progress = ref(0)
const uploading = ref(false)

onMounted(async () => {
  if (!kbStore.kbs.length) await kbStore.fetchKBs()
  // 默认选中第一个 KB（一般是 kb_default）
  if (!kbId.value && kbStore.kbs.length) {
    kbId.value = kbStore.kbs[0].kb_id
  }
})

// 上传完成后由父组件 emit cancel/uploader visible=false，自身会被卸载
// 若 KB 列表有变化，保持 kbId 有效
watch(() => kbStore.kbs, (kbs) => {
  if (kbId.value && !kbs.find((k) => k.kb_id === kbId.value)) {
    kbId.value = kbs[0]?.kb_id || null
  }
})

function onPick(f) {
  const raw = f.raw || f
  if (!raw) return
  file.value = raw
  progress.value = 0
}

async function doUpload() {
  if (!file.value || !kbId.value) return
  uploading.value = true
  try {
    const resp = await kbStore.uploadFile(
      file.value,
      {
        kbId: kbId.value,
        chunkSize: chunkSize.value,
        chunkOverlap: chunkOverlap.value,
        childChunkSize: childChunkSize.value,
        childChunkOverlap: childChunkOverlap.value,
      },
      (p) => (progress.value = p),
    )
    progress.value = 100
    emit('uploaded', resp)
  } finally {
    uploading.value = false
  }
}
</script>

<style scoped>
.uploader { padding: 4px 0; }
.form-row { margin-bottom: 14px; }
.form-label {
  display: block;
  font-size: 13px;
  color: var(--tg-text-secondary, #606266);
  margin-bottom: 6px;
}
.chunk-form { display: flex; gap: 12px; }
.chunk-item { flex: 1; }
.chunk-item label { font-size: 12px; color: var(--tg-text-secondary, #909399); }
.chunk-item .hint { font-size: 11px; color: var(--tg-text-secondary, #c0c4cc); margin-top: 2px; }
.section-label { font-size: 12px; color: var(--tg-text-secondary, #606266); margin-bottom: 6px; font-weight: 500; }
.picked {
  display: flex; align-items: center; gap: 8px;
  margin-top: 12px; padding: 8px 12px;
  background: #f5f7fa; border-radius: 6px; font-size: 14px;
}
.progress { margin-top: 12px; }
.actions { margin-top: 16px; display: flex; gap: 8px; justify-content: flex-end; }
</style>
