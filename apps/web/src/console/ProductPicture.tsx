import { Package } from 'lucide-react'
import type { ReactNode } from 'react'

function Metal({ id, tones }: { id: string; tones: string[] }) {
  return (
    <linearGradient id={id} x1="0" x2="1" y1="0" y2="0">
      {tones.map((tone, index) => (
        <stop key={index} offset={index / (tones.length - 1)} stopColor={tone} />
      ))}
    </linearGradient>
  )
}

const Shadow = ({ x = 120, width = 72 }: { x?: number; width?: number }) => (
  <ellipse cx={x} cy="204" rx={width} ry="6" fill="#22201c" opacity="0.16" />
)

const KETTLE = (
  <>
    <defs>
      <Metal id="steel" tones={['#8d8f8d', '#ecece8', '#c6c8c5', '#f7f7f4', '#b4b6b3', '#7f817f']} />
    </defs>
    <Shadow />
    <path d="M158 94C206 90 208 174 164 174" fill="none" stroke="#2b2926" strokeWidth="13" strokeLinecap="round" />
    <path d="M94 88 64 78l-6 8 32 34Z" fill="#a9aba8" />
    <path d="M78 191 88 94q2-12 14-12h44q12 0 14 12l10 97Z" fill="url(#steel)" />
    <path d="M94 82q30-20 60 0Z" fill="#2b2926" />
    <rect x="117" y="62" width="14" height="11" rx="4" fill="#2b2926" />
    <rect x="120" y="112" width="8" height="58" rx="4" fill="#5d7d84" opacity="0.6" />
    <path d="M120 142h8v24a4 4 0 0 1-8 0Z" fill="#3f6a74" opacity="0.7" />
    <rect x="66" y="190" width="116" height="13" rx="5" fill="#2b2926" />
  </>
)

const KETTLE_PRO = (
  <>
    <defs>
      <Metal id="enamel" tones={['#16302a', '#47705f', '#24463a', '#2f5548', '#112620']} />
    </defs>
    <Shadow width={76} />
    <path d="M88 172C44 164 76 108 44 82" fill="none" stroke="#24463a" strokeWidth="10" strokeLinecap="round" />
    <path d="M162 120h26q12 0 12 12v44" fill="none" stroke="#b2814f" strokeWidth="11" strokeLinecap="round" />
    <path d="m80 190 11-74q2-12 14-12h44q12 0 14 12l11 74Z" fill="url(#enamel)" />
    <rect x="99" y="96" width="56" height="9" rx="4.5" fill="#112620" />
    <rect x="119" y="82" width="16" height="14" rx="5" fill="#b2814f" />
    <rect x="62" y="189" width="130" height="14" rx="5" fill="#1d1c1a" />
    <rect x="112" y="193" width="28" height="6" rx="2" fill="#e8b26a" />
  </>
)

const LAMP = (
  <>
    <defs>
      <Metal id="clay" tones={['#8d3f25', '#cf6f4b', '#b4532f', '#7d351e']} />
      <linearGradient id="light" x1="0" x2="0" y1="0" y2="1">
        <stop offset="0" stopColor="#ffd98a" stopOpacity="0.75" />
        <stop offset="1" stopColor="#ffd98a" stopOpacity="0" />
      </linearGradient>
    </defs>
    <path d="m122 104-20 98h104l-22-98Z" fill="url(#light)" />
    <Shadow x={82} width={48} />
    <path d="M80 194 58 122l84-62" fill="none" stroke="#3a342d" strokeWidth="6" strokeLinecap="round" strokeLinejoin="round" />
    <circle cx="58" cy="122" r="7" fill="#3a342d" />
    <path d="M42 194q0-9 38-9t38 9v4q0 5-38 5t-38-5Z" fill="url(#clay)" />
    <path d="M137 62q1-16 17-16t17 16l14 42h-64Z" fill="url(#clay)" />
    <ellipse cx="153" cy="104" rx="32" ry="6" fill="#ffeec4" />
  </>
)

const SPEAKER = (
  <>
    <defs>
      <Metal id="cloth" tones={['#94601a', '#d29a45', '#c0842d', '#c98f3a', '#855414']} />
      <pattern id="weave" width="4" height="4" patternUnits="userSpaceOnUse">
        <circle cx="1" cy="1" r="0.8" fill="#fff" opacity="0.28" />
        <circle cx="3" cy="3" r="0.8" fill="#3b2505" opacity="0.32" />
      </pattern>
    </defs>
    <Shadow width={74} />
    <path d="M78 112c4-44 80-44 84 0" fill="none" stroke="#5b3a22" strokeWidth="8" strokeLinecap="round" />
    <rect x="50" y="100" width="140" height="102" rx="24" fill="#2b2926" />
    <rect x="56" y="106" width="128" height="86" rx="18" fill="url(#cloth)" />
    <rect x="56" y="106" width="128" height="86" rx="18" fill="url(#weave)" />
    <circle cx="78" cy="112" r="6" fill="#c9c7c0" />
    <circle cx="162" cy="112" r="6" fill="#c9c7c0" />
  </>
)

/** Each drawing, its middle, and its size beside the others: they stand on one shelf. */
const PICTURES: [RegExp, ReactNode, middle: number, scale: number][] = [
  [/KETTLE-PRO/, KETTLE_PRO, 122, 0.86],
  [/KETTLE/, KETTLE, 130, 0.9],
  [/LAMP/, LAMP, 112, 1.08],
  [/SPEAKER/, SPEAKER, 120, 0.74],
]

const FLOOR = 204 // where every drawing touches the shelf

function frame(middle: number, scale: number): string {
  const [width, height] = [200 / scale, 176 / scale]
  return `${middle - width / 2} ${FLOOR - height} ${width} ${height}`
}

/** A drawing of the product; a parcel for one that has no drawing. Alone, it fills its frame. */
export function ProductPicture({ sku, alone = false }: { sku: string; alone?: boolean }) {
  const found = PICTURES.find(([match]) => match.test(sku))
  return (
    <span className="product__picture" aria-hidden="true">
      {found ? <svg viewBox={frame(found[2], alone ? 1 : found[3])}>{found[1]}</svg> : <Package size={64} strokeWidth={1} />}
    </span>
  )
}
