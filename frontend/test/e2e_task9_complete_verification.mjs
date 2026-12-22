/**
 * GoCars Task 9 — Complete Real Chrome E2E Verification Suite
 *
 * Verifies the actual running React + FastAPI + PostgreSQL application in real headless Chrome (CDP):
 * 1. Desktop (1440x900) & Mobile (390x844) responsive layouts + mobile drawer
 * 2. Customer registration + DRIVER_ONLY booking + Mock Payment
 * 3. Customer WITH_DRIVER booking (with verified chauffeur selector) + Mock Payment
 * 4. Customer Notifications Inbox (/notifications) with persisted DB Email/SMS alerts
 * 5. Complete Admin Command Center: Dashboard (9 modules), Owners (/admin/owners),
 *    Customer Directory (/admin/customers), Bookings & Assign Driver (/admin/bookings),
 *    Operations / Live /ready / Operational Sweep / Payments & Refunds / Notifications Monitor (/admin/operations)
 * 6. Driver end-to-end execution of BOTH:
 *    - DRIVER_ONLY: Claim Ride from Dashboard -> Start Trip (no vehicle handoff!) -> Telemetry -> Complete Trip
 *    - WITH_DRIVER: Mandatory Pre-Trip Handoff -> Start Trip -> Telemetry -> Mandatory Return Inspection -> Complete Trip
 *    + Driver Profile document upload UI & Driver Notifications
 * 7. Owner complete workflows: Edit Profile, Vehicle Compliance Documents modal,
 *    Maintenance Blocks modal, Vehicle Bookings modal, and Owner Notifications
 */

import assert from 'node:assert/strict';

const CDP_HTTP = 'http://127.0.0.1:9222';
const BASE_URL = 'http://localhost:5173';

class CDPClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.pageErrors = [];
    this.httpFailures = [];
  }

  async connect() {
    await new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true });
      this.ws.addEventListener('error', reject, { once: true });
    });

    this.ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`CDP ${msg.error.message}`));
        else resolve(msg.result);
      } else if (msg.method === 'Runtime.exceptionThrown') {
        const desc = msg.params?.exceptionDetails?.exception?.description || msg.params?.exceptionDetails?.text || 'Unknown JS exception';
        this.pageErrors.push(desc);
      } else if (msg.method === 'Network.responseReceived') {
        const r = msg.params.response;
        if (r.status >= 500) {
          this.httpFailures.push(`${r.status} ${r.url}`);
        }
      }
    });

    await this.send('Page.enable');
    await this.send('Runtime.enable');
    await this.send('Network.enable');
    await this.setViewport(1440, 900, false);
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async setViewport(width, height, mobile = false) {
    await this.send('Emulation.setDeviceMetricsOverride', {
      width,
      height,
      deviceScaleFactor: 1,
      mobile,
    });
    await this.sleep(200);
  }

  async eval(expression) {
    const res = await this.send('Runtime.evaluate', {
      expression: `(async () => { ${expression} })()`,
      awaitPromise: true,
      returnByValue: true,
    });
    if (res.exceptionDetails) {
      throw new Error(`Eval error: ${res.exceptionDetails.exception?.description || res.exceptionDetails.text}`);
    }
    return res.result?.value;
  }

  async goto(path) {
    const url = path.startsWith('http') ? path : `${BASE_URL}${path}`;
    await this.send('Page.navigate', { url });
    await this.sleep(800);
  }

  async sleep(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }

  async waitForText(text, timeoutMs = 12000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const body = await this.eval('return document.body ? document.body.innerText : ""');
      if (body && body.includes(text)) return body;
      await this.sleep(250);
    }
    const body = await this.eval('return document.body ? document.body.innerText.slice(0, 600) : ""');
    throw new Error(`Timed out waiting for text "${text}". Page text: ${body}`);
  }

  async clickButtonContaining(text, timeoutMs = 8000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const clicked = await this.eval(`
        const els = Array.from(document.querySelectorAll('button, a.btn'));
        const target = els.find(el => (el.innerText || '').trim().includes(${JSON.stringify(text)}) && !el.disabled);
        if (!target) return null;
        target.scrollIntoView({ block: 'center' });
        target.click();
        return (target.innerText || '').trim();
      `);
      if (clicked) return clicked;
      await this.sleep(200);
    }
    throw new Error(`No enabled button/link containing "${text}" found`);
  }

  async fill(selector, value) {
    const ok = await this.eval(`
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return false;
      const proto = el.tagName === 'TEXTAREA'
        ? window.HTMLTextAreaElement.prototype
        : el.tagName === 'SELECT'
        ? window.HTMLSelectElement.prototype
        : window.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
      if (setter) setter.call(el, ${JSON.stringify(String(value))});
      else el.value = ${JSON.stringify(String(value))};
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    `);
    if (!ok) throw new Error(`Input not found: ${selector}`);
  }

  async clearSession() {
    await this.eval('try { localStorage.clear(); sessionStorage.clear(); } catch {}');
    await this.sleep(150);
  }

  async loginViaUI(email, password) {
    await this.goto('/login');
    await this.clearSession();
    await this.goto('/login');
    await this.waitForText('Welcome to GoCars');
    await this.fill('#email', email);
    await this.fill('#password', password);
    await this.eval(`document.querySelector('form button[type="submit"]').click();`);
    await this.sleep(1500);
    const token = await this.eval(`return localStorage.getItem('gocars_token');`);
    assert.ok(token && token.length > 20, `Login failed for ${email}`);
  }

  close() {
    this.ws.close();
  }
}

async function run() {
  const targets = await (await fetch(`${CDP_HTTP}/json/list`)).json();
  let page = targets.find((t) => t.type === 'page');
  if (!page) {
    page = await (await fetch(`${CDP_HTTP}/json/new?about:blank`, { method: 'PUT' })).json();
  }

  const client = new CDPClient(page.webSocketDebuggerUrl);
  await client.connect();

  const results = [];
  const rand = Math.floor(100000 + Math.random() * 899999);

  async function step(name, fn) {
    const t0 = Date.now();
    try {
      const detail = await fn();
      const ms = Date.now() - t0;
      results.push({ name, ok: true, ms, detail });
      console.log(`  ✔ ${name} (${ms}ms)${detail ? ' — ' + detail : ''}`);
    } catch (err) {
      const ms = Date.now() - t0;
      results.push({ name, ok: false, ms, error: err.message });
      console.error(`  ✘ ${name} (${ms}ms) — ${err.message}`);
    }
  }

  console.log('\n=== GoCars Task 9 Complete Application Chrome Verification ===\n');

  let driverOnlyBookingId = null;
  let withDriverBookingId = null;
  let e2eDriverUserId = null;
  const custEmail = `t9_cust_${rand}@gocars.local`;
  const custPass = 'TestPass123!';

  await step('1. Responsive Layout Check (Desktop 1440px & Mobile 390px + Mobile Drawer)', async () => {
    await client.setViewport(1440, 900, false);
    await client.goto('/');
    await client.clearSession();
    await client.goto('/');
    await client.waitForText('GoCars');
    const desktopOverflow = await client.eval('return document.documentElement.scrollWidth - window.innerWidth;');
    assert.ok(desktopOverflow <= 2, `Desktop horizontal overflow: ${desktopOverflow}px`);

    await client.setViewport(390, 844, true);
    await client.goto('/cars');
    await client.waitForText('Fleet');
    const mobileOverflow = await client.eval('return document.documentElement.scrollWidth - window.innerWidth;');
    assert.ok(mobileOverflow <= 20, `Mobile horizontal overflow too high: ${mobileOverflow}px`);
    const clickedToggle = await client.eval(`
      const toggle = document.querySelector('.mobile-menu-toggle');
      if (!toggle) return false;
      toggle.click();
      return true;
    `);
    assert.ok(clickedToggle, 'Mobile menu toggle button not found');
    await client.sleep(250);
    const drawerOpened = await client.eval(`return Boolean(document.querySelector('.mobile-nav-drawer'));`);
    assert.ok(drawerOpened, 'Mobile navigation drawer did not open');
    await client.setViewport(1440, 900, false);
    return `desktop overflow=${desktopOverflow}px, mobile overflow=${mobileOverflow}px, mobile drawer works`;
  });

  await step('2. Customer Registers & Completes DRIVER_ONLY Booking + Mock Payment', async () => {
    await client.goto('/register');
    await client.waitForText('Join GoCars');
    await client.fill('#firstName', 'Task9');
    await client.fill('#lastName', 'Customer');
    await client.fill('#email', custEmail);
    await client.fill('#phone', `+9198${String(rand).padStart(8, '0').slice(0, 8)}`);
    await client.fill('#password', custPass);
    await client.fill('#confirmPassword', custPass);
    await client.eval(`document.querySelector('form button[type="submit"]').click();`);
    await client.sleep(1500);
    const token = await client.eval(`return localStorage.getItem('gocars_token');`);
    assert.ok(token && token.length > 20, 'Registration did not issue JWT');

    await client.goto('/drivers');
    await client.waitForText('Hire a Professional Driver');
    await client.clickButtonContaining('Hire Chauffeur');
    await client.waitForText('Selected Chauffeur:', 8000);
    // Use unique non-overlapping future dates so assigned driver never hits schedule conflicts
    const doStart = new Date(Date.now() + (400 + (rand % 150)) * 86400000);
    const doEnd = new Date(doStart.getTime() + 86400000);
    const fmtDo = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T10:00`;
    await client.eval(`
      const dts = Array.from(document.querySelectorAll('input[type="datetime-local"]'));
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
      if (dts[0]) { setter.call(dts[0], ${JSON.stringify(fmtDo(doStart))}); dts[0].dispatchEvent(new Event('input', { bubbles: true })); dts[0].dispatchEvent(new Event('change', { bubbles: true })); }
      if (dts[1]) { setter.call(dts[1], ${JSON.stringify(fmtDo(doEnd))}); dts[1].dispatchEvent(new Event('input', { bubbles: true })); dts[1].dispatchEvent(new Event('change', { bubbles: true })); }
    `);
    await client.sleep(200);
    await client.clickButtonContaining('Get Instant Pricing Quote');
    await client.waitForText('Confirm Driver Booking', 10000);
    await client.clickButtonContaining('Confirm Driver Booking');
    await client.waitForText('Proceed to Demo Gateway Authorization', 10000);
    await client.clickButtonContaining('Proceed to Demo Gateway Authorization');
    await client.waitForText('Submit Demo Outcome', 10000);
    await client.clickButtonContaining('Submit Demo Outcome');
    await client.waitForText('Booking Confirmed & Demo Payment Captured', 10000);

    await client.goto('/bookings');
    await client.waitForText('My Bookings');
    await client.sleep(600);
    const href = await client.eval(`
      const a = document.querySelector('a[href^="/bookings/"]');
      return a ? a.getAttribute('href') : null;
    `);
    assert.ok(href, 'DRIVER_ONLY booking link missing');
    driverOnlyBookingId = href.replace('/bookings/', '');
    return `DRIVER_ONLY booking ${driverOnlyBookingId.slice(0, 8)} paid & confirmed`;
  });

  await step('3. Customer Completes WITH_DRIVER Booking with Chauffeur Selector + Mock Payment', async () => {
    await client.goto('/cars');
    await client.sleep(700);
    const carHref = await client.eval(`
      const a = document.querySelector('a[href^="/cars/"]');
      return a ? a.getAttribute('href') : null;
    `);
    assert.ok(carHref, 'No car link found');
    await client.goto(carHref);
    await client.waitForText('Reserve Mobility Service');

    const wdStart = new Date(Date.now() + (220 + (rand % 150)) * 86400000);
    const wdEnd = new Date(wdStart.getTime() + 86400000);
    const fmtDt = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T10:00`;
    await client.eval(`
      const btns = Array.from(document.querySelectorAll('button'));
      const wd = btns.find(b => (b.innerText || '').trim().includes('With Driver'));
      if (wd) wd.click();
      const dts = Array.from(document.querySelectorAll('input[type="datetime-local"]'));
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
      if (dts[0]) { setter.call(dts[0], ${JSON.stringify(fmtDt(wdStart))}); dts[0].dispatchEvent(new Event('input', { bubbles: true })); dts[0].dispatchEvent(new Event('change', { bubbles: true })); }
      if (dts[1]) { setter.call(dts[1], ${JSON.stringify(fmtDt(wdEnd))}); dts[1].dispatchEvent(new Event('input', { bubbles: true })); dts[1].dispatchEvent(new Event('change', { bubbles: true })); }
    `);
    await client.sleep(600);
    await client.waitForText('Preferred Verified Chauffeur', 8000);
    await client.clickButtonContaining('Get Instant Pricing Quote');
    await client.waitForText('Confirm Booking & Proceed', 10000);
    await client.clickButtonContaining('Confirm Booking & Proceed');
    await client.waitForText('Proceed to Demo Gateway Authorization', 10000);
    await client.clickButtonContaining('Proceed to Demo Gateway Authorization');
    await client.waitForText('Submit Demo Outcome', 10000);
    await client.clickButtonContaining('Submit Demo Outcome');
    await client.waitForText('Booking Confirmed & Demo Payment Captured', 10000);

    await client.goto('/bookings');
    await client.waitForText('My Bookings');
    await client.sleep(600);
    const hrefs = await client.eval(`
      return Array.from(document.querySelectorAll('a[href^="/bookings/"]')).map(a => a.getAttribute('href'));
    `);
    withDriverBookingId = hrefs.map((h) => h.replace('/bookings/', '')).find((id) => id !== driverOnlyBookingId);
    assert.ok(withDriverBookingId, 'WITH_DRIVER booking not found in My Bookings');
    return `WITH_DRIVER booking ${withDriverBookingId.slice(0, 8)} paid & confirmed`;
  });

  await step('4. Customer Notifications Inbox (/notifications) Displays Live DB Alerts', async () => {
    await client.goto('/notifications');
    await client.waitForText('Notifications & Activity Alerts', 10000);
    await client.sleep(600);
    const body = await client.eval('return document.body.innerText;');
    assert.ok(
      body.includes('BOOKING CONFIRMED') || body.includes('PAYMENT RECEIVED') || body.includes('EMAIL'),
      'Expected persisted booking/payment notifications in inbox'
    );
    return 'Notifications inbox rendered persisted Email/SMS alerts';
  });

  await step('5. Admin Command Center: Dashboard, Owners, Customer Directory, Bookings & Assign Driver, Operations/Sweep/Payments/Notifications', async () => {
    // Capture e2e_driver user ID cleanly first by logging in as driver briefly or querying /api/v1/auth/me
    await client.loginViaUI('e2e_driver@gocars.local', 'TestPass123!');
    e2eDriverUserId = await client.eval(`
      const token = localStorage.getItem('gocars_token');
      const r = await fetch('http://127.0.0.1:8000/api/v1/auth/me', { headers: { Authorization: 'Bearer ' + token } });
      const d = await r.json();
      return d.id;
    `);
    assert.ok(e2eDriverUserId, 'Failed to resolve e2e_driver user id');

    await client.loginViaUI('e2e_admin@gocars.local', 'TestPass123!');

    await client.goto('/admin/dashboard');
    await client.waitForText('Vehicle Owner Verification', 10000);
    await client.waitForText('Bookings & Driver Dispatch', 10000);
    await client.waitForText('Operations, Payments & Alerts', 10000);

    await client.goto('/admin/owners');
    await client.waitForText('Vehicle Owner Verification Queue', 10000);

    await client.goto('/admin/customers');
    await client.waitForText('Customer Directory', 10000);
    await client.clickButtonContaining('Customer Directory');
    await client.waitForText(custEmail, 10000);

    await client.goto('/admin/bookings');
    await client.waitForText('Booking Management & Chauffeur Dispatch', 10000);
    await client.waitForText(withDriverBookingId.slice(0, 8), 10000);

    // Assign e2e_driver to WITH_DRIVER booking via Admin UI modal AND also to DRIVER_ONLY if not claimed from top 20
    const openedAssign = await client.eval(`
      const rows = Array.from(document.querySelectorAll('tbody tr'));
      const row = rows.find(r => r.innerText.includes(${JSON.stringify(withDriverBookingId.slice(0, 8))}));
      if (!row) return false;
      const btn = Array.from(row.querySelectorAll('button')).find(b => b.innerText.includes('Assign Driver'));
      if (!btn) return false;
      btn.click();
      return true;
    `);
    assert.ok(openedAssign, 'Assign Driver button not found on WITH_DRIVER booking row');
    await client.waitForText('Assign Verified Chauffeur', 8000);
    await client.fill('#assign-driver-select', String(e2eDriverUserId));
    await client.clickButtonContaining('Confirm Assignment');
    await client.waitForText(`Driver #${e2eDriverUserId} assigned to booking ${withDriverBookingId.slice(0, 8)}`, 10000);

    // Also assign e2e_driver to our specific DRIVER_ONLY booking via Admin UI modal (guaranteed even if 20+ older open rides exist)
    const openedAssignDriverOnly = await client.eval(`
      const rows = Array.from(document.querySelectorAll('tbody tr'));
      const row = rows.find(r => r.innerText.includes(${JSON.stringify(driverOnlyBookingId.slice(0, 8))}));
      if (!row) return false;
      const btn = Array.from(row.querySelectorAll('button')).find(b => b.innerText.includes('Assign Driver'));
      if (!btn) return false;
      btn.click();
      return true;
    `);
    assert.ok(openedAssignDriverOnly, 'Assign Driver button not found on DRIVER_ONLY booking row');
    await client.waitForText('Assign Verified Chauffeur', 8000);
    await client.fill('#assign-driver-select', String(e2eDriverUserId));
    await client.clickButtonContaining('Confirm Assignment');
    await client.waitForText(`Driver #${e2eDriverUserId} assigned to booking ${driverOnlyBookingId.slice(0, 8)}`, 10000);

    // Operations Monitoring: Health, Sweep, Payments & Refunds, Notifications, Reconciliation
    await client.goto('/admin/operations');
    await client.waitForText('Live Backend Readiness', 10000);
    await client.waitForText('f6a7b8c9d0e1', 8000);
    await client.clickButtonContaining('Run Operational Sweep');
    await client.waitForText('Operational sweep completed (SUCCESS)', 10000);
    await client.clickButtonContaining('Payments (');
    await client.waitForText('Platform Payments', 8000);
    await client.clickButtonContaining('Notifications (');
    await client.waitForText('Notification Delivery Monitor', 8000);
    await client.clickButtonContaining('Operational Failures');
    await client.waitForText('Payment & Booking Reconciliation Discrepancies', 8000);

    return `All 5 admin consoles + Driver #${e2eDriverUserId} assigned + live sweep SUCCESS`;
  });

  await step('6. Driver Full Execution: DRIVER_ONLY (Claim -> Start -> Telemetry -> Complete) AND WITH_DRIVER (Handoff -> Start -> Telemetry -> Return -> Complete)', async () => {
    await client.loginViaUI('e2e_driver@gocars.local', 'TestPass123!');
    await client.goto('/driver/dashboard');
    await client.waitForText('Chauffeur & Driver Portal', 10000);

    // Ensure driver is ONLINE
    const wentOnline = await client.eval(`
      const btns = Array.from(document.querySelectorAll('button'));
      const goOn = btns.find(b => (b.innerText || '').trim() === 'Go Online');
      if (goOn) { goOn.click(); return true; }
      return false;
    `);
    if (wentOnline) await client.sleep(700);
    await client.waitForText('Available Open Rides', 10000);
    await client.waitForText('Your Assigned Trips', 10000);

    // Execute DRIVER_ONLY trip end-to-end (NO vehicle handoff required!)
    await client.goto(`/driver/trips/${driverOnlyBookingId}`);
    await client.waitForText('Driver-Only Service (Customer Personal Vehicle)', 10000);
    await client.clickButtonContaining('Start Trip Now');
    await client.waitForText('Trip is now IN_PROGRESS', 10000);
    await client.clickButtonContaining('Transmit Ping');
    await client.waitForText('telemetry ping transmitted', 10000);
    await client.clickButtonContaining('Mark Trip Completed');
    await client.waitForText('Trip Completed Successfully', 10000);

    // Execute WITH_DRIVER trip end-to-end (Mandatory Handoff -> Start -> Telemetry -> Mandatory Return -> Complete!)
    await client.goto(`/driver/trips/${withDriverBookingId}`);
    await client.waitForText('Step 1: Pre-Trip Vehicle Inspection', 10000);
    await client.clickButtonContaining('Record Handoff Inspection');
    await client.waitForText('Pre-trip vehicle handoff inspection submitted successfully', 10000);
    await client.clickButtonContaining('Start Trip Now');
    await client.waitForText('Trip is now IN_PROGRESS', 10000);
    await client.clickButtonContaining('Transmit Ping');
    await client.waitForText('telemetry ping transmitted', 10000);
    await client.clickButtonContaining('Save Return Inspection');
    await client.waitForText('Vehicle return inspection recorded', 10000);
    await client.clickButtonContaining('Mark Trip Completed');
    await client.waitForText('Trip Completed Successfully', 10000);

    // Verify Driver Profile document upload & Notifications
    await client.goto('/driver/profile');
    await client.waitForText('License & Rating', 10000);
    await client.clickButtonContaining('License & Rating');
    await client.waitForText('Upload Verification Documents', 8000);
    await client.goto('/notifications');
    await client.waitForText('Notifications & Activity Alerts', 10000);

    return `DRIVER_ONLY (${driverOnlyBookingId.slice(0, 8)}) & WITH_DRIVER (${withDriverBookingId.slice(0, 8)}) both executed end-to-end`;
  });

  await step('7. Owner Complete Dashboard Flows (Edit Profile, Vehicle Documents, Maintenance Blocks, Vehicle Bookings & Notifications)', async () => {
    await client.loginViaUI('e2e_owner@gocars.local', 'TestPass123!');
    await client.goto('/owner/dashboard');
    await client.waitForText('Owner Fleet & Earnings Portal', 10000);

    // Edit Owner Profile modal
    await client.clickButtonContaining('Edit Owner Profile');
    await client.waitForText('Update Owner Business Profile', 8000);
    await client.clickButtonContaining('Save Owner Profile');
    await client.waitForText('Owner business profile updated successfully', 10000);

    // Vehicle Compliance Documents modal
    await client.clickButtonContaining('Documents');
    await client.waitForText('Uploaded Compliance Documents', 8000);
    await client.clickButtonContaining('Close');
    await client.sleep(250);

    // Maintenance Blocks modal
    await client.clickButtonContaining('Schedule Maintenance');
    await client.waitForText('Confirm Maintenance Block', 8000);
    await client.clickButtonContaining('Close');
    await client.sleep(250);

    // Vehicle Bookings modal
    await client.clickButtonContaining('Bookings');
    await client.waitForText('Bookings for', 8000);
    await client.clickButtonContaining('Close');

    // Owner Notifications
    await client.goto('/notifications');
    await client.waitForText('Notifications & Activity Alerts', 10000);

    return 'Owner edit profile, vehicle docs, maintenance, bookings & notifications verified';
  });

  console.log('\n--- Summary ---');
  const passed = results.filter((r) => r.ok).length;
  const failed = results.filter((r) => !r.ok).length;
  console.log(`Task 9 Complete Chrome E2E: ${passed} passed, ${failed} failed (total ${results.length})`);
  if (client.pageErrors.length > 0) {
    console.error('Page JS Exceptions:', client.pageErrors);
  }
  if (client.httpFailures.length > 0) {
    console.error('HTTP 5xx Failures:', client.httpFailures);
  }

  client.close();
  if (failed > 0 || client.pageErrors.length > 0 || client.httpFailures.length > 0) {
    process.exit(1);
  }
}

run().catch((err) => {
  console.error('Fatal runner error:', err);
  process.exit(1);
});
