import request from './request'

export const listHistory = (params) => request.get('/history', { params })
export const getHistory = (id) => request.get(`/history/${id}`)
export const deleteHistory = (id) => request.delete(`/history/${id}`)
export const quickGenerate = (payload) => request.post('/generate', payload)
export const exportFile = (payload) =>
  request.post('/export', payload, { responseType: 'blob' })
