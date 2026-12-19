<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import {
  CircleHelp, Maximize, Minimize, Minus, Plus, RotateCcw, X, LoaderCircle,
  Mouse, Hand, Orbit, Move, ZoomIn, Scan, AlertCircle, Eye, EyeOff, ArrowLeft, Navigation,
} from '@lucide/vue'
import type { Scene } from './classroom'
import SplatViewer from './SplatViewer.vue'
import ProfilePicker from './ProfilePicker.vue'
import { useProfile } from './useProfile'
import { text as t, chinese } from './text'

const { scene } = defineProps<{ scene: Scene, back: string, packing?: boolean, disconnected?: boolean }>()
defineEmits<{ reconnect: [] }>()
const { viewer, phase, progress, active, pending, canMove, select, lost, cancel, error, retry, reset } = useProfile(scene)
const help = ref<HTMLDialogElement>()
const full = ref(false)
const canFullscreen = ref(document.fullscreenEnabled)
const touch = window.matchMedia('(pointer: coarse)').matches
const hints = touch ? t.touchHints : t.mouseHints
const mode = ref<'fly' | 'orbit'>('fly')
const flying = computed(() => mode.value === 'fly')
const summary = computed(() => flying.value
  ? (touch ? t.flyTouch : t.flyMouse)
  : (touch ? t.touchSummary : t.mouseSummary))
const actions = computed(() => flying.value ? t.flyActions : [t.orbit, t.pan, t.zoom, t.focus])
const icons = [Orbit, Move, ZoomIn, Scan]
const working = computed(() => phase.value !== 'failed' && phase.value !== 'ready')
const status = computed(() => {
  if (phase.value === 'reset') return t.resetStatus
  if (phase.value === 'restore') return t.restore
  if (phase.value === 'download' && pending.value) return t.loading + ' ' + t[pending.value.id] + ' ' + progress.value + '%'
  return t.render
})
const failure = computed(() => {
  if (error.value === 'lost') return t.lost
  if (error.value === 'render') return active.value ? t.restored : t.renderError
  return t.downloadError
})
const fullLabel = computed(() => canFullscreen.value ? (full.value ? t.exit : t.fullscreen) : (full.value ? t.collapse : t.expand))

function syncFullscreen() {
  full.value = !!document.fullscreenElement
}
async function fullscreen() {
  if (!canFullscreen.value) {
    full.value = !full.value
    return
  }
  try {
    if (document.fullscreenElement) await document.exitFullscreen()
    else await document.documentElement.requestFullscreen()
  } catch {
    canFullscreen.value = false
    full.value = true
  }
}

document.documentElement.lang = chinese ? 'zh-CN' : 'en'
document.addEventListener('fullscreenchange', syncFullscreen)
onBeforeUnmount(() => document.removeEventListener('fullscreenchange', syncFullscreen))
</script>

<template>
  <main class="viewer" :class="{ immersive: !canFullscreen && full, blocked: !canMove }">
    <SplatViewer ref="viewer" v-model:mode="mode" :initial="scene.camera" @lost="lost" />
    <div class="scrim"></div>

    <header>
      <div class="brand">
        <RouterLink class="glass icon-button" :to="back" :aria-label="chinese ? '返回' : 'Back'"><ArrowLeft /></RouterLink>
        <div>
          <h1>{{ scene.name }}</h1>
          <span>3DGS VIEWER</span>
        </div>
      </div>
      <div class="tools">
        <button class="glass help" :aria-label="t.controls" @click="help?.showModal()">
          <CircleHelp /><span>{{ t.controls }}</span>
        </button>
        <button class="glass" :aria-label="fullLabel" :title="fullLabel" @click="fullscreen">
          <component :is="canFullscreen ? (full ? Minimize : Maximize) : (full ? Eye : EyeOff)" />
        </button>
      </div>
    </header>

    <aside v-if="active" class="navigation">
      <button class="glass mode-switch" :data-mode="mode" :disabled="!canMove"
        :title="flying ? t.toOrbit : t.toFly" :aria-label="flying ? t.toOrbit : t.toFly"
        @click="mode = flying ? 'orbit' : 'fly'">
        <component :is="flying ? Navigation : Orbit" />
        <span>{{ flying ? t.fly : t.orbitMode }}</span>
      </button>
      <div class="zoom glass">
        <button :disabled="!canMove" :aria-label="t.plus" :title="t.plus" @click="viewer?.zoom(-120)"><Plus /></button>
        <button :disabled="!canMove" :aria-label="t.minus" :title="t.minus" @click="viewer?.zoom(120)"><Minus /></button>
      </div>
      <button class="glass home" :disabled="!canMove" :title="t.reset" :aria-label="t.reset" @click="reset">
        <RotateCcw />
      </button>
    </aside>

    <div class="feedback" :class="{ central: !active }" aria-live="polite">
      <button v-if="disconnected && active && !working && !error" class="message glass" @click="$emit('reconnect')">
        {{ chinese ? '进度更新中断，点击重连' : 'Status offline. Reconnect' }}
      </button>
      <div v-if="working" class="message glass" role="status">
        <LoaderCircle class="spin" />
        <span>{{ status }}</span>
        <button v-if="active && phase === 'download'" :aria-label="t.cancel" @click="cancel"><X /></button>
      </div>
      <div v-else-if="error" class="message glass failure" role="alert">
        <AlertCircle /><span>{{ failure }}</span><button @click="retry">{{ t.retry }}</button>
        <button v-if="active" :aria-label="t.close" @click="error = null"><X /></button>
      </div>
    </div>

    <footer>
      <div v-if="active" class="hints" aria-hidden="true">
        <component :is="touch ? Hand : Mouse" />
        <span v-for="label in summary" :key="label">{{ label }}</span>
      </div>
      <ProfilePicker
        :profiles="scene.profiles" :active="active" :pending="pending"
        :disabled="working && phase !== 'download'" :packing="packing" @select="select"
      />
    </footer>

    <dialog ref="help" class="help-dialog glass" aria-labelledby="help-title" @click.self="help?.close()">
      <section>
        <div class="dialog-header">
          <h2 id="help-title">{{ t.title }}</h2>
          <button autofocus :aria-label="t.close" @click="help?.close()"><X /></button>
        </div>
        <div v-for="(action, i) in actions" :key="action" class="gesture">
          <component :is="icons[i]" />
          <span>{{ action }}</span><span>{{ hints[i] }}</span>
        </div>
        <p>{{ t.modeHint }}</p>
        <p>{{ t.switchHint }}</p>
      </section>
    </dialog>
  </main>
</template>
