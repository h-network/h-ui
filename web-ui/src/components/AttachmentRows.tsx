import { Download, FileText } from "lucide-solid";
import { For, Show } from "solid-js";
import type { AttachmentRef } from "../lib/types";

export function AttachmentRows(props: { items?: AttachmentRef[]; onDownload: (item: AttachmentRef) => void }) {
  return (
    <Show when={props.items?.length}>
      <div class="attachment-rows" aria-label="Attachments">
        <For each={props.items}>{(item) => <div class="attachment-row">
          <span class="attachment-type" aria-hidden="true"><FileText size={15} /></span>
          <span class="attachment-meta"><strong>{item.filename}</strong><small>{item.mime_type} · {(item.size_bytes / (1024 * 1024)).toFixed(2)} MiB</small></span>
          <button type="button" class="attachment-download" onClick={() => props.onDownload(item)} aria-label={`Download ${item.filename}`}><Download size={14} /> Download</button>
        </div>}</For>
      </div>
    </Show>
  );
}
