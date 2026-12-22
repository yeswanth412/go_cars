/**
 * Real Chrome CDP End-to-End Browser Test Runner for GoCars
 * Connects to a local headless Chrome instance (port 9222) and executes full
 * real-browser user journeys against the live Vite frontend (localhost:5173)
 * and FastAPI backend (localhost:8000).
 */
import assert from 'node:assert/strict';

const CDP_HTTP = 'http://127.0.0.1:9222';
const BASE_URL = 'http://localhost:5173';
const API_URL = 'http://127.0.0.1:8000';

class CDPClient {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.nextId = 1;
    this.pending = new Map();
    this.consoleErrors = [];
    this.pageErrors = [];
    this.failedRequests = [];
  }

  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true });
      this.ws.addEventListener('error', reject, { once: true });
    });

    this.ws.addEventListener('message', (event) => {
      const msg = JSON.parse(event.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`CDP Error: ${JSON.stringify(msg.error)}`));
        else resolve(msg.result);
      } else if (msg.method) {
        this.handleEvent(msg.method, msg.params);
      }
    });

    await this.send('Page.enable');
    await this.send('Runtime.enable');
    await this.send('Network.enable');
    await this.send('DOM.enable');
  }

  handleEvent(method, params) {
    if (method === 'Runtime.consoleAPICalled' && params.type === 'error') {
      const text = (params.args || []).map((a) => a.value || a.description || '').join(' ');
      this.consoleErrors.push(text);
    }
    if (method === 'Runtime.exceptionThrown') {
      const desc = params.exceptionDetails?.exception?.description || params.exceptionDetails?.text || 'Unknown JS exception';
      this.pageErrors.push(desc);
    }
    if (method === 'Network.responseReceived') {
      const status = params.response?.status;
      const url = params.response?.url || '';
      if (status >= 400 && url.startsWith('http://localhost:8000')) {
        this.failedRequests.push({ status, url, statusText: params.response?.statusText });
      }
    }
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async eval(expression) {
    const res = await this.send('Runtime.evaluate', {
      expression: `(async () => { ${expression} })()`,
      awaitPromise: true,
      returnByValue: true,
    });
    if (res.exceptionDetails) {
      throw new Error(`Browser eval exception: ${res.exceptionDetails.exception?.description || res.exceptionDetails.text}`);
    }
    return res.result?.value;
  }

  async goto(path) {
    const target = path.startsWith('http') ? path : `${BASE_URL}${path}`;
    await this.send('Page.navigate', { url: target });
    await this.sleep(800);
    await this.waitForLoad();
  }

  async waitForLoad() {
    for (let i = 0; i < 40; i++) {
      const ready = await this.eval(`return document.readyState === 'complete';`);
      if (ready) break;
      await this.sleep(150);
    }
    await this.sleep(400);
  }

  async waitForText(text, timeoutMs = 10000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const found = await this.eval(`return (document.body?.innerText || '').includes(${JSON.stringify(text)});`);
      if (found) return true;
      await this.sleep(200);
    }
    const snippet = await this.eval(`return (document.body?.innerText || '').slice(0, 600);`);
    throw new Error(`Timed out waiting for text "${text}" on ${await this.currentUrl()}. Page snippet:\n${snippet}`);
  }

  async waitForSelector(selector, timeoutMs = 10000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const found = await this.eval(`return !!document.querySelector(${JSON.stringify(selector)});`);
      if (found) return true;
      await this.sleep(150);
    }
    throw new Error(`Timed out waiting for selector "${selector}" on ${await this.currentUrl()}`);
  }

  async currentUrl() {
    return this.eval(`return window.location.href;`);
  }

  async fill(selector, value) {
    await this.waitForSelector(selector);
    await this.eval(`
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) throw new Error('Element not found: ' + ${JSON.stringify(selector)});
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

  async click(selector) {
    await this.waitForSelector(selector);
    await this.eval(`
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) throw new Error('Element not found: ' + ${JSON.stringify(selector)});
      el.scrollIntoView({ block: 'center' });
      el.click();
    `);
  }

  async clickButtonContaining(text, timeoutMs = 8000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const clicked = await this.eval(`
        const btns = Array.from(document.querySelectorAll('button, a.btn, [role="button"]'));
        const match = btns.find((b) => !b.disabled && (b.innerText || '').toLowerCase().includes(${JSON.stringify(text.toLowerCase())}));
        if (match) {
          match.scrollIntoView({ block: 'center' });
          match.click();
          return true;
        }
        return false;
      `);
      if (clicked) return;
      await this.sleep(200);
    }
    const btnsText = await this.eval(`return Array.from(document.querySelectorAll('button')).map(b => b.innerText.trim()).filter(Boolean).slice(0, 20).join(' | ');`);
    throw new Error(`Could not find enabled button containing "${text}" on ${await this.currentUrl()}. Buttons: ${btnsText}`);
  }

  async clearStorage() {
    await this.eval(`localStorage.clear(); sessionStorage.clear();`);
  }

  sleep(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }

  close() {
    if (this.ws) this.ws.close();
  }
}

async function createTab() {
  const res = await fetch(`${CDP_HTTP}/json/new?about:blank`, { method: 'PUT' });
  const target = await res.json();
  const client = new CDPClient(target.webSocketDebuggerUrl);
  await client.connect();
  return { client, targetId: target.id };
}

async function closeTab(targetId) {
  await fetch(`${CDP_HTTP}/json/close/${targetId}`).catch(() => {});
}

async function runTests() {
  const { client, targetId } = await createTab();
  const results = [];
  const rand = Math.floor(100000 + Math.random() * 899999);
  const custEmail = `browser_cust_${rand}@gocars.local`;
  const custPhone = `+919876${rand}`;

  async function step(name, fn) {
    const t0 = Date.now();
    try {
      const detail = await fn();
      results.push({ name, passed: true, ms: Date.now() - t0, detail: detail || 'OK' });
      console.log(`  ✔ ${name} (${Date.now() - t0}ms)${detail ? ` — ${detail}` : ''}`);
    } catch (err) {
      results.push({ name, passed: false, ms: Date.now() - t0, error: err.message });
      console.error(`  ✘ ${name} (${Date.now() - t0}ms) — ${err.message}`);
    }
  }

  console.log('\n=== GoCars Real Chrome Browser E2E Suite ===\n');

  // 1. Public & Landing
  await step('1. Landing page renders cleanly with 0 JS exceptions', async () => {
    await client.goto('/');
    await client.clearStorage();
    await client.goto('/');
    await client.waitForText('GoCars');
    assert.equal(client.pageErrors.length, 0, `JS page errors: ${client.pageErrors.join('; ')}`);
  });

  await step('2. Public car catalog (/cars) loads live inventory from FastAPI', async () => {
    await client.goto('/cars');
    await client.waitForSelector('.car-card, .cars-grid a');
    const count = await client.eval(`return document.querySelectorAll('.car-card').length;`);
    assert.ok(count > 0, `Expected > 0 cars on /cars, got ${count}`);
    return `${count} vehicles displayed`;
  });

  await step('3. Public chauffeur discovery (/drivers) loads verified drivers from FastAPI', async () => {
    await client.goto('/drivers');
    await client.waitForText('Hire a Professional Driver');
    await client.sleep(700);
    const hireButtons = await client.eval(`return Array.from(document.querySelectorAll('button')).filter(b => b.innerText.includes('Hire Chauffeur')).length;`);
    assert.ok(hireButtons > 0, `Expected verified chauffeurs on /drivers, got ${hireButtons}`);
    return `${hireButtons} verified chauffeurs`;
  });

  // 2. Customer E2E
  await step('4. Customer registration (/register) creates real account and logs in', async () => {
    await client.goto('/register');
    await client.waitForText('Join GoCars');
    await client.fill('#firstName', 'Browser');
    await client.fill('#lastName', 'Traveler');
    await client.fill('#email', custEmail);
    await client.fill('#phone', custPhone);
    await client.fill('#password', 'TestPass123!');
    await client.fill('#confirmPassword', 'TestPass123!');
    await client.click('form button[type="submit"]');
    await client.sleep(1500);
    const token = await client.eval(`return localStorage.getItem('gocars_token');`);
    assert.ok(token && token.length > 20, `Expected JWT token after registration; url=${await client.currentUrl()}`);
    return `registered ${custEmail}`;
  });

  await step('5. Customer profile (/customer/profile) updates and persists emergency contact', async () => {
    await client.goto('/customer/profile');
    await client.waitForText('Customer Profile & Safety');
    await client.fill('#emergency-name', 'Priya Traveler');
    await client.fill('#emergency-phone', '+919876500111');
    await client.clickButtonContaining('Save Profile Changes');
    await client.waitForText('saved successfully');
    // Reload to verify persistence in PostgreSQL
    await client.goto('/customer/profile');
    await client.waitForText('Customer Profile & Safety');
    const savedName = await client.eval(`return document.querySelector('#emergency-name')?.value;`);
    assert.equal(savedName, 'Priya Traveler');
    return 'persisted emergency contact';
  });

  await step('6. Customer dashboard (/customer/dashboard) shows Registered emergency contact & KPIs', async () => {
    await client.goto('/customer/dashboard');
    await client.waitForText('Welcome back, Browser');
    await client.waitForText('Registered');
  });

  await step('7. Customer DRIVER_ONLY booking + authoritative quote + Mock Payment via /drivers', async () => {
    await client.goto('/drivers');
    await client.waitForText('Hire a Professional Driver');
    await client.clickButtonContaining('Hire Chauffeur');
    await client.waitForText('Reserve Mobility Service');
    await client.clickButtonContaining('Get Instant Pricing Quote');
    await client.waitForText('Confirm Driver Booking', 10000);
    await client.clickButtonContaining('Confirm Driver Booking');
    await client.waitForText('Proceed to Demo Gateway Authorization', 10000);
    await client.clickButtonContaining('Proceed to Demo Gateway Authorization');
    await client.waitForText('Submit Demo Outcome', 10000);
    await client.clickButtonContaining('Submit Demo Outcome');
    await client.waitForText('Booking Confirmed & Demo Payment Captured', 10000);
    return 'DRIVER_ONLY booked & paid via mock gateway';
  });

  let withDriverBookingUrl = '';
  await step('8. Customer WITH_DRIVER car booking + Mock Payment + Booking Details + Cancellation', async () => {
    await client.goto('/cars');
    await client.waitForSelector('.car-card a, .car-card');
    const carHref = await client.eval(`
      const link = document.querySelector('a[href^="/cars/"]');
      return link ? link.getAttribute('href') : null;
    `);
    assert.ok(carHref, 'No car detail link found on /cars');
    await client.goto(carHref);
    await client.waitForText('Reserve Mobility Service');
    // Select WITH_DRIVER mode and unique non-overlapping future dates
    const wdStart = new Date(Date.now() + (12 + (rand % 120)) * 86400000);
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
    await client.sleep(300);
    await client.clickButtonContaining('Get Instant Pricing Quote');
    await client.waitForText('Confirm Booking & Proceed', 10000);
    await client.clickButtonContaining('Confirm Booking & Proceed');
    await client.waitForText('Proceed to Demo Gateway Authorization', 10000);
    await client.clickButtonContaining('Proceed to Demo Gateway Authorization');
    await client.waitForText('Submit Demo Outcome', 10000);
    await client.clickButtonContaining('Submit Demo Outcome');
    await client.waitForText('Booking Confirmed & Demo Payment Captured', 10000);
    // Go to My Bookings and open the WITH_DRIVER booking
    await client.goto('/bookings');
    await client.waitForText('My Bookings');
    await client.sleep(600);
    const bkHref = await client.eval(`
      const link = document.querySelector('a[href^="/bookings/"]');
      return link ? link.getAttribute('href') : null;
    `);
    assert.ok(bkHref, 'No booking detail link found on /bookings');
    withDriverBookingUrl = bkHref;
    await client.goto(bkHref);
    await client.waitForText('CONFIRMED');
    // Cancel reservation
    await client.clickButtonContaining('Cancel Reservation');
    await client.waitForSelector('#cancel-reason');
    await client.fill('#cancel-reason', 'Browser E2E cancellation test');
    await client.clickButtonContaining('Confirm Cancellation');
    await client.waitForText('Cancelled', 10000);
    return `booked, paid & cancelled ${bkHref}`;
  });

  await step('9. Customer KYC submission (/customer/verification) submits driving license', async () => {
    await client.goto('/customer/verification');
    await client.waitForText('Verification');
    await client.sleep(600);
    // Fill KYC inputs dynamically
    const filled = await client.eval(`
      const inputs = Array.from(document.querySelectorAll('input'));
      const setVal = (el, v) => {
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
        setter.call(el, v);
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      };
      for (const el of inputs) {
        if (el.type === 'text' && (el.id.toLowerCase().includes('name') || (el.placeholder || '').toLowerCase().includes('name'))) {
          setVal(el, 'Browser Traveler Legal');
        } else if (el.type === 'text' && (el.id.toLowerCase().includes('license') || (el.placeholder || '').toLowerCase().includes('license') || (el.placeholder || '').includes('TS'))) {
          setVal(el, 'TS09BR' + ${JSON.stringify(String(rand))});
        } else if (el.type === 'date') {
          setVal(el, '2032-12-31');
        }
      }
      return inputs.map(i => i.id || i.type).join(',');
    `);
    await client.clickButtonContaining('Submit');
    await client.sleep(1200);
    const bodyText = await client.eval(`return document.body.innerText;`);
    assert.ok(
      bodyText.includes('SUBMITTED') || bodyText.includes('Under Review') || bodyText.includes('submitted'),
      `Expected KYC submitted status; page text: ${bodyText.slice(0, 400)}`
    );
    return 'KYC submitted';
  });

  await step('10. Customer support (/customer/support) creates ticket and posts reply', async () => {
    await client.goto('/customer/support');
    await client.waitForText('Customer Support');
    await client.clickButtonContaining('Create New Ticket');
    await client.fill('#ticket-subject', `E2E Ticket ${rand}`);
    await client.fill('#ticket-desc', 'Testing customer support ticket creation and reply from real Chrome.');
    await client.clickButtonContaining('Submit Support Ticket');
    await client.waitForText(`E2E Ticket ${rand}`);
    // Send follow-up message
    await client.fill('input[placeholder*="Type your response"]', 'Customer follow-up message from E2E');
    await client.clickButtonContaining('Send');
    await client.waitForText('Customer follow-up message from E2E');
    return `ticket E2E Ticket ${rand} created & replied`;
  });

  await step('11. Security: Customer cannot access /admin/dashboard in browser', async () => {
    await client.goto('/admin/dashboard');
    await client.sleep(800);
    const url = await client.currentUrl();
    assert.ok(!url.includes('/admin/dashboard'), `Customer should be redirected away from /admin/dashboard, stayed at ${url}`);
    return `redirected to ${new URL(url).pathname}`;
  });

  // 3. Owner E2E
  await step('12. Owner login, dashboard, business profile, fleet registration, maintenance block, and earnings', async () => {
    await client.clearStorage();
    await client.goto('/login');
    await client.fill('#email', 'e2e_owner@gocars.local');
    await client.fill('#password', 'TestPass123!');
    await client.click('form button[type="submit"]');
    await client.sleep(1500);

    await client.goto('/owner/dashboard');
    await client.waitForText('Owner Fleet & Earnings Portal');
    // Setup business profile if button exists
    const hasSetup = await client.eval(`return document.body.innerText.includes('Setup Owner Profile');`);
    if (hasSetup) {
      await client.clickButtonContaining('Setup Owner Profile');
      await client.fill('#business-name', 'E2E Mobility Fleet');
      await client.fill('#pan-number', 'AAACE1234F');
      await client.fill('#address-line1', 'Plot 42, Jubilee Hills');
      await client.clickButtonContaining('Save Owner Profile');
      await client.waitForText('registered successfully');
    }

    // Register a vehicle on /owner/cars
    await client.goto('/owner/cars');
    await client.waitForText('Fleet');
    await client.clickButtonContaining('Add New Vehicle');
    await client.sleep(400);
    const plate = `TS09E${String(rand).slice(0, 4)}`;
    await client.eval(`
      const inputs = Array.from(document.querySelectorAll('form input'));
      const setVal = (el, v) => {
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
        setter.call(el, v);
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      };
      for (const el of inputs) {
        const ph = (el.placeholder || '').toLowerCase();
        if (ph.includes('maruti')) setVal(el, 'Toyota');
        else if (ph.includes('ertiga')) setVal(el, 'Innova Crysta');
        else if (ph.includes('ts09')) setVal(el, ${JSON.stringify(plate)});
      }
    `);
    await client.clickButtonContaining('Attach Car');
    await client.sleep(1200);
    await client.waitForText('Innova Crysta');

    // Schedule maintenance on dashboard
    await client.goto('/owner/dashboard');
    await client.waitForText('Innova Crysta');
    await client.clickButtonContaining('Schedule Maintenance');
    await client.waitForSelector('#maint-reason');
    await client.fill('#maint-reason', 'Browser E2E 50k Service');
    await client.clickButtonContaining('Confirm Maintenance Block');
    await client.waitForText('Maintenance block scheduled');

    await client.goto('/owner/earnings');
    await client.waitForText('Owner Earnings & Banking Disbursements');
    return `owner onboarded, listed ${plate} & scheduled maintenance`;
  });

  // 4. Admin E2E (Cross-Role)
  await step('13. Admin login, dashboard, customer KYC approval, cars/drivers/settlements/payouts, and support triage', async () => {
    await client.clearStorage();
    await client.goto('/login');
    await client.fill('#email', 'e2e_admin@gocars.local');
    await client.fill('#password', 'TestPass123!');
    await client.click('form button[type="submit"]');
    await client.sleep(1500);

    await client.goto('/admin/dashboard');
    await client.waitForText('Platform Operations & Administration');

    // Approve OUR specific Customer KYC (by license number / name!)
    await client.goto('/admin/customers');
    await client.waitForText('Customer Self-Drive KYC Approvals');
    await client.waitForText(`TS09BR${rand}`);
    const clickedOurKyc = await client.eval(`
      const cards = Array.from(document.querySelectorAll('.card'));
      const ourCard = cards.find(c => (c.innerText || '').includes(${JSON.stringify(`TS09BR${rand}`)}));
      if (!ourCard) return false;
      const btn = Array.from(ourCard.querySelectorAll('button')).find(b => b.innerText.includes('Approve KYC'));
      if (!btn) return false;
      btn.scrollIntoView({ block: 'center' });
      btn.click();
      return true;
    `);
    assert.ok(clickedOurKyc, `Could not click Approve KYC for TS09BR${rand}`);
    await client.waitForText('authorized for self-drive');

    // Check Admin Cars, Drivers, Settlements, Payouts pages load cleanly
    await client.goto('/admin/cars');
    await client.waitForText('Vehicle Listing Approvals');
    await client.goto('/admin/drivers');
    await client.waitForText('Driver');
    await client.goto('/admin/settlements');
    await client.waitForText('Settlement');
    await client.goto('/admin/payouts');
    await client.waitForText('Partner Payout Runs');

    // Admin Support Triage & Reply to Customer's Ticket
    await client.goto('/admin/support');
    await client.waitForText('Support Tickets & Incident Triage');
    await client.waitForText(`E2E Ticket ${rand}`);
    await client.eval(`
      const cards = Array.from(document.querySelectorAll('div'));
      const card = cards.find(d => d.innerText && d.innerText.includes(${JSON.stringify(`E2E Ticket ${rand}`)}) && d.style.cursor === 'pointer');
      if (card) card.click();
    `);
    await client.sleep(600);
    await client.fill('input[placeholder*="official admin response"]', 'Admin E2E reply confirmed!');
    await client.clickButtonContaining('Post Reply');
    await client.waitForText('Admin E2E reply confirmed!');
    return 'KYC approved + all admin panels verified + support replied';
  });

  // 5. Cross-Role Customer SELF_DRIVE + Admin Reply Visibility
  await step('14. Cross-Role: Approved Customer books SELF_DRIVE, pays, starts & completes trip, sees Admin support reply', async () => {
    await client.clearStorage();
    await client.goto('/login');
    await client.fill('#email', custEmail);
    await client.fill('#password', 'TestPass123!');
    await client.click('form button[type="submit"]');
    await client.sleep(1500);

    // Verify Admin reply visible on /customer/support
    await client.goto('/customer/support');
    await client.waitForText('Admin E2E reply confirmed!');

    // Book SELF_DRIVE on first car
    await client.goto('/cars');
    const carHref = await client.eval(`return document.querySelector('a[href^="/cars/"]')?.getAttribute('href');`);
    await client.goto(carHref);
    await client.waitForText('Reserve Mobility Service');
    // Pick unique non-overlapping future dates
    const d1 = new Date(Date.now() + (150 + (rand % 120)) * 86400000);
    const d2 = new Date(d1.getTime() + 86400000);
    const fmt = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T10:00`;
    await client.eval(`
      const dts = Array.from(document.querySelectorAll('input[type="datetime-local"]'));
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
      if (dts[0]) { setter.call(dts[0], ${JSON.stringify(fmt(d1))}); dts[0].dispatchEvent(new Event('input', { bubbles: true })); dts[0].dispatchEvent(new Event('change', { bubbles: true })); }
      if (dts[1]) { setter.call(dts[1], ${JSON.stringify(fmt(d2))}); dts[1].dispatchEvent(new Event('input', { bubbles: true })); dts[1].dispatchEvent(new Event('change', { bubbles: true })); }
    `);
    await client.clickButtonContaining('Get Instant Pricing Quote');
    await client.waitForText('Confirm Booking & Proceed', 10000);
    await client.clickButtonContaining('Confirm Booking & Proceed');
    await client.waitForText('Proceed to Demo Gateway Authorization', 10000);
    await client.clickButtonContaining('Proceed to Demo Gateway Authorization');
    await client.waitForText('Submit Demo Outcome', 10000);
    await client.clickButtonContaining('Submit Demo Outcome');
    await client.waitForText('Booking Confirmed & Demo Payment Captured', 10000);

    // Open booking details, Start Trip, Complete Trip
    await client.goto('/bookings');
    await client.sleep(600);
    const bkHref = await client.eval(`
      const links = Array.from(document.querySelectorAll('a[href^="/bookings/"]'));
      return links[0]?.getAttribute('href') || null;
    `);
    assert.ok(bkHref, 'No SELF_DRIVE booking link found');
    await client.goto(bkHref);
    await client.waitForText('Start Trip');
    await client.clickButtonContaining('Start Trip');
    await client.sleep(400);
    await client.eval(`
      const modalBtns = Array.from(document.querySelectorAll('.modal-card button'));
      const startBtn = modalBtns.find(b => b.innerText.includes('Start Trip'));
      if (startBtn) startBtn.click();
    `);
    await client.waitForText('Trip In Progress', 10000);
    await client.clickButtonContaining('Complete Trip');
    await client.sleep(400);
    await client.eval(`
      const modalBtns = Array.from(document.querySelectorAll('.modal-card button'));
      const compBtn = modalBtns.find(b => b.innerText.includes('Complete Trip'));
      if (compBtn) compBtn.click();
    `);
    await client.waitForText('Trip Completed Successfully', 10000);
    return `SELF_DRIVE booked, paid, started & completed (${bkHref})`;
  });

  // 6. Driver E2E
  await step('15. Driver login, availability toggle, profile, and earnings ledger', async () => {
    await client.clearStorage();
    await client.goto('/login');
    await client.fill('#email', 'e2e_driver@gocars.local');
    await client.fill('#password', 'TestPass123!');
    await client.click('form button[type="submit"]');
    await client.sleep(1500);

    await client.goto('/driver/dashboard');
    await client.waitForText('Chauffeur & Driver Portal');
    // Toggle availability
    const initiallyOnline = await client.eval(`return document.body.innerText.includes('Go Offline');`);
    if (initiallyOnline) {
      await client.clickButtonContaining('Go Offline');
      await client.waitForText('OFFLINE');
      await client.clickButtonContaining('Go Online');
      await client.waitForText('ONLINE');
    } else {
      await client.clickButtonContaining('Go Online');
      await client.waitForText('ONLINE');
    }

    await client.goto('/driver/profile');
    await client.waitForText('License & Rating');
    await client.clickButtonContaining('License & Rating');
    await client.waitForText('TS09E2E20260001');

    await client.goto('/driver/earnings');
    await client.waitForText('Chauffeur Earnings & Payout Ledger');
    return 'driver portal, availability toggle, profile & earnings verified';
  });

  await step('16. Notifications: Live browser actions persisted Email & SMS mock notifications in DB', async () => {
    // Log in as Admin via browser and verify /api/v1/admin/notifications recorded live events
    await client.clearStorage();
    await client.goto('/login');
    await client.fill('#email', 'e2e_admin@gocars.local');
    await client.fill('#password', 'TestPass123!');
    await client.click('form button[type="submit"]');
    await client.sleep(1200);
    const notifData = await client.eval(`
      const token = localStorage.getItem('gocars_token');
      const res = await fetch('http://localhost:8000/api/v1/admin/notifications?limit=100', {
        headers: { Authorization: 'Bearer ' + token }
      });
      return await res.json();
    `);
    assert.ok(notifData.total >= 6, `Expected >= 6 live notifications from E2E actions, got ${notifData.total}`);
    const events = new Set((notifData.items || []).map((i) => i.event_type));
    assert.ok(events.has('BOOKING_CREATED'), 'Missing BOOKING_CREATED notification');
    assert.ok(events.has('PAYMENT_SUCCESS'), 'Missing PAYMENT_SUCCESS notification');
    assert.ok(events.has('BOOKING_CONFIRMED'), 'Missing BOOKING_CONFIRMED notification');
    assert.ok(events.has('BOOKING_CANCELLED'), 'Missing BOOKING_CANCELLED notification');
    assert.ok(events.has('TRIP_STARTED'), 'Missing TRIP_STARTED notification');
    assert.ok(events.has('TRIP_COMPLETED'), 'Missing TRIP_COMPLETED notification');
    assert.ok(events.has('SUPPORT_TICKET_REPLY'), 'Missing SUPPORT_TICKET_REPLY notification');
    return `${notifData.total} notifications persisted (${events.size} distinct event types)`;
  });

  console.log('\n--- Summary ---');
  const passed = results.filter((r) => r.passed).length;
  const failed = results.filter((r) => !r.passed).length;
  console.log(`Browser E2E: ${passed} passed, ${failed} failed (total ${results.length})`);
  if (client.pageErrors.length > 0) {
    console.log('Uncaught Page Errors:', client.pageErrors);
  }
  if (client.failedRequests.length > 0) {
    console.log('HTTP 4xx/5xx API Responses observed:', client.failedRequests);
  }

  client.close();
  await closeTab(targetId);

  if (failed > 0) process.exit(1);
}

runTests().catch((err) => {
  console.error('Fatal runner error:', err);
  process.exit(1);
});
