<template>
  <div class="mode-switcher">
    <button
      :class="['mode-btn', { active: modeState.mode === 'local' }]"
      @click="switchMode('local')"
      :disabled="modeState.loading"
      :title="$t('nav.modeLocalTitle')"
    >
      {{ $t('nav.modeLocal') }}
    </button>
    <button
      :class="['mode-btn', { active: modeState.mode === 'api' }]"
      @click="switchMode('api')"
      :disabled="modeState.loading"
      :title="$t('nav.modeApiTitle')"
    >
      {{ $t('nav.modeApi') }}
    </button>
  </div>
</template>

<script setup>
import { onMounted } from 'vue'
import modeState, { setBackendMode as setLocalMode, setModelName, setLoading } from '../store/backendMode'
import { getBackendMode, setBackendMode as setRemoteMode } from '../api/config'

async function switchMode(mode) {
  if (modeState.mode === mode || modeState.loading) return
  setLoading(true)
  try {
    const res = await setRemoteMode(mode)
    setLocalMode(mode)
    if (res.data?.llm_model) {
      setModelName(res.data.llm_model)
    }
  } catch (err) {
    console.error('Failed to switch backend mode:', err)
  } finally {
    setLoading(false)
  }
}

onMounted(async () => {
  try {
    const res = await getBackendMode()
    if (res.data?.mode) {
      setLocalMode(res.data.mode)
    }
    if (res.data?.llm_model) {
      setModelName(res.data.llm_model)
    }
  } catch {
    // Backend non raggiungibile, usa il valore locale
  }
})
</script>

<style scoped>
.mode-switcher {
  display: flex;
  align-items: center;
  background: #F5F5F5;
  border-radius: 4px;
  padding: 2px;
  gap: 2px;
}

.mode-btn {
  border: none;
  background: transparent;
  padding: 4px 10px;
  font-family: 'JetBrains Mono', monospace;
  font-size: 11px;
  font-weight: 600;
  color: #999;
  border-radius: 3px;
  cursor: pointer;
  transition: all 0.2s;
  white-space: nowrap;
  letter-spacing: 0.3px;
}

.mode-btn:hover:not(:disabled) {
  color: #666;
  background: #E8E8E8;
}

.mode-btn.active {
  background: #000;
  color: #FFF;
}

.mode-btn:disabled {
  cursor: wait;
  opacity: 0.5;
}
</style>
