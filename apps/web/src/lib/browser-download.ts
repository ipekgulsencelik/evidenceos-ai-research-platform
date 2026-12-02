/** Browser adapter for a user-initiated local download. */
import type { TextDownloadArtifact } from "./citation-download";

import type { DocxArtifact } from "./docx-citation";

export function downloadTextArtifact(artifact: TextDownloadArtifact): void {
  downloadBlob(artifact.filename, new Blob([artifact.text], { type: artifact.mimeType }));
}

export function downloadDocxArtifact(artifact: DocxArtifact): void {
  downloadBlob(artifact.filename, new Blob([artifact.bytes], { type: artifact.mimeType }));
}

function downloadBlob(filename: string, blob: Blob): void {
  const url = URL.createObjectURL(blob);
  try {
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    try {
      anchor.click();
    } finally {
      anchor.remove();
    }
  } finally {
    // Delay revocation until the browser has consumed the object URL.
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
