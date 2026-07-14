<template>
  <div class="content-works">
    <div class="page-header">
      <h1>作品中心</h1>
    </div>

    <div class="toolbar">
      <div class="toolbar-left">
        <span class="toolbar-label">抖音账号</span>
        <el-select
          v-model="selectedAccountId"
          placeholder="选择账号"
          clearable
          style="width: 240px"
          @change="handleAccountChange"
        >
          <el-option label="全部" value="all" />
          <el-option
            v-for="acc in douyinAccounts"
            :key="acc.id"
            :label="acc.name"
            :value="acc.id"
          />
        </el-select>
      </div>
      <div class="toolbar-right">
        <el-button
          type="primary"
          :loading="syncing"
          :disabled="!canSync"
          @click="handleSync"
        >
          同步作品
        </el-button>
        <el-button :loading="loading" @click="fetchWorks">刷新</el-button>
      </div>
    </div>

    <div v-if="syncMessage" class="sync-status">
      <el-alert
        :title="syncMessage"
        :type="syncAlertType"
        :closable="true"
        show-icon
        @close="syncMessage = ''"
      />
    </div>

    <div class="works-table">
      <el-table
        v-loading="loading"
        :data="works"
        style="width: 100%"
        @row-click="openDetail"
      >
        <el-table-column label="封面" width="90">
          <template #default="{ row }">
            <el-image
              v-if="row.cover_url"
              :src="row.cover_url"
              fit="cover"
              class="cover-thumb"
              :preview-src-list="[row.cover_url]"
              preview-teleported
              @click.stop
            />
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column prop="title" label="标题" min-width="180" show-overflow-tooltip />
        <el-table-column label="账号" width="120" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.account_name || accountNameMap[row.account_id] || '-' }}
          </template>
        </el-table-column>
        <el-table-column label="发布时间" width="170">
          <template #default="{ row }">
            {{ formatTime(row.publish_time) }}
          </template>
        </el-table-column>
        <el-table-column label="播放" width="90">
          <template #default="{ row }">
            {{ formatMetric(row.play_count) }}
          </template>
        </el-table-column>
        <el-table-column label="点赞" width="90">
          <template #default="{ row }">
            {{ formatMetric(row.like_count) }}
          </template>
        </el-table-column>
        <el-table-column label="评论" width="90">
          <template #default="{ row }">
            {{ formatMetric(row.comment_count) }}
          </template>
        </el-table-column>
        <el-table-column label="转发" width="90">
          <template #default="{ row }">
            {{ formatMetric(row.share_count) }}
          </template>
        </el-table-column>
        <el-table-column label="收藏" width="90">
          <template #default="{ row }">
            {{ formatMetric(row.collect_count) }}
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            {{ row.status_text || row.status_code || '-' }}
          </template>
        </el-table-column>
        <el-table-column label="同步时间" width="170">
          <template #default="{ row }">
            {{ formatTime(row.last_synced_at) }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button size="small" @click.stop="openDetail(row)">详情</el-button>
            <el-button
              size="small"
              type="primary"
              :disabled="!row.share_url"
              @click.stop="openShareUrl(row)"
            >
              打开
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination-wrap">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[20]"
          layout="total, prev, pager, next"
          @current-change="fetchWorks"
        />
      </div>
    </div>

    <el-drawer
      v-model="drawerVisible"
      title="作品详情"
      size="420px"
      destroy-on-close
    >
      <template v-if="currentWork">
        <div class="detail-section">
          <h3>{{ currentWork.title || '无标题' }}</h3>
          <p class="detail-meta">
            账号：{{ currentWork.account_name || accountNameMap[currentWork.account_id] || '-' }}
          </p>
        </div>
        <el-descriptions :column="1" border>
          <el-descriptions-item
            v-for="([key, value]) in rawMetricEntries"
            :key="key"
            :label="key"
          >
            {{ formatMetricValue(value) }}
          </el-descriptions-item>
        </el-descriptions>
        <el-empty
          v-if="rawMetricEntries.length === 0"
          description="暂无扩展指标"
        />
      </template>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { ElMessage } from 'element-plus'
import { accountApi } from '@/api/account'
import { contentApi } from '@/api/content'

const douyinAccounts = ref([])
const selectedAccountId = ref('all')
const works = ref([])
const loading = ref(false)
const syncing = ref(false)
const syncMessage = ref('')
const syncAlertType = ref('info')
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const drawerVisible = ref(false)
const currentWork = ref(null)

let pollTimer = null

const accountNameMap = computed(() => {
  const map = {}
  douyinAccounts.value.forEach((acc) => {
    map[acc.id] = acc.name
  })
  return map
})

const canSync = computed(() => {
  return selectedAccountId.value !== 'all' && selectedAccountId.value != null && !syncing.value
})

const rawMetricEntries = computed(() => {
  const metrics = currentWork.value?.raw_metrics
  if (!metrics || typeof metrics !== 'object') return []
  return Object.entries(metrics)
})

const formatMetric = (value) => {
  if (value === null || value === undefined || value === '') return '-'
  return value
}

const formatMetricValue = (value) => {
  if (value === null || value === undefined || value === '') return '-'
  if (typeof value === 'object') return JSON.stringify(value)
  return value
}

const formatTime = (value) => {
  if (!value) return '-'
  return value
}

const normalizeAccounts = (rawList) => {
  return (rawList || [])
    .map((item) => {
      if (Array.isArray(item)) {
        return {
          id: item[0],
          type: item[1],
          name: item[3]
        }
      }
      return {
        id: item.id,
        type: item.type,
        name: item.name || item.userName
      }
    })
    .filter((acc) => Number(acc.type) === 3)
}

const fetchAccounts = async () => {
  try {
    const res = await accountApi.getAccounts()
    if (res.code === 200 && res.data) {
      douyinAccounts.value = normalizeAccounts(res.data)
    }
  } catch (error) {
    console.error('获取抖音账号失败:', error)
  }
}

const buildListParams = () => {
  const params = {
    page: page.value,
    page_size: pageSize.value
  }
  if (selectedAccountId.value !== 'all' && selectedAccountId.value != null) {
    params.account_id = selectedAccountId.value
  }
  return params
}

const fetchWorks = async () => {
  loading.value = true
  try {
    const res = await contentApi.listWorks(buildListParams())
    if (res.code === 200 && res.data) {
      works.value = res.data.list || []
      total.value = res.data.total || 0
      page.value = res.data.page || page.value
      pageSize.value = res.data.page_size || pageSize.value
    }
  } catch (error) {
    console.error('获取作品列表失败:', error)
  } finally {
    loading.value = false
  }
}

const handleAccountChange = () => {
  page.value = 1
  fetchWorks()
}

const clearPollTimer = () => {
  if (pollTimer) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
}

const sleep = (ms) => new Promise((resolve) => {
  pollTimer = setTimeout(resolve, ms)
})

const pollJobUntilDone = async (jobId) => {
  const deadline = Date.now() + 120000
  while (Date.now() < deadline) {
    await sleep(2000)
    const res = await contentApi.getJob(jobId)
    const job = res.data || {}
    const status = job.status
    if (status === 'success' || status === 'failed') {
      return job
    }
    syncMessage.value = `同步中…（${status || 'pending'}）`
    syncAlertType.value = 'info'
  }
  throw new Error('同步超时，请稍后刷新列表查看结果')
}

const handleSync = async () => {
  if (selectedAccountId.value === 'all' || selectedAccountId.value == null) {
    ElMessage.warning('请先选择具体抖音账号再同步')
    return
  }

  syncing.value = true
  syncMessage.value = '正在创建同步任务…'
  syncAlertType.value = 'info'

  try {
    const res = await contentApi.sync(selectedAccountId.value, 20)
    const jobId = res.data?.job_id
    if (!jobId) {
      throw new Error('未返回同步任务 ID')
    }

    syncMessage.value = '同步任务已创建，正在拉取作品…'
    const job = await pollJobUntilDone(jobId)

    if (job.status === 'success') {
      const count = job.fetched_count != null ? job.fetched_count : ''
      syncMessage.value = count !== ''
        ? `同步成功，共拉取 ${count} 条`
        : (job.message || '同步成功')
      syncAlertType.value = 'success'
      ElMessage.success('同步成功')
      await fetchWorks()
    } else {
      syncMessage.value = job.message || '同步失败'
      syncAlertType.value = 'error'
      ElMessage.error(job.message || '同步失败')
    }
  } catch (error) {
    syncMessage.value = error.message || '同步失败'
    syncAlertType.value = 'error'
  } finally {
    clearPollTimer()
    syncing.value = false
  }
}

const openDetail = (row) => {
  currentWork.value = row
  drawerVisible.value = true
}

const openShareUrl = (row) => {
  if (!row.share_url) return
  window.open(row.share_url, '_blank')
}

onMounted(async () => {
  await fetchAccounts()
  await fetchWorks()
})

onUnmounted(() => {
  clearPollTimer()
})
</script>

<style lang="scss" scoped>
@use '@/styles/variables.scss' as *;

.content-works {
  .page-header {
    margin-bottom: 20px;

    h1 {
      margin: 0;
      font-size: 22px;
      color: $text-primary;
    }
  }

  .toolbar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 16px;
    gap: 12px;
    flex-wrap: wrap;

    .toolbar-left {
      display: flex;
      align-items: center;
      gap: 8px;
    }

    .toolbar-label {
      color: $text-regular;
      white-space: nowrap;
    }

    .toolbar-right {
      display: flex;
      gap: 8px;
    }
  }

  .sync-status {
    margin-bottom: 16px;
  }

  .works-table {
    background: #fff;
    padding: 16px;
    border-radius: 4px;
  }

  .cover-thumb {
    width: 56px;
    height: 74px;
    border-radius: 4px;
  }

  .pagination-wrap {
    margin-top: 16px;
    display: flex;
    justify-content: flex-end;
  }

  .detail-section {
    margin-bottom: 16px;

    h3 {
      margin: 0 0 8px;
      font-size: 16px;
    }

    .detail-meta {
      margin: 0;
      color: $text-secondary;
      font-size: 13px;
    }
  }
}
</style>
