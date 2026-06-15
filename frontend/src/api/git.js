import request from './request'

const BASE = import.meta.env.VITE_API_BASE || '/api'

// ===== Git Repos =====
export const listRepos = (params) => request.get('/git-repos', { params })
export const createRepo = (payload) => request.post('/git-repos', payload)
export const getRepo = (id) => request.get(`/git-repos/${id}`)
export const updateRepo = (id, payload) => request.patch(`/git-repos/${id}`, payload)
export const deleteRepo = (id) => request.delete(`/git-repos/${id}`)

export const cloneRepo = (id) => request.post(`/git-repos/${id}/clone`)
export const pullRepo = (id) => request.post(`/git-repos/${id}/pull`)
export const getDiff = (id, params) => request.get(`/git-repos/${id}/diff`, { params })
export const indexRepo = (id) => request.post(`/git-repos/${id}/index`)
export const deleteIndex = (id) => request.delete(`/git-repos/${id}/index`)
export const searchCode = (payload) => request.post('/git-repos/search-code', payload)
