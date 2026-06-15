import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import * as kbApi from '@/api/knowledge'

export const useKbStore = defineStore('kb', () => {
  // ===== Knowledge Bases =====
  const kbs = ref([])
  const currentKbId = ref(null)  // 当前选中的知识库（null=全部）
  const kbsLoading = ref(false)

  // ===== Documents =====
  const docs = ref([])
  const total = ref(0)
  const loading = ref(false)
  const filters = ref({ status: '', keyword: '' })

  // ===== Computed =====
  const currentKb = computed(() => kbs.value.find((k) => k.kb_id === currentKbId.value) || null)

  // ===== KB Actions =====

  async function fetchKBs() {
    kbsLoading.value = true
    try {
      const data = await kbApi.listKBs({ page: 1, page_size: 100 })
      kbs.value = data.items || []
    } finally {
      kbsLoading.value = false
    }
  }

  async function createKB(payload) {
    const kb = await kbApi.createKB(payload)
    kbs.value = [kb, ...kbs.value]
    return kb
  }

  async function updateKB(kbId, payload) {
    const kb = await kbApi.updateKB(kbId, payload)
    const idx = kbs.value.findIndex((k) => k.kb_id === kbId)
    if (idx >= 0) kbs.value[idx] = kb
    return kb
  }

  async function removeKB(kbId, force = false) {
    const r = await kbApi.deleteKB(kbId, force)
    kbs.value = kbs.value.filter((k) => k.kb_id !== kbId)
    if (currentKbId.value === kbId) currentKbId.value = null
    // 清空 docs 以避免显示已删除 KB 的文档
    if (currentKbId.value == null) docs.value = []
    return r
  }

  function selectKB(kbId) {
    currentKbId.value = kbId
    fetchList()
  }

  // ===== Doc Actions =====

  async function fetchList(page = 1, pageSize = 50) {
    loading.value = true
    try {
      const params = { page, page_size: pageSize }
      if (filters.value.status) params.status = filters.value.status
      if (filters.value.keyword) params.keyword = filters.value.keyword
      if (currentKbId.value) params.kb_id = currentKbId.value
      const data = await kbApi.listDocs(params)
      docs.value = data.items || []
      total.value = data.total || 0
    } finally {
      loading.value = false
    }
  }

  async function uploadFile(file, opts = {}, onProgress) {
    const resp = await kbApi.uploadDoc(file, opts, onProgress)
    // optimistic insert
    docs.value = [
      {
        doc_id: resp.doc_id,
        kb_id: resp.kb_id,
        filename: resp.filename,
        file_type: resp.file_type,
        file_size: resp.file_size,
        chunk_count: 0,
        chunk_size: resp.chunk_size || 0,
        chunk_overlap: resp.chunk_overlap || 0,
        child_chunk_size: resp.child_chunk_size || 0,
        child_chunk_overlap: resp.child_chunk_overlap || 20,
        status: resp.status,
        created_at: resp.created_at,
        updated_at: resp.created_at,
      },
      ...docs.value,
    ]
    // 同步 KB 计数（粗略 +1，详情会由下次轮询/拉取校准）
    const kb = kbs.value.find((k) => k.kb_id === resp.kb_id)
    if (kb) kb.doc_count = (kb.doc_count || 0) + 1
    return resp
  }

  async function pollStatus(docId, onUpdate, timeoutMs = 180000) {
    const start = Date.now()
    while (Date.now() - start < timeoutMs) {
      const data = await kbApi.getDoc(docId)
      if (onUpdate) onUpdate(data)
      if (data.status === 'ready' || data.status === 'failed') {
        // 同步 chunk_count 到 KB 计数
        const kb = kbs.value.find((k) => k.kb_id === data.kb_id)
        if (kb && data.status === 'ready') {
          kb.chunk_count = (kb.chunk_count || 0) + (data.chunk_count || 0)
        }
        return data
      }
      await new Promise((r) => setTimeout(r, 2000))
    }
    throw new Error('polling timeout')
  }

  async function retryDoc(docId, opts = {}) {
    const resp = await kbApi.retryDoc(docId, opts)
    // 把列表里该 doc 的状态/字段更新
    const idx = docs.value.findIndex((d) => d.doc_id === docId)
    if (idx >= 0) {
      const d = docs.value[idx]
      docs.value[idx] = {
        ...d,
        filename: resp.filename,
        file_type: resp.file_type,
        file_size: resp.file_size,
        chunk_size: resp.chunk_size,
        chunk_overlap: resp.chunk_overlap,
        child_chunk_size: resp.child_chunk_size,
        child_chunk_overlap: resp.child_chunk_overlap,
        status: resp.status,
        error_message: null,
        chunk_count: 0,
      }
    }
    return resp
  }

  async function removeDoc(docId) {
    const doc = docs.value.find((d) => d.doc_id === docId)
    await kbApi.deleteDoc(docId)
    docs.value = docs.value.filter((d) => d.doc_id !== docId)
    total.value = Math.max(0, total.value - 1)
    if (doc) {
      const kb = kbs.value.find((k) => k.kb_id === doc.kb_id)
      if (kb) {
        kb.doc_count = Math.max(0, (kb.doc_count || 0) - 1)
        kb.chunk_count = Math.max(0, (kb.chunk_count || 0) - (doc.chunk_count || 0))
      }
    }
  }

  async function searchKB(query, topK = 5) {
    return kbApi.searchKB(query, topK)
  }

  return {
    // state
    kbs,
    currentKbId,
    currentKb,
    kbsLoading,
    docs,
    total,
    loading,
    filters,
    // actions
    fetchKBs,
    createKB,
    updateKB,
    removeKB,
    selectKB,
    fetchList,
    uploadFile,
    pollStatus,
    retryDoc,
    removeDoc,
    searchKB,
  }
})
