<template>
  <header class="tg-header">
    <div class="tg-header-left" @click="$router.push('/')">
      <img src="/favicon.svg" alt="logo" class="tg-logo" />
      <div class="tg-brand">
        <div class="tg-brand-name">TestGenAI</div>
        <div class="tg-brand-slogan">AI 智能测试用例生成</div>
      </div>
    </div>
    <nav class="tg-nav">
      <router-link to="/chat/new" class="tg-nav-item">
        <el-icon><ChatDotRound /></el-icon><span>智能对话</span>
      </router-link>
      <router-link to="/knowledge" class="tg-nav-item">
        <el-icon><Files /></el-icon><span>知识库</span>
      </router-link>
      <router-link to="/git-repos" class="tg-nav-item">
        <el-icon><Folder /></el-icon><span>代码仓库</span>
      </router-link>
      <router-link to="/history" class="tg-nav-item">
        <el-icon><Clock /></el-icon><span>历史</span>
      </router-link>
    </nav>
    <div class="tg-header-right">
      <el-tooltip :content="healthTip" placement="bottom">
        <span class="health-dot" :class="healthCls"></span>
      </el-tooltip>
      <span class="muted">v1.1</span>
    </div>
  </header>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { health } from '@/api/knowledge'

const healthCls = ref('unknown')
const healthTip = ref('健康检查中…')

async function check() {
  try {
    const h = await health()
    if (h.status === 'ok' && h.milvus === 'ok') {
      healthCls.value = 'ok'
      healthTip.value = `Milvus OK · ${h.milvus_collection_rows} chunks · dim=${h.embedding_dim}`
    } else {
      healthCls.value = 'err'
      healthTip.value = `后端异常: ${h.milvus}`
    }
  } catch (e) {
    healthCls.value = 'err'
    healthTip.value = '后端不可达'
  }
}
onMounted(() => {
  check()
  setInterval(check, 30000)
})
</script>

<style scoped>
.tg-header {
  height: 56px;
  display: flex;
  align-items: center;
  padding: 0 20px;
  background: #fff;
  border-bottom: 1px solid var(--tg-border);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.03);
  position: sticky;
  top: 0;
  z-index: 100;
}
.tg-header-left {
  display: flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
}
.tg-logo { width: 32px; height: 32px; }
.tg-brand-name { font-weight: 700; font-size: 16px; line-height: 1.1; }
.tg-brand-slogan { font-size: 11px; color: var(--tg-text-secondary); }
.tg-nav {
  display: flex;
  margin-left: 40px;
  gap: 4px;
  flex: 1;
}
.tg-nav-item {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 14px;
  border-radius: 6px;
  color: var(--tg-text);
  font-size: 14px;
  transition: all 0.2s;
}
.tg-nav-item:hover { background: #f0f2f5; }
.tg-nav-item.router-link-active {
  background: #ecf5ff;
  color: var(--tg-primary);
}
.tg-header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}
.health-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
}
.health-dot.ok { background: var(--tg-success); box-shadow: 0 0 6px rgba(103,194,58,0.5); }
.health-dot.err { background: var(--tg-danger); }
.health-dot.unknown { background: #c0c4cc; }
</style>
