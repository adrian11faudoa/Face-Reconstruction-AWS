import React, { useRef, useState } from "react";

/**
 * Target image viewer with drag-and-drop. Mirrors the desktop app's TargetImagePanel.
 * (Zoom/pan is handled with native CSS — simpler than the desktop's QGraphicsView
 * since the browser already gives us pinch-zoom and scroll for free with overflow.)
 */
export default function TargetImagePanel({ file, onFileChange }) {
  const inputRef = useRef(null);
  const [isDragOver, setIsDragOver] = useState(false);
  const [url, setUrl] = useState(null);
  const [dims, setDims] = useState(null);

  function setFile(f) {
    if (!f) return;
    onFileChange(f);
    const objUrl = URL.createObjectURL(f);
    setUrl(objUrl);
    const img = new Image();
    img.onload = () => setDims({ w: img.width, h: img.height });
    img.src = objUrl;
  }

  function handleDrop(e) {
    e.preventDefault();
    setIsDragOver(false);
    const f = e.dataTransfer.files?.[0];
    if (f && f.type.startsWith("image/")) setFile(f);
  }

  return (
    <div className="panel target-panel">
      <div className="panel-header-row">
        <div className="panel-header">Target Image</div>
        <button className="btn btn-secondary" onClick={() => inputRef.current?.click()}>
          Open
        </button>
      </div>
      <input
        ref={inputRef}
        type="file"
        accept="image/*"
        hidden
        onChange={(e) => setFile(e.target.files?.[0])}
      />

      {!url ? (
        <div
          className={`drop-zone ${isDragOver ? "drop-zone-active" : ""}`}
          style={{ minHeight: 300 }}
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragOver(true);
          }}
          onDragLeave={() => setIsDragOver(false)}
          onDrop={handleDrop}
        >
          ⊕ Drop target image here
          <br />
          or click Open
        </div>
      ) : (
        <div className="image-view">
          <img src={url} alt="target" className="contained-image" />
        </div>
      )}

      <div className="status-label">
        {dims ? `${file?.name} — ${dims.w}×${dims.h}px` : "No image loaded"}
      </div>
    </div>
  );
}
