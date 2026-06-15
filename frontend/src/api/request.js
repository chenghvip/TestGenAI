import axios from 'axios'
import { ElMessage } from 'element-plus'

const request = axios.create({
  baseURL: import.meta.env.VITE_API_BASE || '/api',
  timeout: 120000,
})

request.interceptors.request.use((config) => {
  return config
})

request.interceptors.response.use(
  (resp) => resp.data,
  (err) => {
    const status = err.response?.status
    const data = err.response?.data
    const msg =
      data?.message ||
      (status === 413 ? '文件过大' : status === 415 ? '不支持的文件类型' : null) ||
      err.message ||
      '请求失败'

    // 401/404 等业务错误用 toast
    if (status && status !== 404) {
      ElMessage.error(`[${status}] ${msg}`)
    } else if (!status) {
      ElMessage.error(`网络错误: ${msg}`)
    }
    return Promise.reject({ status, code: data?.code, message: msg, raw: err })
  }
)

export default request
