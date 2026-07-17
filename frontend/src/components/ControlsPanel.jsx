import React from "react";

const MODES = [
  { id: "face_swap", icon: "⇄", title: "Face Swap", desc: "Replace existing face" },
  { id: "reconstruction", icon: "⊙", title: "Reconstruct", desc: "Restore partial face" },
  { id: "full_generation", icon: "✦", title: "Generate", desc: "Create missing face" },
];

/**
 * Processing controls: mode selector, parameter sliders, run button.
 * Mirrors the desktop app's ControlsPanel.
 */
export default function ControlsPanel({
  mode,
  setMode,
  params,
  setParams,
  onRun,
  isProcessing,
  progress,
  canRun,
}) {
  function updateParam(key, value) {
    setParams((p) => ({ ...p, [key]: value }));
  }

  return (
    <div className="panel controls-panel">
      <div className="panel-header">Processing</div>

      <div className="control-group">
        <div className="control-group-title">Mode</div>
        {MODES.map((m) => (
          <button
            key={m.id}
            className={`mode-button ${mode === m.id ? "mode-button-active" : ""}`}
            onClick={() => setMode(m.id)}
            disabled={isProcessing}
          >
            <div>{m.icon} {m.title}</div>
            <div className="mode-button-desc">{m.desc}</div>
          </button>
        ))}
      </div>

      <div className="control-group">
        <div className="control-group-title">Parameters</div>
        <LabeledSlider
          label="Identity Strength"
          value={params.identity_strength}
          onChange={(v) => updateParam("identity_strength", v)}
          disabled={isProcessing}
        />
        <LabeledSlider
          label="Realism Strength"
          value={params.realism_strength}
          onChange={(v) => updateParam("realism_strength", v)}
          disabled={isProcessing}
        />
        <LabeledSlider
          label="Face Restoration"
          value={params.restoration_strength}
          onChange={(v) => updateParam("restoration_strength", v)}
          disabled={isProcessing}
        />
        <LabeledSlider
          label="Blend Strength"
          value={params.blend_strength}
          onChange={(v) => updateParam("blend_strength", v)}
          disabled={isProcessing}
        />
      </div>

      <div className="control-group">
        <div className="control-group-title">Generation</div>
        <div className="spin-row">
          <label>Steps</label>
          <input
            type="number"
            min={10}
            max={100}
            value={params.num_steps}
            onChange={(e) => updateParam("num_steps", Number(e.target.value))}
            disabled={isProcessing}
          />
        </div>
        <div className="spin-row">
          <label>Seed</label>
          <input
            type="number"
            min={-1}
            value={params.seed}
            onChange={(e) => updateParam("seed", Number(e.target.value))}
            disabled={isProcessing}
            placeholder="Random"
          />
        </div>
      </div>

      {isProcessing && (
        <div className="progress-block">
          <div className="progress-bar-track">
            <div className="progress-bar-fill" style={{ width: `${progress?.pct ?? 0}%` }} />
          </div>
          <div className="status-label">{progress?.message ?? ""}</div>
        </div>
      )}

      {!isProcessing ? (
        <button className="btn btn-run" onClick={onRun} disabled={!canRun}>
          ▶ Process
        </button>
      ) : (
        <button className="btn btn-danger" disabled>
          Processing…
        </button>
      )}
    </div>
  );
}

function LabeledSlider({ label, value, onChange, disabled }) {
  return (
    <div className="slider-row">
      <span className="slider-label">{label}</span>
      <input
        type="range"
        min={0}
        max={100}
        value={Math.round(value * 100)}
        onChange={(e) => onChange(Number(e.target.value) / 100)}
        disabled={disabled}
        className="control-slider"
      />
      <span className="slider-value">{Math.round(value * 100)}%</span>
    </div>
  );
}
