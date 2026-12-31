/** An order number on a small shipping label, wherever an order is named. */
export function OrderTag({ number }: { number: string }) {
  return (
    <span className="order-tag" dir="ltr">
      {number}
    </span>
  )
}

/** The store's mark: the same label, blank. */
export function Mark() {
  return (
    <svg className="mark" viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
      <path
        fill="currentColor"
        fillRule="evenodd"
        d="M8.2 4H20a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H8.2a2 2 0 0 1-1.5-.7l-5-6a2 2 0 0 1 0-2.6l5-6A2 2 0 0 1 8.2 4ZM7.5 10.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6Z"
      />
    </svg>
  )
}
