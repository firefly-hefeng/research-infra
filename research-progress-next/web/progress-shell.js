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
    };
    const icon = name => '<svg aria-hidden="true" viewBox="0 0 24 24">' + icons[name] + '</svg>';
    const primary = [
      ['工作台', '/#overview', 'grid'], ['数据管理', '/#data-platform', 'database'],
      ['团队进度', '#team', 'chart'], ['文献管理', '/papers/', 'book'],
      ['服务器资源', '/#servers', 'server'], ['原点文档', '/#documents', 'file'],
    ];
    const views = [
      ['team', '进度总览'], ['notebooks', '实验记录本'], ['directions', '研究方向'], ['research', '成果管理'],
      ['daily', '提交日报'], ['upload', '提交周报'], ['knowledge', '使用说明'],
    ];
    this.innerHTML = `
      <aside class="progress-rail" aria-label="主导航">
        <a class="progress-brand" id="registry-link" href="/" aria-label="科研工作台首页">
          ${icon('layers')}<span>科研工作台<small>SOUNEX LAB</small></span>
        </a>
        <nav class="progress-modules" aria-label="科研工作区">
          ${primary.map(([label, href, symbol]) => href === '#team'
            ? `<a data-progress-section="team" aria-current="location">${icon(symbol)}${label}</a>`
            : `<a href="${href}">${icon(symbol)}${label}</a>`).join('')}
        </nav>
        <nav class="progress-views" aria-label="科研进度导航">
          ${views.map(([view, label]) => `<a data-progress-section="${view}">${label}</a>`).join('')}
        </nav>
        <div class="progress-help">
          <a href="/#documents/workspace-guide">${icon('book')}如何使用</a>
          <a href="/#agent">${icon('code')}Agent 接入</a>
        </div>
      </aside>`;
    for (const link of this.querySelectorAll('[data-progress-section]')) {
      link.href = home + '#' + link.dataset.progressSection;
    }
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
