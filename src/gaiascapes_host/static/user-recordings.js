/* Import a catalog or append a recording through the Sound Sources tiles. */
(() => {
  const dialog = document.getElementById("recordingEntryDialog");
  const form = document.getElementById("recordingEntryForm");
  const importFields = document.getElementById("recordingImportFields");
  const localFields = document.getElementById("recordingLocalFields");
  const catalogFile = form.elements.namedItem("catalog");
  const summary = document.getElementById("recordingImportSummary");
  const status = document.getElementById("recordingEntryStatus");
  const submit = document.getElementById("recordingEntrySubmit");
  const close = document.getElementById("recordingEntryClose");
  const mib = 1024 * 1024;
  let selection;
  let busy = false;

  document.querySelectorAll("[data-recording-action]").forEach((button) => {
    button.addEventListener("click", () => {
      selection = button.dataset;
      const importing = selection.recordingAction === "import";
      form.reset();
      importFields.hidden = importFields.disabled = !importing;
      localFields.hidden = localFields.disabled = importing;
      summary.textContent = "";
      status.textContent = "";
      document.getElementById("recordingEntryTile").textContent = selection.recordingLabel;
      document.getElementById("recordingEntryTitle").textContent = importing ? uiText("Import catalog") : uiText("Add local sound/picture");
      submit.textContent = importing ? uiText("Import recordings") : uiText("Add recording");
      submit.disabled = false;
      dialog.showModal();
    });
  });

  async function readCatalog(file) {
    if (!file || file.size > mib) throw new Error(uiText("Choose a catalog JSON file up to 1 MiB."));
    let catalog;
    try {
      catalog = JSON.parse(await file.text());
    } catch {
      throw new Error(uiText("Choose a valid JSON catalog."));
    }
    if (catalog?.format_version !== 1 || !Array.isArray(catalog.recordings)
        || !catalog.recordings.length || catalog.recordings.length > 100) {
      throw new Error(uiText("Choose a version 1 Gaiascapes catalog with 1–100 recordings."));
    }
    if (catalog.recordings.some((entry) => entry?.kind !== selection.recordingKind)) {
      throw new Error(uiText("This catalog must contain only recordings for {value1}.", {value1: selection.recordingLabel}));
    }
    return catalog;
  }

  catalogFile.addEventListener("change", async () => {
    const file = catalogFile.files[0];
    summary.textContent = "";
    status.textContent = "";
    if (!file) return;
    try {
      const entries = (await readCatalog(file)).recordings;
      if (catalogFile.files[0] === file) {
        const pictured = entries.filter((entry) => entry.picture).length;
        const label = entries.length === 1 ? uiText("recording") : uiText("recordings");
        summary.textContent = uiText("{value1} {value2} · {value3} with pictures", {value1: entries.length, value2: label, value3: pictured});
      }
    } catch (error) {
      if (catalogFile.files[0] === file) status.textContent = error.message;
    }
  });

  function checkMedia(file, image) {
    const url = URL.createObjectURL(file);
    const player = document.createElement(image ? "img" : "audio");
    return new Promise((resolve, reject) => {
      const unavailable = () => reject(new Error(image ? uiText("The picture could not be opened.") : uiText("The audio could not be opened.")));
      const pending = setTimeout(unavailable, 10000);
      const ready = () => {
        const duration = player.duration;
        if (!image && (!Number.isFinite(duration) || duration <= 0)) unavailable();
        else resolve(duration);
      };
      player.onerror = unavailable;
      if (image) player.onload = ready;
      else {
        player.preload = "metadata";
        player.onloadedmetadata = ready;
      }
      player.src = url;
      player.addEventListener("error", () => clearTimeout(pending), {once: true});
      player.addEventListener(image ? "load" : "loadedmetadata", () => clearTimeout(pending), {once: true});
    }).finally(() => {
      player.removeAttribute("src");
      URL.revokeObjectURL(url);
    });
  }

  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", (event) => {
    if (busy) event.preventDefault();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy || !selection) return;
    busy = true;
    close.disabled = submit.disabled = true;
    const importing = selection.recordingAction === "import";
    status.textContent = importing ? uiText("Checking and downloading catalog media…") : uiText("Checking and saving the recording…");
    try {
      let body;
      const headers = {};
      if (importing) {
        body = JSON.stringify(await readCatalog(catalogFile.files[0]));
        headers["Content-Type"] = "application/json";
      } else {
        body = new FormData(form);
        const sound = body.get("sound");
        const picture = body.get("picture");
        if (!sound.size || sound.size > 64 * mib || !picture.size || picture.size > 10 * mib) {
          throw new Error(uiText("Choose audio up to 64 MiB and a picture up to 10 MiB."));
        }
        const [duration] = await Promise.all([checkMedia(sound, false), checkMedia(picture, true)]);
        body.set("duration_seconds", String(duration));
      }
      const response = await fetch(`/api/recordings/catalog/${selection.recordingKind}/${selection.recordingAction}`, {
        method: "POST", headers, body,
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? uiText(result.detail) : uiText("Unable to save the recording."));
      const skipped = result.skipped ? " " + uiText("{count} already in the catalog.", {count: result.skipped}) : "";
      status.textContent = uiText("Added {value1} {value2}.{value3}", {value1: result.added, value2: result.added === 1 ? uiText("recording") : uiText("recordings"), value3: skipped});
      form.reset();
      summary.textContent = "";
      document.dispatchEvent(new Event("user-recordings-changed"));
    } catch (error) {
      status.textContent = error.message;
    } finally {
      busy = false;
      close.disabled = submit.disabled = false;
    }
  });
})();
