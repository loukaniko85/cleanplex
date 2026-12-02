import { createContext, useContext, useEffect, useMemo, type ReactNode } from 'react'
import { en, type PluralForms } from './en'

export type Lang = 'en'
export type Dir = 'ltr'
export type TranslationKey = keyof typeof en
export type TranslationVars = Record<string, string | number>
export type TranslateFn = (key: TranslationKey, vars?: TranslationVars) => string

export { en }

const PLURAL_RULES = new Intl.PluralRules('en')
export const INTL_LOCALE = 'en-US'

function resolvePlural(entry: PluralForms, count: number): string {
  const category = PLURAL_RULES.select(count) as keyof PluralForms
  return entry[category] ?? entry.other
}

export function translate(lang: Lang, key: TranslationKey, vars?: TranslationVars): string {
  void lang
  const entry = en[key]
  const template = typeof entry === 'string'
    ? entry
    : resolvePlural(entry, Number(vars?.count ?? 0))
  if (!vars) return template
  return template.replace(/\{(\w+)\}/g, (match, name) => (
    Object.prototype.hasOwnProperty.call(vars, name) ? String(vars[name]) : match
  ))
}

function toDate(value: Date | number | string): Date | null {
  const d = value instanceof Date ? value : new Date(value)
  return Number.isNaN(d.getTime()) ? null : d
}

export function formatNumberFor(_lang: Lang, value: number, options?: Intl.NumberFormatOptions): string {
  return new Intl.NumberFormat(INTL_LOCALE, options).format(value)
}

export function formatDateFor(_lang: Lang, value: Date | number | string, options?: Intl.DateTimeFormatOptions): string {
  const d = toDate(value)
  if (!d) return ''
  return new Intl.DateTimeFormat(INTL_LOCALE, options).format(d)
}

export function formatDateTimeFor(_lang: Lang, value: Date | number | string, options?: Intl.DateTimeFormatOptions): string {
  const d = toDate(value)
  if (!d) return ''
  return new Intl.DateTimeFormat(
    INTL_LOCALE,
    options ?? { year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit' },
  ).format(d)
}

export function formatTimeFor(_lang: Lang, value: Date | number | string, options?: Intl.DateTimeFormatOptions): string {
  const d = toDate(value)
  if (!d) return ''
  return new Intl.DateTimeFormat(
    INTL_LOCALE,
    options ?? { hour: 'numeric', minute: '2-digit', second: '2-digit' },
  ).format(d)
}

export interface I18nContextValue {
  lang: Lang
  dir: Dir
  t: TranslateFn
  formatNumber: (value: number, options?: Intl.NumberFormatOptions) => string
  formatDate: (value: Date | number | string, options?: Intl.DateTimeFormatOptions) => string
  formatDateTime: (value: Date | number | string, options?: Intl.DateTimeFormatOptions) => string
  formatTime: (value: Date | number | string, options?: Intl.DateTimeFormatOptions) => string
}

const CONTEXT_VALUE: I18nContextValue = {
  lang: 'en',
  dir: 'ltr',
  t: (key, vars) => translate('en', key, vars),
  formatNumber: (value, options) => formatNumberFor('en', value, options),
  formatDate: (value, options) => formatDateFor('en', value, options),
  formatDateTime: (value, options) => formatDateTimeFor('en', value, options),
  formatTime: (value, options) => formatTimeFor('en', value, options),
}

const I18nContext = createContext<I18nContextValue>(CONTEXT_VALUE)

export function I18nProvider({ children }: { children: ReactNode }) {
  useEffect(() => {
    document.documentElement.lang = 'en'
    document.documentElement.dir = 'ltr'
  }, [])
  return <I18nContext.Provider value={CONTEXT_VALUE}>{children}</I18nContext.Provider>
}

export function useT(): I18nContextValue {
  return useContext(I18nContext)
}
