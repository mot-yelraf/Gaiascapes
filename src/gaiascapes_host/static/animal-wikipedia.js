/* Wikipedia companion for the audible recording.
 * Article text is rendered as text, keeping remote markup out of the dashboard.
 */
globalThis.animalWikipedia = (() => {
  const panel = document.getElementById("animalWikipedia");
  const button = document.getElementById("animalImageButton");
  const picture = document.getElementById("animalImage");
  const caption = document.getElementById("animalCaption");
  const credit = document.getElementById("animalImageCredit");
  const dialog = document.getElementById("animalArticle");
  const heading = document.getElementById("animalArticleTitle");
  const content = document.getElementById("animalArticleText");
  const source = document.getElementById("animalArticleSource");
  const visibility = document.getElementById("animalImageVisibility");
  const details = document.getElementById("animalImageDetails");
  visibility?.addEventListener("change", (event) => {
    details.hidden = event.target.value === "hide";
    if (details.hidden) close();
    refreshPointer();
  });
  const cache = new Map();
  let current = "";
  let currentPicture = "";
  let controller;
  let currentEvent = null;
  let pointerFrame = null;

  function drawPointer() {
    pointerFrame = null;
    const pointer = document.getElementById("animalLocationPointer");
    if (!pointer) return;
    pointer.setAttribute("hidden", "");
    panel.style.transform = "";
    if (panel.hidden || picture.hidden || !currentEvent) return;
    const west = panel.dataset.hemisphere === "west";
    const mapVisible = !document.getElementById("mapView").hidden;
    // Measure from the original grid position so repeated redraws cannot drift.
    if (mapVisible && matchMedia("(min-width: 601px)").matches) {
      const card = panel.getBoundingClientRect();
      const stage = document.querySelector("#mapView .map-stage").getBoundingClientRect();
      const gap = west ? stage.left - card.right : card.left - stage.right;
      const offset = Math.max(0, gap) / 2 * (west ? 1 : -1);
      panel.style.transform = `translateX(${offset}px)`;
    }
    const bounds = picture.getBoundingClientRect();
    const start = {x: west ? bounds.right : bounds.left, y: bounds.top + bounds.height / 2};
    const map = document.getElementById("worldMap");
    let end;
    if (mapVisible) {
      if (!Number.isFinite(currentEvent.longitude) || !Number.isFinite(currentEvent.latitude)
          || typeof projectCoordinates !== "function") return;
      const matrix = map.getScreenCTM();
      if (!matrix) return;
      const projected = projectCoordinates(currentEvent.longitude, currentEvent.latitude);
      const point = map.createSVGPoint();
      point.x = projected.x;
      point.y = projected.y;
      end = point.matrixTransform(matrix);
    } else {
      const location = document.querySelector('#dashboardView [data-status-field="background-location"]');
      if (!location) return;
      const target = location.getBoundingClientRect();
      end = {x: west ? target.left : target.right, y: target.top + target.height / 2};
    }
    const bend = start.x + (west ? 24 : -24);
    const path = `M ${start.x} ${start.y} C ${bend} ${start.y}, ${bend} ${end.y}, ${end.x} ${end.y}`;
    document.getElementById("animalLocationOutline").setAttribute("d", path);
    document.getElementById("animalLocationLine").setAttribute("d", path);
    const dot = document.getElementById("animalLocationDot");
    dot.setAttribute("cx", end.x);
    dot.setAttribute("cy", end.y);
    pointer.removeAttribute("hidden");
  }

  function refreshPointer() {
    if (pointerFrame === null && typeof requestAnimationFrame === "function") {
      pointerFrame = requestAnimationFrame(drawPointer);
    }
  }
  if (typeof ResizeObserver !== "undefined") {
    const observer = new ResizeObserver(refreshPointer);
    observer.observe(panel.closest("main"));
    observer.observe(panel);
    observer.observe(document.getElementById("worldMap"));
  }
  globalThis.addEventListener?.("resize", refreshPointer);
  globalThis.addEventListener?.("scroll", refreshPointer, true);
  picture.addEventListener("load", refreshPointer);

  function subject(event) {
    if (event?.kind === "waterfall") return event.traits?.wikipedia_title || "";
    if (!["birdsong", "frog_calls", "whale_song", "dolphin_calls", "bear_calls", "feline_calls", "canine_calls", "elephant_calls", "primate_calls"].includes(event?.kind)) return "";
    const traits = event.traits || {};
    if (traits.wikipedia_title || traits.scientific_name) return traits.wikipedia_title || traits.scientific_name;
    if (traits.common_name && traits.media_url?.startsWith("/user-recording-media/")) return traits.common_name;
    const mammal = {bear_calls: "Bear", feline_calls: "Felidae", canine_calls: "Canidae", elephant_calls: "Elephant", primate_calls: "Primate"}[event.kind];
    if (mammal) return traits.common_name || mammal;
    const title = (traits.title || "").replace(/^File:/, "");
    if (event.kind === "birdsong") return title.match(/^([A-Z][a-z]+ [a-z]+)\b/)?.[1] || "Bird vocalization";
    if (event.kind === "frog_calls") return "Frog";
    // Mixed or unidentified recordings retain a group article instead of guessing a species.
    if (/blue and fin|whale and dolphin/i.test(title)) return "Cetacean vocalization";
    const marine = ["Indo-Pacific bottlenose dolphin", "Indo-Pacific humpback dolphin",
      "Pacific white-sided dolphin", "North Atlantic right whale", "Bottlenose dolphin",
      "Humpback whale", "Blue whale", "Fin whale", "Gray whale", "Killer whale",
      "Minke whale", "Sei whale", "Sperm whale"];
    if (/Amazonian river dolphin/i.test(title)) return "Amazon river dolphin";
    return marine.find(name => title.toLowerCase().startsWith(name.toLowerCase()))
      || (event.kind === "whale_song" ? "Whale" : "Dolphin");
  }

  function close() {
    if (dialog.open) dialog.close();
    button.setAttribute("aria-expanded", "false");
  }
  button.addEventListener("click", () => {
    dialog.showModal();
    button.setAttribute("aria-expanded", "true");
    content.scrollTop = 0;
  });
  dialog.addEventListener("click", event => {
    if (!event.target.closest("a")) close();
  });
  dialog.addEventListener("close", () => button.setAttribute("aria-expanded", "false"));

  async function fetchArticle(language, title, signal, linkedLanguage) {
    const query = new URLSearchParams({action: "query", format: "json", formatversion: "2",
      origin: "*", redirects: "1", titles: title, prop: "pageimages|extracts|pageprops",
      piprop: "thumbnail|name", pithumbsize: "640", pilicense: "free", explaintext: "1"});
    if (linkedLanguage) {
      query.set("prop", query.get("prop") + "|langlinks");
      query.set("lllang", linkedLanguage);
    }
    if (language === "zh") query.set("variant", "zh-hans");
    const response = await fetch(`https://${language}.wikipedia.org/w/api.php?${query}`, {signal});
    if (!response.ok) throw new Error(uiText("HTTP {status}", {status: response.status}));
    const page = (await response.json()).query?.pages?.[0];
    return page && !page.missing && page.pageprops?.disambiguation === undefined
      ? {...page, language} : null;
  }

  async function articleFor(title, language, signal, sourceLanguage) {
    const original = await fetchArticle(sourceLanguage, title, signal, language === sourceLanguage ? null : language);
    const link = original?.langlinks?.[0]?.title;
    if (link) {
      const localized = await fetchArticle(language, link, signal).catch(error => {
        if (signal.aborted) throw error;
        return null;
      });
      if (localized?.extract) return localized;
    }
    if (!original?.extract) throw new Error(uiText("No matching article"));
    return original;
  }

  async function update(event) {
    currentEvent = event;
    refreshPointer();
    const title = subject(event);
    const articleLanguage = event?.traits?.wikipedia_language;
    const sourceLanguage = event?.kind === "waterfall" && /^[a-z]{2,3}$/.test(articleLanguage)
      ? articleLanguage : "en";
    const subjectKey = title ? `${sourceLanguage}:${title}` : "";
    const supplied = event?.traits?.picture;
    const localPicture = /^\/user-recording-media\/[0-9a-f]{64}\.(?:jpe?g|png|webp)$/.test(supplied?.url) ? supplied.url : "";
    const longitude = event?.longitude;
    const side = typeof longitude === "number" && longitude < 0 ? "west" : "east";
    panel.dataset.hemisphere = side;
    panel.closest("main").dataset.animalSide = side;
    if (subjectKey === current && localPicture === currentPicture) return;
    current = subjectKey;
    currentPicture = localPicture;
    controller?.abort();
    close();
    panel.hidden = !title;
    panel.closest("main").classList.toggle("has-animal", Boolean(title));
    picture.hidden = true;
    picture.onerror = null;
    picture.removeAttribute("src");
    credit.hidden = true;
    credit.textContent = uiText("Image credits and license");
    credit.onclick = null;
    credit.removeAttribute("href");
    button.disabled = true;
    if (!title) return;
    if (localPicture) {
      const name = event.traits.common_name || title;
      caption.textContent = name;
      picture.alt = supplied.alt || name;
      picture.src = localPicture;
      picture.hidden = false;
      picture.onerror = () => {
        picture.hidden = true;
        caption.textContent = uiText("{value1} · Image unavailable", {value1: name});
        refreshPointer();
      };
      const attribution = [supplied.creator, supplied.license, supplied.context].filter(Boolean).join(" · ");
      credit.textContent = attribution || uiText("Image source");
      if (supplied.source_url?.startsWith("https://")) credit.href = supplied.source_url;
      else if (supplied.license_url?.startsWith("https://")) credit.href = supplied.license_url;
      credit.hidden = !attribution && !credit.getAttribute("href");
      return;
    }
    caption.textContent = uiText("{value1} · Loading Wikipedia…", {value1: title});
    const requestController = new AbortController();
    controller = requestController;
    const timeout = setTimeout(() => requestController.abort(), 12000);
    try {
      const language = uiLocale.language || "en";
      const key = `${language}:${subjectKey}`;
      let page = cache.get(key);
      if (!page) {
        page = await articleFor(title, language, requestController.signal, sourceLanguage);
        cache.set(key, page);
        if (cache.size > 64) cache.delete(cache.keys().next().value);
      }
      if (current !== subjectKey || controller !== requestController) return;
      heading.textContent = page.title;
      content.textContent = page.extract;
      const articleTag = page.language === "zh" ? "zh-Hans" : page.language;
      heading.setAttribute("lang", articleTag);
      content.setAttribute("lang", articleTag);
      heading.setAttribute("dir", "auto");
      content.setAttribute("dir", "auto");
      const articleBase = page.language === "zh" ? "zh.wikipedia.org/zh-hans" : `${page.language}.wikipedia.org/wiki`;
      source.href = `https://${articleBase}/${encodeURIComponent(page.title.replaceAll(" ", "_"))}`;
      const languageFallback = page.language !== language;
      const englishFallback = languageFallback && page.language === "en";
      source.textContent = englishFallback ? uiText("Wikipedia contributors · English article and attribution")
        : uiText("Wikipedia contributors · Original article and attribution");
      const captionTitle = englishFallback ? uiText("{title} (English article)", {title: page.title}) : page.title;
      caption.textContent = uiText("{title} · Wikipedia", {title: captionTitle});
      button.disabled = false;
      button.setAttribute("aria-label", uiText("Read Wikipedia: {title}", {title: page.title}));
      // Wikipedia serves images through both its upload and thumbnail hosts.
      if (["https://upload.wikimedia.org/", "https://thumb.wikimedia.org/"]
          .some(prefix => page.thumbnail?.source?.startsWith(prefix))) {
        picture.alt = page.title;
        picture.src = page.thumbnail.source;
        picture.hidden = false;
        picture.onerror = () => {
          picture.hidden = true;
          refreshPointer();
          caption.textContent = uiText("{value1} · Image unavailable · Read Wikipedia", {value1: captionTitle});
        };
        credit.href = `https://${page.language}.wikipedia.org/wiki/${encodeURIComponent(`File:${page.pageimage}`)}`;
        credit.hidden = !page.pageimage;
        if (picture.decode) await picture.decode().catch(() => {});
      } else {
        caption.textContent = uiText("{value1} · No Wikipedia image · Read article", {value1: captionTitle});
      }
    } catch (error) {
      if (current === subjectKey && controller === requestController) {
        caption.textContent = uiText("{value1} · Wikipedia unavailable. Click to retry.", {value1: title});
        button.disabled = true;
        credit.textContent = uiText("Retry Wikipedia");
        credit.href = "#animalWikipedia";
        credit.hidden = false;
        credit.onclick = () => { current = ""; update(event); return false; };
      }
    } finally {
      clearTimeout(timeout);
      refreshPointer();
    }
  }
  return {update, subject, refreshPointer};
})();
