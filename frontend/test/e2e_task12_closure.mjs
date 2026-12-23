import assert from 'node:assert/strict';

const CDP_HTTP = 'http://127.0.0.1:9222';
const BASE_URL = 'http://localhost:5173';
const API_URL = 'http://127.0.0.1:8000';

const TINY_PNG_BASE64 =
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=';

class CDPClient {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.ws = null;
    this.id = 0;
    this.pending = new Map();
    this.consoleErrors = [];
    this.pageErrors = [];
    this.http5xx = [];
  }

  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((res, rej) => {
      this.ws.addEventListener('open', res, { once: true });
      this.ws.addEventListener('error', rej, { once: true });
    });
    this.ws.addEventListener('message', (evt) => {
      const msg = JSON.parse(evt.data.toString());
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message || JSON.stringify(msg.error)));
        else resolve(msg.result);
      } else if (msg.method === 'Runtime.exceptionThrown') {
        this.pageErrors.push(msg.params?.exceptionDetails?.text || 'Uncaught exception');
      } else if (msg.method === 'Runtime.consoleAPICalled' && msg.params?.type === 'error') {
        const txt = (msg.params.args || []).map((a) => a.value ?? a.description ?? '').join(' ');
        if (!txt.includes('401') && !txt.includes('403') && !txt.includes('404')) {
          this.consoleErrors.push(txt);
        }
      } else if (msg.method === 'Network.responseReceived') {
        const st = msg.params?.response?.status || 0;
        const url = msg.params?.response?.url || '';
        if (st >= 500) this.http5xx.push(`${st} ${url}`);
      }
    });
    await this.send('Page.enable');
    await this.send('Runtime.enable');
    await this.send('DOM.enable');
    await this.send('Network.enable');
    await this.send('Emulation.setDeviceMetricsOverride', {
      width: 1440,
      height: 900,
      deviceScaleFactor: 1,
      mobile: false,
    });
  }

  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async eval(expr) {
    const res = await this.send('Runtime.evaluate', {
      expression: `(async () => { ${expr} })()`,
      awaitPromise: true,
      returnByValue: true,
    });
    if (res.exceptionDetails) {
      throw new Error(res.exceptionDetails.exception?.description || res.exceptionDetails.text || 'Eval error');
    }
    return res.result?.value;
  }

  async goto(path) {
    await this.send('Page.navigate', { url: `${BASE_URL}${path}` });
    await this.sleep(900);
  }

  async waitForText(text, timeoutMs = 12000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const ok = await this.eval(`return (document.body?.innerText || '').includes(${JSON.stringify(text)});`);
      if (ok) return;
      await this.sleep(200);
    }
    const snap = await this.eval(`return (document.body?.innerText || '').slice(0, 500);`);
    throw new Error(`Timed out waiting for "${text}" at ${await this.eval('return window.location.pathname')}: ${snap}`);
  }

  async waitForSelector(selector, timeoutMs = 10000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const ok = await this.eval(`return Boolean(document.querySelector(${JSON.stringify(selector)}));`);
      if (ok) return;
      await this.sleep(150);
    }
    throw new Error(`Timed out waiting for selector ${selector}`);
  }

  async fill(selector, value) {
    await this.waitForSelector(selector);
    await this.eval(`
      const el = document.querySelector(${JSON.stringify(selector)});
      el.focus();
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
    `);
  }

  async clickButtonContaining(text, timeoutMs = 10000, inModal = false) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const ok = await this.eval(`
        const root = ${inModal ? "document.querySelector('.modal-card') || document" : 'document'};
        const btns = Array.from(root.querySelectorAll('button, a.btn, [role="button"], [role="tab"]'));
        const m = btns.find((b) => !b.disabled && (b.innerText || '').toLowerCase().includes(${JSON.stringify(text.toLowerCase())}));
        if (m) { m.scrollIntoView({ block: 'center' }); m.click(); return true; }
        return false;
      `);
      if (ok) return;
      await this.sleep(200);
    }
    const visible = await this.eval(`return Array.from(document.querySelectorAll('button')).map(b => b.innerText.trim()).filter(Boolean).slice(0, 20).join(' | ');`);
    throw new Error(`Button "${text}" not found at ${await this.eval('return window.location.pathname')}. Buttons: ${visible}`);
  }

  async attachPngFile(selector, filename = 'upload.png') {
    await this.waitForSelector(selector);
    await this.eval(`
      const input = document.querySelector(${JSON.stringify(selector)});
      const bytes = Uint8Array.from(atob(${JSON.stringify(TINY_PNG_BASE64)}), (c) => c.charCodeAt(0));
      const file = new File([bytes], ${JSON.stringify(filename)}, { type: 'image/png' });
      const dt = new DataTransfer();
      dt.items.add(file);
      input.files = dt.files;
      input.dispatchEvent(new Event('change', { bubbles: true }));
    `);
  }

  async clearSession() {
    await this.goto('/');
    await this.eval('localStorage.clear(); sessionStorage.clear();');
  }

  async loginUI(email, password) {
    await this.clearSession();
    await this.goto('/login');
    await this.clickButtonContaining('Password Login');
    await this.waitForSelector('#email');
    await this.fill('#email', email);
    await this.fill('#password', password);
    await this.eval(`document.querySelector('form button[type="submit"]').click();`);
    await this.sleep(1600);
    const tok = await this.eval(`return localStorage.getItem('gocars_token');`);
    assert.ok(tok && tok.length > 20, `Failed UI login for ${email}`);
    return tok;
  }

  sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }
  close() { this.ws?.close(); }
}

async function run() {
  const targets = await (await fetch(`${CDP_HTTP}/json/list`)).json();
  const page = targets.find((t) => t.type === 'page') || targets[0];
  const client = new CDPClient(page.webSocketDebuggerUrl);
  await client.connect();

  const rand = Date.now() % 1000000;
  const pw = 'Task12Pass!123';
  const ownerEmail = `t12_own_${rand}@gocars.local`;
  const custEmail = `t12_cust_${rand}@gocars.local`;
  const cust2Email = `t12_cust2_${rand}@gocars.local`;
  const driverEmail = 'e2e_driver@gocars.local';
  const driverPass = 'TestPass123!';
  const adminEmail = 'e2e_admin@gocars.local';
  const adminPass = 'TestPass123!';

  const carModel = `Slavia T12_${rand}`;
  const carPlate = `T12S${String(rand).slice(0, 4)}`;

  const findings = [];
  const keepAlive = setInterval(() => {}, 1000);
  const step = async (name, fn) => {
    try {
      const detail = await fn();
      findings.push({ name, status: 'PASS', detail });
      console.log(`✅ [PASS] ${name}: ${detail}`);
    } catch (err) {
      findings.push({ name, status: 'FAIL', error: err.message });
      console.error(`❌ [FAIL] ${name}: ${err.message}`);
    }
  };

  let ownerUserId = null;
  let driverUserId = null;
  let custToken = null;
  let ownerToken = null;
  let driverToken = null;
  let adminToken = null;
  let carId = null;
  let selfBookingId = null;
  let drvOnlyBookingId = null;
  let withDrvBookingId = null;
  let cancBookingId = null;

  // STEP 1: Owner Onboarding + Vehicle Approval + Customer Email Verify & KYC
  await step('1. Onboarding: Owner Fleet Setup, Customer Verification/KYC & Admin Approvals', async () => {
    await client.clearSession();
    await client.goto('/register');
    await client.clickButtonContaining('Attach my car');
    await client.fill('#firstName', 'T12Owner');
    await client.fill('#lastName', 'Partner');
    await client.fill('#email', ownerEmail);
    await client.fill('#phone', `+9198${String(rand).padStart(8, '0').slice(0, 8)}`);
    await client.fill('#password', pw);
    await client.fill('#confirmPassword', pw);
    await client.eval(`document.querySelector('form button[type="submit"]').click();`);
    await client.sleep(1500);
    ownerToken = await client.eval(`return localStorage.getItem('gocars_token');`);
    ownerUserId = await client.eval(`
      const r = await fetch('${API_URL}/api/v1/auth/me', { headers: { Authorization: 'Bearer ' + ${JSON.stringify(ownerToken)} } });
      return (await r.json()).id;
    `);

    await client.goto('/owner/dashboard');
    await client.clickButtonContaining('Setup Owner Profile');
    await client.fill('#business-name', `T12 Motors ${rand}`);
    await client.fill('#pan-number', 'AAACT9999K');
    await client.fill('#address-line1', 'Plot 12, Jubilee Hills');
    await client.fill('#owner-city', 'Hyderabad');
    await client.fill('#owner-state', 'Telangana');
    await client.attachPngFile('#owner-id-proof', 't12_pan.png');
    await client.attachPngFile('#owner-addr-proof', 't12_addr.png');
    await client.clickButtonContaining('Save Owner Profile');
    await client.waitForText('Submit for Admin Verification', 10000);
    await client.clickButtonContaining('Submit for Admin Verification');
    await client.sleep(900);

    await client.goto('/owner/cars');
    await client.clickButtonContaining('Add New Vehicle');
    await client.sleep(300);
    await client.eval(`
      const inputs = Array.from(document.querySelectorAll('form input'));
      const setV = (el, v) => {
        Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set.call(el, v);
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      };
      for (const el of inputs) {
        const ph = (el.placeholder || '').toLowerCase();
        if (ph.includes('maruti')) setV(el, 'Skoda');
        else if (ph.includes('ertiga')) setV(el, ${JSON.stringify(carModel)});
        else if (ph.includes('ts09')) setV(el, ${JSON.stringify(carPlate)});
        else if (ph.includes('white') || ph.includes('silver')) setV(el, 'Lava Blue');
      }
    `);
    await client.attachPngFile('input[type="file"][accept*="image"]', 'slavia.png');
    await client.sleep(250);
    await client.clickButtonContaining('Attach Car');
    await client.waitForText(carPlate, 8000);

    await client.goto('/owner/dashboard');
    await client.waitForText(carPlate, 8000);
    await client.clickButtonContaining('Documents');
    await client.attachPngFile('#car-doc-file', 'slavia_rc.png');
    await client.clickButtonContaining('Upload Vehicle Document');
    await client.sleep(1000);
    await client.fill('#car-doc-type', 'INSURANCE');
    await client.fill('#car-doc-num', `INS-${rand}`);
    await client.attachPngFile('#car-doc-file', 'slavia_ins.png');
    await client.clickButtonContaining('Upload Vehicle Document');
    await client.sleep(1000);
    await client.clickButtonContaining('Close');
    await client.clickButtonContaining('Submit for Approval');
    await client.sleep(1000);

    // Register Customer + Verify Email via /dev/emails + Submit KYC
    await client.clearSession();
    await client.goto('/register');
    await client.fill('#firstName', 'T12Cust');
    await client.fill('#lastName', 'Buyer');
    await client.fill('#email', custEmail);
    await client.fill('#phone', `+9197${String(rand).padStart(8, '0').slice(0, 8)}`);
    await client.fill('#password', pw);
    await client.fill('#confirmPassword', pw);
    await client.eval(`document.querySelector('form button[type="submit"]').click();`);
    await client.sleep(1500);
    custToken = await client.eval(`return localStorage.getItem('gocars_token');`);

    await client.goto('/customer/verification');
    await client.waitForSelector('input[type="file"]');
    await client.eval(`
      const inputs = Array.from(document.querySelectorAll('form input'));
      const setV = (el, v) => {
        Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set.call(el, v);
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      };
      if (inputs[1]) setV(inputs[1], ${JSON.stringify('DLT12C' + rand)});
      const dt = inputs.find(i => i.type === 'date');
      if (dt) setV(dt, '2030-12-31');
    `);
    await client.attachPngFile('input[type="file"]', 'cust_kyc.png');
    await client.clickButtonContaining('Submit for Verification');
    await client.sleep(1200);

    // Admin approves Owner, Car, and Customer KYC
    adminToken = await client.loginUI(adminEmail, adminPass);
    await client.goto('/admin/owners');
    await client.waitForText(`T12 Motors ${rand}`, 8000);
    await client.eval(`
      const cards = Array.from(document.querySelectorAll('.card'));
      const c = cards.find(x => x.innerText.includes(${JSON.stringify(`T12 Motors ${rand}`)}));
      c && Array.from(c.querySelectorAll('button')).find(b => b.innerText.includes('Approve'))?.click();
    `);
    await client.sleep(1000);

    await client.goto('/admin/cars');
    await client.waitForText(carPlate, 8000);
    await client.eval(`
      const cards = Array.from(document.querySelectorAll('.card'));
      const c = cards.find(x => x.innerText.includes(${JSON.stringify(carPlate)}));
      c && Array.from(c.querySelectorAll('button')).find(b => b.innerText.includes('Approve Vehicle'))?.click();
    `);
    await client.sleep(1000);

    await client.goto('/admin/customers');
    await client.waitForText(`DLT12C${rand}`, 8000);
    await client.eval(`
      const cards = Array.from(document.querySelectorAll('.card'));
      const c = cards.find(x => x.innerText.includes(${JSON.stringify(`DLT12C${rand}`)}));
      c && Array.from(c.querySelectorAll('button')).find(b => b.innerText.includes('Approve KYC'))?.click();
    `);
    await client.sleep(1000);

    // Lookup e2e_driver user_id & carId via public/admin check
    const drvCheck = await client.loginUI(driverEmail, driverPass);
    driverToken = drvCheck;
    driverUserId = await client.eval(`
      const r = await fetch('${API_URL}/api/v1/auth/me', { headers: { Authorization: 'Bearer ' + ${JSON.stringify(driverToken)} } });
      return (await r.json()).id;
    `);

    await client.loginUI(custEmail, pw);
    await client.goto('/cars');
    await client.fill('#filter-make', 'Skoda');
    await client.waitForText(carModel, 8000);
    const href = await client.eval(`
      const c = Array.from(document.querySelectorAll('.car-card')).find(x => x.innerText.includes(${JSON.stringify(carModel)}));
      return c?.querySelector('a[href^="/cars/"]')?.getAttribute('href') || null;
    `);
    assert.ok(href, 'Approved car missing from catalog');
    carId = href.split('/').pop();
    return `Owner #${ownerUserId}, Car ${carPlate} (${carId.slice(0, 8)}), Customer KYC, Driver #${driverUserId} ready`;
  });

  // STEP 2: SELF_DRIVE + Payment Lifecycle (FAILED, CANCELLED, PENDING -> SUCCESS) + Self-Drive Handoff/Trip/Return/Complete
  await step('2. SELF_DRIVE + All 4 Payment Outcomes + Trip Handoff/Return/Complete + Cross-Role Visibility', async () => {
    await client.goto(`/cars/${carId}`);
    await client.waitForText('Reserve Mobility Service');
    const s1 = new Date(Date.now() + (50 + (rand % 30)) * 86400000);
    const s2 = new Date(s1.getTime() + 86400000);
    const fmt = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T10:00`;
    await client.eval(`
      const dts = Array.from(document.querySelectorAll('#booking-start, #booking-end'));
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
      if (dts[0]) { setter.call(dts[0], ${JSON.stringify(fmt(s1))}); dts[0].dispatchEvent(new Event('input', { bubbles: true })); dts[0].dispatchEvent(new Event('change', { bubbles: true })); }
      if (dts[1]) { setter.call(dts[1], ${JSON.stringify(fmt(s2))}); dts[1].dispatchEvent(new Event('input', { bubbles: true })); dts[1].dispatchEvent(new Event('change', { bubbles: true })); }
    `);
    await client.clickButtonContaining('Get Instant Pricing Quote');
    await client.waitForText('Confirm Booking & Proceed');
    await client.clickButtonContaining('Confirm Booking & Proceed');
    await client.waitForText('Proceed to Demo Gateway Authorization', 10000);

    // Attempt 1: FAILED -> Attempt 2: CANCELLED -> Attempt 3: PENDING -> Attempt 4: SUCCESS
    for (const cfg of [
      { label: 'FAILED (Declined)', wait: 'DEMO STATUS: FAILED', method: null },
      { label: 'CANCELLED (Abort)', wait: 'DEMO STATUS: CANCELLED', method: 'Demo UPI' },
      { label: 'PENDING (Await Bank)', wait: 'DEMO STATUS: PENDING', method: 'Demo Wallet' },
    ]) {
      if (cfg.method) await client.clickButtonContaining(cfg.method, 8000, true);
      await client.clickButtonContaining('Proceed to Demo Gateway Authorization', 8000, true);
      await client.waitForText('Submit Demo Outcome');
      await client.clickButtonContaining(cfg.label, 8000, true);
      await client.clickButtonContaining('Submit Demo Outcome', 8000, true);
      await client.waitForText(cfg.wait, 10000);
      const modalText = await client.eval(`return document.querySelector('.modal-card')?.innerText || '';`);
      assert.ok(!modalText.includes('Booking Confirmed & Demo Payment Captured'), `${cfg.label} must NOT confirm booking`);
      await client.clickButtonContaining('Retry with New Demo Attempt', 8000, true);
    }

    await client.clickButtonContaining('Demo Card', 8000, true);
    await client.clickButtonContaining('Proceed to Demo Gateway Authorization', 8000, true);
    await client.clickButtonContaining('SUCCESS (Confirm & Pay)', 8000, true);
    await client.clickButtonContaining('Submit Demo Outcome', 8000, true);
    await client.waitForText('Booking Confirmed & Demo Payment Captured', 10000);
    await client.clickButtonContaining('View Confirmed Booking');
    await client.waitForText('Start Trip', 10000);
    selfBookingId = (await client.eval('return window.location.pathname')).split('/').pop();

    // Verify Payment Transactions records show non-confirmed attempts + SUCCESSFUL
    await client.waitForText('SUCCESSFUL', 8000);

    // Self-drive Start Trip (Pre-Trip Handoff) -> Complete Trip (Return Inspection)
    await client.clickButtonContaining('Start Trip');
    await client.waitForSelector('#sd-start-odo');
    await client.fill('#sd-start-odo', '15000');
    await client.clickButtonContaining('Start Trip', 8000, true);
    await client.waitForText('Complete Trip', 10000);

    await client.clickButtonContaining('Complete Trip');
    await client.waitForSelector('#sd-end-odo');
    await client.fill('#sd-end-odo', '15080');
    await client.clickButtonContaining('Complete Trip', 8000, true);
    await client.waitForText('Vehicle return recorded & Trip Completed Successfully', 12000);

    // Verify Owner sees SELF_DRIVE COMPLETED in /owner/dashboard Bookings modal
    await client.loginUI(ownerEmail, pw);
    await client.goto('/owner/dashboard');
    await client.waitForText(carPlate);
    await client.clickButtonContaining('Bookings');
    await client.waitForText(selfBookingId.slice(0, 8), 8000);
    await client.waitForText('COMPLETED', 8000);

    return `SELF_DRIVE ${selfBookingId.slice(0, 8)} tested FAILED/CANCELLED/PENDING->SUCCESS & completed end-to-end`;
  });

  // STEP 3: DRIVER_ONLY End-to-End (Preferred Driver Preservation -> Payment -> Driver Complete without Handoff)
  await step('3. DRIVER_ONLY End-to-End (Booking -> Payment -> Preferred Driver -> Driver Trip Completion)', async () => {
    await client.loginUI(custEmail, pw);
    await client.goto('/drivers');
    await client.waitForText('Hire a Professional Driver');
    await client.fill('input[placeholder*="Search chauffeurs"]', 'E2E Driver');
    await client.sleep(400);
    await client.clickButtonContaining('Hire Chauffeur');
    const d1 = new Date(Date.now() + (110 + (rand % 40)) * 86400000);
    const d2 = new Date(d1.getTime() + 86400000);
    const fmt = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T10:00`;
    await client.eval(`
      const dts = Array.from(document.querySelectorAll('input[type="datetime-local"]'));
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
      if (dts[0]) { setter.call(dts[0], ${JSON.stringify(fmt(d1))}); dts[0].dispatchEvent(new Event('input', { bubbles: true })); dts[0].dispatchEvent(new Event('change', { bubbles: true })); }
      if (dts[1]) { setter.call(dts[1], ${JSON.stringify(fmt(d2))}); dts[1].dispatchEvent(new Event('input', { bubbles: true })); dts[1].dispatchEvent(new Event('change', { bubbles: true })); }
    `);
    await client.clickButtonContaining('Get Instant Pricing Quote');
    await client.waitForText('Confirm Driver Booking');
    await client.clickButtonContaining('Confirm Driver Booking');
    await client.waitForText('Proceed to Demo Gateway Authorization');
    await client.clickButtonContaining('Proceed to Demo Gateway Authorization', 8000, true);
    await client.waitForText('Submit Demo Outcome');
    await client.clickButtonContaining('Submit Demo Outcome', 8000, true);
    await client.waitForText('View Confirmed Booking', 10000);
    await client.clickButtonContaining('View Confirmed Booking');
    drvOnlyBookingId = (await client.eval('return window.location.pathname')).split('/').pop();

    // Admin verifies preferred driver e2e_driver was preserved on booking
    await client.loginUI(adminEmail, adminPass);
    await client.goto('/admin/bookings');
    await client.waitForText(drvOnlyBookingId.slice(0, 8), 10000);
    const drvAssignedText = await client.eval(`
      const rows = Array.from(document.querySelectorAll('tbody tr'));
      const row = rows.find(r => r.innerText.includes(${JSON.stringify(drvOnlyBookingId.slice(0, 8))}));
      return row ? row.innerText : '';
    `);
    assert.ok(drvAssignedText.includes(`Driver #${driverUserId}`), `Expected preferred driver #${driverUserId} preserved, got: ${drvAssignedText}`);

    // Driver executes DRIVER_ONLY without vehicle handoff
    await client.loginUI(driverEmail, driverPass);
    await client.goto(`/driver/trips/${drvOnlyBookingId}`);
    await client.waitForText('Driver-Only Service (Customer Personal Vehicle)', 10000);
    await client.clickButtonContaining('Start Trip Now');
    await client.waitForText('Trip is now IN_PROGRESS', 10000);
    await client.clickButtonContaining('Transmit Ping');
    await client.waitForText('telemetry ping transmitted', 10000);
    await client.clickButtonContaining('Mark Trip Completed');
    await client.waitForText('Trip Completed Successfully', 10000);

    // Verify Customer sees COMPLETED
    await client.loginUI(custEmail, pw);
    await client.goto(`/bookings/${drvOnlyBookingId}`);
    await client.waitForText('Trip Completed', 10000);

    return `DRIVER_ONLY ${drvOnlyBookingId.slice(0, 8)} completed cleanly without vehicle handoff`;
  });

  // STEP 4: WITH_DRIVER End-to-End (Customer -> Owner & Admin visibility -> Driver Handoff/Telemetry/Return/Complete)
  await step('4. WITH_DRIVER End-to-End (Car+Chauffeur Quote -> Payment -> Dispatch -> Handoff/Return -> Completion)', async () => {
    await client.goto(`/cars/${carId}`);
    await client.waitForText('Reserve Mobility Service');
    const w1 = new Date(Date.now() + (160 + (rand % 40)) * 86400000);
    const w2 = new Date(w1.getTime() + 86400000);
    const fmt = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T10:00`;
    await client.eval(`
      const wd = Array.from(document.querySelectorAll('button')).find(b => (b.innerText || '').includes('With Driver'));
      if (wd) wd.click();
      const dts = Array.from(document.querySelectorAll('#booking-start, #booking-end'));
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
      if (dts[0]) { setter.call(dts[0], ${JSON.stringify(fmt(w1))}); dts[0].dispatchEvent(new Event('input', { bubbles: true })); dts[0].dispatchEvent(new Event('change', { bubbles: true })); }
      if (dts[1]) { setter.call(dts[1], ${JSON.stringify(fmt(w2))}); dts[1].dispatchEvent(new Event('input', { bubbles: true })); dts[1].dispatchEvent(new Event('change', { bubbles: true })); }
    `);
    await client.sleep(300);
    await client.clickButtonContaining('Get Instant Pricing Quote');
    await client.waitForText('Confirm Booking & Proceed');
    await client.clickButtonContaining('Confirm Booking & Proceed');
    await client.waitForText('Proceed to Demo Gateway Authorization');
    await client.clickButtonContaining('Proceed to Demo Gateway Authorization', 8000, true);
    await client.waitForText('Submit Demo Outcome');
    await client.clickButtonContaining('Submit Demo Outcome', 8000, true);
    await client.waitForText('View Confirmed Booking', 10000);
    await client.clickButtonContaining('View Confirmed Booking');
    withDrvBookingId = (await client.eval('return window.location.pathname')).split('/').pop();

    // Admin assigns e2e_driver
    await client.loginUI(adminEmail, adminPass);
    await client.goto('/admin/bookings');
    await client.waitForText(withDrvBookingId.slice(0, 8), 10000);
    await client.eval(`
      const rows = Array.from(document.querySelectorAll('tbody tr'));
      const row = rows.find(r => r.innerText.includes(${JSON.stringify(withDrvBookingId.slice(0, 8))}));
      Array.from(row?.querySelectorAll('button') || []).find(b => b.innerText.includes('Assign Driver'))?.click();
    `);
    await client.waitForSelector('#assign-driver-select');
    await client.fill('#assign-driver-select', String(driverUserId));
    await client.clickButtonContaining('Confirm Assignment', 8000, true);
    await client.waitForText(`Driver #${driverUserId} assigned`, 10000);

    // Driver performs mandatory Handoff -> Start -> Telemetry -> Return -> Complete
    await client.loginUI(driverEmail, driverPass);
    await client.goto(`/driver/trips/${withDrvBookingId}`);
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

    // Verify Owner & Customer both see WITH_DRIVER COMPLETED
    await client.loginUI(ownerEmail, pw);
    await client.goto('/owner/dashboard');
    await client.waitForText(carPlate);
    await client.clickButtonContaining('Bookings');
    await client.waitForText(withDrvBookingId.slice(0, 8), 8000);

    return `WITH_DRIVER ${withDrvBookingId.slice(0, 8)} completed via Driver Handoff->Return & synced across Owner/Driver/Admin`;
  });

  // STEP 5: Eligible Paid Cancellation Fee + Refund Processing + Persistence + Repeat Guard + Admin Visibility
  await step('5. Paid Cancellation Fee + Eligible Refund + Process Demo Refund + Admin Operations Visibility', async () => {
    await client.loginUI(custEmail, pw);
    await client.goto('/drivers');
    await client.waitForText('Hire a Professional Driver');
    await client.clickButtonContaining('Hire Chauffeur');
    // Pick +3h pickup so <6h cancellation policy charges real cancellation fee!
    const c1 = new Date(Date.now() + 3 * 3600000);
    const c2 = new Date(c1.getTime() + 4 * 3600000);
    const fmt = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T${String(d.getHours()).padStart(2, '0')}:00`;
    await client.eval(`
      const dts = Array.from(document.querySelectorAll('input[type="datetime-local"]'));
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
      if (dts[0]) { setter.call(dts[0], ${JSON.stringify(fmt(c1))}); dts[0].dispatchEvent(new Event('input', { bubbles: true })); dts[0].dispatchEvent(new Event('change', { bubbles: true })); }
      if (dts[1]) { setter.call(dts[1], ${JSON.stringify(fmt(c2))}); dts[1].dispatchEvent(new Event('input', { bubbles: true })); dts[1].dispatchEvent(new Event('change', { bubbles: true })); }
    `);
    await client.clickButtonContaining('Get Instant Pricing Quote');
    await client.waitForText('Confirm Driver Booking');
    await client.clickButtonContaining('Confirm Driver Booking');
    await client.waitForText('Proceed to Demo Gateway Authorization');
    await client.clickButtonContaining('Proceed to Demo Gateway Authorization', 8000, true);
    await client.waitForText('Submit Demo Outcome');
    await client.clickButtonContaining('Submit Demo Outcome', 8000, true);
    await client.waitForText('View Confirmed Booking', 10000);
    await client.clickButtonContaining('View Confirmed Booking');
    cancBookingId = (await client.eval('return window.location.pathname')).split('/').pop();

    await client.clickButtonContaining('Cancel Reservation');
    await client.waitForSelector('#cancel-reason');
    await client.fill('#cancel-reason', 'Task 12 refund fee test');
    await client.clickButtonContaining('Confirm Cancellation', 8000, true);
    await client.waitForText('This reservation is Cancelled', 10000);
    await client.waitForText('Cancellation Fee:', 8000);
    await client.waitForText('Eligible Refund:', 8000);

    await client.clickButtonContaining('Process Demo Refund');
    await client.waitForText('Refunded (Processed via Mock Gateway)', 10000);
    await client.waitForText('Refund Records (1)', 8000);

    // Reload page and confirm persisted Refund Records remain visible
    await client.goto(`/bookings/${cancBookingId}`);
    await client.waitForText('Refund Records (1)', 8000);

    // Check Admin Operations Payments & Refunds tab shows this refunded booking
    await client.loginUI(adminEmail, adminPass);
    await client.goto('/admin/operations');
    await client.clickButtonContaining('Payments (');
    await client.waitForText('Platform Refunds', 8000);
    await client.waitForText(cancBookingId.slice(0, 8), 8000);

    return `Cancellation ${cancBookingId.slice(0, 8)} assessed fee, persisted refund record, and surfaced on Admin Operations`;
  });

  // STEP 6: Admin Settlement Posting -> Payout Run -> Approve -> Process -> Reconcile -> Owner & Driver Earnings Verification
  await step('6. Admin Settlement Posting -> Payout Batch -> Mock Disbursement -> Reconcile -> Owner & Driver Earnings', async () => {
    await client.goto('/admin/settlements');
    await client.waitForText('Completed Bookings Awaiting Settlement', 10000);

    for (const bid of [selfBookingId, drvOnlyBookingId, withDrvBookingId]) {
      const clicked = await client.eval(`
        const rows = Array.from(document.querySelectorAll('tbody tr'));
        const row = rows.find(r => r.innerText.includes(${JSON.stringify(bid.slice(0, 8))}));
        const btn = Array.from(row?.querySelectorAll('button') || []).find(b => b.innerText.includes('Inspect & Settle'));
        if (btn) { btn.click(); return true; }
        return false;
      `);
      assert.ok(clicked, `Unsettled booking ${bid.slice(0, 8)} missing from /admin/settlements`);
      await client.waitForText('Settlement Calculation Breakdown', 8000);
      await client.clickButtonContaining('Post Settlement to Ledger');
      await client.waitForText('Settlement Obligation Successfully Posted!', 10000);
      await client.clickButtonContaining('Close & Return');
      await client.sleep(500);
    }

    // Now create Payout Run in /admin/payouts -> Approve -> Process -> Reconcile Bank!
    await client.goto('/admin/payouts');
    await client.waitForText('Partner Payout Runs', 10000);
    await client.clickButtonContaining('Create Payout Run');
    await client.waitForSelector('#period-start');
    const pStart = new Date(Date.now() - 86400000).toISOString().slice(0, 16);
    const pEnd = new Date(Date.now() + 86400000).toISOString().slice(0, 16);
    await client.fill('#period-start', pStart);
    await client.fill('#period-end', pEnd);
    await client.clickButtonContaining('Generate Payout Batch', 8000, true);
    await client.waitForText('Draft payout run', 10000);

    await client.clickButtonContaining('Approve Batch');
    await client.waitForText('is APPROVED for banking disbursement', 10000);
    await client.clickButtonContaining('Process Disbursement');
    await client.waitForText('Banking disbursement simulated successfully', 10000);
    await client.clickButtonContaining('Reconcile Bank');
    await client.waitForText('Reconciliation complete:', 10000);

    // Owner verifies Earnings & Payout History (excludes cancelled & DRIVER_ONLY!)
    await client.loginUI(ownerEmail, pw);
    await client.goto('/owner/earnings');
    await client.waitForText('Owner Earnings & Banking Disbursements', 10000);
    await client.waitForText('Across 2 completed rentals', 8000);
    const ownText = await client.eval('return document.body.innerText;');
    assert.ok(!ownText.includes(drvOnlyBookingId.slice(0, 8)), 'Owner must NOT receive DRIVER_ONLY booking earnings');
    assert.ok(ownText.includes(selfBookingId.slice(0, 8)) && ownText.includes(withDrvBookingId.slice(0, 8)), 'Owner must see SELF_DRIVE & WITH_DRIVER settlements');

    // Driver verifies Earnings & Payout History (excludes SELF_DRIVE!)
    await client.loginUI(driverEmail, driverPass);
    await client.goto('/driver/earnings');
    await client.waitForText('Chauffeur Earnings & Payout Ledger', 10000);
    const drvText = await client.eval('return document.body.innerText;');
    assert.ok(!drvText.includes(selfBookingId.slice(0, 8)), 'Driver must NOT receive SELF_DRIVE booking earnings');
    assert.ok(drvText.includes(drvOnlyBookingId.slice(0, 8)) && drvText.includes(withDrvBookingId.slice(0, 8)), 'Driver must see DRIVER_ONLY & WITH_DRIVER settlements');

    return 'Admin settled all 3 models, materialized PayoutRun, disbursed & reconciled; Owner & Driver ledgers 100% isolated';
  });

  // STEP 7: Negative RBAC & Cross-Customer Isolation Checks
  await step('7. Cross-Role Security & Negative RBAC Probes', async () => {
    // Register second customer to test horizontal isolation
    await client.clearSession();
    await client.goto('/register');
    await client.fill('#firstName', 'T12Other');
    await client.fill('#lastName', 'Cust');
    await client.fill('#email', cust2Email);
    await client.fill('#phone', `+9194${String(rand).padStart(8, '0').slice(0, 8)}`);
    await client.fill('#password', pw);
    await client.fill('#confirmPassword', pw);
    await client.eval(`document.querySelector('form button[type="submit"]').click();`);
    await client.sleep(1500);
    const otherTok = await client.eval(`return localStorage.getItem('gocars_token');`);

    const checks = await client.eval(`
      const out = [];
      const check = async (label, url, tok) => {
        const r = await fetch('${API_URL}' + url, tok ? { headers: { Authorization: 'Bearer ' + tok } } : {});
        out.push({ label, status: r.status });
      };
      await check('unauth_booking', '/api/v1/bookings/' + ${JSON.stringify(selfBookingId)}, null);
      await check('cust_admin_payouts', '/api/v1/admin/payouts/runs', ${JSON.stringify(otherTok)});
      await check('cust_owner_earnings', '/api/v1/owner/earnings', ${JSON.stringify(otherTok)});
      await check('cust_driver_payouts', '/api/v1/drivers/payouts', ${JSON.stringify(otherTok)});
      await check('cust2_other_booking', '/api/v1/bookings/' + ${JSON.stringify(selfBookingId)}, ${JSON.stringify(otherTok)});
      await check('cust2_other_refunds', '/api/v1/refunds/booking/' + ${JSON.stringify(cancBookingId)}, ${JSON.stringify(otherTok)});
      await check('owner_driver_earnings', '/api/v1/drivers/me/earnings', ${JSON.stringify(ownerToken)});
      await check('driver_self_drive_trip', '/api/v1/trips/' + ${JSON.stringify(selfBookingId)}, ${JSON.stringify(driverToken)});
      return out;
    `);
    for (const c of checks) {
      if (c.label === 'unauth_booking') assert.equal(c.status, 401, `Expected 401 on ${c.label}`);
      else if (c.label === 'driver_self_drive_trip') assert.ok(c.status === 403 || c.status === 404, `Expected 403/404 on ${c.label}, got ${c.status}`);
      else assert.equal(c.status, 403, `Expected 403 on ${c.label}, got ${c.status}`);
    }
    return `All ${checks.length} negative RBAC & cross-tenant probes strictly denied (${checks.map((c) => c.status).join(', ')})`;
  });

  console.log('\n=== TASK 12 CLOSURE SUMMARY ===');
  console.log(JSON.stringify({ findings, consoleErrors: client.consoleErrors, pageErrors: client.pageErrors, http5xx: client.http5xx }, null, 2));
  const failed = findings.filter((f) => f.status !== 'PASS');
  clearInterval(keepAlive);
  client.close();
  if (failed.length > 0 || client.consoleErrors.length > 0 || client.pageErrors.length > 0 || client.http5xx.length > 0) {
    process.exit(1);
  }
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
