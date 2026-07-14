import { http } from '@/utils/request'

export const contentApi = {
  sync(accountId, limit = 20) {
    return http.post('/content/sync', { account_id: accountId, limit })
  },
  getJob(jobId) {
    return http.get(`/content/sync/${jobId}`)
  },
  listWorks(params = {}) {
    return http.get('/content/works', params)
  }
}
