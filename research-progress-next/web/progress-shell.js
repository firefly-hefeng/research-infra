'use strict';

class ProgressSidebar extends HTMLElement {
  static get observedAttributes() { return ['active-view']; }

  connectedCallback() {
    if (this.querySelector('nav')) return;
    const home = this.getAttribute('home') || '';
    const icons = {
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
      ['团队进度', '#team', 'chart'], ['文献管理', '/papers/', 'book'],
      ['服务器资源', '/#servers', 'server'], ['原点文档', '/#documents', 'file'],
    ];
    const views = [
      ['team', '进度总览', 'layers'], ['notebooks', '实验记录本', 'book'], ['directions', '研究方向', 'compass'], ['research', '成果管理', 'chart'],
      ['daily', '提交日报', 'file'], ['upload', '提交周报', 'file'], ['knowledge', '使用说明', 'code'],
    ];
    this.innerHTML = `
      <div class="progress-rail">
       <div class="hub-global"><div class="hub-global-inner">
        <a class="progress-brand" id="registry-link" href="/" aria-label="科研工作台首页">
          <span class="hub-mark">${icon('layers')}</span><strong>Sounex Hub</strong>
        </a>
        <form class="hub-search" role="search" aria-label="搜索团队项目">
          <button type="submit" aria-label="搜索项目">${icon('search')}</button>
          <input type="search" aria-label="搜索项目名称、编号或成员" placeholder="搜索项目、编号或成员" maxlength="120" autocomplete="off">
        </form>
        <button class="hub-menu" type="button" aria-label="工作区菜单" aria-expanded="false" aria-controls="hub-global-links">${icon('menu')}</button>
        <div class="hub-global-links" id="hub-global-links">
        <nav class="progress-modules" aria-label="科研工作区">
          ${primary.map(([label, href, symbol]) => href === '#team'
            ? `<a data-progress-section="team" aria-current="location">${icon(symbol)}${label}</a>`
            : `<a href="${href}">${icon(symbol)}${label}</a>`).join('')}
        </nav>
        <div class="progress-help"><a href="/#agent">${icon('code')}Agent 接入</a></div>
        </div>
       </div></div>
       <div class="hub-tabs"><nav class="progress-views" aria-label="科研进度导航">
         ${views.map(([view,label,symbol]) => `<a data-progress-section="${view}">${icon(symbol)}${label}</a>`).join('')}
       </nav></div>
      </div>`;
    for (const link of this.querySelectorAll('[data-progress-section]')) {
      link.href = home + '#' + link.dataset.progressSection;
    }
    const form = this.querySelector('.hub-search'), search = form.querySelector('input');
    form.onsubmit = event => {
      event.preventDefault();
      const q = search.value.trim();
      location.href = home + '#team' + (q ? '?' + new URLSearchParams({q}) : '');
    };
    const menu = this.querySelector('.hub-menu');
    const setMenu = open => menu.setAttribute('aria-expanded',String(open));
    menu.onclick = () => setMenu(menu.getAttribute('aria-expanded') !== 'true');
    this.addEventListener('keydown', event => {
      if (event.key === 'Escape' && menu.getAttribute('aria-expanded') === 'true') {
        setMenu(false); menu.focus();
      }
    });
    this.addEventListener('focusout', event => {
      if (!this.contains(event.relatedTarget)) setMenu(false);
    });
    this.addEventListener('click', event => { if (event.target.closest('a')) setMenu(false); });
    this.updateSelection();
  }

  attributeChangedCallback() { this.updateSelection(); }

  updateSelection() {
    const current = this.getAttribute('active-view');
    for (const link of this.querySelectorAll('.progress-views a')) {
      if (link.dataset.progressSection === current) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }
  }
}

customElements.define('progress-sidebar', ProgressSidebar);
