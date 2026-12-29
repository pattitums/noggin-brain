import { createPortal } from "react-dom";
import useSheet from "./useSheet.js";

// A dialog: a bottom sheet on a phone, a centred card on a wider screen. Esc, Back, a tap
// outside or (on a phone) a swipe down closes it. It's drawn at the end of the page, so a pop-up
// opened from inside another sheet still covers the whole screen.
export default function Sheet({ title, onClose, children, accent }) {
  const { sheetProps } = useSheet(onClose);

  return createPortal(
    <div className="sheet-backdrop modal" onClick={onClose}>
      <div className="sheet" role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}
        {...sheetProps} style={{ ...(accent ? { borderTop: `4px solid ${accent}` } : {}), ...sheetProps.style }}>
        <div className="sheet-grip" />
        <div className="sheet-head">
          <h2>{title}</h2>
          <button type="button" className="ghost small" onClick={onClose} aria-label="Close">✕</button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  );
}
