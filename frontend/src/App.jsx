import React, { useState, useCallback } from "react";
import ReferencePanel from "./components/ReferencePanel.jsx";
import TargetImagePanel from "./components/TargetImagePanel.jsx";
import PreviewPanel from "./components/PreviewPanel.jsx";
import ControlsPanel from "./components/ControlsPanel.jsx";
import ExportDialog from "./components/ExportDialog.jsx";
import { submitFullJob, pollJobUntilDone } from "./api/client.js";

const DEFAULT_PARAMS = {
  identity_strength: 0.85,
  realism_strength: 0.75,
  restoration_strength: 0.70,
  blend_strength: 0.80,
  num_steps: 30,
  seed: -1,
};

export default function App() {
  const [referenceFiles, setReferenceFiles] = useState([]);
  const [targetFile, setTargetFile] = useState(null);
  const [targetUrl, setTargetUrl] = useState(null);

  const [mode, setMode] = useState("face_swap");
  const [params, setParams] = useState(DEFAULT_PARAMS);

  const [isProcessing, setIsProcessing] = useState(false);
  const [progress, setProgress] = useState({ pct: 0, message: "" });
  const [resultUrl, setResultUrl] = useState(null);
  const [metrics, setMetrics] = useState(null);
  const [statusMessage, setStatusMessage] = useState(
    "Ready · Load reference photos and a target image to begin."
  );
  const [showExport, setShowExport] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);

  const handleTargetChange = useCallback((file) => {
    setTargetFile(file);
    setTargetUrl(URL.createObjectURL(file));
  }, []);

  const canRun = referenceFiles.length > 0 && !!targetFile && !isProcessing;

  async function handleRun() {
    if (!canRun) return;
    setIsProcessing(true);
    setErrorMessage(null);
    setResultUrl(null);
    setMetrics(null);
    setProgress({ pct: 0, message: "Submitting job…" });
    setStatusMessage("Processing…");

    try {
      const jobId = await submitFullJob({ targetFile, referenceFiles, mode, params });

      const finalStatus = await pollJobUntilDone(jobId, (status) => {
        setProgress({ pct: status.progress_pct, message: status.progress_message });
        setStatusMessage(`[${status.progress_pct}%] ${status.progress_message}`);
      });

      setResultUrl(finalStatus.result_url);
      setMetrics(finalStatus.metrics);

      const score = finalStatus.metrics
        ? Math.round(
            (0.4 * finalStatus.metrics.identity_similarity +
              0.25 * finalStatus.metrics.face_quality +
              0.2 * finalStatus.metrics.lighting_consistency +
              0.15 * finalStatus.metrics.blend_quality) *
              100
          )
        : null;

      setStatusMessage(
        score !== null ? `✓ Processing complete — Overall score: ${score}%` : "✓ Processing complete"
      );
    } catch (err) {
      setErrorMessage(err.message || String(err));
      setStatusMessage(`✗ Failed: ${err.message || err}`);
    } finally {
      setIsProcessing(false);
    }
  }

  return (
    <div className="app-root">
      <div className="app-header">
        <span className="app-title">Face Reconstruction Studio</span>
        <span className="app-subtitle">AWS Edition</span>
      </div>

      {errorMessage && (
        <div className="error-banner">
          ⚠ {errorMessage}
          <button className="error-dismiss" onClick={() => setErrorMessage(null)}>
            ✕
          </button>
        </div>
      )}

      <div className="app-grid">
        <ReferencePanel files={referenceFiles} onFilesChange={setReferenceFiles} />
        <TargetImagePanel file={targetFile} onFileChange={handleTargetChange} />
        <PreviewPanel
          beforeUrl={targetUrl}
          afterUrl={resultUrl}
          metrics={metrics}
          onExport={() => setShowExport(true)}
        />
        <ControlsPanel
          mode={mode}
          setMode={setMode}
          params={params}
          setParams={setParams}
          onRun={handleRun}
          isProcessing={isProcessing}
          progress={progress}
          canRun={canRun}
        />
      </div>

      <div className="status-bar">{statusMessage}</div>

      {showExport && resultUrl && (
        <ExportDialog
          resultUrl={resultUrl}
          suggestedName={(targetFile?.name?.replace(/\.[^.]+$/, "") || "result") + "_reconstructed"}
          onClose={() => setShowExport(false)}
        />
      )}
    </div>
  );
}
