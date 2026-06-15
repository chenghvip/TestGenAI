<template>
  <div class="page">
    <div class="hero card">
      <div class="hero-left">
        <h1>TestGenAI · AI 智能测试用例生成</h1>
        <p class="lead">
          融合 RAG 检索与多轮对话，将需求文档、PRD、接口说明
          一键转换为结构化、可导出的测试用例方案。
        </p>
        <div class="hero-cta">
          <el-button type="primary" size="large" @click="$router.push('/chat/new')">
            <el-icon><ChatDotRound /></el-icon><span>开始智能对话</span>
          </el-button>
          <el-button size="large" @click="$router.push('/knowledge')">
            <el-icon><Files /></el-icon><span>管理知识库</span>
          </el-button>
        </div>
      </div>
      <div class="hero-right">
        <div class="feature">
          <div class="icon" style="background:#ecf5ff;color:#409eff;">
            <el-icon :size="22"><Document /></el-icon>
          </div>
          <div class="text">
            <div class="title">知识库 RAG</div>
            <div class="muted">上传 PRD / 接口文档，自动检索相关片段</div>
          </div>
        </div>
        <div class="feature">
          <div class="icon" style="background:#f0f9eb;color:#67c23a;">
            <el-icon :size="22"><ChatLineSquare /></el-icon>
          </div>
          <div class="text">
            <div class="title">多轮对话</div>
            <div class="muted">澄清需求、补充边界、迭代修订</div>
          </div>
        </div>
        <div class="feature">
          <div class="icon" style="background:#fdf6ec;color:#e6a23c;">
            <el-icon :size="22"><Download /></el-icon>
          </div>
          <div class="text">
            <div class="title">多格式导出</div>
            <div class="muted">Excel / JSON / Markdown 测试方案</div>
          </div>
        </div>
      </div>
    </div>

    <div class="stats">
      <el-row :gutter="16">
        <el-col :span="6">
          <div class="stat-card card">
            <div class="stat-label">知识库文档</div>
            <div class="stat-value">{{ stats.docs }}</div>
          </div>
        </el-col>
        <el-col :span="6">
          <div class="stat-card card">
            <div class="stat-label">向量分块</div>
            <div class="stat-value">{{ stats.chunks }}</div>
          </div>
        </el-col>
        <el-col :span="6">
          <div class="stat-card card">
            <div class="stat-label">对话会话</div>
            <div class="stat-value">{{ stats.sessions }}</div>
          </div>
        </el-col>
        <el-col :span="6">
          <div class="stat-card card">
            <div class="stat-label">向量维度</div>
            <div class="stat-value">{{ stats.dim }}</div>
          </div>
        </el-col>
      </el-row>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { Document, ChatLineSquare, Download, ChatDotRound, Files } from '@element-plus/icons-vue'
import * as kbApi from '@/api/knowledge'
import * as chatApi from '@/api/chat'

const stats = ref({ docs: 0, chunks: 0, sessions: 0, dim: '-' })

onMounted(async () => {
  let healthData = null
  try {
    healthData = await kbApi.health()
    stats.value.dim = healthData.embedding_dim || '-'
  } catch (_) { /* */ }
  try {
    const docs = await kbApi.listDocs({ page: 1, page_size: 1 })
    stats.value.docs = docs.total || 0
    stats.value.chunks = healthData?.milvus_collection_rows || 0
  } catch (_) { /* */ }
  try {
    const sess = await chatApi.listSessions({ page: 1, page_size: 1 })
    stats.value.sessions = sess.total || 0
  } catch (_) { /* */ }
})
</script>

<style scoped>
.hero {
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: 32px;
  padding: 36px 40px;
  background: linear-gradient(135deg, #ecf5ff 0%, #f0f9eb 100%);
  border: none;
}
.hero-left h1 { font-size: 28px; margin: 0 0 12px; color: var(--tg-text); }
.lead { font-size: 15px; line-height: 1.7; color: var(--tg-text-secondary); max-width: 540px; }
.hero-cta { margin-top: 24px; display: flex; gap: 12px; }
.hero-right { display: flex; flex-direction: column; gap: 14px; justify-content: center; }
.feature {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  background: #fff;
  border-radius: 8px;
  box-shadow: 0 1px 4px rgba(0,0,0,0.04);
}
.feature .icon {
  width: 40px; height: 40px; border-radius: 8px;
  display: flex; align-items: center; justify-content: center;
}
.feature .title { font-weight: 600; }
.stats { margin-top: 20px; }
.stat-card { padding: 18px 20px; }
.stat-label { font-size: 13px; color: var(--tg-text-secondary); }
.stat-value { font-size: 28px; font-weight: 700; color: var(--tg-primary); margin-top: 4px; }
</style>
