/**
 * API client for the Control API.
 * Reads base URL and API key from Vite env vars (set at build time).
 *
 *   VITE_API_BASE_URL=https://api.yourapp.example.com
 *   VITE_API_KEY=your-shared-secret
 */

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";
const API_KEY = import.meta.env.VITE_API_KEY || "";

function headers(extra = {}) {
  return {
    ...(API_KEY ? { "X-API-Key": API_KEY } : {}),
    ...extra,
  };
}

async function handleResponse(resp) {
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      detail = body.detail || detail;
    } catch {
      // ignore parse failure
    }
    throw new Error(detail);
  }
  return resp.json();
}

/**
 * Create a new job. Returns { job_id, upload_urls }.
 * upload_urls is a map like { target: "<presigned PUT url>", reference_0: "...", ... }
 */
export async function createJob(numReferences) {
  const form = new FormData();
  form.append("num_references", String(numReferences));

  const resp = await fetch(`${API_BASE}/jobs`, {
    method: "POST",
    headers: headers(),
    body: form,
  });
  return handleResponse(resp);
}

/**
 * Upload a single image file directly to S3 using a presigned URL.
 * No image bytes pass through our API — keeps the control tier cheap and simple.
 */
export async function uploadToPresignedUrl(presignedUrl, file) {
  const resp = await fetch(presignedUrl, {
    method: "PUT",
    headers: { "Content-Type": "image/png" },
    body: file,
  });
  if (!resp.ok) {
    throw new Error(`Upload failed (${resp.status})`);
  }
}

/**
 * Tell the control API that uploads are complete and processing should begin.
 * This wakes the GPU instance if it's stopped.
 */
export async function startProcessing(jobId, params) {
  const resp = await fetch(`${API_BASE}/jobs/${jobId}/start`, {
    method: "POST",
    headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify(params),
  });
  return handleResponse(resp);
}

/**
 * Poll job status. Returns status, progress, and a presigned result URL once completed.
 */
export async function getJobStatus(jobId) {
  const resp = await fetch(`${API_BASE}/jobs/${jobId}`, {
    headers: headers(),
  });
  return handleResponse(resp);
}

export async function deleteJob(jobId) {
  const resp = await fetch(`${API_BASE}/jobs/${jobId}`, {
    method: "DELETE",
    headers: headers(),
  });
  return handleResponse(resp);
}

export async function getInstanceStatus() {
  const resp = await fetch(`${API_BASE}/instance/status`, {
    headers: headers(),
  });
  return handleResponse(resp);
}

/**
 * High-level helper: uploads target + all reference images directly to S3,
 * then kicks off processing. Returns the job_id.
 */
export async function submitFullJob({ targetFile, referenceFiles, mode, params }) {
  const { job_id, upload_urls } = await createJob(referenceFiles.length);

  await uploadToPresignedUrl(upload_urls.target, targetFile);
  await Promise.all(
    referenceFiles.map((file, i) => uploadToPresignedUrl(upload_urls[`reference_${i}`], file))
  );

  await startProcessing(job_id, {
    mode,
    num_references: referenceFiles.length,
    ...params,
  });

  return job_id;
}

/**
 * Poll until the job reaches a terminal state (completed/failed), calling
 * onProgress with each status update along the way.
 */
export function pollJobUntilDone(jobId, onProgress, intervalMs = 2500) {
  return new Promise((resolve, reject) => {
    const tick = async () => {
      try {
        const status = await getJobStatus(jobId);
        onProgress?.(status);

        if (status.status === "completed") {
          resolve(status);
          return;
        }
        if (status.status === "failed") {
          reject(new Error(status.error || "Processing failed"));
          return;
        }
        setTimeout(tick, intervalMs);
      } catch (e) {
        reject(e);
      }
    };
    tick();
  });
}
