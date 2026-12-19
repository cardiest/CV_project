<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  Video, FolderOpen, ArrowUpFromLine, CircleHelp, X, Box, ArrowUpRight, Film, ChevronRight,
  Scan, MoveHorizontal, Layers, RotateCcw, LoaderCircle, CircleAlert, Clock3,
} from '@lucide/vue'
import classroomPhoto from '../../../samples/preview.jpg'
import BrandBar from '../BrandBar.vue'
import TransferBar from '../TransferBar.vue'
import { useJob } from '../stores/job'
import { useLibrary } from '../stores/library'
import { bytes, duration, tr } from '../ui'
import { useCapture } from './useCapture'
import { useUpload } from './useUpload'

const { file, preview, seconds, invalid, unplayable, clear, choose, metadata } = useCapture()
const { busy, error, cancelled, loaded, total, percent, trace, idle, rate, submit, reset, cancel } = useUpload()
const camera = ref<HTMLInputElement>()
const library = ref<HTMLInputElement>()
const player = ref<HTMLVideoElement>()
const hasDemo = import.meta.env.HAS_CLASSROOM
const help = ref<HTMLDialogElement>()
const job = useJob()
const libraryStore = useLibrary()
const router = useRouter()
function select(event: Event) {
  if (choose(event)) reset()
}
async function send() {
  if (!file.value || busy.value) return
  player.value?.pause()
  invalid.value = ''
  const id = await submit(file.value)
  if (id) {
    libraryStore.accept(id, file.value)
    job.open(id)
    clear()
    await router.push('/jobs/' + id)
  }
}
</script>

<template>
  <main class="mobile-page">
    <div class="mobile-inner">
      <BrandBar :library="!file">
        <button class="glass tip-button capture-help" :aria-label="tr('拍摄指南','Capture tips')" @click="help?.showModal()">
          <CircleHelp /><span>{{ tr('拍摄指南','Capture tips') }}</span>
        </button>
      </BrandBar>

      <input ref="camera" hidden type="file" accept="video/*" capture="environment" :disabled="busy" @change="select">
      <input ref="library" hidden type="file" accept="video/*" :disabled="busy" @change="select">
      <section class="capture-layout">
        <component v-if="!file" :is="hasDemo ? 'RouterLink' : 'div'" :to="hasDemo ? '/jobs/classroom/view' : undefined"
          class="scene-cover" :style="{ '--poster': 'url(' + classroomPhoto + ')' }">
          <img :src="classroomPhoto" alt="">
          <div class="scan-points"></div>
          <div class="scan-beam"></div>
          <div class="focus-frame"><i></i><i></i><i></i><i></i></div>
          <span v-if="hasDemo" class="demo-link glass"><Box />{{ tr('查看教室示例','Explore classroom') }}<ArrowUpRight /></span>
        </component>
        <div v-else class="clip-preview">
          <video ref="player" :key="preview" :src="preview" :controls="!busy" playsinline preload="metadata"
            @loadedmetadata="metadata" @error="unplayable = true"></video>
          <p v-if="unplayable">{{ tr('当前浏览器无法预览，可上传后由服务器检查。','Preview unavailable. The server can check this clip.') }}</p>
          <button v-if="!busy" class="glass remove" :aria-label="tr('移除视频','Remove video')" @click="clear"><X /></button>
        </div>

        <div class="capture-actions">
          <template v-if="!file">
            <h1>{{ tr('用视频重建','Turn video into') }} <em>3D</em>{{ tr(' 场景','') }}</h1>
            <p class="subtext">{{ tr('围绕主体缓慢移动，保持相邻画面重叠。','Move slowly around your subject. Keep it centered and overlap each view.') }}</p>
            <p v-if="invalid" class="issue" role="alert"><CircleAlert />{{ invalid }}</p>
            <div class="buttons">
              <button class="action primary" @click="camera?.click()"><Video />{{ tr('拍摄视频','Record video') }}</button>
              <button class="action secondary" @click="library?.click()"><FolderOpen />{{ tr('选择本地视频','Choose local video') }}</button>
            </div>
            <RouterLink v-if="job.id" :to="'/jobs/' + job.id" class="resume">
              <Clock3 />{{ tr('继续上次任务','Resume last job') }}<ChevronRight />
            </RouterLink>
            <p v-else class="limits">MP4 / MOV <span>·</span> {{ tr('最长 60 秒','Up to 60 s') }} <span>·</span> 200 MiB</p>
          </template>
          <template v-else>
            <h1>{{ busy ? (percent === 100 ? tr('等待服务器确认','Awaiting confirmation') : tr('正在上传视频','Uploading video')) : tr('预览视频','Review video') }}</h1>
            <div class="file-line"><Film /><span>{{ file.name }}</span>
              <small>{{ seconds ? duration(seconds) + '  ·  ' : '' }}{{ bytes(file.size) }}</small>
            </div>
            <template v-if="busy">
              <div class="sent" aria-live="polite">
                <span>{{ bytes(loaded) }}{{ total ? ' / ' + bytes(total) : '' }}</span>
                <strong v-if="percent !== null">{{ percent }}%</strong><LoaderCircle v-else class="spin" />
              </div>
              <TransferBar :value="percent" :aria-label="tr('上传进度','Upload progress')" />
              <p class="subtext">
                <template v-if="idle >= 8">
                  {{ percent === 100 ? tr('已等待确认','Waiting for confirmation') : tr('上传无进展','Upload stalled') }}
                  {{ idle }} {{ tr('秒','s') }} · {{ tr('60 秒无响应后可重试','Retry after 60 s without a response') }}
                </template>
                <template v-else>
                  <span v-if="rate && percent !== 100">{{ bytes(rate) }}/s · </span>
                  {{ tr('请保持页面打开，确认后自动进入任务页。','Keep this page open until the server confirms receipt.') }}
                </template>
              </p>
              <small v-if="idle >= 8" class="upload-trace">{{ tr('上传编号','Upload ID') }} {{ trace }}</small>
              <button class="action secondary" @click="cancel"><X />{{ tr('取消上传','Cancel upload') }}</button>
            </template>
            <template v-else>
              <p v-if="invalid || error" role="alert" class="issue"><CircleAlert />{{ invalid || error }}</p>
              <p v-else-if="cancelled" role="status" class="subtext">{{ tr('已停止上传。重试将重新发送视频，并复用已接收的任务。','Upload stopped. Retrying sends the clip again and reuses any accepted job.') }}</p>
              <p v-else class="subtext">{{ tr('确认后将上传至重建服务器，生成可交互的 3D 场景。','Upload this video to the reconstruction server to create an interactive 3D scene.') }}</p>
              <small v-if="error && trace" class="upload-trace">{{ tr('上传编号','Upload ID') }} {{ trace }}</small>
              <div class="buttons">
                <button class="action primary" :disabled="seconds > 60 || (seconds > 0 && seconds < 1)" @click="send"><ArrowUpFromLine />{{ error || cancelled ? tr('重试上传','Retry upload') : tr('上传并重建','Upload and reconstruct') }}</button>
                <div class="duo">
                  <button class="action secondary" @click="camera?.click()"><RotateCcw />{{ tr('重拍','Retake') }}</button>
                  <button class="action secondary" @click="library?.click()"><FolderOpen />{{ tr('重新选择','Replace') }}</button>
                </div>
              </div>
            </template>
          </template>
        </div>
      </section>
    </div>

    <dialog ref="help" class="help-dialog glass" aria-labelledby="tips-title" @click.self="help?.close()">
      <section>
        <div class="dialog-header">
          <h2 id="tips-title">{{ tr('拍摄指南','Capture tips') }}</h2>
          <button autofocus :aria-label="tr('关闭','Close')" @click="help?.close()"><X /></button>
        </div>
        <div class="gesture"><Scan />{{ tr('将主体放在画面中央，避免被方形裁切。','Keep the subject inside the central square.') }}</div>
        <div class="gesture"><MoveHorizontal />{{ tr('缓慢绕行，保持相邻画面重叠，避免原地转动。','Move around the subject with overlapping views. Avoid rotating in place.') }}</div>
        <div class="gesture"><Layers />{{ tr('选择光线稳定、物体静止且纹理丰富的场景。','Choose a still, textured scene with even lighting.') }}</div>
        <p>{{ tr('建议录制 10–30 秒。若浏览器未唤起相机，可用系统相机录制后选择本地视频。','Aim for 10–30 seconds. If the camera does not open, record in the camera app and select the saved video.') }}</p>
      </section>
    </dialog>
  </main>
</template>
