/* The portal owns browser history. Each module keeps its own document and view state. */
(() => {
  'use strict';
  const defaults = { papers: 'discover', progress: 'team' };
  const modulePath = path => /^\/(papers|progress)\/?$/.exec(path)?.[1];
  const fragment = (module, hash) => '#' + (hash.replace(/^#/, '') || defaults[module]);
  const portalHash = (module, hash) => '#' + module + '/' + fragment(module, hash).slice(1);
  const localModule = modulePath(location.pathname);

  function parse(hash) {
    const match = /^#(papers|progress)(?:\/(.*))?$/.exec(hash);
    return match ? { module: match[1], hash: fragment(match[1], match[2] || '') } : null;
  }

  function replaceChildHash(hash, notify) {
    const oldURL = location.href;
    if (location.hash === hash) return;
    history.replaceState(history.state, '', hash);
    if (notify) window.dispatchEvent(new HashChangeEvent('hashchange', { oldURL, newURL: location.href }));
  }

  function portalURL(url) {
    if (url.origin !== location.origin) return null;
    if (url.pathname === '/') return url;
    const module = modulePath(url.pathname);
    if (!module) return null;
    const next = new URL('/', url);
    next.search = url.search;
    next.searchParams.delete('workspace');
    next.hash = portalHash(module, url.hash);
    return next;
  }

  function linkClicks(handle, child) {
    window.addEventListener('click', event => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = event.target.closest?.('a[href]');
      if (!link || (link.target && link.target !== '_self') || link.hasAttribute('download')) return;
      const url = new URL(link.href, location.href);
      if (!['http:', 'https:'].includes(url.protocol)) return;
      if (url.origin !== location.origin) {
        if (child) link.target = '_top';
        return;
      }
      const anchor = link.getAttribute('href').startsWith('#') && document.getElementById(url.hash.slice(1));
      if (anchor) {
        if (child) {
          event.preventDefault();
          anchor.focus({ preventScroll: true });
          anchor.scrollIntoView({ block: 'start' });
        }
        return;
      }
      if (!child && url.pathname === '/' && !parse(url.hash)) return; // Native portal tabs.
      if (handle(url)) event.preventDefault();
      else if (child) link.target = '_top'; // Standalone pages use the normal browser window.
    });
  }

  if (localModule) {
    if (window === window.top) {
      // Resolve bookmarks and links shared before the common sidebar was introduced.
      location.replace(portalURL(new URL(location.href)));
      return;
    }
    if (new URLSearchParams(location.search).get('workspace') !== '1') return;
    let host;
    try { host = parent.RmpWorkspace; } catch { return; }
    if (!host?.owns(window.frameElement, localModule)) return;
    document.documentElement.classList.add('workspace-embedded');
    // A second click may have changed the requested view while this document was loading.
    const requested = host.parse(parent.location.hash);
    if (requested?.module === localModule) replaceChildHash(requested.hash, false);
    function setHash(hash, { replace = false, notify = true } = {}) {
      const next = fragment(localModule, hash);
      const oldURL = location.href;
      replaceChildHash(next, false);
      host.childRoute(window.frameElement, localModule, next, replace);
      if (notify && oldURL !== location.href) {
        window.dispatchEvent(new HashChangeEvent('hashchange', { oldURL, newURL: location.href }));
      }
    }
    window.RmpWorkspace = {
      child: true, setHash,
      get visible() { return !document.hidden && window.frameElement?.hidden === false; },
      apply: hash => replaceChildHash(fragment(localModule, hash), true),
      returnTo: () => host.returnTo()
    };
    linkClicks(url => {
      if (modulePath(url.pathname) === localModule) {
        setHash(url.hash);
        return true;
      }
      return host.open(url);
    }, true);
    return;
  }

  if (!['/', '/index.html'].includes(location.pathname) || window !== window.top) return;
  if (location.pathname === '/index.html') {
    history.replaceState(history.state, '', '/' + location.search + location.hash);
  }
  const frames = new Map();
  const errors = new Map();
  const owns = (frame, module) => Boolean(frame && frames.get(module) === frame);

  function open(url, { replace = false } = {}) {
    const next = portalURL(new URL(url, location.href));
    if (!next) return false;
    // Keep gateway/development query parameters when switching between modules.
    if (!next.search) next.search = location.search;
    const oldURL = location.href;
    if (next.href !== oldURL) {
      history[replace ? 'replaceState' : 'pushState'](history.state, '', next.href);
      window.dispatchEvent(new HashChangeEvent('hashchange', { oldURL, newURL: next.href }));
    }
    return true;
  }

  function childRoute(frame, module, hash, replace) {
    if (!owns(frame, module) || parse(location.hash)?.module !== module || frame.hidden) return;
    const next = new URL(location.href);
    next.hash = portalHash(module, hash);
    open(next, { replace });
  }

  function childBridge(frame) {
    try {
      const child = frame.contentWindow.RmpWorkspace;
      if (child?.child) return child;
    } catch { /* A login response may refuse embedding. */ }
  }

  async function loaded(frame, module) {
    const route = parse(location.hash);
    const child = childBridge(frame);
    if (child) {
      if (route?.module === module) child.apply(route.hash);
      return;
    }
    let loginRequired = false;
    try {
      const result = await fetch(frame.src, { method: 'HEAD', redirect: 'manual', cache: 'no-store' });
      loginRequired = result.type === 'opaqueredirect' || result.status === 401;
    } catch { /* A temporary network error can be retried in place. */ }
    if (!owns(frame, module) || errors.has(module)) return;
    const notice = document.createElement('p');
    notice.className = 'module-load-error';
    notice.setAttribute('role', 'status');
    notice.append(loginRequired ? '请重新登录后打开这个工作区。' : '这个工作区暂时无法打开。');
    const action = document.createElement('button');
    action.type = 'button';
    action.className = 'button';
    action.textContent = loginRequired ? '飞书登录' : '重试';
    action.onclick = () => {
      if (loginRequired) {
        location.assign('/auth/login?return_to=' + encodeURIComponent(window.RmpWorkspace.returnTo()));
        return;
      }
      errors.delete(module);
      frames.delete(module);
      notice.remove();
      frame.remove();
      show(parse(location.hash));
    };
    notice.append(action);
    errors.set(module, notice);
    frame.after(notice);
    frame.hidden = true;
    notice.hidden = parse(location.hash)?.module !== module;
  }

  function show(route) {
    const container = document.getElementById('module-workspace');
    if (!container) return;
    for (const [module, frame] of frames) frame.hidden = module !== route?.module || errors.has(module);
    for (const [module, notice] of errors) notice.hidden = module !== route?.module;
    if (!route) return;
    const title = document.getElementById('workspace-label').textContent;
    const existing = frames.get(route.module);
    if (existing) {
      existing.title = title;
      childBridge(existing)?.apply(route.hash);
      return;
    }
    const frame = document.createElement('iframe');
    frame.className = 'workspace-module-frame';
    frame.title = title;
    frames.set(route.module, frame);
    const src = new URL('/' + route.module + '/', location.origin);
    src.searchParams.set('workspace', '1');
    src.hash = route.hash;
    frame.src = src;
    frame.addEventListener('load', () => loaded(frame, route.module));
    container.append(frame);
  }

  window.RmpWorkspace = {
    child: false, parse, show, open, owns, childRoute,
    returnTo: () => location.pathname + location.search + location.hash
  };
  linkClicks(open, false);
})();
