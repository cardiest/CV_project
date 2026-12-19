import { createApp } from 'vue'
import '@fontsource-variable/manrope'
import './style.css'
import ViewerView from './viewer/ViewerView.vue'
import { classroom } from './viewer/classroom'

createApp(ViewerView, { scene: classroom }).mount('#app')
