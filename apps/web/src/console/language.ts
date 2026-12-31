import { useSyncExternalStore } from 'react'

export type Language = 'ar' | 'en'

const LANGUAGE_KEY = 'resolveflow.language'
const listeners = new Set<() => void>()

/** The language picked on the page. Until one is picked, the store is Arabic and staff English. */
export function language(): Language {
  const saved = localStorage.getItem(LANGUAGE_KEY)
  if (saved === 'ar' || saved === 'en') return saved
  return /^\/(staff|cases)/.test(window.location.pathname) ? 'en' : 'ar'
}

export function setLanguage(next: Language): void {
  localStorage.setItem(LANGUAGE_KEY, next)
  listeners.forEach((listener) => listener())
}

/** Used once, at the top of the app: the whole page is drawn again when the language changes. */
export function useLanguage(): Language {
  return useSyncExternalStore((listener) => {
    listeners.add(listener)
    return () => listeners.delete(listener)
  }, language)
}

/** The text in the page's language. */
export const t = (english: string, arabic: string): string =>
  language() === 'ar' ? arabic : english

export type Text = [english: string, arabic: string]

/** A known code in the page's language; an unknown one is shown as it is. */
export function label(names: Record<string, Text>, code: string | null | undefined): string {
  const name = names[code ?? '']
  return name ? t(...name) : (code ?? '')
}

export const direction = () => (language() === 'ar' ? 'rtl' : 'ltr')
/** Typed text picks its own direction; an empty field follows the page. */
export const typed = (value: string) => (value ? 'auto' : direction())
/** How many of a product. Isolated in Arabic, where the sign would jump to the other side. */
export const times = (count: number) => t(`×${count}`, `\u2066×${count}\u2069`)
export const locale = () => (language() === 'ar' ? 'ar-EG-u-nu-latn' : 'en-GB')

export const STATES: Record<string, Text> = {
  INTAKE: ['Intake', 'تسجيل'],
  INVESTIGATE: ['Investigate', 'تحقيق'],
  RECONCILE: ['Reconcile', 'مطابقة'],
  PROPOSE: ['Propose', 'تجهيز الحلول'],
  AWAITING_AGREEMENT: ['Awaiting agreement', 'مستني موافقة العميل'],
  EXECUTE: ['Execute', 'تنفيذ'],
  RESOLVED: ['Resolved', 'اتحلّت'],
  ESCALATED: ['Needs a person', 'محتاجة موظف'],
}

export const ISSUES: Record<string, Text> = {
  damaged: ['Damaged', 'وصل تالف'],
  missing_item: ['Missing item', 'قطعة ناقصة'],
  wrong_item: ['Wrong item', 'منتج غلط'],
  late: ['Late', 'متأخر'],
  undelivered: ['Not delivered', 'ما وصلش'],
  refund_request: ['Refund request', 'طلب استرجاع'],
  duplicate_charge: ['Charged twice', 'اتخصم مرتين'],
  other: ['Other', 'حاجة تانية'],
}

export const REMEDIES: Record<string, Text> = {
  refund: ['Refund', 'استرجاع الفلوس'],
  replacement: ['Replacement', 'استبدال'],
  status_update: ['Status update', 'متابعة التوصيل'],
  store_credit: ['Store credit', 'رصيد في المتجر'],
}

export const DELIVERIES: Record<string, Text> = {
  PENDING: ['Being prepared', 'بنجهّزه'],
  IN_TRANSIT: ['On the way', 'في الطريق'],
  DELIVERED: ['Delivered', 'وصل'],
  LOST: ['Being traced', 'بندوّر عليه'],
}

const PRODUCTS: Record<string, string> = {
  'Electric kettle (pro)': 'غلاية كهربا برو',
  'Electric kettle': 'غلاية كهربا',
  'Desk lamp': 'لمبة مكتب',
  'Bluetooth speaker': 'سماعة بلوتوث',
}

export const product = (description: string) => t(description, PRODUCTS[description] ?? description)
