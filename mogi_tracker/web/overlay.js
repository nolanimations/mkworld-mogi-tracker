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
  const SPACINGS = ["roomy", "snug"];

  function fit() {
    resetTags();
    root.style.transform = "none";
    root.style.left = "0px";
    root.style.width = "";
    delete root.dataset.tracks;
    const bar = root.querySelector(".bar");
    if (bar) bar.style.width = "";
    if (fixedScale > 0) {
      root.style.transform = `scale(${fixedScale})`;
      return;
    }
    const picks = root.querySelector(".list-picks");
    if (picks) {
      const box = root.getBoundingClientRect();
      root.style.transform = `scale(${floor3(Math.min(innerWidth / box.width, innerHeight / box.height))})`;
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
    const modes = root.querySelector(".rail") ? ["rail", "strip"] : [null];
    let pick = null;
    for (const mode of modes) {
      const m = measureList(list, mode);
      if (!pick || m.s > pick.s) pick = { ...m, mode };
    }
    if (pick.mode) root.dataset.tracks = pick.mode;
    root.style.width = `${innerWidth / pick.s}px`;
    list.style.width = `${innerWidth / pick.s - pick.frame}px`;
    root.style.transform = `scale(${pick.s})`;
  }

  function measureList(list, mode) {
    if (mode) root.dataset.tracks = mode;
    root.style.width = "max-content";
    list.style.width = "";
    const cells = list.querySelectorAll(".cell");
    const step = cells.length ? cells[0].offsetHeight + parseFloat(getComputedStyle(list).rowGap) : 0;
    const rail = mode === "rail" ? root.querySelector(".rail").getBoundingClientRect().height : 0;
    const listHeight = list.getBoundingClientRect().height;
    const pad = root.getBoundingClientRect().height - Math.max(listHeight, rail);
    const fullHeight = Math.max(listHeight + (LIST_PAGE - cells.length) * step, rail) + pad;
    const tags = [...list.querySelectorAll(".tag")];
    list.classList.add("narrowest");
    tags.forEach((t) => { t.style.fontSize = `${smallestOf(t)}px`; });
    const narrowest = root.getBoundingClientRect().width;
    tags.forEach((t) => { t.style.fontSize = ""; });
    list.classList.remove("narrowest");
    const frame = root.getBoundingClientRect().width - list.getBoundingClientRect().width;   // pad
    return { s: floor3(Math.min(innerHeight / fullHeight, innerWidth / narrowest)), frame };
  }

  // track picks
  const TILE = 204 / 124, TILE_GAP = 4;
  const BAR_TRACKS = { width: 370, height: 86, most: 38 };
  const RAIL = { row: 52, gap: 6, most: 44 };
  const STRIP = { count: 4, height: 30 };
  const pics = new Map();
  const initials = (name) => name.replace(/[^\p{L}\p{N} ]/gu, "").split(/\s+/).filter(Boolean).map((w) => w[0]).join("").slice(0, 3);

  function pic(src) {
    if (!pics.has(src)) {
      const img = new Image();
      img.src = src;
      pics.set(src, img);
    }
    const node = pics.get(src).cloneNode();
    node.alt = "";
    return node;
  }

  function tile({ i, t, now }, h) {
    const node = el("span", "tk");
    node.style.setProperty("--h", `${h}px`);
    if (!t) {
      node.classList.add("todo");
      node.append(el("b", "", String(i + 1)));
      return node;
    }
    if (now) node.classList.add("now");
    if (t.icon) {
      node.classList.add("pic");
      node.append(pic(t.icon));
    }
    const name = t.abbr || initials(t.name);
    const text = t.from ? `${t.from_abbr || initials(t.from)}>${name}` : t.icon ? "" : name;
    if (t.from) node.classList.add("route");
    else if (!t.icon) node.classList.add("noicon");
    if (text) node.append(el("b", "", text));
    return node;
  }

  function addTracks(box, end, layout, state) {
    const r = state.race, known = state.tracks.races;
    const races = Array.from({ length: r.of }, (_, i) => ({ i, t: known[String(i + 1)] || null, now: i === r.number }));
    const n = races.length;
    if (layout !== "list") {
      let best = null;
      for (let rows = 1; rows <= 3; rows++) {
        const cols = Math.ceil(n / rows);
        const h = Math.floor(Math.min(BAR_TRACKS.most, (BAR_TRACKS.height - (rows - 1) * TILE_GAP) / rows,
          (BAR_TRACKS.width - (cols - 1) * TILE_GAP) / cols / TILE));
        if (!best || h > best.h) best = { cols, h };
      }
      const seg = el("div", "tracks");
      seg.style.gridTemplateColumns = `repeat(${best.cols}, auto)`;
      seg.append(...races.map((x) => tile(x, best.h)));
      box.insertBefore(seg, end);
      return box;
    }
    const fits = n <= LIST_PAGE;    // one per row
    const h = fits ? RAIL.most : Math.floor((LIST_PAGE * RAIL.row - RAIL.gap - (n - 1) * TILE_GAP) / n);
    const rail = el("div", "rail");
    rail.style.gap = `${fits ? RAIL.row - h : TILE_GAP}px`;
    rail.append(...races.map((x) => tile(x, h)));
    const strip = el("span", "strip");
    strip.append(...races.filter((x) => x.t && x.i <= r.number).slice(-STRIP.count).map((x) => tile(x, STRIP.height)));
    end.prepend(strip);
    const wrap = el("div", "with-rail");
    wrap.append(box, rail);
    return wrap;
  }

  // picks only
  const ONLY_BAR = { height: 116, tiles: 86, reserve: 170 };
  const ONLY_LIST = { width: 360, pad: 36, reserve: 80 };

  function picksOnly(end, layout, state) {
    const r = state.race, known = state.tracks.races, bar = layout !== "list";
    const races = Array.from({ length: r.of }, (_, i) => ({ i, t: known[String(i + 1)] || null, now: i === r.number }));
    const n = races.length;
    const s = fixedScale > 0 ? fixedScale : bar ? innerHeight / ONLY_BAR.height : innerWidth / ONLY_LIST.width;
    const room = bar ? { width: innerWidth / s - ONLY_BAR.reserve, height: ONLY_BAR.tiles }
      : { width: ONLY_LIST.width - ONLY_LIST.pad, height: innerHeight / s - ONLY_LIST.reserve };
    let best = null;
    for (let rows = 1; rows <= n; rows++) {
      const cols = Math.ceil(n / rows);
      const h = Math.floor(Math.min((room.height - (rows - 1) * TILE_GAP) / rows, (room.width - (cols - 1) * TILE_GAP) / cols / TILE));
      if (!best || h > best.h) best = { cols, h };
    }
    const grid = el("div", "tracks");
    grid.style.gridTemplateColumns = `repeat(${best.cols}, auto)`;
    grid.append(...races.map((x) => tile(x, best.h)));
    const box = el("div", bar ? "bar picks" : "list-picks");
    box.append(grid, end);
    return box;
  }

  // Hide the picks during a race
  const PICKS_WAIT = 5000, PICKS_FADE = { duration: 400, easing: "ease-in-out" };
  let hidePicks = false, racing = null, picksTimer = null;

  function watchRace(state, on) {
    if (!on) {
      clearTimeout(picksTimer);
      hidePicks = false;
      racing = null;
      return;
    }
    const now = Boolean(state.tracks.races[String(state.race.number + 1)]);
    if (now === racing) return;
    const first = racing === null;
    racing = now;
    clearTimeout(picksTimer);
    if (first) hidePicks = now;
    else if (now !== hidePicks) picksTimer = setTimeout(() => crossfade(() => { hidePicks = now; }), PICKS_WAIT);
  }

  function crossfade(change) {
    const ghost = root.cloneNode(true);
    ghost.removeAttribute("id");
    ghost.classList.add("ghost");
    root.after(ghost);
    change();
    draw(last);
    ghost.animate([{ opacity: 1 }, { opacity: 0 }], PICKS_FADE).finished.then(() => ghost.remove());
    root.animate([{ opacity: 0 }, { opacity: 1 }], PICKS_FADE);
  }

  function fitTiles() {
    for (const b of root.querySelectorAll(".tk:not(.todo) b")) {
      b.style.fontSize = "";
      const room = b.parentElement.clientWidth - 6;
      if (b.offsetParent && b.offsetWidth > room) b.style.fontSize = `${(parseFloat(getComputedStyle(b).fontSize) * room) / b.offsetWidth}px`;
    }
    for (const t of root.querySelectorAll(".strip .tk")) t.style.visibility = t.offsetLeft < 0 ? "hidden" : "";   // the oldest that don't fit beside @N are hidden
  }

  // names that don't fit shrink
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
    const tracks = state.settings.overlay_tracks && state.tracks && state.tracks.on;
    const only = tracks && state.settings.overlay_only_tracks;
    watchRace(state, tracks && !only && state.settings.overlay_hide_racing);
    let teams = state.teams;
    if (!teams.length) {
      // no capture yet
      const count = ffa ? Math.min(state.lobby, 12) : Math.max(2, state.lobby / (parseInt(state.format, 10) || 4));
      teams = Array.from({ length: count }, (_, i) => ({ tag: "–", short: "–", total: 0, rank: i + 1, gap: i ? 0 : null, mine: false }));
    }
    clearTimeout(pageTimer);
    let flipped = false;
    const perPage = layout === "list" ? LIST_PAGE : PAGE;
    if (teams.length > perPage && (ffa || layout === "list") && !only) {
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
    const keepRoom = layout === "list";
    root.classList.toggle("no-picks", hidePicks && keepRoom);
    root.replaceChildren(only ? picksOnly(end, layout, state) : tracks && (!hidePicks || keepRoom) ? addTracks(box, end, layout, state) : box);
    fit();
    fitTags();
    fitTiles();
    if (flipped) {        // next page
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
  addEventListener("resize", () => { if (last) draw(last); });
  const fonts = Promise.all(["italic 20px MKRace", "20px MKFallback", "20px MKScore"]
    .map((f) => document.fonts.load(f, "A1★"))).catch(() => {});
  const initialPing = ping().then((now) => { run = now; }).catch(() => {});
  Promise.all([fonts, initialPing]).then(connect);
})();
