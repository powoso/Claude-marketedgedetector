/* ============================================================
   MarketEdge — Dashboard Application
   ============================================================ */

// ---------- State ----------
const state = {
  markets: [],
  theme: localStorage.getItem('me_theme') || 'dark',
  charts: {},
};

// ---------- Init ----------
document.addEventListener('DOMContentLoaded', () => {
  applyTheme(state.theme);
  setupNavigation();
  setupMenuToggle();
  checkHealth();
  loadDashboard();
});

// ---------- Theme ----------
function toggleTheme() {
  state.theme = state.theme === 'dark' ? 'light' : 'dark';
  localStorage.setItem('me_theme', state.theme);
  applyTheme(state.theme);
}

function applyTheme(t) {
  document.documentElement.setAttribute('data-theme', t);
  // Rebuild charts with new colors on theme change
  Object.values(state.charts).forEach(c => c.destroy?.());
  state.charts = {};
}

// ---------- Navigation ----------
function setupNavigation() {
  document.querySelectorAll('.nav-item[data-page]').forEach(item => {
    item.addEventListener('click', (e) => {
      e.preventDefault();
      const page = item.dataset.page;
      showPage(page);
    });
  });
}

function showPage(page) {
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
  document.querySelector(`.nav-item[data-page="${page}"]`)?.classList.add('active');

  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  const el = document.getElementById(`page-${page}`);
  if (el) el.classList.add('active');

  const titles = {
    dashboard: 'Dashboard', markets: 'Markets', arbitrage: 'Arbitrage Scanner',
    calibration: 'Calibration Engine', patterns: 'Pattern Detection',
    risk: 'Risk Management', positions: 'Positions & Trades',
  };
  document.getElementById('pageTitle').textContent = titles[page] || page;

  // Load page data
  const loaders = {
    dashboard: loadDashboard,
    markets: loadMarkets,
    arbitrage: loadArbitrage,
    calibration: loadCalibration,
    patterns: loadPatterns,
    risk: loadRisk,
    positions: loadPositions,
  };
  loaders[page]?.();

  // Close mobile sidebar
  document.getElementById('sidebar').classList.remove('open');
}

function setupMenuToggle() {
  document.getElementById('menuToggle').addEventListener('click', () => {
    document.getElementById('sidebar').classList.toggle('open');
  });
}

// ---------- API Helper ----------
async function api(path, opts = {}) {
  try {
    const resp = await fetch(`/api${path}`, opts);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return await resp.json();
  } catch (err) {
    console.error(`API ${path}:`, err);
    return null;
  }
}

// ---------- Health Check ----------
async function checkHealth() {
  const data = await api('/health');
  const dot = document.querySelector('.status-dot');
  const text = document.querySelector('.status-text');
  if (data?.status === 'ok') {
    dot.classList.add('connected');
    text.textContent = `${data.markets_loaded} markets`;
  } else {
    dot.classList.add('error');
    text.textContent = 'Disconnected';
  }
}

// ---------- Poll ----------
async function triggerPoll() {
  const btn = document.getElementById('pollBtn');
  btn.disabled = true;
  btn.innerHTML = '<span class="shimmer" style="width:80px;height:12px;display:inline-block"></span> Polling...';

  const data = await api('/poll', { method: 'POST' });

  btn.disabled = false;
  btn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="16" height="16"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg> Poll Markets`;

  if (data?.total) {
    showToast(`Fetched ${data.total} markets`, 'success');
    checkHealth();
    loadDashboard();
  } else {
    showToast('Poll failed — check API keys', 'error');
  }
}

// ---------- Dashboard ----------
async function loadDashboard() {
  const [markets, pnl, calSum] = await Promise.all([
    api('/markets?limit=200'),
    api('/pnl'),
    api('/calibration/summary'),
  ]);

  if (markets) {
    state.markets = markets;
    document.getElementById('statMarkets').textContent = markets.length.toLocaleString();
    renderRecentMarkets(markets.slice(0, 30));
    document.getElementById('marketCount').textContent = markets.length;
    renderPlatformChart(markets);
    renderPriceDistChart(markets);
  }

  if (pnl) {
    const v = pnl.combined_pnl;
    const el = document.getElementById('statPnl');
    el.textContent = `$${v >= 0 ? '+' : ''}${v.toLocaleString(undefined, {minimumFractionDigits: 2})}`;
    el.className = 'stat-value ' + (v >= 0 ? 'pnl-positive' : 'pnl-negative');
    document.getElementById('statPositions').textContent = pnl.total_positions;
  }

  if (calSum) {
    const bs = calSum.brier_score;
    document.getElementById('statBrier').textContent = bs != null ? bs.toFixed(4) : 'N/A';
  }
}

function renderRecentMarkets(markets) {
  const tbody = document.querySelector('#recentMarketsTable tbody');
  tbody.innerHTML = markets.map(m => `
    <tr>
      <td><span class="platform-badge ${m.platform}">${m.platform}</span></td>
      <td class="question-text" title="${esc(m.question)}">${esc(m.question)}</td>
      <td><span class="price ${priceClass(m.yes_price)}">${(m.yes_price * 100).toFixed(1)}%</span></td>
      <td class="text-right money">$${fmtNum(m.volume_usd)}</td>
      <td class="text-right money">$${fmtNum(m.liquidity_usd)}</td>
      <td><span class="text-muted">${esc(m.category || '—')}</span></td>
    </tr>
  `).join('');
}

function renderPlatformChart(markets) {
  const counts = {};
  markets.forEach(m => { counts[m.platform] = (counts[m.platform] || 0) + 1; });

  const labels = Object.keys(counts);
  const data = Object.values(counts);
  const colors = labels.map(l => platformColor(l));

  if (state.charts.platform) state.charts.platform.destroy();
  const ctx = document.getElementById('platformChart').getContext('2d');
  state.charts.platform = new Chart(ctx, {
    type: 'doughnut',
    data: { labels, datasets: [{ data, backgroundColor: colors, borderWidth: 0 }] },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: '65%',
      plugins: {
        legend: { position: 'bottom', labels: { color: getCSS('--text-secondary'), padding: 16, font: { size: 12 } } },
      },
    },
  });
}

function renderPriceDistChart(markets) {
  const bins = Array.from({length: 10}, () => 0);
  markets.forEach(m => {
    const idx = Math.min(Math.floor(m.yes_price * 10), 9);
    bins[idx]++;
  });
  const labels = bins.map((_, i) => `${i*10}-${(i+1)*10}%`);

  if (state.charts.priceDist) state.charts.priceDist.destroy();
  const ctx = document.getElementById('priceDistChart').getContext('2d');
  state.charts.priceDist = new Chart(ctx, {
    type: 'bar',
    data: {
      labels,
      datasets: [{
        data: bins,
        backgroundColor: bins.map((_, i) => {
          const hue = 230 + i * 12;
          return `hsla(${hue}, 70%, 60%, 0.7)`;
        }),
        borderRadius: 4,
        borderSkipped: false,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { display: false }, ticks: { color: getCSS('--text-muted'), font: { size: 11 } } },
        y: { grid: { color: getCSS('--border-secondary') }, ticks: { color: getCSS('--text-muted'), font: { size: 11 } } },
      },
    },
  });
}

// ---------- Markets ----------
async function loadMarkets() {
  const platform = document.getElementById('platformFilter').value;
  const url = platform ? `/markets?platform=${platform}&limit=500` : '/markets?limit=500';
  const data = await api(url);
  if (!data) return;

  state.markets = data;
  const tbody = document.querySelector('#allMarketsTable tbody');
  tbody.innerHTML = data.map(m => `
    <tr>
      <td><span class="platform-badge ${m.platform}">${m.platform}</span></td>
      <td class="question-text" title="${esc(m.question)}">${esc(m.question)}</td>
      <td class="text-right"><span class="price ${priceClass(m.yes_price)}">${(m.yes_price * 100).toFixed(1)}%</span></td>
      <td class="text-right money">$${fmtNum(m.volume_usd)}</td>
      <td class="text-right money">$${fmtNum(m.liquidity_usd)}</td>
      <td><span class="text-muted">${esc(m.category || '—')}</span></td>
    </tr>
  `).join('');
}

// ---------- Arbitrage ----------
async function loadArbitrage() {
  const threshold = parseFloat(document.getElementById('arbThreshold').value) / 100;
  const data = await api(`/arbitrage?threshold=${threshold}`);
  if (!data) return;

  document.getElementById('arbCount').textContent = data.length;
  document.getElementById('arbMaxGap').textContent = data.length ? (data[0].gap * 100).toFixed(1) + '%' : '—';
  const avg = data.length ? data.reduce((s, d) => s + d.gap, 0) / data.length : 0;
  document.getElementById('arbAvgGap').textContent = data.length ? (avg * 100).toFixed(1) + '%' : '—';

  const table = document.getElementById('arbTable');
  const empty = document.getElementById('arbEmpty');

  if (!data.length) {
    table.style.display = 'none';
    empty.style.display = 'flex';
    return;
  }
  table.style.display = '';
  empty.style.display = 'none';

  const tbody = table.querySelector('tbody');
  tbody.innerHTML = data.map(d => `
    <tr>
      <td class="question-text" title="${esc(d.question)}">${esc(d.question)}</td>
      <td><span class="platform-badge ${d.platform_a}">${d.platform_a}</span></td>
      <td><span class="price ${priceClass(d.price_a)}">${(d.price_a * 100).toFixed(1)}%</span></td>
      <td><span class="platform-badge ${d.platform_b}">${d.platform_b}</span></td>
      <td><span class="price ${priceClass(d.price_b)}">${(d.price_b * 100).toFixed(1)}%</span></td>
      <td><span class="gap-badge">${(d.gap * 100).toFixed(1)}%</span></td>
      <td class="text-muted" style="font-size:0.78rem;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(d.direction)}">${esc(d.direction)}</td>
    </tr>
  `).join('');
}

// ---------- Calibration ----------
async function loadCalibration() {
  const [summary, curve, bias, brierByDomain] = await Promise.all([
    api('/calibration/summary'),
    api('/calibration/curve?bins=10'),
    api('/calibration/bias'),
    api('/calibration/brier-by-group?group_by=domain'),
  ]);

  if (summary) {
    document.getElementById('calTotal').textContent = summary.total_predictions;
    document.getElementById('calBrier').textContent = summary.brier_score != null ? summary.brier_score.toFixed(4) : 'N/A';
    document.getElementById('calWinRate').textContent = summary.win_rate != null ? (summary.win_rate * 100).toFixed(1) + '%' : 'N/A';
  }

  if (bias) {
    document.getElementById('calBias').textContent = bias.bias != null ? (bias.bias > 0 ? '+' : '') + bias.bias.toFixed(4) : 'N/A';
    const recEl = document.getElementById('biasRec');
    recEl.textContent = bias.recommendation || '';
    recEl.className = 'bias-recommendation';
    if (bias.bias > 0.02) recEl.classList.add('overconfident');
    else if (bias.bias < -0.02) recEl.classList.add('underconfident');
    else recEl.classList.add('well-calibrated');
  }

  if (curve && curve.length) {
    renderCalibrationChart(curve);
    const tbody = document.querySelector('#calCurveTable tbody');
    tbody.innerHTML = curve.map(b => {
      const obs = b.mean_observed != null ? (b.mean_observed * 100).toFixed(1) + '%' : '—';
      const delta = b.mean_observed != null ? ((b.mean_predicted - b.mean_observed) * 100).toFixed(1) : '—';
      const deltaClass = b.mean_observed != null ? (Math.abs(b.mean_predicted - b.mean_observed) > 0.05 ? 'pnl-negative' : 'pnl-positive') : '';
      return `
        <tr>
          <td>${(b.bin_lower * 100).toFixed(0)}–${(b.bin_upper * 100).toFixed(0)}%</td>
          <td class="price">${(b.mean_predicted * 100).toFixed(1)}%</td>
          <td class="price">${obs}</td>
          <td>${b.count}</td>
          <td class="${deltaClass}">${delta !== '—' ? delta + '%' : '—'}</td>
        </tr>
      `;
    }).join('');
  }

  if (brierByDomain && Object.keys(brierByDomain).length) {
    renderBrierDomainChart(brierByDomain);
  }
}

function renderCalibrationChart(curve) {
  const predicted = curve.map(b => b.mean_predicted * 100);
  const observed = curve.filter(b => b.mean_observed != null).map(b => b.mean_observed * 100);
  const labels = curve.map(b => `${(b.bin_lower * 100).toFixed(0)}–${(b.bin_upper * 100).toFixed(0)}`);
  const perfectLine = curve.map(b => b.mean_predicted * 100);

  if (state.charts.calibration) state.charts.calibration.destroy();
  const ctx = document.getElementById('calibrationChart').getContext('2d');
  state.charts.calibration = new Chart(ctx, {
    type: 'line',
    data: {
      labels,
      datasets: [
        {
          label: 'Perfect Calibration',
          data: perfectLine,
          borderColor: getCSS('--text-muted'),
          borderDash: [6, 4],
          borderWidth: 1.5,
          pointRadius: 0,
          fill: false,
        },
        {
          label: 'Observed',
          data: curve.map(b => b.mean_observed != null ? b.mean_observed * 100 : null),
          borderColor: getCSS('--accent-blue'),
          backgroundColor: 'rgba(99,102,241,0.15)',
          borderWidth: 2.5,
          pointRadius: 5,
          pointBackgroundColor: getCSS('--accent-blue'),
          fill: true,
          spanGaps: true,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: getCSS('--text-secondary'), font: { size: 11 } } } },
      scales: {
        x: { title: { display: true, text: 'Predicted Probability', color: getCSS('--text-muted') }, grid: { display: false }, ticks: { color: getCSS('--text-muted') } },
        y: { title: { display: true, text: 'Observed Frequency', color: getCSS('--text-muted') }, grid: { color: getCSS('--border-secondary') }, ticks: { color: getCSS('--text-muted') }, min: 0, max: 100 },
      },
    },
  });
}

function renderBrierDomainChart(data) {
  const labels = Object.keys(data);
  const values = Object.values(data);
  const colors = labels.map((_, i) => `hsla(${220 + i * 40}, 65%, 55%, 0.8)`);

  if (state.charts.brierDomain) state.charts.brierDomain.destroy();
  const ctx = document.getElementById('brierDomainChart').getContext('2d');
  state.charts.brierDomain = new Chart(ctx, {
    type: 'bar',
    data: {
      labels,
      datasets: [{
        label: 'Brier Score',
        data: values,
        backgroundColor: colors,
        borderRadius: 4,
        borderSkipped: false,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      indexAxis: 'y',
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { color: getCSS('--border-secondary') }, ticks: { color: getCSS('--text-muted') }, min: 0, max: 0.5,
          title: { display: true, text: 'Brier Score (lower = better)', color: getCSS('--text-muted') } },
        y: { grid: { display: false }, ticks: { color: getCSS('--text-secondary'), font: { size: 12 } } },
      },
    },
  });
}

// ---------- Patterns ----------
async function loadPatterns() {
  const [spikes, stale, regimes] = await Promise.all([
    api('/volume-spikes'),
    api('/patterns/stale'),
    api('/patterns/liquidity-regimes'),
  ]);

  if (spikes) {
    const tbody = document.querySelector('#spikesTable tbody');
    tbody.innerHTML = spikes.slice(0, 15).map(s => `
      <tr>
        <td><span class="platform-badge ${s.platform}">${s.platform}</span></td>
        <td class="question-text" title="${esc(s.question)}">${esc(s.question)}</td>
        <td class="text-right money">$${fmtNum(s.volume_usd)}</td>
        <td><span class="price ${priceClass(s.yes_price)}">${(s.yes_price * 100).toFixed(1)}%</span></td>
      </tr>
    `).join('');
  }

  if (stale) {
    const tbody = document.querySelector('#staleTable tbody');
    tbody.innerHTML = stale.slice(0, 20).map(s => `
      <tr>
        <td><span class="platform-badge ${s.platform}">${s.platform}</span></td>
        <td class="question-text" title="${esc(s.question)}">${esc(s.question)}</td>
        <td><span class="price ${priceClass(s.yes_price)}">${(s.yes_price * 100).toFixed(1)}%</span></td>
        <td class="text-right money">$${fmtNum(s.volume_usd)}</td>
        <td class="text-right money">$${fmtNum(s.liquidity_usd)}</td>
      </tr>
    `).join('');
  }

  if (regimes) {
    renderLiquidityChart(regimes);
  }
}

function renderLiquidityChart(regimes) {
  const labels = ['Deep', 'Moderate', 'Thin', 'Stale'];
  const keys = ['deep', 'moderate', 'thin', 'stale'];
  const data = keys.map(k => regimes[k]?.length || 0);
  const colors = ['#22c55e', '#6366f1', '#f59e0b', '#ef4444'];

  if (state.charts.liquidity) state.charts.liquidity.destroy();
  const ctx = document.getElementById('liquidityChart').getContext('2d');
  state.charts.liquidity = new Chart(ctx, {
    type: 'doughnut',
    data: {
      labels,
      datasets: [{ data, backgroundColor: colors, borderWidth: 0 }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: '60%',
      plugins: {
        legend: { position: 'bottom', labels: { color: getCSS('--text-secondary'), padding: 16, font: { size: 12 } } },
      },
    },
  });
}

// ---------- Risk ----------
async function loadRisk() {
  const [drawdown, exposure] = await Promise.all([
    api('/risk/drawdown'),
    api('/risk/exposure'),
  ]);

  if (drawdown) {
    const dd = drawdown.drawdown_pct;
    const el = document.getElementById('riskDrawdown');
    el.textContent = dd.toFixed(1) + '%';
    el.className = 'stat-value ' + (dd > 15 ? 'pnl-negative' : dd > 10 ? '' : 'pnl-positive');
    document.getElementById('riskDrawdownSub').textContent = `of ${drawdown.max_drawdown_pct}% max`;
    document.getElementById('riskPeak').textContent = '$' + drawdown.peak_value.toLocaleString();
    document.getElementById('riskCurrent').textContent = '$' + drawdown.current_value.toLocaleString();
  }

  if (exposure && !exposure.message) {
    const grid = document.getElementById('exposureGrid');
    let html = '';
    if (exposure.by_domain) {
      html += '<div class="exposure-item"><div class="exposure-label">Exposure by Domain</div>';
      for (const [k, v] of Object.entries(exposure.by_domain)) {
        html += `<div class="exposure-value">${esc(k)}: ${v}</div>`;
      }
      html += '</div>';
    }
    if (exposure.by_direction) {
      html += '<div class="exposure-item"><div class="exposure-label">Directional</div>';
      for (const [k, v] of Object.entries(exposure.by_direction)) {
        html += `<div class="exposure-value">${k}: ${v}</div>`;
      }
      html += '</div>';
    }
    if (exposure.by_platform) {
      html += '<div class="exposure-item"><div class="exposure-label">By Platform</div>';
      for (const [k, v] of Object.entries(exposure.by_platform)) {
        html += `<div class="exposure-value">${esc(k)}: ${v}</div>`;
      }
      html += '</div>';
    }
    grid.innerHTML = html || '<div class="empty-state"><p>No positions to analyze.</p></div>';
  }

  updateKelly();
}

async function updateKelly() {
  const prob = parseInt(document.getElementById('kellyProb').value) / 100;
  const price = parseInt(document.getElementById('kellyPrice').value) / 100;
  document.getElementById('kellyProbVal').textContent = (prob * 100).toFixed(0) + '%';
  document.getElementById('kellyPriceVal').textContent = (price * 100).toFixed(0) + '%';

  const data = await api(`/risk/kelly?predicted_prob=${prob}&market_price=${price}`);
  if (data) {
    document.getElementById('kellyFrac').textContent = (data.kelly_fraction * 100).toFixed(1) + '%';
    document.getElementById('kellyCorr').textContent = (data.kelly_correlated * 100).toFixed(1) + '%';
    document.getElementById('kellySize').textContent = '$' + data.position_size_usd.toLocaleString();
  }
}

// ---------- Positions ----------
async function loadPositions() {
  const [positions, txns] = await Promise.all([
    api('/positions'),
    api('/transactions'),
  ]);

  if (positions) {
    const table = document.getElementById('positionsTable');
    const empty = document.getElementById('posEmpty');
    document.getElementById('posCount').textContent = positions.length;

    if (!positions.length) {
      table.style.display = 'none';
      empty.style.display = 'flex';
    } else {
      table.style.display = '';
      empty.style.display = 'none';
      const tbody = table.querySelector('tbody');
      tbody.innerHTML = positions.map(p => {
        const pnl = (p.current_price - p.avg_entry_price) * p.shares;
        return `
          <tr>
            <td><span class="platform-badge ${p.platform}">${p.platform}</span></td>
            <td class="question-text">${esc(p.question || p.market_id)}</td>
            <td><span class="badge">${p.side}</span></td>
            <td class="text-right">${p.shares}</td>
            <td class="text-right price">${(p.avg_entry_price * 100).toFixed(1)}%</td>
            <td class="text-right price">${(p.current_price * 100).toFixed(1)}%</td>
            <td class="text-right ${pnl >= 0 ? 'pnl-positive' : 'pnl-negative'}">$${pnl.toFixed(2)}</td>
          </tr>
        `;
      }).join('');
    }
  }

  if (txns) {
    const tbody = document.querySelector('#txnTable tbody');
    tbody.innerHTML = txns.slice(0, 50).map(t => `
      <tr>
        <td class="text-muted">${t.executed_at?.slice(0, 16) || '—'}</td>
        <td><span class="platform-badge ${t.platform}">${t.platform}</span></td>
        <td class="text-muted">${esc(t.market_id)}</td>
        <td><span class="badge">${t.side}</span></td>
        <td class="text-right">${t.shares}</td>
        <td class="text-right price">${(t.price * 100).toFixed(1)}%</td>
        <td class="text-right money">$${t.fee_usd?.toFixed(2) || '0.00'}</td>
      </tr>
    `).join('');
  }
}

// ---------- Toast ----------
function showToast(msg, type = 'info') {
  const container = document.getElementById('toastContainer');
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.textContent = msg;
  container.appendChild(toast);
  setTimeout(() => { toast.style.opacity = '0'; setTimeout(() => toast.remove(), 300); }, 4000);
}

// ---------- Utilities ----------
function esc(str) {
  if (!str) return '';
  const d = document.createElement('div');
  d.textContent = str;
  return d.innerHTML;
}

function fmtNum(n) {
  if (n == null) return '0';
  if (n >= 1e6) return (n / 1e6).toFixed(1) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(1) + 'K';
  return n.toFixed(0);
}

function priceClass(p) {
  if (p >= 0.7) return 'high';
  if (p >= 0.3) return 'mid';
  return 'low';
}

function platformColor(p) {
  const map = { polymarket: '#818cf8', kalshi: '#22d3ee', metaculus: '#fbbf24', manifold: '#c084fc' };
  return map[p] || '#6b7280';
}

function getCSS(prop) {
  return getComputedStyle(document.documentElement).getPropertyValue(prop).trim();
}
