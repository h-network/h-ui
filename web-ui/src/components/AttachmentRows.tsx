import { Download, FileText } from "lucide-solid";
import { For, Show } from "solid-js";
import type { AttachmentRef } from "../lib/types";

function fileType(item: AttachmentRef): string {
  const name = item.filename.toLowerCase();
  const mime = item.mime_type.toLowerCase();
  const ext = name.includes(".") ? name.split(".").pop() || "" : "";
  if (mime === "image/png" || ext === "png") return "PNG";
  if (mime === "image/jpeg" || ext === "jpg" || ext === "jpeg") return "JPEG";
  if (mime === "image/webp" || ext === "webp") return "WEBP";
  if (mime === "image/gif" || ext === "gif") return "GIF";
  if (mime === "image/svg+xml" || ext === "svg") return "SVG";
  if (mime === "application/pdf" || ext === "pdf") return "PDF";
  if (mime.includes("zip") || ["zip", "gz", "tgz"].includes(ext)) return "ZIP";
  if (mime.startsWith("text/csv") || ext === "csv") return "CSV";
  if (mime.includes("html") || ["html", "htm"].includes(ext)) return "HTML";
  if (mime.includes("javascript") || ["js", "mjs"].includes(ext)) return "JS";
  if (ext) return ext.slice(0, 6).toUpperCase();
  return "FILE";
}

function humanSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

function scriptable(item: AttachmentRef): boolean {
  const mime = item.mime_type.toLowerCase();
  const ext = item.filename.toLowerCase().split(".").pop() || "";
  return mime.includes("svg") || mime.includes("html") || mime.includes("javascript")
    || mime.includes("xml") || ["svg", "html", "htm", "js", "mjs", "xml"].includes(ext);
}

export function AttachmentRows(props: {
  items?: AttachmentRef[];
  direction?: "in" | "out";
  unavailableIds?: Set<string>;
  onDownload: (item: AttachmentRef) => void;
}) {
  return (
    <Show when={props.items?.length}>
      <div class={`attachment-rows is-${props.direction || "out"}`} aria-label="Attachments">
        <For each={props.items}>{(item) => {
          const unavailable = () => props.unavailableIds?.has(item.attachment_id) || false;
          return <div class={`attachment-row ${unavailable() ? "is-unavailable" : ""}`}>
            <span class="attachment-type" aria-hidden="true"><FileText size={15} /></span>
            <span class="attachment-meta">
              <strong>{item.filename}</strong>
              <small>{humanSize(item.size_bytes)}</small>
              <Show when={scriptable(item)}><small class="attachment-safe-note">No inline preview</small></Show>
            </span>
            <span class="attachment-badges">
              <span class="attachment-type-badge">{fileType(item)}</span>
              <span class="attachment-direction">{item.direction === "in" ? "IN" : "OUT"}</span>
            </span>
            <button type="button" class="attachment-download" disabled={unavailable()}
              onClick={() => props.onDownload(item)}
              aria-label={unavailable() ? `${item.filename}: no longer available` : `Download ${item.filename}`}>
              <Download size={14} aria-hidden="true" /> {unavailable() ? "No longer available" : "Download"}
            </button>
          </div>;
        }}</For>
      </div>
    </Show>
  );
}
