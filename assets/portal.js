const copyButton = document.querySelector("[data-copy]");
if (copyButton) {
  const source = document.getElementById(copyButton.dataset.copy);
  const status = copyButton.closest("section").querySelector('[role="status"]');
  if (copyButton.dataset.page) {
    history.replaceState(null, "", copyButton.dataset.page);
    window.addEventListener("pagehide", () => {
      source.defaultValue = source.value = "";
    });
  }
  copyButton.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(source.value);
      status.textContent = copyButton.dataset.copied;
    } catch {
      source.focus();
      source.select();
      status.textContent = copyButton.dataset.fallback;
    }
  });
}
