<script setup lang="ts">
import { computed, defineAsyncComponent } from 'vue'
import { useRoute } from 'vue-router'
import { Box, Check, CircleAlert, Clock3, Layers, Images, LoaderCircle, Scan, RefreshCw, ChevronRight, Plus } from '@lucide/vue'
import { stages } from '../api/jobs'
import { tr, duration } from '../ui'
import BrandBar from '../BrandBar.vue'
import TransferBar from '../TransferBar.vue'
import { useJobStatus } from './useJobStatus'

const ViewerView = defineAsyncComponent(() => import('../viewer/ViewerView.vue'))
const route = useRoute()
const { job, connection, refresh, incidents, message } = useJobStatus()
const steps = [
  { icon: Clock3, name: tr('排队等待','In queue') },
  { icon: Images, name: tr('提取视频帧','Extract frames') },
  { icon: Scan, name: tr('相机位姿与三维重建','Estimate poses and reconstruct') },
  { icon: Layers, name: tr('压缩并发布模型','Compress and publish') },
]
const titles = [
  tr('已进入队列','Waiting in queue'), tr('正在提取视频帧','Extracting frames'),
  tr('正在重建场景','Reconstructing scene'), tr('正在压缩模型','Compressing models'),
  tr('场景已就绪','Scene ready'),
]
const state = computed(() => job.status?.state)
const index = computed(() => stages.findIndex(stage => stage === state.value))
const problem = computed(() => {
  if (connection.value === 'missing' || state.value === 'expired') return tr('结果已过期或当前会话无权访问，请重新提交视频。','This result has expired or belongs to another session. Please upload again.')
  if (state.value !== 'failed') return ''
  const messages: Record<string, string> = {
    INSUFFICIENT_FRAMES: tr('有效帧不足，请录制更长的视频。','Too few frames. Record a longer clip.'),
    GPU_OOM: tr('服务器显存不足，请尝试更短的视频。','GPU memory exhausted. Try a shorter clip.'),
    DECODE_FAILED: tr('视频解码失败，请转为 H.264 格式后重试。','Video decoding failed. Try H.264.'),
    PACK_FAILED: tr('模型压缩失败，请检查服务器打包工具。','Model compression failed. Check the server packing tools.'),
    INFERENCE_FAILED: tr('三维重建失败，请检查服务器的模型和 GPU 环境。','Reconstruction failed. Check the model and GPU environment.'),
    WORKER_INTERRUPTED: tr('服务器处理被中断，请重新提交。','Processing was interrupted. Please resubmit.'),
  }
  return messages[job.status?.error?.code ?? ''] || job.status?.error?.message || tr('请重新提交视频。','Please upload again.')
})
const detail = computed(() => {
  const s = job.status
  if (!s) return tr('正在读取任务状态…','Checking status…')
  if (s.state === 'queued' && s.queue_position) return tr('队列位置 ','Queue position ') + s.queue_position
  if (s.state === 'reconstructing') return tr('正在估计相机位姿并生成 3D 高斯。','Estimating camera poses and generating 3D Gaussians.')
  if (s.state === 'packing') return job.scene ? tr('轻量版已就绪，高清版仍在生成。','Lite is ready. High is still processing.') : tr('正在生成轻量版。','Preparing Lite.')
  if (s.state === 'ready' && !job.scene) return tr('正在读取模型清单。','Loading the scene manifest.')
  if (s.state === 'ready') return job.scene?.profiles.length === 2 ? tr('轻量版和高清版均已就绪。','Both Lite and High are ready.') : tr('可查看轻量版。','Lite is available.')
  return tr('视频已接收，可离开此页面，稍后继续查看。','Video received. You can leave and return later.')
})
const framePercent = computed(() => {
  const progress = job.status?.progress
  return state.value === 'extracting' && progress && progress.total > 0
    ? Math.min(100, Math.floor(100 * progress.completed / progress.total)) : null
})
</script>

<template>
  <ViewerView v-if="route.params.view && job.scene" :key="job.id" :scene="job.scene"
    :back="'/jobs/' + job.id" :packing="state === 'packing'" :disconnected="connection === 'retry'" @reconnect="refresh" />
  <main v-else class="mobile-page">
    <div class="mobile-inner">
      <BrandBar back library />
      <section class="job-panel">
        <div class="job-heading">
          <div class="status-icon" :class="{ failed: problem }">
            <CircleAlert v-if="problem" /><Box v-else-if="job.scene" /><LoaderCircle v-else class="spin" />
          </div>
          <div v-if="job.status" class="elapsed"><Clock3 />{{ tr('已用时','Elapsed') }} {{ duration(job.status.elapsed_ms / 1000) }}</div>
        </div>
        <h1 aria-live="polite">{{ problem ? tr('无法完成任务','Job unavailable') : titles[index] || tr('连接服务器','Connecting') }}</h1>
        <p v-if="problem" role="alert" class="issue">{{ problem }}</p>
        <template v-else>
          <p class="subtext">{{ detail }}</p>
          <ol class="steps">
            <li v-for="(step, i) in steps" :key="step.name" :class="{ complete: index > i, current: index === i }"
              :aria-current="index === i ? 'step' : undefined">
              <div class="step-line">
                <div class="step-icon"><Check v-if="index > i" /><component :is="step.icon" v-else /></div>
                {{ step.name }}
                <small v-if="index === i && job.status?.progress">{{ job.status.progress.completed }} / {{ job.status.progress.total }}
                  {{ i === 3 ? tr('档','profiles') : tr('帧','frames') }}</small>
                <small v-else-if="index === i">{{ i === 0 ? tr('等待中','Waiting') : tr('进行中','Active') }}</small>
              </div>
              <TransferBar v-if="index === i" :value="framePercent" :aria-label="step.name" />
            </li>
          </ol>
          <p v-if="job.status?.warning" class="issue"><CircleAlert />{{ tr('高清版生成失败，轻量版仍可使用。','High failed. Lite remains available.') }}</p>
          <div v-if="connection === 'retry'" role="alert" class="issue">
            <span>{{ message }}<br>{{ tr('正在自动重试，无需重新上传。','Retrying automatically. No need to upload again.') }}</span>
            <button @click="refresh"><RefreshCw />{{ tr('重新连接','Retry') }}</button>
          </div>
          <details v-if="incidents.length" class="poll-log">
            <summary>{{ tr('连接记录','Connection log') }} ({{ incidents.length }})</summary>
            <p v-for="line in incidents" :key="line">{{ line }}</p>
          </details>
          <RouterLink v-if="job.scene" class="action primary" :to="'/jobs/' + job.id + '/view'">
            <Box />{{ state === 'packing' ? tr('查看轻量版','Open Lite') : tr('查看 3D 场景','Open 3D scene') }}<ChevronRight />
          </RouterLink>
        </template>
        <RouterLink class="action secondary" to="/" @click="problem && job.forget()"><Plus />{{ tr('新建任务','New capture') }}</RouterLink>
      </section>
    </div>
  </main>
</template>
