import { Languages } from 'lucide-react'

import { icon } from './icon'
import { language, setLanguage } from './language'

/** Switches the page to the other language; the button is written in that language. */
export function LanguageButton() {
  const other = language() === 'ar' ? 'en' : 'ar'
  return (
    <button type="button" className="quiet" lang={other} onClick={() => setLanguage(other)}>
      <Languages {...icon} />
      {other === 'ar' ? 'العربية' : 'English'}
    </button>
  )
}
