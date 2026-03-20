/**
 * API per la configurazione del backend (cambio modalità local/api)
 */
import service from './index'

/**
 * Ottieni la modalità corrente del backend
 */
export function getBackendMode() {
  return service.get('/api/config/mode')
}

/**
 * Imposta la modalità del backend
 * @param {'local'|'api'} mode
 */
export function setBackendMode(mode) {
  return service.post('/api/config/mode', { mode })
}
