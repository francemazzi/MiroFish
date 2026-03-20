import { createI18n } from 'vue-i18n'
import it from './it.json'
import zh from './zh.json'
import en from './en.json'

const savedLocale = localStorage.getItem('mirofish-locale') || 'it'

const i18n = createI18n({
  legacy: false,
  locale: savedLocale,
  fallbackLocale: 'en',
  messages: { it, zh, en }
})

export function setLocale(locale) {
  i18n.global.locale.value = locale
  localStorage.setItem('mirofish-locale', locale)
}

export function getLocale() {
  return i18n.global.locale.value
}

export default i18n
