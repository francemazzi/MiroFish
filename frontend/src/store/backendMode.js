/**
 * Store reattivo per la modalità backend (local / api)
 * Persiste la scelta in localStorage e la sincronizza con il backend
 */
import { reactive } from 'vue'

const STORAGE_KEY = 'mirofish-backend-mode'

const state = reactive({
  mode: localStorage.getItem(STORAGE_KEY) || 'local', // 'local' | 'api'
  modelName: '',
  loading: false
})

export function getBackendMode() {
  return state.mode
}

export function setBackendMode(mode) {
  if (mode !== 'local' && mode !== 'api') return
  state.mode = mode
  localStorage.setItem(STORAGE_KEY, mode)
}

export function setModelName(name) {
  state.modelName = name
}

export function setLoading(val) {
  state.loading = val
}

export default state
