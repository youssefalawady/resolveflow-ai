import { language, setLanguage } from './language'

/** Switches the page to the other language; the button is written in that language. */
export function LanguageButton() {
  const other = language() === 'ar' ? 'en' : 'ar'
  return (
    <button type="button" className="language" lang={other} onClick={() => setLanguage(other)}>
      🌐 {other === 'ar' ? 'العربية' : 'English'}
    </button>
  )
}
