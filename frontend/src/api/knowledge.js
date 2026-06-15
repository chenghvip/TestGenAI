import request from './request'

export const health = () => request.get('/health')

// ===== Knowledge Base =====
export const listKBs = (params) => request.get('/knowledge-bases', { params })
export const createKB = (payload) => request.post('/knowledge-bases', payload)
export const getKB = (kbId) => request.get(`/knowledge-bases/${kbId}`)
export const updateKB = (kbId, payload) => request.patch(`/knowledge-bases/${kbId}`, payload)
export const deleteKB = (kbId, force = false) =>
  request.delete(`/knowledge-bases/${kbId}`, { params: force ? { force: true } : {} })
export const getKBDocs = (kbId, params) => request.get(`/knowledge-bases/${kbId}/docs`, { params })

// ===== Knowledge Document =====
export const uploadDoc = (file, opts = {}, onProgress) => {
  const fd = new FormData()
  fd.append('file', file)
  if (opts.kbId) fd.append('kb_id', opts.kbId)
  if (opts.chunkSize) fd.append('chunk_size', String(opts.chunkSize))
  if (opts.chunkOverlap != null && opts.chunkOverlap !== '')
    fd.append('chunk_overlap', String(opts.chunkOverlap))
  if (opts.childChunkSize != null && opts.childChunkSize !== '')
    fd.append('child_chunk_size', String(opts.childChunkSize))
  if (opts.childChunkOverlap != null && opts.childChunkOverlap !== '')
    fd.append('child_chunk_overlap', String(opts.childChunkOverlap))
  return request.post('/knowledge/upload', fd, {
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress: (e) => {
      if (onProgress && e.total) onProgress(Math.round((e.loaded * 100) / e.total))
    },
  })
}

export const listDocs = (params) => request.get('/knowledge/list', { params })
export const getDoc = (docId) => request.get(`/knowledge/${docId}`)
export const deleteDoc = (docId) => request.delete(`/knowledge/${docId}`)
export const retryDoc = (docId, opts = {}) => {
  // opts: { file?: File, chunkSize?, chunkOverlap?, childChunkSize?, childChunkOverlap? }
  const fd = new FormData()
  if (opts.file) fd.append('file', opts.file)
  if (opts.chunkSize) fd.append('chunk_size', String(opts.chunkSize))
  if (opts.chunkOverlap != null && opts.chunkOverlap !== '')
    fd.append('chunk_overlap', String(opts.chunkOverlap))
  if (opts.childChunkSize != null && opts.childChunkSize !== '')
    fd.append('child_chunk_size', String(opts.childChunkSize))
  if (opts.childChunkOverlap != null && opts.childChunkOverlap !== '')
    fd.append('child_chunk_overlap', String(opts.childChunkOverlap))
  return request.post(`/knowledge/${docId}/retry`, fd, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
}
export const searchKB = (query, topK = 5, docId = null) =>
  request.post('/knowledge/search', { query, top_k: topK, doc_id: docId })
