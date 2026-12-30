(() => {
  const csrfMeta = document.querySelector('meta[name=csrf-token]');
  const csrf = csrfMeta ? csrfMeta.content : '';
  const $ = (id) => document.getElementById(id);

  // Persist the selected appearance across pages.
  const themeToggle = $('themeToggle');
  if (themeToggle) {
    const syncThemeControl = () => {
      const dark = document.documentElement.dataset.theme === 'dark';
      themeToggle.setAttribute('aria-label', `Switch to ${dark ? 'light' : 'dark'} theme`);
      themeToggle.setAttribute('aria-pressed', String(dark));
      $('themeToggle').querySelector('.theme-icon').textContent = dark ? '☼' : '☾';
      $('themeToggle').querySelector('.theme-label').textContent = dark ? 'Light' : 'Dark';
    };
    syncThemeControl();
    themeToggle.addEventListener('click', () => {
      const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      try {
        localStorage.setItem('wildfire-theme', next);
      } catch (_) {}
      syncThemeControl();
    });
  }

  // cards that lean toward the pointer
  if (matchMedia('(pointer: fine)').matches && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    document.querySelectorAll('[data-tilt]').forEach((el) => {
      el.addEventListener('pointermove', (e) => {
        const r = el.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
        el.style.transform = `perspective(700px) rotateX(${(-y * 9).toFixed(2)}deg) rotateY(${(x * 11).toFixed(2)}deg) translateZ(8px)`;
      });
      el.addEventListener('pointerleave', () => { el.style.transform = ''; });
    });
  }

  // home: see-through navigation at the top, and photo layers that stack up with the scroll
  const layers = $('layers');
  if (layers) {
    const texts = [...layers.querySelectorAll('article')], planes = [...layers.querySelectorAll('.stack img')];
    const ease = (t) => 1 - (1 - t) ** 3, clamp = (v) => Math.min(1, Math.max(0, v));
    let queued = false;
    const update = () => {
      queued = false;
      document.body.classList.toggle('scrolled', scrollY > innerHeight * .75);
      const r = layers.getBoundingClientRect(), pos = clamp(-r.top / (r.height - innerHeight)) * texts.length;
      const active = Math.min(texts.length - 1, Math.floor(pos));
      texts.forEach((t, i) => t.classList.toggle('on', i === active));
      planes.forEach((p, i) => {
        const k = i ? ease(clamp((pos - i + .3) / .5)) : 1;
        p.style.opacity = k;
        p.style.transform = `translateZ(calc(var(--gap) * ${i} + ${((1 - k) * 260).toFixed(1)}px))`;
        p.classList.toggle('top', i === active);
      });
      layers.style.setProperty('--turn', (pos * 5).toFixed(2) + 'deg');
      layers.style.setProperty('--sink', active);
    };
    const queue = () => { if (!queued) { queued = true; requestAnimationFrame(update); } };
    addEventListener('scroll', queue, { passive: true }); addEventListener('resize', queue); update();
  }

  // confirm dialogs for destructive forms
  document.querySelectorAll('form[data-confirm]').forEach(f =>
    f.addEventListener('submit', e => { if (!confirm(f.dataset.confirm)) e.preventDefault(); }));

  // click an image to open it full size
  document.querySelectorAll('img.zoomable').forEach(i => i.addEventListener('click', () => window.open(i.src, '_blank')));

  // ---------------------------------------------------------------- upload page
  if ($('uploadForm')) {
    const input = $('fileInput'), zone = $('dropzone'), btn = $('analyzeBtn'), err = $('errorBox');
    let file = null;
    const IMG = /\.(jpe?g|png|webp|bmp|tiff?|gif|ppm|pgm|jfif)$/i, VID = /\.(mp4|avi|mov|mkv|webm|m4v|wmv|flv|mpe?g|3gp)$/i;
    const showError = (m) => { err.textContent = m; err.classList.remove('d-none'); };
    // the drop area mirrors its state: empty, file held over it, file chosen
    const drawZone = () => {
      const over = zone.classList.contains('drag');
      zone.classList.toggle('has-file', !!file && !over);
      $('dropTitle').textContent = over ? 'Let go to add it' : file ? 'Ready to analyze' : 'Drop your file here';
      $('dropHint').textContent = file ? 'Start the analysis below, or swap in a different file.' : 'Add a photo or video of the area you want checked.';
      $('dropAction').classList.toggle('btn-primary', !file); $('dropAction').classList.toggle('btn-outline-secondary', !!file);
      $('dropAction').textContent = file ? 'Choose another file' : 'Browse files';
    };
    const reset = () => { file = null; input.value = ''; $('preview').classList.add('d-none'); btn.disabled = true; $('thumb').classList.add('d-none'); drawZone(); };
    const pick = (f) => {
      err.classList.add('d-none');
      if (!f) return;
      if (!IMG.test(f.name) && !VID.test(f.name)) { reset(); return showError('Unsupported file type. Please choose an image or a video.'); }
      file = f;
      $('preview').classList.remove('d-none');
      $('fileMeta').innerHTML = `<div class="fw-semibold">${f.name.replace(/[<>&]/g, '')}</div><div class="small text-secondary">${(f.size / 1048576).toFixed(1)} MB</div>`;
      const t = $('thumb');
      if (IMG.test(f.name) && f.type.startsWith('image/') && f.type !== 'image/tiff') { t.src = URL.createObjectURL(f); t.classList.remove('d-none'); } else t.classList.add('d-none');
      const shown = !t.classList.contains('d-none');
      $('dropImage').classList.toggle('d-none', !shown);
      if (shown) $('dropImage').src = t.src;
      $('dropType').textContent = shown ? '' : f.name.split('.').pop().toUpperCase();
      drawZone();
      btn.disabled = false;
    };
    input.addEventListener('change', () => pick(input.files[0]));
    $('clearBtn').addEventListener('click', reset);
    ['dragenter', 'dragover'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); if (!zone.classList.contains('drag')) { zone.classList.add('drag'); drawZone(); } }));
    ['dragleave', 'drop'].forEach(ev => zone.addEventListener(ev, e => {
      e.preventDefault();
      if (ev === 'dragleave' && zone.contains(e.relatedTarget)) return;   // still inside, just over a child
      zone.classList.remove('drag'); drawZone();
    }));
    zone.addEventListener('drop', e => pick(e.dataTransfer.files[0]));
    zone.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });

    $('uploadForm').addEventListener('submit', (e) => {
      e.preventDefault();
      if (!file) return;
      const isVideo = VID.test(file.name);
      const fd = new FormData(); fd.append('file', file);
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/predict');
      xhr.setRequestHeader('X-CSRF-Token', csrf);
      btn.disabled = true; err.classList.add('d-none'); $('progressWrap').classList.remove('d-none');
      xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) $('progressBar').style.width = (ev.loaded / ev.total * 100) + '%'; };
      xhr.upload.onload = () => { $('overlayText').textContent = `Analyzing your ${isVideo ? 'video' : 'image'}...`; $('overlay').classList.remove('d-none'); document.body.classList.add('is-analyzing');
        const t = $('thumb'), si = $('scanImage'); if (!t.classList.contains('d-none')) { si.src = t.src; si.classList.remove('d-none'); } else si.classList.add('d-none'); };
      const fail = (m) => { document.body.classList.remove('is-analyzing'); $('overlay').classList.add('d-none'); $('progressWrap').classList.add('d-none'); $('progressBar').style.width = '0'; btn.disabled = false; showError(m); };
      xhr.onload = () => {
        let r = {}; try { r = JSON.parse(xhr.responseText); } catch (_) {}
        if (xhr.status === 200 && r.ok) window.location.href = r.url; else fail(r.error || 'Something went wrong. Please try again.');
      };
      xhr.onerror = () => fail('Network error. Please check your connection and try again.');
      xhr.send(fd);
    });
  }

  // ---------------------------------------------------------------- charts: shared theme
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const charts = [];
  const paint = () => charts.forEach((c) => {
    for (const ax of Object.values(c.options.scales)) { ax.ticks.color = css('--muted'); ax.grid.color = ax.grid.tickColor = css('--line'); if (ax.title) ax.title.color = css('--muted'); }
    c.options.plugins.legend.labels.color = css('--ink');
    for (const ds of c.data.datasets) if (ds.colorVar) ds.borderColor = ds.backgroundColor = ds.pointBorderColor = ds.pointBackgroundColor = css(ds.colorVar);
    c.update('none');
  });
  const scales = () => ({ x: { grid: { display: false }, ticks: {} }, y: { beginAtZero: true, grid: {}, border: { display: false }, ticks: { precision: 0 } } });
  if (window.Chart) {
    Chart.defaults.font.family = 'Barlow, system-ui, sans-serif'; Chart.defaults.font.size = 13;
    new MutationObserver(paint).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  }

  // ---------------------------------------------------------------- dashboard charts
  if ($('fireChart') && window.Chart) {
    // same severity colours as the result labels
    const palette = ['#4f8f68', '#93a544', '#d39a35', '#dd6b35', '#b93a2c'];
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const countUp = (el, n) => {
      if (calm || !n) { el.textContent = n; return; }
      const t0 = performance.now();
      const tick = (t) => { const k = Math.min(1, Math.max(0, (t - t0) / 700)); el.textContent = Math.round(n * (1 - (1 - k) ** 3)); if (k < 1) requestAnimationFrame(tick); };
      requestAnimationFrame(tick);
    };
    fetch('/api/dashboard').then(r => r.json()).then(d => {
      document.querySelectorAll('[data-stat]').forEach(el => countUp(el, d.totals[el.dataset.stat]));
      const bar = (id, s) => charts.push(new Chart($(id), { type: 'bar', data: { labels: s.labels, datasets: [{ data: s.values, backgroundColor: palette, borderRadius: 4, maxBarThickness: 64 }] },
        options: { maintainAspectRatio: false, plugins: { legend: { display: false, labels: {} } }, scales: scales() } }));
      bar('fireChart', d.fire); bar('smokeChart', d.smoke);
      charts.push(new Chart($('historyChart'), { type: 'line', data: { labels: d.history.labels, datasets: [
        { label: 'Images', data: d.history.images, borderColor: '#e8743b', backgroundColor: 'rgba(232,116,59,.16)', fill: true, tension: .3, pointRadius: 2 },
        { label: 'Videos', data: d.history.videos, borderColor: '#5b93b5', backgroundColor: 'rgba(91,147,181,.16)', fill: true, tension: .3, pointRadius: 2 }] },
        options: { maintainAspectRatio: false, interaction: { mode: 'index', intersect: false }, plugins: { legend: { labels: { boxWidth: 12 } } }, scales: scales() } }));
      paint();
    });
  }

  // ---------------------------------------------------------------- model performance charts
  if ($('accChart') && window.Chart) {
    const runs = JSON.parse($('accChart').dataset.history);
    const curve = (id, key, scale, unit, digits) => {
      const set = (label, k, colorVar) => ({ label, colorVar, borderColor: css(colorVar), backgroundColor: css(colorVar), pointBorderColor: css(colorVar), pointBackgroundColor: css(colorVar), data: runs.map(r => r[k] * scale), borderWidth: 2, pointRadius: 4, tension: 0 });
      const axes = scales();
      axes.x.title = { display: true, text: 'Epoch' }; axes.y.beginAtZero = false; axes.y.ticks = {};
      charts.push(new Chart($(id), { type: 'line', data: { labels: runs.map(r => r.epoch), datasets: [set('Training', 'train_' + key, '--series-1'), set('Validation', 'val_' + key, '--series-2')] },
        options: { maintainAspectRatio: false, interaction: { mode: 'index', intersect: false }, scales: axes,
          plugins: { legend: { labels: { boxWidth: 12 } }, tooltip: { callbacks: { title: (t) => `Epoch ${t[0].label}`, label: (c) => `${c.dataset.label}: ${c.parsed.y.toFixed(digits)}${unit}` } } } } }));
    };
    curve('accChart', 'acc', 100, '%', 1); curve('lossChart', 'loss', 1, '', 3);
    paint();
  }
})();
