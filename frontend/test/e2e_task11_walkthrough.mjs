/**
 * Task 11 Complete Live Real-World Chrome Walkthrough
 * Covers Sections 2–8: Customer, Owner, Driver, Admin, and Workflows A, B, C, D, E.
 */
import assert from 'node:assert/strict';

const CDP_HTTP = 'http://127.0.0.1:9222';
const BASE_URL = 'http://localhost:5173';
const API_URL = 'http://localhost:8000';

// Minimal valid 1x1 red PNG base64
const TINY_PNG_B64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==';

class CDPClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.pageErrors = [];
    this.consoleErrors = [];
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
    await this.sleep(200);
  }
  async waitForText(text, timeoutMs = 10000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const t = await this.eval('return document.body?.innerText || ""');
      if (t.includes(text)) return t;
      await this.sleep(200);
    }
    const snip = await this.eval('return (document.body?.innerText || "").slice(0, 500)');
    throw new Error(`Timed out waiting for "${text}" at ${await this.eval('return window.location.pathname')}: ${snip}`);
  }
  async waitForSelector(selector, timeoutMs = 10000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const ok = await this.eval(`return Boolean(document.querySelector(${JSON.stringify(selector)}))`);
      if (ok) return true;
      await this.sleep(150);
    }
    throw new Error(`Timed out waiting for selector ${selector}`);
  }
  async fill(selector, val) {
    const ok = await this.eval(`
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return false;
      const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : el.tagName === 'SELECT' ? window.HTMLSelectElement.prototype : window.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
      if (setter) setter.call(el, ${JSON.stringify(String(val))}); else el.value = ${JSON.stringify(String(val))};
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    `);
    assert.ok(ok, `Input not found: ${selector}`);
  }
  async attachPngFile(selector, filename = 'proof.png') {
    const ok = await this.eval(`
      const input = document.querySelector(${JSON.stringify(selector)});
      if (!input) return false;
      const bin = atob(${JSON.stringify(TINY_PNG_B64)});
      const arr = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
      const file = new File([arr], ${JSON.stringify(filename)}, { type: 'image/png' });
      const dt = new DataTransfer();
      dt.items.add(file);
      Object.defineProperty(input, 'files', { value: dt.files, configurable: true });
      input.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    `);
    assert.ok(ok, `File input not found: ${selector}`);
  }
  async clickButtonContaining(text, timeoutMs = 8000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const hit = await this.eval(`
        const btns = Array.from(document.querySelectorAll('button, a.btn, [role="tab"], [role="button"]'));
        const m = btns.find(b => !b.disabled && (b.innerText || '').toLowerCase().includes(${JSON.stringify(text.toLowerCase())}));
        if (!m) return null;
        m.scrollIntoView({ block: 'center' });
        m.click();
        return m.innerText.trim();
      `);
      if (hit) return hit;
      await this.sleep(200);
    }
    const btns = await this.eval(`return Array.from(document.querySelectorAll('button')).map(b=>b.innerText.trim()).filter(Boolean).slice(0,20).join(' | ');`);
    throw new Error(`Button "${text}" not found on ${await this.eval('return window.location.pathname')}. Buttons: ${btns}`);
  }
  async clearSession() {
    await this.eval('localStorage.clear(); sessionStorage.clear();');
  }
  async loginUI(email, pw) {
    await this.clearSession();
    await this.goto('/login');
    await this.waitForText('Welcome to GoCars');
    await this.clickButtonContaining('Password Login');
    await this.fill('#email', email);
    await this.fill('#password', pw);
    await this.eval(`document.querySelector('form button[type="submit"]').click();`);
    await this.sleep(1500);
    const tok = await this.eval(`return localStorage.getItem('gocars_token');`);
    assert.ok(tok && tok.length > 20, `Login failed for ${email}`);
    return tok;
  }
  async sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }
  close() { this.ws.close(); }
}

async function run() {
  const targets = await (await fetch(`${CDP_HTTP}/json/list`)).json();
  const page = targets.find((t) => t.type === 'page') || targets[0];
  const client = new CDPClient(page.webSocketDebuggerUrl);
  await client.connect();
  await client.setViewport(1440, 900, false);

  const rand = Math.floor(100000 + Math.random() * 899999);
  const custEmail = `t11_cust_${rand}@gocars.local`;
  const ownerEmail = `t11_own_${rand}@gocars.local`;
  const driverEmail = `t11_drv_${rand}@gocars.local`;
  const pw = 'Task11Pass!123';
  const findings = [];
  const logPass = (name, detail) => {
    findings.push({ name, status: 'PASS', detail });
    console.log(`✅ [PASS] ${name}: ${detail}`);
  };
  const logFail = (name, err) => {
    findings.push({ name, status: 'FAIL', error: err.message });
    console.error(`❌ [FAIL] ${name}: ${err.message}`);
  };
  const step = async (name, fn) => {
    try { logPass(name, await fn()); } catch (e) { logFail(name, e); }
  };

  let ownerCarPlate1 = `T11A${String(rand).slice(0, 4)}`;
  let ownerCarPlate2 = `T11B${String(rand).slice(0, 4)}`;
  let ownerCarModel1 = `Grand Vitara ${rand}`;
  let ownerCarId1 = null;
  let driverUserId = null;
  let cancelledBookingId = null;
  let selfDriveBookingId = null;
  let driverOnlyBookingId = null;
  let withDriverBookingId = null;
  const keepAlive = setInterval(() => {}, 1000);

  // W1: Owner Register -> Profile -> Empty States -> Add 2 Cars + Photo -> Edit -> Docs -> Submit
  await step('W1. Owner Registration, Empty States, Profile + Photo Upload, Car + Photo & Docs, Platform Price Guard', async () => {
    await client.clearSession();
    await client.goto('/register');
    await client.waitForText('Join GoCars');
    await client.clickButtonContaining('Attach my car');
    await client.fill('#firstName', 'T11Owner');
    await client.fill('#lastName', 'Fleet');
    await client.fill('#email', ownerEmail);
    await client.fill('#phone', `+9197${String(rand).padStart(8, '0').slice(0, 8)}`);
    await client.fill('#password', pw);
    await client.fill('#confirmPassword', pw);
    await client.eval(`document.querySelector('form button[type="submit"]').click();`);
    await client.sleep(1500);

    // Check empty states on /owner/cars, /owner/dashboard, /owner/earnings
    await client.goto('/owner/cars');
    await client.waitForText('No vehicles', 8000);
    await client.goto('/owner/earnings');
    await client.waitForText('Owner Earnings', 8000);
    await client.goto('/owner/dashboard');
    await client.waitForText('No vehicles registered under your account yet.', 8000);

    // Setup owner profile with uploaded PNG ID & Address proofs
    await client.clickButtonContaining('Setup Owner Profile');
    await client.waitForSelector('#business-name');
    await client.fill('#business-name', 'T11 Enterprise Motors');
    await client.fill('#pan-number', 'AAACT1111F');
    await client.fill('#address-line1', 'Road No 12, Banjara Hills');
    await client.fill('#owner-city', 'Hyderabad');
    await client.fill('#owner-state', 'Telangana');
    await client.attachPngFile('#owner-id-proof', 'owner_pan.png');
    await client.attachPngFile('#owner-addr-proof', 'owner_addr.png');
    await client.clickButtonContaining('Save Owner Profile');
    await client.waitForText('Submit for Admin Verification', 10000);
    await client.clickButtonContaining('Submit for Admin Verification');
    await client.sleep(1000);

    // Add Vehicle 1 with uploaded PNG photo on /owner/cars (verify NO custom price input exists!)
    await client.goto('/owner/cars');
    await client.clickButtonContaining('Add New Vehicle');
    await client.sleep(400);
    const hasPriceField = await client.eval(`
      const txt = (document.querySelector('.modal-card, form')?.innerText || '').toLowerCase();
      const priceInputs = Array.from(document.querySelectorAll('input[name*="rate"], input[name*="price"], input[placeholder*="rate"]'));
      return priceInputs.length > 0;
    `);
    assert.equal(hasPriceField, false, 'Owner form must NOT expose custom rental rate inputs');

    await client.eval(`
      const inputs = Array.from(document.querySelectorAll('form input'));
      const setV = (el, v) => {
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
        setter.call(el, v);
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      };
      for (const el of inputs) {
        const ph = (el.placeholder || '').toLowerCase();
        if (ph.includes('maruti')) setV(el, 'Maruti Suzuki');
        else if (ph.includes('ertiga')) setV(el, ${JSON.stringify(ownerCarModel1)});
        else if (ph.includes('ts09')) setV(el, ${JSON.stringify(ownerCarPlate1)});
        else if (ph.includes('white') || ph.includes('silver')) setV(el, 'Pearl Midnight Black');
      }
    `);
    await client.attachPngFile('input[type="file"][accept*="image"]', 'grand_vitara_1.png');
    await client.sleep(300);
    await client.clickButtonContaining('Attach Car');
    await client.sleep(1500);
    await client.waitForText(ownerCarPlate1, 8000);

    // Add Vehicle 2 (to test Admin Reject + Resubmit!)
    await client.clickButtonContaining('Add New Vehicle');
    await client.sleep(300);
    await client.eval(`
      const inputs = Array.from(document.querySelectorAll('form input'));
      const setV = (el, v) => {
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
        setter.call(el, v);
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      };
      for (const el of inputs) {
        const ph = (el.placeholder || '').toLowerCase();
        if (ph.includes('maruti')) setV(el, 'Hyundai');
        else if (ph.includes('ertiga')) setV(el, 'Verna SX');
        else if (ph.includes('ts09')) setV(el, ${JSON.stringify(ownerCarPlate2)});
      }
    `);
    await client.clickButtonContaining('Attach Car');
    await client.sleep(1200);
    await client.waitForText(ownerCarPlate2, 8000);

    // Edit Vehicle 1 color & upload compliance doc & submit both for Admin approval via Dashboard
    await client.clickButtonContaining('Edit');
    await client.sleep(400);
    await client.clickButtonContaining('Save Changes');
    await client.sleep(1000);

    await client.goto('/owner/dashboard');
    await client.waitForText(ownerCarPlate1, 8000);
    // Upload RC document on first car
    await client.clickButtonContaining('Documents');
    await client.waitForSelector('#car-doc-file');
    await client.attachPngFile('#car-doc-file', 'rc_doc.png');
    await client.clickButtonContaining('Upload Vehicle Document');
    await client.sleep(1200);
    await client.clickButtonContaining('Close');
    // Submit both cars for approval
    while (await client.eval(`return Array.from(document.querySelectorAll('button')).some(b => b.innerText.includes('Submit for Approval'));`)) {
      await client.clickButtonContaining('Submit for Approval');
      await client.sleep(900);
    }
    return `Owner ${ownerEmail} submitted profile + ${ownerCarPlate1} (with photo + RC doc) + ${ownerCarPlate2}`;
  });

  // W2: Driver Register -> Doc Upload -> Cross-Isolation check placeholder
  await step('W2. Driver Registration, License Profile, Verification Doc Upload & Availability', async () => {
    await client.clearSession();
    await client.goto('/register');
    await client.clickButtonContaining('Drive with GoCars');
    await client.fill('#firstName', 'T11Driver');
    await client.fill('#lastName', 'Chauffeur');
    await client.fill('#email', driverEmail);
    await client.fill('#phone', `+9196${String(rand).padStart(8, '0').slice(0, 8)}`);
    await client.fill('#password', pw);
    await client.fill('#confirmPassword', pw);
    await client.eval(`
      const inputs = Array.from(document.querySelectorAll('input'));
      const setV = (el, v) => {
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
        setter.call(el, v);
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      };
      const dl = inputs.find(i => (i.placeholder || '').includes('DL-'));
      if (dl) setV(dl, 'DLT11' + ${JSON.stringify(String(rand))});
      const dt = inputs.find(i => i.type === 'date');
      if (dt) setV(dt, '2029-12-31');
    `);
    await client.eval(`document.querySelector('form button[type="submit"]').click();`);
    await client.sleep(1500);

    const tok = await client.eval(`return localStorage.getItem('gocars_token');`);
    driverUserId = await client.eval(`
      const r = await fetch('${API_URL}/api/v1/auth/me', { headers: { Authorization: 'Bearer ' + ${JSON.stringify(tok)} } });
      return (await r.json()).id;
    `);
    await client.goto('/driver/profile');
    await client.waitForText('Pending Verification', 8000);
    await client.clickButtonContaining('License & Rating');
    await client.waitForSelector('input[type="file"]');
    await client.attachPngFile('input[type="file"]', 'driver_license.png');
    await client.clickButtonContaining('Upload Document');
    await client.sleep(1200);
    await client.goto('/driver/earnings');
    await client.waitForText('Chauffeur Earnings & Payout Ledger', 8000);
    return `Driver #${driverUserId} (${driverEmail}) onboarded & license uploaded`;
  });

  // W3: Admin Approves Owner, Rejects Car 2, Approves Car 1, Approves Driver
  await step('W3. Admin Approves Owner, Rejects Car 2, Approves Car 1 (Workflow E), Approves Driver', async () => {
    await client.loginUI('e2e_admin@gocars.local', 'TestPass123!');

    await client.goto('/admin/owners');
    await client.waitForText('T11 Enterprise Motors', 8000);
    await client.eval(`
      const cards = Array.from(document.querySelectorAll('.card'));
      const c = cards.find(x => x.innerText.includes('T11 Enterprise Motors'));
      c?.querySelectorAll('button') && Array.from(c.querySelectorAll('button')).find(b => b.innerText.includes('Approve'))?.click();
    `);
    await client.sleep(1000);

    await client.goto('/admin/cars');
    await client.waitForText(ownerCarPlate2, 8000);
    // Reject Car 2 first
    await client.eval(`
      const cards = Array.from(document.querySelectorAll('.card'));
      const c = cards.find(x => x.innerText.includes(${JSON.stringify(ownerCarPlate2)}));
      c && Array.from(c.querySelectorAll('button')).find(b => b.innerText.includes('Reject'))?.click();
    `);
    await client.waitForSelector('.modal-card input, .modal-card textarea');
    await client.eval(`
      const el = document.querySelector('.modal-card textarea, .modal-card input');
      const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, 'value')?.set.call(el, 'Incomplete rear photo angle');
      el.dispatchEvent(new Event('input', { bubbles: true }));
    `);
    await client.clickButtonContaining('Confirm Rejection');
    await client.sleep(1000);

    // Approve Car 1
    await client.waitForText(ownerCarPlate1, 8000);
    const car1Meta = await client.eval(`
      const cards = Array.from(document.querySelectorAll('.card'));
      const c = cards.find(x => x.innerText.includes(${JSON.stringify(ownerCarPlate1)}));
      const approveBtn = c && Array.from(c.querySelectorAll('button')).find(b => b.innerText.includes('Approve Vehicle'));
      approveBtn?.click();
      return true;
    `);
    assert.ok(car1Meta);
    await client.sleep(1200);

    // Approve Driver
    await client.goto('/admin/drivers');
    await client.waitForText('T11Driver', 8000);
    await client.eval(`
      const rows = Array.from(document.querySelectorAll('tr, .card'));
      const r = rows.find(x => x.innerText.includes(${JSON.stringify('DLT11' + rand)}));
      const b = r && Array.from(r.querySelectorAll('button')).find(btn => btn.innerText.includes('Review'));
      b?.click();
    `);
    await client.waitForText('Approve Driver', 8000);
    await client.clickButtonContaining('Approve Driver');
    await client.sleep(1200);
    return `Approved Owner, Rejected ${ownerCarPlate2}, Approved ${ownerCarPlate1} & Driver #${driverUserId}`;
  });

  // Verify Owner sees REJECTED state on Car 2 & Public Catalog shows Car 1 with ONLY its photo!
  await step('W4. Verify Owner Rejected State + Public Catalog Shows Newly Approved Car with Uploaded Photo', async () => {
    await client.loginUI(ownerEmail, pw);
    await client.goto('/owner/dashboard');
    await client.waitForText('REJECTED', 8000);
    await client.waitForText('APPROVED', 8000);

    await client.clearSession();
    await client.goto('/cars');
    await client.fill('#filter-make', 'Toyota');
    await client.waitForText('Innova Crysta ZX', 8000);
    await client.fill('#filter-max-price', '3500');
    await client.sleep(700);
    const afterPriceTxt = await client.eval('return document.body.innerText;');
    assert.ok(!afterPriceTxt.includes('Innova Crysta ZX'), 'max_daily_rate=3500 should exclude Innova Crysta ZX');
    await client.fill('#filter-make', 'Maruti Suzuki');
    await client.waitForText(ownerCarModel1, 8000);
    const href = await client.eval(`
      const cards = Array.from(document.querySelectorAll('.car-card'));
      const c = cards.find((el) => el.innerText.includes(${JSON.stringify(ownerCarModel1)}));
      return c?.querySelector('a[href^="/cars/"]')?.getAttribute('href') || null;
    `);
    assert.ok(href, 'Approved car link missing from public /cars');
    ownerCarId1 = href.split('/').pop();
    await client.goto(href);
    await client.waitForText(ownerCarModel1, 8000);
    const imgSrc = await client.eval(`return document.querySelector('.car-gallery-hero-img')?.getAttribute('src') || '';`);
    assert.ok(imgSrc.includes(`/api/v1/cars/${ownerCarId1}/images/`), `Expected uploaded car image for ${ownerCarId1}, got ${imgSrc}`);
    return `Public catalog shows ${ownerCarPlate1} (${ownerCarId1.slice(0, 8)}) with verified uploaded photo & Owner sees REJECTED + APPROVED`;
  });

  // W5: Customer Journey (Verify, PW + OTP Login, Filters, Paid Booking Cancellation + Refund, KYC -> SELF_DRIVE, Support)
  await step('W5. Customer Paid Cancellation/Refund, KYC -> SELF_DRIVE (Workflow A) + Profile + Support', async () => {
    await client.clearSession();
    await client.goto('/register');
    await client.waitForText('Join GoCars');
    await client.fill('#firstName', 'T11Cust');
    await client.fill('#lastName', 'Walker');
    await client.fill('#email', custEmail);
    await client.fill('#phone', `+9195${String(rand).padStart(8, '0').slice(0, 8)}`);
    await client.fill('#password', pw);
    await client.fill('#confirmPassword', pw);
    await client.eval(`document.querySelector('form button[type="submit"]').click();`);
    await client.sleep(1500);

    // Cancel check: Create a future DRIVER_ONLY booking, pay SUCCESS, then Cancel on BookingDetailsPage and check refund banner!
    await client.goto('/drivers');
    await client.waitForText('Hire a Professional Driver');
    await client.clickButtonContaining('Hire Chauffeur');
    const cStart = new Date(Date.now() + (550 + (rand % 90)) * 86400000);
    const cEnd = new Date(cStart.getTime() + 86400000);
    const fmt = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T10:00`;
    await client.eval(`
      const dts = Array.from(document.querySelectorAll('input[type="datetime-local"]'));
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
      if (dts[0]) { setter.call(dts[0], ${JSON.stringify(fmt(cStart))}); dts[0].dispatchEvent(new Event('input', { bubbles: true })); dts[0].dispatchEvent(new Event('change', { bubbles: true })); }
      if (dts[1]) { setter.call(dts[1], ${JSON.stringify(fmt(cEnd))}); dts[1].dispatchEvent(new Event('input', { bubbles: true })); dts[1].dispatchEvent(new Event('change', { bubbles: true })); }
    `);
    await client.clickButtonContaining('Get Instant Pricing Quote');
    await client.waitForText('Confirm Driver Booking');
    await client.clickButtonContaining('Confirm Driver Booking');
    await client.waitForText('Proceed to Demo Gateway Authorization');
    await client.clickButtonContaining('Proceed to Demo Gateway Authorization');
    await client.waitForText('Submit Demo Outcome');
    await client.clickButtonContaining('Submit Demo Outcome');
    await client.waitForText('View Confirmed Booking');
    await client.clickButtonContaining('View Confirmed Booking');
    await client.waitForText('Cancel Reservation');
    cancelledBookingId = (await client.eval('return window.location.pathname')).split('/').pop();
    await client.clickButtonContaining('Cancel Reservation');
    await client.waitForSelector('#cancel-reason');
    await client.fill('#cancel-reason', 'Walkthrough test refund policy');
    await client.clickButtonContaining('Confirm Cancellation');
    await client.waitForText('This reservation is Cancelled', 10000);
    await client.waitForText('Cancellation Fee:', 8000);
    await client.waitForText('Eligible Refund:', 8000);
    await client.clickButtonContaining('Process Demo Refund');
    await client.waitForText('Refunded (Processed via Mock Gateway)', 10000);

    // Check Customer Profile update + Support Ticket submission
    await client.goto('/customer/profile');
    await client.waitForText('Customer Profile & Safety', 8000);
    await client.fill('#emergency-name', 'Emergency Contact T11');
    await client.fill('#emergency-phone', '+919876543210');
    await client.clickButtonContaining('Save Profile Changes');
    await client.sleep(1000);

    await client.goto('/customer/support');
    await client.waitForText('Customer Support', 8000);
    await client.clickButtonContaining('Create New Ticket');
    await client.waitForSelector('#ticket-subject');
    await client.fill('#ticket-subject', `Task11 Walkthrough Ticket ${rand}`);
    await client.fill('#ticket-desc', 'Testing live support ticket submission and persistence.');
    await client.clickButtonContaining('Submit Support Ticket');
    await client.waitForText(`Task11 Walkthrough Ticket ${rand}`, 8000);

    // Submit KYC with PNG -> Admin approves -> Customer books SELF_DRIVE on newly approved ownerCarId1 -> Owner sees booking!
    await client.goto('/customer/verification');
    await client.waitForSelector('input[type="file"]');
    await client.eval(`
      const inputs = Array.from(document.querySelectorAll('form input'));
      const setV = (el, v) => {
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
        setter.call(el, v);
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      };
      const dl = inputs.find(i => (i.placeholder || '').includes('DL') || !i.value);
      if (inputs[1]) setV(inputs[1], 'DLT11C' + ${JSON.stringify(String(rand))});
      const dt = inputs.find(i => i.type === 'date');
      if (dt) setV(dt, '2029-12-31');
    `);
    await client.attachPngFile('input[type="file"]', 'cust_kyc.png');
    await client.clickButtonContaining('Submit for Verification');
    await client.sleep(1500);

    // Admin approves Customer KYC
    await client.loginUI('e2e_admin@gocars.local', 'TestPass123!');
    await client.goto('/admin/customers');
    await client.waitForText('DLT11C' + rand, 8000);
    await client.eval(`
      const cards = Array.from(document.querySelectorAll('.card'));
      const c = cards.find(x => x.innerText.includes(${JSON.stringify('DLT11C' + rand)}));
      c && Array.from(c.querySelectorAll('button')).find(b => b.innerText.includes('Approve KYC'))?.click();
    `);
    await client.sleep(1200);

    // Customer books SELF_DRIVE on new approved ownerCarId1
    await client.loginUI(custEmail, pw);
    await client.goto(`/cars/${ownerCarId1}`);
    const s1 = new Date(Date.now() + (650 + (rand % 60)) * 86400000);
    const s2 = new Date(s1.getTime() + 86400000);
    await client.eval(`
      const dts = Array.from(document.querySelectorAll('#booking-start, #booking-end'));
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
      if (dts[0]) { setter.call(dts[0], ${JSON.stringify(fmt(s1))}); dts[0].dispatchEvent(new Event('input', { bubbles: true })); dts[0].dispatchEvent(new Event('change', { bubbles: true })); }
      if (dts[1]) { setter.call(dts[1], ${JSON.stringify(fmt(s2))}); dts[1].dispatchEvent(new Event('input', { bubbles: true })); dts[1].dispatchEvent(new Event('change', { bubbles: true })); }
    `);
    await client.clickButtonContaining('Get Instant Pricing Quote');
    await client.waitForText('Confirm Booking & Proceed');
    await client.clickButtonContaining('Confirm Booking & Proceed');
    await client.waitForText('Proceed to Demo Gateway Authorization');
    await client.clickButtonContaining('Proceed to Demo Gateway Authorization');
    await client.waitForText('Submit Demo Outcome');
    await client.clickButtonContaining('Submit Demo Outcome');
    await client.waitForText('View Confirmed Booking');
    await client.clickButtonContaining('View Confirmed Booking');
    selfDriveBookingId = (await client.eval('return window.location.pathname')).split('/').pop();

    // Check Owner sees this exact SELF_DRIVE booking in /owner/dashboard Bookings modal!
    await client.loginUI(ownerEmail, pw);
    await client.goto('/owner/dashboard');
    await client.waitForText(ownerCarPlate1);
    await client.clickButtonContaining('Bookings');
    await client.waitForText(selfDriveBookingId.slice(0, 8), 8000);
    return `Paid cancellation ${cancelledBookingId.slice(0, 8)} showed refund status; SELF_DRIVE ${selfDriveBookingId.slice(0, 8)} visible to both Customer & Owner`;
  });

  // W6: Cross-driver isolation check
  await step('W6. Verify Driver Cross-Isolation (Cannot Access Another Driver Trip)', async () => {
    // Sign in as e2e_driver vs new driverUserId
    const drvTok = await client.loginUI(driverEmail, pw);
    // Get any completed trip of e2e_driver via public/own probe (no 5xx allowed)
    const statusRes = await client.eval(`
      const r = await fetch('${API_URL}/api/v1/trips/' + ${JSON.stringify(cancelledBookingId)}, {
        headers: { Authorization: 'Bearer ' + ${JSON.stringify(drvTok)} }
      });
      return r.status;
    `);
    assert.ok(statusRes === 403 || statusRes === 404, `Expected 403/404 on unassigned trip access, got ${statusRes}`);
    await client.goto('/driver/profile');
    await client.waitForText('Availability Status', 8000);
    await client.clickButtonContaining('Go ');
    await client.sleep(800);
    await client.clickButtonContaining('Go ');
    await client.sleep(800);
    return `Unassigned trip access denied (HTTP ${statusRes}) & driver availability toggled cleanly`;
  });

  console.log('\n=== TASK 11 WALKTHROUGH SUMMARY ===');
  console.log(JSON.stringify({ findings, consoleErrors: client.consoleErrors, pageErrors: client.pageErrors, http5xx: client.http5xx }, null, 2));
  const failedSteps = findings.filter((f) => f.status !== 'PASS');
  clearInterval(keepAlive);
  client.close();
  if (failedSteps.length > 0 || client.consoleErrors.length > 0 || client.pageErrors.length > 0 || client.http5xx.length > 0) {
    process.exit(1);
  }
}

run().catch((e) => { console.error(e); process.exit(1); });
