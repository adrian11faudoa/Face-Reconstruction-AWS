import React, { useRef, useState } from "react";

/**
 * Reference photo gallery with drag-and-drop, mirrors the desktop app's ReferencePanel.
 */
export default function ReferencePanel({ files, onFilesChange }) {
  const inputRef = useRef(null);
  const [isDragOver, setIsDragOver] = useState(false);

  function handleFiles(fileList) {
    const accepted = Array.from(fileList).filter((f) => f.type.startsWith("image/"));
    if (accepted.length) {
      onFilesChange([...files, ...accepted]);
    }
  }

  function handleDrop(e) {
    e.preventDefault();
    setIsDragOver(false);
    handleFiles(e.dataTransfer.files);
  }

  function removeAt(index) {
    onFilesChange(files.filter((_, i) => i !== index));
  }

  return (
    <div className="panel reference-panel">
      <div className="panel-header">Reference Photos</div>
      <div className="panel-subtitle">Faces to learn identity from</div>

      <button className="btn btn-action" onClick={() => inputRef.current?.click()}>
        ＋ Add Images
      </button>
      <input
        ref={inputRef}
        type="file"
        accept="image/*"
        multiple
        hidden
        onChange={(e) => handleFiles(e.target.files)}
      />

      <div
        className={`drop-zone ${isDragOver ? "drop-zone-active" : ""} ${files.length ? "drop-zone-hidden" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragOver(true);
        }}
        onDragLeave={() => setIsDragOver(false)}
        onDrop={handleDrop}
      >
        ⊕ Drop reference photos here
        <br />
        or click Add Images
      </div>

      <div className="thumbnail-grid">
        {files.map((file, i) => (
          <ThumbnailCard key={i} file={file} onRemove={() => removeAt(i)} />
        ))}
      </div>

      <div className="status-label">
        {files.length === 0
          ? "No reference photos"
          : `${files.length} reference photo${files.length > 1 ? "s" : ""}`}
      </div>

      {files.length > 0 && (
        <button className="btn btn-danger" onClick={() => onFilesChange([])}>
          Clear All
        </button>
      )}
    </div>
  );
}

function ThumbnailCard({ file, onRemove }) {
  const [url] = useState(() => URL.createObjectURL(file));

  return (
    <div className="thumbnail-card">
      <img src={url} alt={file.name} className="thumbnail-image" />
      <div className="thumbnail-label">
        {file.name.length > 14 ? file.name.slice(0, 12) + "…" : file.name}
      </div>
      <button className="thumbnail-remove" onClick={onRemove}>
        ✕
      </button>
    </div>
  );
}
