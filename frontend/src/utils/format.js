export function formatBytes(b) {
  if (b < 1024) return b + ' B'
  if (b < 1024 * 1024) return (b / 1024).toFixed(1) + ' KB'
  return (b / 1024 / 1024).toFixed(2) + ' MB'
}

export function formatTime(s) {
  if (!s) return ''
  // 后端 datetime.utcnow() → ISO 字符串可能带或不带 'Z' / tz offset
  // 统一视为 UTC，强制按 Asia/Shanghai (UTC+8) 渲染，避免浏览器本机时区干扰
  let iso = String(s)
  if (!/[Zz]|[+-]\d{2}:?\d{2}$/.test(iso)) {
    iso = iso + 'Z'  // naive datetime = 后端存的 UTC
  }
  const d = new Date(iso)
  if (isNaN(d.getTime())) return String(s)
  const fmt = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
  // Intl zh-CN 默认 "2026/06/07 10:30"，归一成分隔符
  return fmt.format(d).replace(/\//g, '-').replace(/\s/g, ' ').trim()
}

export function statusType(s) {
  return { processing: 'warning', ready: 'success', failed: 'danger' }[s] || 'info'
}

export function statusLabel(s) {
  return { processing: '处理中', ready: '就绪', failed: '失败' }[s] || s
}
