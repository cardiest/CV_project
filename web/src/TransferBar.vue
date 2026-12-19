<script setup lang="ts">
import { Progress } from 'vant'
import 'vant/es/progress/style'
defineProps<{ value: number | null }>()
</script>

<template>
  <div class="transfer" :class="{ moving: value === null }" role="progressbar"
    :aria-valuenow="value ?? undefined" aria-valuemin="0" aria-valuemax="100">
    <Progress :percentage="value ?? 32" :show-pivot="false" color="var(--lime)" track-color="#ffffff1a" stroke-width="6" />
  </div>
</template>
