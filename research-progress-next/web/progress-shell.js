'use strict';

function progressPageVisible() {
  return !document.hidden && window.RmpWorkspace?.visible !== false;
}

function setProgressHash(value, {replace = false} = {}) {
  const hash = value.startsWith('#') ? value : '#' + value;
  if (window.RmpWorkspace?.child) {
    window.RmpWorkspace.setHash(hash, {replace, notify: !replace});
  } else if (replace) {
    history.replaceState(null, '', hash);
  } else {
    location.hash = hash;
  }
}

function progressLoginUrl() {
  const login = new URL('/auth/login', location.origin);
  const returnTo = window.RmpWorkspace?.child
    ? window.RmpWorkspace.returnTo()
    : location.pathname + location.search + location.hash;
  login.searchParams.set('return_to', returnTo);
  return login.href;
}

class ProgressSidebar extends HTMLElement {
  static get observedAttributes() { return ['active-view']; }

  connectedCallback() {
    this.events = new AbortController();
    if (this.querySelector('nav')) {
      this.bindMenu();
      return;
    }
    const home = this.getAttribute('home') || '';
    const icons = {
      headphones: '<path d="M3.5 14v-2a8.5 8.5 0 0 1 17 0v2"/><rect x="3" y="12" width="4.5" height="8" rx="2" fill="currentColor" stroke="none"/><rect x="16.5" y="12" width="4.5" height="8" rx="2" fill="currentColor" stroke="none"/>',
      layers: '<path d="m3 7 9-4 9 4-9 4-9-4Zm0 5 9 4 9-4M3 17l9 4 9-4"/>',
      grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
      database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v7c0 4 16 4 16 0V5M4 12v7c0 4 16 4 16 0v-7"/>',
      chart: '<path d="M4 18V9m5 9V4m5 14v-7m5 7V6M2 22h20"/>',
      book: '<path d="M12 5C8 2 4 3 2 4v15c3-1 6-1 10 2 4-3 7-3 10-2V4c-2-1-6-2-10 1v16Z"/>',
      server: '<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M7 6.5h.01M7 17.5h.01M12 6.5h5M12 17.5h5"/>',
      file: '<path d="M14 2H5v20h14V7l-5-5Zm0 0v5h5M8 12h8M8 16h8"/>',
      code: '<path d="m7 6-6 6 6 6m10-12 6 6-6 6m-3-15-4 18"/>',
      search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
      users: '<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2m1-15a3 3 0 0 1 0 6m2 3a5 5 0 0 1 3 5"/>',
      compass: '<circle cx="12" cy="12" r="9"/><path d="m15 9-2 4-4 2 2-4 4-2Z"/>',
      menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
    };
    const icon = name => '<svg aria-hidden="true" viewBox="0 0 24 24">' + icons[name] + '</svg>';
    const primary = [
      ['工作台', '/#overview', 'grid'], ['数据管理', '/#data-platform', 'database'],
      ['团队进度', '#team', 'chart'], ['文献管理', '/#papers/discover', 'book'],
      ['服务器资源', '/#servers', 'server'], ['文档中心', '/#documents', 'file'],
    ];
    const views = [
      ['team', '进度总览', 'layers'], ['notebooks', '实验记录本', 'book'], ['research', '成果管理', 'chart'],
      ['daily', '提交日报', 'file'], ['upload', '提交周报', 'file'], ['knowledge', '使用说明', 'code'],
    ];
    this.innerHTML = `
      <aside class="sidebar" aria-label="主导航">
        <a class="brand" id="registry-link" href="/" aria-label="科研工作台首页">
          <span class="brand-mark">${icon('headphones')}</span><span>SOUNEX LAB</span>
        </a>
        <form class="sidebar-search" role="search" aria-label="搜索团队项目">
          <button type="submit" aria-label="搜索项目">${icon('search')}</button>
          <input type="search" aria-label="搜索项目名称、编号或成员" placeholder="搜索项目、编号或成员" maxlength="120" autocomplete="off">
        </form>
        <button type="button" class="sidebar-workspace-toggle" aria-label="科研工作区菜单" aria-expanded="false" aria-controls="progress-workspaces">
          ${icon('menu')}<span>工作区</span>
        </button>
        <div class="sidebar-global" id="progress-workspaces">
          <nav class="navigation platform-navigation" aria-label="科研工作区">
            ${primary.map(([label, href, symbol]) => href.startsWith('#')
              ? `<a class="nav-link active" aria-current="location" data-progress-section="${href.slice(1)}">${icon(symbol)}${label}</a>`
              : `<a class="nav-link" href="${href}">${icon(symbol)}${label}</a>`).join('')}
          </nav>
          <a class="nav-link sidebar-agent-mobile" href="/#agent">${icon('code')}Agent 接入</a>
        </div>
        <nav class="navigation navigation-secondary" aria-label="科研进度导航">
          <span class="sidebar-label">团队进度</span>
          ${views.map(([view,label,symbol]) => `<a class="nav-link" data-progress-section="${view}">${icon(symbol)}${label}</a>`).join('')}
        </nav>
        <div class="sidebar-bottom">
          <a class="nav-link" href="/#agent">${icon('code')}Agent 接入</a>
        </div>
      </aside>`;
    for (const link of this.querySelectorAll('[data-progress-section]')) {
      link.href = home + '#' + link.dataset.progressSection;
    }
    const form = this.querySelector('.sidebar-search'), search = form.querySelector('input');
    form.onsubmit = event => {
      event.preventDefault();
      const q = search.value.trim();
      const hash = '#team' + (q ? '?' + new URLSearchParams({q}) : '');
      if (home) location.href = home + hash;
      else setProgressHash(hash);
    };
    this.bindMenu();
    this.updateSelection();
  }

  disconnectedCallback() { this.events.abort(); }

  bindMenu() {
    const button = this.querySelector('.sidebar-workspace-toggle');
    const panel = this.querySelector('.sidebar-global');
    const mobile = matchMedia('(max-width: 760px)');
    const options = {signal: this.events.signal};
    const close = () => button.setAttribute('aria-expanded', 'false');
    const isOpen = () => button.getAttribute('aria-expanded') === 'true';
    button.addEventListener('click', () => button.setAttribute('aria-expanded', String(!isOpen())), options);
    this.addEventListener('keydown', event => {
      if (event.key === 'Escape' && isOpen()) {
        close();
        button.focus();
        event.preventDefault();
      }
      if (event.key === 'ArrowDown' && event.target === button) {
        button.setAttribute('aria-expanded', 'true');
        panel.querySelector('a').focus();
        event.preventDefault();
      }
    }, options);
    document.addEventListener('pointerdown', event => {
      if (isOpen() && !panel.contains(event.target) && !button.contains(event.target)) close();
    }, options);
    this.addEventListener('focusout', event => {
      if (isOpen() && !panel.contains(event.relatedTarget) && event.relatedTarget !== button) close();
    }, options);
    panel.addEventListener('click', event => {
      if (isOpen() && event.target.closest('a')) {
        close();
        button.focus();
      }
    }, options);
    mobile.addEventListener('change', close, options);
  }

  attributeChangedCallback() { this.updateSelection(); }

  updateSelection() {
    const current = this.getAttribute('active-view');
    for (const link of this.querySelectorAll('.navigation-secondary a')) {
      const selected = link.dataset.progressSection === current;
      link.classList.toggle('active', selected);
      if (selected) {
        link.setAttribute('aria-current', 'page');
        if (matchMedia('(max-width: 760px)').matches) {
          const nav = link.parentElement;
          const x = link.offsetLeft;
          if (x < nav.scrollLeft) nav.scrollLeft = x;
          else if (x + link.offsetWidth > nav.scrollLeft + nav.clientWidth) nav.scrollLeft = x + link.offsetWidth - nav.clientWidth;
        }
      } else link.removeAttribute('aria-current');
    }
  }
}

customElements.define('progress-sidebar', ProgressSidebar);
