import { useEffect, useState } from "react"

// The app's one tooltip. Every title="..." shows as this themed tooltip instead of the browser's own one, which waits
// about a second, ignores the theme and is tiny. Mounted once, in App, so a tooltip is just a title attribute.
//
// Rules: a title only names an icon-only control, or shows text that is cut off (truncate). No title that repeats the
// visible text or explains the obvious. Icon-only buttons carry the same text in aria-label.
//
// Look and timing: after 300ms, under the element and centered on it (above it near the bottom of the window), kept
// inside the window. While it shows, the title moves to data-title so the browser shows nothing, and moves back when
// the pointer leaves. An iframe keeps its title: it only names the iframe for screen readers.

const DELAY_MS = 300
const GAP = 6

type Tip = { text: string; left: number; right: number; y: number; above: boolean }

export default function TitleTooltips() {
  const [tip, setTip] = useState<Tip | null>(null)

  useEffect(() => {
    let target: Element | null = null
    let timer = 0

    function hide() {
      window.clearTimeout(timer)
      if (target !== null) {
        // If React set a new title meanwhile, keep that one.
        if (!target.hasAttribute("title")) {
          target.setAttribute("title", target.getAttribute("data-title") ?? "")
        }
        target.removeAttribute("data-title")
        target = null
      }
      setTip(null)
    }

    function onOver(event: MouseEvent) {
      // data-title too: that is the element whose title is moved out right now.
      const element = event.target instanceof Element ? event.target.closest("[title], [data-title]") : null
      if (element === target) {
        return
      }
      hide()
      const text = element?.getAttribute("title") ?? ""
      if (element === null || element.tagName === "IFRAME" || text.trim() === "") {
        return
      }
      target = element
      element.setAttribute("data-title", text)
      element.removeAttribute("title")
      timer = window.setTimeout(() => {
        const box = element.getBoundingClientRect()
        const above = box.bottom > window.innerHeight - 80
        setTip({ text: text, left: box.left, right: box.right, y: above ? box.top - GAP : box.bottom + GAP, above: above })
      }, DELAY_MS)
    }

    function onLeave(event: MouseEvent) {
      if (event.relatedTarget === null) {
        hide()
      }
    }

    document.addEventListener("mouseover", onOver)
    document.addEventListener("mouseout", onLeave)
    document.addEventListener("mousedown", hide)
    document.addEventListener("keydown", hide)
    document.addEventListener("wheel", hide, { passive: true })
    return () => {
      hide()
      document.removeEventListener("mouseover", onOver)
      document.removeEventListener("mouseout", onLeave)
      document.removeEventListener("mousedown", hide)
      document.removeEventListener("keydown", hide)
      document.removeEventListener("wheel", hide)
    }
  }, [])

  if (tip === null) {
    return null
  }
  // Centered on the element. Near a window edge (max-w-xs is 320px, half is 160) it lines up with the element's edge
  // instead, so it stays inside the window.
  const middle = (tip.left + tip.right) / 2
  let left: number | undefined = middle
  let right: number | undefined = undefined
  let shift = "-translate-x-1/2"
  if (middle < 168) {
    left = Math.max(tip.left, 8)
    shift = ""
  } else if (middle > window.innerWidth - 168) {
    left = undefined
    right = Math.max(window.innerWidth - tip.right, 8)
    shift = ""
  }
  return (
    <div
      role="tooltip"
      className={"pointer-events-none fixed z-[100] w-max max-w-xs rounded-md border bg-popover px-2 py-1 text-xs whitespace-pre-line text-popover-foreground shadow-overlay " + shift}
      style={{
        left: left,
        right: right,
        top: tip.above ? undefined : tip.y,
        bottom: tip.above ? window.innerHeight - tip.y : undefined,
      }}
    >
      {tip.text}
    </div>
  )
}
