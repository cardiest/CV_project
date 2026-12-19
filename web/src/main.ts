import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { RouterView } from 'vue-router'
import '@fontsource-variable/manrope'
import './style.css'
import './mobile.css'
import { router } from './router'

document.documentElement.lang = navigator.language.startsWith('zh') ? 'zh-CN' : 'en'
createApp(RouterView).use(createPinia()).use(router).mount('#app')
