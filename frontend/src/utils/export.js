import { saveAs } from 'file-saver'
import * as XLSX from 'xlsx'

export function exportCasesToExcel(cases, filename = 'testcases.xlsx') {
  if (!cases || !cases.length) {
    throw new Error('没有用例可导出')
  }
  const rows = cases.map((c, i) => ({
    序号: c.id ?? i + 1,
    模块: c.module || '',
    标题: c.title || '',
    前置条件: c.precondition || '',
    步骤: Array.isArray(c.steps) ? c.steps.join('\n') : c.steps || '',
    预期: c.expected || '',
    优先级: c.priority || '',
    类型: c.type || '',
  }))
  const ws = XLSX.utils.json_to_sheet(rows)
  const wb = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(wb, ws, '用例')
  const buf = XLSX.write(wb, { type: 'array', bookType: 'xlsx' })
  saveAs(new Blob([buf], { type: 'application/octet-stream' }), filename)
}

export function downloadBlob(blob, filename) {
  saveAs(blob, filename)
}
