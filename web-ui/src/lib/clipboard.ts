function copyTextFallback(text: string): boolean {
  const prevFocus = document.activeElement as HTMLElement | null;
  const ta = document.createElement("textarea");
  ta.className = "sr-copy-buf";
  ta.setAttribute("readonly", "");
  ta.setAttribute("aria-hidden", "true");
  ta.tabIndex = -1;
  ta.value = text;
  document.body.appendChild(ta);
  let copied = false;
  try {
    ta.focus();
    ta.select();
    if (typeof ta.setSelectionRange === "function") {
      ta.setSelectionRange(0, text.length);
    }
    copied = Boolean(document.execCommand && document.execCommand("copy"));
  } catch {
    copied = false;
  } finally {
    ta.remove();
    if (prevFocus && typeof prevFocus.focus === "function") {
      prevFocus.focus();
    }
  }
  return copied;
}

export async function copyText(text: string): Promise<boolean> {
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      return copyTextFallback(text);
    }
  }
  return copyTextFallback(text);
}
