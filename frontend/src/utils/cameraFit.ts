import { useCallback, useEffect, useRef } from 'react'

/**
 * Fits a 4:3 camera box inside its dialog so the whole window (title, messages,
 * camera, buttons) shows without scrolling on any screen: the box gets the height
 * the rest of the window leaves, and is never wider than that allows.
 * Use the returned callback as the camera box's ref.
 */
export const useCameraFit = () => {
  const cleanup = useRef<(() => void) | null>(null)
  useEffect(() => () => cleanup.current?.(), [])
  return useCallback((box: HTMLElement | null) => {
    cleanup.current?.()
    cleanup.current = null
    const paper = box?.closest<HTMLElement>('.MuiDialog-paper')
    const content = box?.closest<HTMLElement>('.MuiDialogContent-root')
    if (!box || !paper || !content) return
    const fit = () => {
      const style = getComputedStyle(paper)
      const margins = Math.max(parseFloat(style.marginTop) + parseFloat(style.marginBottom), paper.classList.contains('MuiDialog-paperFullScreen') ? 0 : 48)
      let rest = 0
      for (const child of Array.from(paper.children)) if (child !== content) rest += (child as HTMLElement).offsetHeight
      const others = content.scrollHeight - box.offsetHeight
      const room = window.innerHeight - margins - rest - others - 6
      const width = `${Math.max(160, Math.floor(room * 4 / 3))}px`
      if (box.style.maxWidth !== width) box.style.maxWidth = width
    }
    const resize = new ResizeObserver(fit)
    const watch = () => { resize.disconnect(); resize.observe(paper); Array.from(content.children).forEach(c => resize.observe(c)) }
    const mutations = new MutationObserver(() => { watch(); fit() })
    mutations.observe(content, { childList: true, subtree: true, characterData: true })
    window.addEventListener('resize', fit)
    watch()
    fit()
    cleanup.current = () => { resize.disconnect(); mutations.disconnect(); window.removeEventListener('resize', fit) }
  }, [])
}
