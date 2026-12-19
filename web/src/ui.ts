import { chinese } from './viewer/text'

export const tr = (zh: string, en: string) => chinese ? zh : en
export const bytes = (n: number) => n >= 1000000 ? (n / 1e6).toFixed(2) + ' MB' : Math.round(n / 1000) + ' KB'
export const duration = (seconds: number) =>
  [Math.floor(seconds / 60), Math.floor(seconds % 60)].map(n => String(n).padStart(2, '0')).join(':')
