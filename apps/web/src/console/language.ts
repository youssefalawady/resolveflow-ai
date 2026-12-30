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
export const locale = () => (language() === 'ar' ? 'ar-EG-u-nu-latn' : 'en-GB')

export const STATES: Record<string, Text> = {
  INTAKE: ['INTAKE', 'تسجيل'],
  INVESTIGATE: ['INVESTIGATE', 'تحقيق'],
  RECONCILE: ['RECONCILE', 'مطابقة'],
  PROPOSE: ['PROPOSE', 'تجهيز الحلول'],
  AWAITING_AGREEMENT: ['AWAITING AGREEMENT', 'مستني موافقة العميل'],
  EXECUTE: ['EXECUTE', 'تنفيذ'],
  RESOLVED: ['RESOLVED', 'اتحلّت'],
  ESCALATED: ['ESCALATED', 'محتاجة موظف'],
}

export const ISSUES: Record<string, Text> = {
  damaged: ['damaged', 'وصل تالف'],
  missing_item: ['missing item', 'قطعة ناقصة'],
  wrong_item: ['wrong item', 'منتج غلط'],
  late: ['late', 'متأخر'],
  undelivered: ['not delivered', 'ما وصلش'],
  refund_request: ['refund request', 'طلب استرجاع'],
  duplicate_charge: ['charged twice', 'اتخصم مرتين'],
  other: ['other', 'حاجة تانية'],
}

export const REMEDIES: Record<string, Text> = {
  refund: ['refund', 'استرجاع الفلوس'],
  replacement: ['replacement', 'استبدال'],
  status_update: ['status update', 'متابعة التوصيل'],
  store_credit: ['store credit', 'رصيد في المتجر'],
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
