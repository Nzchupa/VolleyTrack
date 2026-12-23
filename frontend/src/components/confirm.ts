export interface Question {
  text: string
  /** Label of the button that does it, a verb such as "Видалити". */
  action: string
  answer: (yes: boolean) => void
}

let ask: ((question: Question) => void) | null = null

/** Called by the one ConfirmHost of the app. */
export function setConfirmHost(host: ((question: Question) => void) | null) {
  ask = host
}

/** Ask before something that cannot be undone; true when the owner agreed. */
export function confirmAction(text: string, action: string): Promise<boolean> {
  return new Promise((resolve) => {
    if (ask) {
      ask({ text, action, answer: resolve })
    } else {
      resolve(false)
    }
  })
}
