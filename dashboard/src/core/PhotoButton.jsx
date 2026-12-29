import { useRef } from "react";
import Icon from "./Icon.jsx";
import useMedia from "./useMedia.js";

// Photo buttons, the same as the capture box's: a camera button that takes a photo (phones and
// tablets only; a computer has no camera to open) and a photos button that picks saved photos
// from the library (camera roll) or the files. `onFiles(files)` gets the chosen files.
export default function PhotoButton({ onFiles, disabled, max = 4 }) {
  const touch = useMedia("(pointer: coarse)");
  const camera = useRef(null);
  const library = useRef(null);
  const got = (e) => { if (e.target.files.length) onFiles([...e.target.files].slice(0, max)); e.target.value = ""; };

  return (
    <>
      {touch && (
        <button type="button" className="ghost icon-only" disabled={disabled} title="Take a photo" aria-label="Take a photo"
          onClick={() => camera.current.click()}><Icon name="camera" size={20} /></button>
      )}
      <button type="button" className="ghost icon-only" disabled={disabled} title="Choose photos" aria-label="Choose photos"
        onClick={() => library.current.click()}><Icon name="image" size={20} /></button>
      <input ref={camera} type="file" accept="image/*" capture="environment" hidden onChange={got} />
      <input ref={library} type="file" accept="image/*" multiple hidden onChange={got} />
    </>
  );
}
