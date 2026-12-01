import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import TransportDispatchView from '@/views/TransportDispatchView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/transport-dispatch', name: 'transport-dispatch', component: TransportDispatchView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
