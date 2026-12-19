<script setup lang="ts">
import { ArrowLeft, Library } from '@lucide/vue'
import { tr } from './ui'
defineProps<{ back?: boolean, library?: boolean }>()
</script>

<template>
  <header class="mobile-bar">
    <div class="brand">
      <RouterLink v-if="back" to="/" class="glass icon-button" :aria-label="tr('返回首页','Home')"><ArrowLeft /></RouterLink>
      <img v-else src="/mark.svg" width="36" height="40" alt="">
      <div><b>SplatCam</b><span>MOBILE 3DGS</span></div>
    </div>
    <div class="bar-actions">
      <RouterLink v-if="library" to="/library" class="glass tip-button library-link"><Library />{{ tr('任务仓库','Library') }}</RouterLink>
      <slot />
    </div>
  </header>
</template>
