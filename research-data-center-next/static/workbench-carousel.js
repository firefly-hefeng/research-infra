"use strict";

(() => {
  const root = document.getElementById("workbench-carousel");
  if (!root) return;
  const hero = root.closest("#overview");
  const controls = root.querySelector(".workbench-carousel-controls");
  const tabs = [...controls.querySelectorAll("[role=tab]")];
  const panels = tabs.map(tab => document.getElementById(tab.getAttribute("aria-controls")));
  const rotation = controls.querySelector(".workbench-rotation");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  let current = 0, timer;
  let playing = !reducedMotion.matches, hovering = false, visible = true;

  function schedule() {
    clearTimeout(timer);
    const label = playing ? "暂停自动轮播" : "播放自动轮播";
    rotation.setAttribute("aria-label", label);
    rotation.title = label;
    rotation.classList.toggle("is-paused", !playing);
    if (playing && visible && !hovering && !hero.hidden && !document.hidden && document.hasFocus()) {
      timer = setTimeout(() => show((current + 1) % tabs.length), 8000);
    }
  }

  function show(index) {
    current = index;
    tabs.forEach((tab, position) => {
      const active = position === index;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
      panels[position].inert = !active;
      panels[position].setAttribute("aria-hidden", String(!active));
    });
    schedule();
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => { playing = false; show(index); });
    tab.addEventListener("keydown", event => {
      const targets = {
        ArrowLeft: (current - 1 + tabs.length) % tabs.length,
        ArrowRight: (current + 1) % tabs.length, Home: 0, End: tabs.length - 1
      };
      if (!(event.key in targets)) return;
      event.preventDefault();
      playing = false;
      show(targets[event.key]);
      tabs[current].focus();
    });
  });
  rotation.addEventListener("click", () => {
    playing = !playing;
    hovering = false;
    schedule();
  });
  root.addEventListener("focusin", event => {
    if (event.target !== rotation) { playing = false; schedule(); }
  });
  root.addEventListener("pointerenter", event => {
    if (event.pointerType === "mouse") { hovering = true; schedule(); }
  });
  root.addEventListener("pointerleave", () => { hovering = false; schedule(); });
  reducedMotion.addEventListener("change", () => {
    if (reducedMotion.matches) playing = false;
    schedule();
  });
  new MutationObserver(schedule).observe(hero, {attributes: true, attributeFilter: ["hidden"]});
  if ("IntersectionObserver" in window) {
    new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; schedule(); }).observe(root);
  }
  window.addEventListener("focus", schedule);
  window.addEventListener("blur", () => clearTimeout(timer));
  document.addEventListener("visibilitychange", schedule);
  controls.hidden = false;
  schedule();
})();
