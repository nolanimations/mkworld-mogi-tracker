// OBS overlay
(() => {
  "use strict";
  const params = new URLSearchParams(location.search);
  if (window.parent !== window) window.parent.postMessage("mkw-overlay-ready", "*");
  const root = document.getElementById("overlay");
  const fixedScale = parseFloat(params.get("scale"));

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  const floor3 = (x) => Math.floor(x * 1000) / 1000;   // do NOTTT round up
  const SPACINGS = ["roomy", "snug"];                    // roomiest first, without either: the tightest

  function fit() {
    resetTags();
    root.style.transform = "none";
    root.style.left = "0px";
    root.style.width = "";
    const bar = root.querySelector(".bar");
    if (bar) bar.style.width = "";
    if (fixedScale > 0) {
      root.style.transform = `scale(${fixedScale})`;
      return;
    }
    if (!bar) {
      fitList(root.querySelector(".list"));
      return;
    }
    // bar
    const widthWith = (mode) => {
      bar.classList.add(mode);
      const w = bar.getBoundingClientRect().width;
      bar.classList.remove(mode);
      return w;
    };
    const measure = () => {
      const narrow = widthWith("narrowest"), wide = widthWith("widest");
      const rootBox = root.getBoundingClientRect();
      const frame = rootBox.width - bar.getBoundingClientRect().width;   // pad
      return { narrow, wide, frame, s: floor3(Math.min(innerHeight / rootBox.height, innerWidth / (narrow + frame))) };
    };
    bar.classList.remove(...SPACINGS);
    let m = measure();
    if (!bar.classList.contains("ffa")) {
      for (const spacing of SPACINGS) {
        bar.classList.add(spacing);
        const roomier = measure();
        if (roomier.s >= m.s) {
          m = roomier;
          break;
        }
        bar.classList.remove(spacing);
      }
    }
    const { narrow, wide, frame, s } = m;
    const width = Math.min(Math.max(innerWidth / s - frame, narrow), wide);
    bar.style.width = `${width}px`;
    root.style.left = `${Math.max(0, (innerWidth - (width + frame) * s) / 2)}px`;
    root.style.transform = `scale(${s})`;
  }

  const LIST_PAGE = 12;

  function fitList(list) {
    if (!list) return;
    root.style.width = "max-content";
    list.style.width = "";
    const cells = list.querySelectorAll(".cell");
    const step = cells.length ? cells[0].offsetHeight + parseFloat(getComputedStyle(list).rowGap) : 0;
    const fullHeight = root.getBoundingClientRect().height + (LIST_PAGE - cells.length) * step;
    const tags = [...list.querySelectorAll(".tag")];
    list.classList.add("narrowest");
    tags.forEach((t) => { t.style.fontSize = `${smallestOf(t)}px`; });
    const narrowest = root.getBoundingClientRect().width;
    tags.forEach((t) => { t.style.fontSize = ""; });
    list.classList.remove("narrowest");
    const frame = root.getBoundingClientRect().width - list.getBoundingClientRect().width;   // pad
    const s = floor3(Math.min(innerHeight / fullHeight, innerWidth / narrowest));
    root.style.width = `${innerWidth / s}px`;
    list.style.width = `${innerWidth / s - frame}px`;
    root.style.transform = `scale(${s})`;
  }

  // names that don't fit shrink: on the bar only a little, and if that isn't enough they slide back and forth
  const SHRINK_TO = 0.75;
  const SLIDE_SPEED = 30, SLIDE_HOLD = 1500;
  const OUTLINE = 2.6;   // --olw in overlay.css
  const smallestOf = (tag) => Math.round(parseFloat(getComputedStyle(tag).fontSize) * SHRINK_TO);

  function tagFor(text) {
    const tag = el("span", "tag"), name = el("span", "name");
    name.append(el("span", "run", text));
    tag.append(name);
    return tag;
  }

  function resetTags() {
    for (const tag of root.querySelectorAll(".tag")) {
      tag.querySelector(".run").getAnimations().forEach((a) => a.cancel());
      tag.classList.remove("slides");
      tag.style.fontSize = tag.querySelector(".name").style.width = "";
      tag.style.removeProperty("--olw");
      tag.style.removeProperty("--shrunk");
    }
  }

  function fitTags() {
    const range = document.createRange();
    const scale = root.getBoundingClientRect().width / root.offsetWidth || 1;
    for (const tag of root.querySelectorAll(".bar .tag, .list .tag")) {
      const name = tag.querySelector(".name"), run = tag.querySelector(".run");
      const style = getComputedStyle(tag);
      const room = tag.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
      const full = parseFloat(style.fontSize), smallest = smallestOf(tag);
      const used = () => { range.selectNodeContents(tag); return range.getBoundingClientRect().width / scale; };
      let size = full;
      if (tag.closest(".list")) {
        if (used() > room) tag.style.fontSize = `${(size = Math.floor((full * room) / used()))}px`;
        while (used() > room && size > 1) tag.style.fontSize = `${--size}px`;
        if (size < full) {
          tag.style.setProperty("--olw", `${(OUTLINE * size) / full}px`);
          tag.style.setProperty("--shrunk", size / full);
        }
        continue;
      }
      while (used() > room && size > smallest) tag.style.fontSize = `${--size}px`;
      const over = used() - room;
      if (over < 1) continue;
      tag.classList.add("slides");
      name.style.width = `${run.getBoundingClientRect().width / scale - over}px`;
      const slide = (over / SLIDE_SPEED) * 1000, total = 2 * (SLIDE_HOLD + slide), at = (ms) => ms / total;
      run.animate([
        { transform: "none", offset: 0 },
        { transform: "none", offset: at(SLIDE_HOLD), easing: "ease-in-out" },
        { transform: `translateX(${-over}px)`, offset: at(SLIDE_HOLD + slide) },
        { transform: `translateX(${-over}px)`, offset: at(2 * SLIDE_HOLD + slide), easing: "ease-in-out" },
        { transform: "none", offset: 1 },
      ], { duration: total, iterations: Infinity });
    }
  }

  const SHUFFLE = { duration: 520, easing: "cubic-bezier(.2,.8,.2,1)" };
  const PAGE = 8, PAGE_SECONDS = 5;
  const FLIP = { duration: 420, easing: "cubic-bezier(.2,.8,.2,1)", fill: "backwards" };
  let last = null, pageTimer = null, shownPage = null;

  function places() {
    return new Map([...root.querySelectorAll(".cell[data-key]")].map((c) => [c.dataset.key, [c.offsetLeft, c.offsetTop]]));
  }

  function shuffle(before) {
    let moved = false;
    for (const cell of root.querySelectorAll(".cell[data-key]")) {
      const was = before.get(cell.dataset.key);
      if (!was) continue;
      const dx = was[0] - cell.offsetLeft, dy = was[1] - cell.offsetTop;
      if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue;
      moved = true;
      cell.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], SHUFFLE);
    }
    if (moved) {
      for (const gap of root.querySelectorAll(".diff, .seam")) {
        gap.animate([{ opacity: 0 }, { opacity: 0, offset: 0.7 }, { opacity: 1 }], SHUFFLE);
      }
    }
  }

  function draw(state) {
    last = state;
    const before = places();
    const layout = params.get("layout") || state.settings.overlay_layout;
    const ffa = state.format === "FFA";
    let teams = state.teams;
    if (!teams.length) {
      // no capture yet
      const count = ffa ? Math.min(state.lobby, 12) : Math.max(2, state.lobby / (parseInt(state.format, 10) || 4));
      teams = Array.from({ length: count }, (_, i) => ({ tag: "–", short: "–", total: 0, rank: i + 1, gap: i ? 0 : null, mine: false }));
    }
    clearTimeout(pageTimer);
    let flipped = false;
    const perPage = layout === "list" ? LIST_PAGE : PAGE;
    if (teams.length > perPage && (ffa || layout === "list")) {
      const pages = Math.ceil(teams.length / perPage), size = Math.ceil(teams.length / pages);
      const page = Math.floor(Date.now() / (PAGE_SECONDS * 1000)) % pages;
      flipped = shownPage !== null && page !== shownPage;
      shownPage = page;
      teams = teams.slice(page * size, page * size + size).map((t, i) => (i ? t : { ...t, gap: null }));
      pageTimer = setTimeout(() => draw(last), PAGE_SECONDS * 1000 - (Date.now() % (PAGE_SECONDS * 1000)));
    }
    const box = el("div", (layout === "list" ? "list" : "bar") + (ffa ? " ffa" : ""));
    if (!ffa && teams.length <= 3) box.classList.add("few");        // even wider cells, if roomy fits (fit)
    teams.forEach((t, i) => {
      const diff = i && t.gap !== null ? `+${t.gap}` : null;
      const cell = el("div", "cell" + (t.mine ? " mine" : ""));
      if (t.key) cell.dataset.key = t.key;
      if (layout === "list") {
        cell.append(el("span", "rank r" + t.rank, t.rank), tagFor(t.short || t.tag), el("span", "score", t.total));
        if (diff) cell.append(el("span", "seam", diff));
      } else {
        if (diff) box.append(el("span", "diff" + (t.mine || teams[i - 1].mine ? " by-mine" : ""), diff));
        const tag = tagFor(t.short || t.tag);
        if (ffa) tag.prepend(el("span", "pos", t.rank));
        cell.append(tag, el("span", "score", t.total));
      }
      box.append(cell);
    });
    const end = el("div", "end");
    const r = state.race;
    if (r.delta) end.append(el("span", "missing", (r.delta < 0 ? "−" : "+") + Math.abs(r.delta)));
    const left = el("span", "left");
    left.append(el("span", "at", "@"), String(r.left));
    end.append(left);
    box.append(end);
    root.style.transform = "none";
    root.replaceChildren(box);
    fit();
    fitTags();
    if (flipped) {        // next page: the players swipe in from the right, one after another
      box.querySelectorAll(".cell, .diff").forEach((node, i) => node.animate(
        [{ opacity: 0, transform: "translateX(36px)" }, { opacity: 1, transform: "none" }], { ...FLIP, delay: i * 22 }));
    } else {
      shuffle(before);
    }
  }

  function connect() {
    if (params.has("once")) {
      fetch("/api/state").then((r) => r.json()).then(draw);
      return;
    }
    const stream = new EventSource("/api/events");
    stream.onmessage = (e) => draw(JSON.parse(e.data));
    stream.onerror = () => { stream.close(); setTimeout(reconnect, 3000); };
  }

  // OBS keeps this page open across app restarts
  let run = null;
  const ping = () => fetch("/api/ping", { cache: "no-store" }).then((r) => r.json()).then((p) => p.run);
  function reconnect() {
    ping().then((now) => {
      if (run && now !== run) location.reload();
      else connect();
    }).catch(() => setTimeout(reconnect, 3000));
  }
  addEventListener("resize", () => { fit(); fitTags(); });
  Promise.all(["italic 20px MKRace", "20px MKFallback", "20px MKScore"].map((f) => document.fonts.load(f, "A1★")))
    .catch(() => {}).then(() => ping().then((now) => { run = now; }).catch(() => {})).then(connect);
})();
