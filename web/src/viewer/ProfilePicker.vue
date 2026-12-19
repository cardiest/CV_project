<script setup lang="ts">
import type { Profile } from './classroom'
import { text as t, countLabel, chinese } from './text'
import { LoaderCircle } from '@lucide/vue'

defineProps<{
  profiles: Profile[]
  active?: Profile
  pending?: Profile
  disabled: boolean
  packing?: boolean
}>()
const emit = defineEmits<{ select: [profile: Profile] }>()
</script>

<template>
  <div class="profiles glass" :class="{ single: profiles.length === 1 && !packing }" role="group" :aria-label="t.qualityLabel">
    <button
      v-for="p in profiles"
      :key="p.id"
      class="profile"
      :data-profile="p.id"
      :aria-pressed="active?.id === p.id"
      :aria-busy="pending?.id === p.id"
      :disabled="disabled || pending?.id === p.id"
      @click="emit('select', p)"
    >
      <svg class="density" viewBox="0 0 32 32" fill="currentColor" aria-hidden="true">
        <template v-if="p.id === 'lite'">
          <circle v-for="i in 9" :key="i" :cx="5 + ((i - 1) % 3) * 11" :cy="5 + Math.floor((i - 1) / 3) * 11" r="3.25" />
        </template>
        <template v-else>
          <circle v-for="i in 25" :key="i" :cx="4 + ((i - 1) % 5) * 6" :cy="4 + Math.floor((i - 1) / 5) * 6" r="1.85" />
        </template>
      </svg>
      <span class="profile-label">
        <strong>{{ t[p.id] }}</strong>
        <small>{{ countLabel(p.count) }} <span>·</span> {{ (p.bytes / 1e6).toFixed(2) }} MB</small>
      </span>
    </button>
    <button v-if="profiles.length === 1 && packing" class="profile" disabled>
      <LoaderCircle class="spin" />
      <span class="profile-label"><strong>{{ t.quality }}</strong><small>{{ chinese ? '生成中' : 'Processing' }}</small></span>
    </button>
  </div>
</template>
