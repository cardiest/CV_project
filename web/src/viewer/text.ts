export const chinese = navigator.language.startsWith('zh')
export const text = chinese ? {
  lite: '轻量', quality: '高清', qualityLabel: '压缩级别',
  controls: '操作指南', close: '关闭', retry: '重试', cancel: '取消',
  fullscreen: '全屏', exit: '退出全屏', expand: '隐藏工具栏', collapse: '显示工具栏',
  plus: '放大', minus: '缩小', reset: '复位视角', loading: '正在加载',
  render: '正在绘制场景', restore: '正在恢复上一档', resetStatus: '正在复位',
  downloadError: '模型下载失败，请检查网络后重试。',
  renderError: '无法显示模型，请检查 WebGL2 支持或尝试轻量版。',
  restored: '切换失败，已恢复上一档。',
  lost: '图形上下文已丢失，请重新加载场景。',
  title: '浏览教室', orbit: '旋转', pan: '平移', zoom: '缩放', focus: '聚焦',
  touchHints: ['单指拖动', '双指拖动', '双指捏合', '轻点场景'],
  mouseHints: ['左键拖动', '右键拖动', '滚动滚轮', '点击场景'],
  touchSummary: ['单指旋转', '双指平移', '捏合缩放'],
  mouseSummary: ['左键旋转', '右键平移', '滚轮缩放'],
  switchHint: '切换底部的压缩级别，对比同一视角的细节。',
} : {
  lite: 'Lite', quality: 'High', qualityLabel: 'Compression level',
  controls: 'Controls', close: 'Close', retry: 'Retry', cancel: 'Cancel',
  fullscreen: 'Full screen', exit: 'Exit full screen', expand: 'Hide controls', collapse: 'Show controls',
  plus: 'Zoom in', minus: 'Zoom out', reset: 'Reset view', loading: 'Loading',
  render: 'Rendering scene', restore: 'Restoring previous model', resetStatus: 'Resetting view',
  downloadError: 'Download failed. Check your connection and try again.',
  renderError: 'Cannot display the model. Check WebGL2 support or try Lite.',
  restored: 'Switch failed. Previous model restored.',
  lost: 'Graphics context lost. Reload the scene to continue.',
  title: 'Explore the classroom', orbit: 'Orbit', pan: 'Pan', zoom: 'Zoom', focus: 'Focus',
  touchHints: ['Drag one finger', 'Drag two fingers', 'Pinch', 'Tap the scene'],
  mouseHints: ['Left drag', 'Right drag', 'Scroll', 'Click the scene'],
  touchSummary: ['Drag to orbit', 'Two-finger pan', 'Pinch to zoom'],
  mouseSummary: ['Drag to orbit', 'Right-drag to pan', 'Scroll to zoom'],
  switchHint: 'Switch profiles at the bottom to compare details from the same viewpoint.',
}

export const countLabel = (n: number) => chinese
  ? n / 10000 + ' 万'
  : n >= 1000000 ? n / 1000000 + 'M' : n / 1000 + 'K'
