<script setup lang="ts">
import ViewerView from './ViewerView.vue'
import { classroom } from './classroom'
</script>

<template>
  <ViewerView :scene="classroom" back="/" />
</template>
