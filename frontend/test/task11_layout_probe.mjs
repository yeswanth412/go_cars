import assert from 'node:assert/strict';

const CDP_HTTP = 'http://127.0.0.1:9222';
const BASE_URL = 'http://localhost:5173';

class CDPClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.consoleErrors = [];
    this.pageErrors = [];
    this.http5xx = [];
  }
  async connect() {
    await new Promise((res, rej) => {
      this.ws.addEventListener('open', res, { once: true });
      this.ws.addEventListener('error', rej, { once: true });
    });
    this.ws.addEventListener('message', (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && this.pending.has(m.id)) {
        const { resolve, reject } = this.pending.get(m.id);
        this.pending.delete(m.id);
        if (m.error) reject(new Error(JSON.stringify(m.error)));
        else resolve(m.result);
      } else if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
        const t = (m.params.args || []).map((a) => a.value || a.description || '').join(' ');
        this.consoleErrors.push(t);
      } else if (m.method === 'Runtime.exceptionThrown') {
        this.pageErrors.push(m.params.exceptionDetails?.exception?.description || m.params.exceptionDetails?.text || 'JS error');
      } else if (m.method === 'Network.responseReceived') {
        const s = m.params.response?.status;
        if (s >= 500) this.http5xx.push(`${s} ${m.params.response?.url}`);
      }
    });
    await this.send('Page.enable');
    await this.send('Runtime.enable');
    await this.send('Network.enable');
    await this.send('Emulation.enable').catch(() => {});
  }
  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async setViewport(width, height, mobile = false) {
    await this.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: mobile ? 2 : 1, mobile });
    await this.sleep(200);
  }
  async eval(expr) {
    const r = await this.send('Runtime.evaluate', { expression: `(async()=>{${expr}})()`, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result?.value;
  }
  async goto(path) {
    await this.send('Page.navigate', { url: `${BASE_URL}${path}` });
    await this.sleep(850);
    for (let i = 0; i < 20; i++) {
      const loading = await this.eval(`return Boolean(document.querySelector('.spinner-container'))`);
      if (!loading) break;
      await this.sleep(150);
    }
    await this.sleep(250);
  }
  async loginViaUI(email, password) {
    await this.setViewport(1440, 900, false);
    await this.eval('localStorage.clear(); sessionStorage.clear();');
    await this.goto('/login');
    await this.eval(`
      const setVal = (sel, val) => {
        const el = document.querySelector(sel);
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
        setter.call(el, val);
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      };
      setVal('#email', ${JSON.stringify(email)});
      setVal('#password', ${JSON.stringify(password)});
      document.querySelector('form button[type="submit"]').click();
    `);
    await this.sleep(1500);
    const tok = await this.eval(`return localStorage.getItem('gocars_token');`);
    assert.ok(tok && tok.length > 20, `Failed UI login for ${email}`);
  }
  async sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }
  close() { this.ws.close(); }
}

async function auditLayout(client, route) {
  await client.goto(route);
  return client.eval(`
    const scrollW = document.documentElement.scrollWidth;
    const innerW = window.innerWidth;
    const brokenImgs = Array.from(document.querySelectorAll('img')).filter(i => i.complete && i.naturalWidth === 0).map(i => i.src);
    const clipped = [];
    for (const el of document.querySelectorAll('button, a.btn, input, select, .card, .car-card')) {
      const scrollBox = el.closest('[style*="overflow-x"], .table-responsive');
      if (scrollBox && scrollBox.getBoundingClientRect().right <= innerW + 2) continue;
      const r = el.getBoundingClientRect();
      if (r.width === 0 && el.offsetParent !== null) clipped.push('zero:' + (el.innerText || el.tagName));
      if (r.right > innerW + 2 && r.width > 0) clipped.push('right:' + (el.innerText || el.className || el.tagName).slice(0, 30) + '(' + Math.round(r.right) + '>' + innerW + ')');
    }
    // Check header overlap on top content
    const header = document.querySelector('header, .app-header, nav');
    const hBottom = header ? header.getBoundingClientRect().bottom : 0;
    const h1 = document.querySelector('main h1, .page-header h1, h1');
    const h1Top = h1 ? h1.getBoundingClientRect().top : 999;
    const headerOverlap = h1 && h1Top < hBottom - 2 ? { hBottom, h1Top } : null;
    return {
      expected: ${JSON.stringify(route)},
      actual: window.location.pathname,
      scrollW,
      innerW,
      overflow: scrollW - innerW,
      brokenImgs,
      clipped: clipped.slice(0, 6),
      headerOverlap,
      bodyLen: (document.body?.innerText || '').trim().length,
    };
  `);
}

async function run() {
  const targets = await (await fetch(`${CDP_HTTP}/json/list`)).json();
  const page = targets.find((t) => t.type === 'page') || targets[0];
  const client = new CDPClient(page.webSocketDebuggerUrl);
  await client.connect();

  const viewports = [
    { w: 1440, h: 900, m: false },
    { w: 1280, h: 800, m: false },
    { w: 390, h: 844, m: true },
    { w: 360, h: 800, m: true },
  ];

  const report = [];
  const checkSet = async (label, routes) => {
    console.log(`=== ${label} ===`);
    for (const vp of viewports) {
      await client.setViewport(vp.w, vp.h, vp.m);
      for (const r of routes) {
        const a = await auditLayout(client, r);
        const bad = a.actual !== a.expected || a.overflow > 1 || a.brokenImgs.length > 0 || a.clipped.length > 0 || a.headerOverlap || a.bodyLen < 30;
        if (bad) {
          console.log(`BUG [${vp.w}x${vp.h}] ${r}:`, JSON.stringify(a));
          report.push({ vp: `${vp.w}x${vp.h}`, ...a });
        }
      }
    }
  };

  await client.setViewport(1440, 900, false);
  await client.eval('localStorage.clear(); sessionStorage.clear();');
  await checkSet('PUBLIC', ['/', '/cars', '/cars/eacce6fe-cd04-4e38-97e5-755634884162', '/drivers', '/login', '/register', '/forgot-password', '/dev/emails']);

  await client.loginViaUI('e2e_admin@gocars.local', 'TestPass123!');
  await checkSet('ADMIN', ['/admin/dashboard', '/admin/customers', '/admin/owners', '/admin/drivers', '/admin/cars', '/admin/bookings', '/admin/payouts', '/admin/settlements', '/admin/support', '/admin/operations']);

  await client.loginViaUI('demo_owner@gocars.com', 'DemoOwner123!');
  await checkSet('OWNER', ['/owner/dashboard', '/owner/cars', '/owner/earnings', '/notifications']);

  await client.loginViaUI('e2e_driver@gocars.local', 'TestPass123!');
  await checkSet('DRIVER', ['/driver/dashboard', '/driver/profile', '/driver/earnings', '/notifications']);

  // Register a lightweight customer via UI for CUSTOMER responsive layout probing across all 4 viewports
  const probeRand = Date.now() % 1000000;
  await client.setViewport(1440, 900, false);
  await client.eval('localStorage.clear(); sessionStorage.clear();');
  await client.goto('/register');
  await client.eval(`
    const setV = (sel, val) => {
      const el = document.querySelector(sel);
      if (!el) return;
      Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set.call(el, val);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    };
    setV('#firstName', 'Layout');
    setV('#lastName', 'Probe');
    setV('#email', ${JSON.stringify(`t11_probe_${probeRand}@gocars.local`)});
    setV('#phone', ${JSON.stringify(`+9194${String(probeRand).padStart(8, '0').slice(0, 8)}`)});
    setV('#password', 'ProbePass123!');
    setV('#confirmPassword', 'ProbePass123!');
    document.querySelector('form button[type="submit"]').click();
  `);
  await client.sleep(1500);
  await checkSet('CUSTOMER', ['/customer/dashboard', '/customer/profile', '/customer/support', '/customer/verification', '/bookings', '/notifications']);

  console.log(`SUMMARY: ${report.length} layout/route issues | consoleErrors=${client.consoleErrors.length} | pageErrors=${client.pageErrors.length} | http5xx=${client.http5xx.length}`);
  if (client.consoleErrors.length) console.log('consoleErrors:', client.consoleErrors);
  if (client.pageErrors.length) console.log('pageErrors:', client.pageErrors);
  if (client.http5xx.length) console.log('http5xx:', client.http5xx);
  client.close();
  if (report.length > 0 || client.consoleErrors.length > 0 || client.pageErrors.length > 0 || client.http5xx.length > 0) {
    process.exit(1);
  }
}

run().catch((e) => { console.error(e); process.exit(1); });
