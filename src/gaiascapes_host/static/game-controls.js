/* Session playback and per-tile answer visibility, shared by both views. */
(() => {
  const buttons = document.querySelectorAll("[data-playback-action]");
  const toggle = document.getElementById("playButton");
  const previous = document.getElementById("previousButton");
  const playIcon = toggle.querySelector('[data-playback-icon="play"]');
  const pauseIcon = toggle.querySelector('[data-playback-icon="pause"]');
  const status = document.getElementById("playbackControlStatus");
  let playing = false;
  let canGoBack = false;
  let pending = false;

  function refresh() {
    toggle.setAttribute("aria-label", uiText(playing ? "Pause Gaiascapes" : "Play Gaiascapes"));
    toggle.title = uiText(playing ? "Pause" : "Play");
    playIcon.toggleAttribute("hidden", playing);
    pauseIcon.toggleAttribute("hidden", !playing);
    previous.disabled = !canGoBack;
    buttons.forEach(button => {
      button.setAttribute("aria-disabled", String(pending || button.disabled));
    });
  }
  globalThis.gaiascapesControls = {
    setPlaying(active, previousAvailable) {
      playing = Boolean(active);
      canGoBack = Boolean(previousAvailable);
      refresh();
    },
    showError(detail) { status.textContent = detail; },
  };
  buttons.forEach(button => button.addEventListener("click", async () => {
    if (pending || button.disabled) return;
    const action = button.dataset.playbackAction;
    pending = true;
    status.textContent = "";
    refresh();
    try {
      if (action === "toggle" && playing) await stopPlayback();
      else {
        if (action === "next") status.textContent = uiText("Loading next recording…");
        if (action === "previous") status.textContent = uiText("Loading previous recording…");
        if (await startPlayback(action === "toggle" ? null : action)) status.textContent = "";
      }
    } catch (error) {
      status.textContent = error.message;
      await updateStatus();
    } finally {
      pending = false;
      refresh();
    }
  }));
  refresh();

  const selectors = Array.from(document.querySelectorAll("[data-status-visibility]"));
  selectors.forEach((selector) => {
    selector.addEventListener("change", (event) => {
      selectors.filter(other => other.dataset.statusVisibility === selector.dataset.statusVisibility)
        .forEach((other) => {
          other.querySelectorAll('input[type="radio"]').forEach((input) => {
            input.checked = input.value === event.target.value;
          });
          other.closest(".status-card").removeAttribute("title");
          document.getElementById(other.getAttribute("aria-controls")).hidden = event.target.value === "hide";
        });
    });
  });
  // The first status request may have finished before this script loaded.
  updateStatus();
})();
