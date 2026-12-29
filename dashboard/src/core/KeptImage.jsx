import { useEffect, useState } from "react";
import { blobUrl } from "./api.js";

// A photo Noggin kept from a capture (GET /api/brain/images/<ref>), as a small thumbnail that
// opens full size in a new tab. Shows nothing once the photo is no longer kept.
export default function KeptImage({ refId, alt = "Captured photo" }) {
  const [src, setSrc] = useState(null);
  useEffect(() => {
    let url = null, live = true;
    blobUrl(`/api/brain/images/${refId}`).then((u) => { url = u; if (live) setSrc(u); else URL.revokeObjectURL(u); }).catch(() => {});
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [refId]);
  if (!src) return null;
  return (
    <a className="kept-image" href={src} target="_blank" rel="noreferrer" title="Open the photo">
      <img src={src} alt={alt} />
    </a>
  );
}
