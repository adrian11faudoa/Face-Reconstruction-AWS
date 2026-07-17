import React, { useRef, useState } from "react";

/**
 * Before/after comparison with a draggable split slider, plus quality metrics.
 * Mirrors the desktop app's PreviewPanel.
 */
export default function PreviewPanel({ beforeUrl, afterUrl, metrics, onExport }) {
  const [split, setSplit] = useState(50);
  const containerRef = useRef(null);
  const dragging = useRef(false);

  function updateSplitFromClientX(clientX) {
    const rect = containerRef.current.getBoundingClientRect();
    const pct = ((clientX - rect.left) / rect.width) * 100;
    setSplit(Math.max(2, Math.min(98, pct)));
  }

  function handleMouseDown(e) {
    dragging.current = true;
    updateSplitFromClientX(e.clientX);
  }
  function handleMouseMove(e) {
    if (dragging.current) updateSplitFromClientX(e.clientX);
  }
  function handleMouseUp() {
    dragging.current = false;
  }

  return (
    <div className="panel preview-panel">
      <div className="panel-header-row">
        <div className="panel-header">Preview</div>
        {afterUrl && (
          <button className="btn btn-action" onClick={onExport}>
            ⬇ Export
          </button>
        )}
      </div>

      <div
        ref={containerRef}
        className="comparison-view"
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onMouseLeave={handleMouseUp}
      >
        {!beforeUrl && !afterUrl ? (
          <div className="comparison-empty">No result yet</div>
        ) : (
          <>
            {beforeUrl && (
              <div className="comparison-layer" style={{ clipPath: `inset(0 ${100 - split}% 0 0)` }}>
                <img src={beforeUrl} alt="before" />
                <span className="comparison-label comparison-label-left">BEFORE</span>
              </div>
            )}
            {afterUrl && (
              <div className="comparison-layer" style={{ clipPath: `inset(0 0 0 ${split}%)` }}>
                <img src={afterUrl} alt="after" />
                <span className="comparison-label comparison-label-right">AFTER</span>
              </div>
            )}
            <div className="comparison-divider" style={{ left: `${split}%` }}>
              <div className="comparison-handle">⇔</div>
            </div>
          </>
        )}
      </div>

      <input
        type="range"
        min={0}
        max={100}
        value={split}
        onChange={(e) => setSplit(Number(e.target.value))}
        className="split-slider"
      />

      {metrics && (
        <div className="metrics-frame">
          <Metric label="Identity" value={metrics.identity_similarity} />
          <Metric label="Quality" value={metrics.face_quality} />
          <Metric label="Lighting" value={metrics.lighting_consistency} />
          <Metric label="Blend" value={metrics.blend_quality} />
        </div>
      )}
    </div>
  );
}

function Metric({ label, value }) {
  const pct = Math.round((value ?? 0) * 100);
  const color = pct >= 75 ? "#4CAF50" : pct >= 50 ? "#FF9800" : "#F44336";
  return (
    <div className="metric-col">
      <div className="metric-value" style={{ color }}>{pct}%</div>
      <div className="metric-name">{label}</div>
    </div>
  );
}
