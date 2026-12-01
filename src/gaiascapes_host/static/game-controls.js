/* Session playback and per-tile answer visibility, shared by both views. */
(() => {
  const buttons = document.querySelectorAll("[data-playback-action]");
  const toggle = document.getElementById("playButton");
  const previous = document.getElementById("previousButton");
  const playIcon = toggle.querySelector('[data-playback-icon="play"]');
  const pauseIcon = toggle.querySelector('[data-playback-icon="pause"]');
  const status = document.getElementById("playbackControlStatus");
  const recent = document.getElementById("recentRecordings");
  const recentList = document.getElementById("recentRecordingList");
  let recentSignature = "";
  let playing = false;
  let canGoBack = false;
  let randomBackground = false;
  let pending = false;

  function refresh() {
    toggle.setAttribute("aria-label", uiText(playing ? "Pause Gaiascapes" : "Play Gaiascapes"));
    toggle.title = uiText(playing ? "Pause" : "Play");
    playIcon.toggleAttribute("hidden", playing);
    pauseIcon.toggleAttribute("hidden", !playing);
    previous.disabled = !canGoBack;
    buttons.forEach(button => {
      if (button.dataset.playbackAction === "next") {
        const title = uiText(randomBackground ? "Play next sound" : "Play next recording");
        button.setAttribute("aria-label", title);
        button.title = title;
      }
      button.setAttribute("aria-disabled", String(pending || button.disabled));
    });
    recentList?.querySelectorAll("button").forEach(button => {
      button.disabled = pending;
    });
  }

  function renderRecent(recordings) {
    if (!recentList) return;
    const signature = JSON.stringify(recordings);
    if (signature === recentSignature) return;
    recentSignature = signature;
    recent.hidden = recordings.length === 0;
    if (recent.hidden) recent.open = false;
    recentList.replaceChildren(...recordings.map(recording => {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = [recording.title, recording.place].filter(Boolean).join(" · ");
      if (!button.textContent) button.textContent = uiText("Play recording");
      button.addEventListener("click", () => playAction("recent", recording.media_url));
      item.append(button);
      return item;
    }));
  }
  globalThis.gaiascapesControls = {
    setPlaying(active, previousAvailable, random = false, recordings = []) {
      playing = Boolean(active);
      canGoBack = Boolean(previousAvailable);
      randomBackground = Boolean(random);
      renderRecent(recordings);
      refresh();
    },
    showError(detail) { status.textContent = detail; },
  };
  async function playAction(action, mediaUrl) {
    if (pending) return;
    pending = true;
    status.textContent = "";
    refresh();
    try {
      if (action === "toggle" && playing) await stopPlayback();
      else {
        if (action === "next") status.textContent = uiText(randomBackground ? "Loading next sound…" : "Loading next recording…");
        if (action === "previous") status.textContent = uiText("Loading previous recording…");
        if (await startPlayback(action === "toggle" ? null : action, mediaUrl)) {
          status.textContent = "";
          if (action === "recent") {
            recent.open = false;
            recent.querySelector("summary").focus();
          }
        }
      }
    } catch (error) {
      status.textContent = error.message;
      await updateStatus();
    } finally {
      pending = false;
      refresh();
    }
  }
  buttons.forEach(button => button.addEventListener("click", () => {
    if (!button.disabled) return playAction(button.dataset.playbackAction);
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
