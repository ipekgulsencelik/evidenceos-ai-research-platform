/** Browser adapter for a user-initiated local download. */
import type { TextDownloadArtifact } from "./citation-download";

export function downloadTextArtifact(artifact: TextDownloadArtifact): void {
  const url = URL.createObjectURL(new Blob([artifact.text], { type: artifact.mimeType }));
  try {
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = artifact.filename;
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
