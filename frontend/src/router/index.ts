import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import StartWorkObstacleView from '@/views/StartWorkObstacleView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 固定路径要排在 /:moduleKey 之前，避免被模块页兜底匹配。
    { path: '/start-work-obstacle', name: 'startWorkObstacle', component: StartWorkObstacleView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
