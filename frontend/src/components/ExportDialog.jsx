import React, { useState } from "react";

/**
 * Simple export modal — downloads the result image as PNG/JPEG/WebP.
 * The browser already handles "save as" via the download attribute,
 * so unlike the desktop app we don't need a native file dialog.
 */
export default function ExportDialog({ resultUrl, suggestedName, onClose }) {
  const [format, setFormat] = useState("png");
  const [quality, setQuality] = useState(95);

  async function handleSave() {
    const resp = await fetch(resultUrl);
    const blob = await resp.blob();

    // Re-encode to the chosen format/quality using a canvas (result comes back as PNG from the API)
    const img = await blobToImage(blob);
    const canvas = document.createElement("canvas");
    canvas.width = img.width;
    canvas.height = img.height;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(img, 0, 0);

    const mime = format === "jpeg" ? "image/jpeg" : format === "webp" ? "image/webp" : "image/png";
    canvas.toBlob(
      (outBlob) => {
        const url = URL.createObjectURL(outBlob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${suggestedName}.${format}`;
        a.click();
        URL.revokeObjectURL(url);
        onClose();
      },
      mime,
      format === "png" ? undefined : quality / 100
    );
  }

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-dialog" onClick={(e) => e.stopPropagation()}>
        <h3>Export Image</h3>

        <label className="modal-label">Format</label>
        <select value={format} onChange={(e) => setFormat(e.target.value)} className="modal-select">
          <option value="png">PNG (lossless)</option>
          <option value="jpeg">JPEG (smaller)</option>
          <option value="webp">WebP (efficient)</option>
        </select>

        {format !== "png" && (
          <>
            <label className="modal-label">Quality: {quality}</label>
            <input
              type="range"
              min={1}
              max={100}
              value={quality}
              onChange={(e) => setQuality(Number(e.target.value))}
            />
          </>
        )}

        <div className="modal-buttons">
          <button className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button className="btn btn-action" onClick={handleSave}>Save…</button>
        </div>
      </div>
    </div>
  );
}

function blobToImage(blob) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = URL.createObjectURL(blob);
  });
}
