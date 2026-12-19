<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { ArrowUpRight, Box, ChevronRight, CircleAlert, Clock3, Library, Plus, RefreshCw } from '@lucide/vue'
import BrandBar from '../BrandBar.vue'
import { readHistory, type State } from '../api/jobs'
import { useLibrary } from '../stores/library'
import { bytes, duration, tr } from '../ui'

const library = useLibrary()
const syncing = ref(false)
const offline = ref(false)
const filter = ref(0)
const filters = [tr('全部','All'), tr('处理中','Active'), tr('已完成','Ready'), tr('异常','Issues')]
const names: Record<State, string> = {
  queued: tr('排队中','Queued'), extracting: tr('正在抽帧','Extracting'), reconstructing: tr('重建中','Reconstructing'),
  packing: tr('压缩中','Packing'), ready: tr('已完成','Ready'), failed: tr('失败','Failed'), expired: tr('已过期','Expired'),
}
const rows = computed(() => library.entries.map(entry => ({
  ...entry, group: entry.unavailable || ['failed', 'expired'].includes(entry.state) ? 3 : entry.state === 'ready' ? 2 : 1,
})))
const visible = computed(() => rows.value.filter(e => !filter.value || e.group === filter.value))
const date = new Intl.DateTimeFormat(undefined, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
const controller = new AbortController()
let timer: number | undefined
async function sync() {
  window.clearTimeout(timer)
  if (document.hidden || syncing.value) return
  syncing.value = true
  library.read()
  try {
    const jobs = await readHistory(controller.signal)
    if (controller.signal.aborted) return
    jobs.forEach(library.update)
    offline.value = false
  } catch {
    offline.value = true
  } finally {
    syncing.value = false
    if (!controller.signal.aborted && (offline.value || rows.value.some(row => row.group === 1))) {
      timer = window.setTimeout(sync, offline.value ? 15000 : 5000)
    }
  }
}
void sync()
window.addEventListener('online', sync)
document.addEventListener('visibilitychange', sync)
onBeforeUnmount(() => {
  controller.abort()
  window.clearTimeout(timer)
  window.removeEventListener('online', sync)
  document.removeEventListener('visibilitychange', sync)
})
</script>

<template>
  <main class="mobile-page">
    <div class="mobile-inner">
      <BrandBar back>
        <RouterLink to="/" class="glass tip-button library-link"><Plus />{{ tr('新建任务','New capture') }}</RouterLink>
      </BrandBar>
      <section class="library">
        <div class="job-heading">
          <h1>{{ tr('任务仓库','Library') }} <em>{{ rows.length }}</em></h1>
          <button class="glass" :aria-label="tr('刷新任务','Refresh jobs')" :disabled="syncing" @click="sync">
            <RefreshCw :class="{ spin: syncing }" />
          </button>
        </div>
        <p class="subtext">{{ tr('任务记录保存在本机浏览器，打开模型需要连接服务器。','Records stay in this browser. Opening a model requires a server connection.') }}</p>
        <p v-if="!library.persistent" class="issue" role="alert">{{ tr('浏览器存储不可用，部分记录只能在当前页面查看。','Local storage is unavailable. Some records may only last for this tab.') }}</p>
        <p v-if="offline" class="issue" role="status">{{ tr('未能同步，正在显示本地记录。','Sync unavailable. Showing local records.') }}</p>
        <div class="filters" role="group" :aria-label="tr('状态筛选','Filter by status')">
          <button v-for="(label,i) in filters" :key="label" :aria-pressed="i === filter" @click="filter = i">{{ label }}</button>
        </div>
        <ul v-if="visible.length" class="records">
          <li v-for="row in visible" :key="row.job_id" :class="{ problem: row.group === 3, ready: row.group === 2 }">
            <RouterLink :to="'/jobs/' + row.job_id" class="record">
              <div class="status-icon"><CircleAlert v-if="row.group === 3" /><Box v-else-if="row.group === 2" /><Clock3 v-else /></div>
              <div class="record-info">
                <strong>{{ row.name || tr('场景 ','Scene ') + row.job_id.slice(-6).toUpperCase() }}</strong>
                <time>{{ date.format(row.created_ms) }}{{ row.size ? ' · ' + bytes(row.size) : '' }}</time>
              </div>
              <ChevronRight />
            </RouterLink>
            <div class="record-status">
              <b>{{ row.unavailable ? tr('暂不可访问','Unavailable') : names[row.state] }}</b>
              <span>{{ duration(row.elapsed_ms / 1000) }}</span>
              <RouterLink v-if="row.group !== 3 && row.manifest_revision" :to="'/jobs/' + row.job_id + '/view'">
                {{ row.state === 'packing' ? tr('查看轻量版','Open Lite') : tr('查看模型','Open scene') }}<ArrowUpRight />
              </RouterLink>
            </div>
          </li>
        </ul>
        <div v-else class="empty-records">
          <Library />
          <p>{{ syncing ? tr('正在同步任务…','Syncing jobs…') : rows.length ? tr('没有该状态的任务','No matching jobs') : tr('还没有任务，上传视频后会保存在这里。','Your jobs will appear here after upload.') }}</p>
        </div>
      </section>
    </div>
  </main>
</template>

<style scoped>
.library { width: min(100%, 760px); margin: 46px auto; }
.library h1 em { margin-left: 8px; font-size: .74em; }
.job-heading { margin-bottom: 0; }
.library .subtext { font-size: 14px; margin-top: 10px; }
.filters { display: flex; margin: 22px 0 18px; gap: 4px; border-radius: 16px; padding: 4px; background: #222624; }
.filters button { flex: 1; color: #bec6c2; font-weight: 700; font-size: 14px; }
.filters button[aria-pressed=true] { color: #17200e; background: var(--lime); }
.records { list-style: none; display: grid; gap: 14px; padding: 0; margin: 0; grid-template-columns: repeat(auto-fit,minmax(min(310px,100%),1fr)); }
.records li { background: #1c201e; border: 1px solid #ffffff1c; border-radius: 20px; padding: 0 16px; min-width: 0; --tone: #b2d8fc; }
.records .problem { --tone: #ffd4ab; }
.records .ready { --tone: var(--lime); }
.status-icon { background: color-mix(in srgb, var(--tone) 10%, transparent); color: var(--tone); width: 44px; height: 44px; border-radius: 14px; }
.status-icon svg { width: 22px; }
.record { display: flex; align-items: center; gap: 12px; padding: 18px 0; }
.record-info { display: grid; gap: 5px; flex: 1; min-width: 0; }
.record-info strong { white-space: nowrap; text-overflow: ellipsis; overflow: hidden; }
time, .record-status { font-size: 12px; color: var(--muted); }
.record-status { display: flex; min-height: 50px; align-items: center; border-top: 1px solid #ffffff15; gap: 10px; }
.record-status b { color: var(--tone); font-size: 13px; }
.record-status a { display: flex; align-items: center; gap: 4px; margin-left: auto; font-weight: 700; color: var(--lime); font-size: 14px; min-height: 44px; }
.record-status svg { width: 16px; }
.empty-records { text-align: center; padding: 64px 0; color: var(--muted); font-size: 14px; }
.empty-records svg { width: 42px; height: 42px; color: var(--lime); margin-bottom: 15px; }
@media (max-width: 400px) {
  .library { margin: 30px auto; }
  .filters button { font-size: 13px; }
  .records li { padding-inline: 12px; }
  .record { gap: 8px; }
}
</style>
