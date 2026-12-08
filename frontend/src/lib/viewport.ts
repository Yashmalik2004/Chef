/**
 * Keeps the app sized to the part of the screen the user can actually see.
 *
 * - Sets `--app-height` on <html> to the visual viewport height, so the layout
 *   shrinks above an on-screen keyboard (iOS Safari overlays the keyboard and
 *   does not resize the page; Android Chrome resizes it via
 *   `interactive-widget=resizes-content` in index.html, and this agrees).
 * - Toggles the `kb-open` class on <html> while a text field is focused and the
 *   keyboard takes up screen space. CSS uses it through the `typing:` and `short:`
 *   variants (see index.css) to hide decorative parts and keep the input visible.
 * - Keeps the focused field in view after the keyboard opens or the screen rotates.
 *
 * Pinch-zoom also shrinks the visual viewport; it is ignored so zooming in never
 * squashes the layout.
 */

const KEYBOARD_MIN_PX = 120; // a smaller loss of height is browser chrome, not a keyboard

function isEditable(el: Element | null): boolean {
  if (!el) return false;
  if (el instanceof HTMLTextAreaElement) return !el.readOnly && !el.disabled;
  if (el instanceof HTMLInputElement) {
    const nonText = ['button', 'checkbox', 'radio', 'range', 'color', 'file', 'submit', 'reset', 'image', 'hidden'];
    return !nonText.includes(el.type) && !el.readOnly && !el.disabled;
  }
  return (el as HTMLElement).isContentEditable === true;
}

export function installViewportTracking(): () => void {
  const vv = window.visualViewport;
  const root = document.documentElement;
  let baseline = 0; // tallest visible height seen at the current width (keyboard closed)
  let baselineWidth = window.innerWidth;
  let frame = 0;

  const update = () => {
    frame = 0;
    const zoomed = vv ? vv.scale > 1.01 : false;
    if (zoomed) return; // pinch-zoom: leave the layout alone
    const height = vv ? vv.height : window.innerHeight;
    if (Math.abs(window.innerWidth - baselineWidth) > 1) { // rotation or resize: start over
      baselineWidth = window.innerWidth;
      baseline = 0;
    }
    const typing = isEditable(document.activeElement);
    if (!typing || height > baseline) baseline = Math.max(height, typing ? baseline : 0);
    const keyboard = typing && baseline - height >= KEYBOARD_MIN_PX;

    root.style.setProperty('--app-height', `${Math.round(height)}px`);
    const was = root.classList.contains('kb-open');
    root.classList.toggle('kb-open', keyboard);

    if (keyboard) {
      // iOS scrolls the whole page to reveal the field; the app already fits the
      // visible area, so undo that and scroll only the field's own container.
      if (window.scrollY !== 0) window.scrollTo(0, 0);
      if (!was) {
        const el = document.activeElement as HTMLElement | null;
        window.setTimeout(() => el?.scrollIntoView({ block: 'nearest', inline: 'nearest' }), 60);
      }
    }
  };
  const schedule = () => { if (!frame) frame = window.requestAnimationFrame(update); };
  const onFocusOut = () => window.setTimeout(schedule, 50); // let focus settle on the next field

  update();
  vv?.addEventListener('resize', schedule);
  vv?.addEventListener('scroll', schedule);
  window.addEventListener('resize', schedule);
  window.addEventListener('orientationchange', schedule);
  document.addEventListener('focusin', schedule);
  document.addEventListener('focusout', onFocusOut);

  return () => {
    vv?.removeEventListener('resize', schedule);
    vv?.removeEventListener('scroll', schedule);
    window.removeEventListener('resize', schedule);
    window.removeEventListener('orientationchange', schedule);
    document.removeEventListener('focusin', schedule);
    document.removeEventListener('focusout', onFocusOut);
    if (frame) window.cancelAnimationFrame(frame);
    root.classList.remove('kb-open');
    root.style.removeProperty('--app-height');
  };
}

/** True on phones and tablets (no hover, coarse pointer). */
export const isTouchDevice = (): boolean =>
  typeof window !== 'undefined' && window.matchMedia('(hover: none) and (pointer: coarse)').matches;
