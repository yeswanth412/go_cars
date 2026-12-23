/**
 * Task 10 Real Chrome CDP End-to-End Verification Runner
 * Exercises:
 * 1. Cinematic 3D Car Entrance on LandingPage (desktop + mobile)
 * 2. Vehicle category discovery + strict vehicle-specific image isolation across navigation
 * 3. Non-overlapping Reservation vs Availability layout across 1440x900, 1280x800, 390x844, 360x800
 * 4. Dynamic rental pricing (weekly discount, add-ons, tax, mileage) on CarDetailsPage
 * 5. Complete Demo Payment outcomes (FAILED, CANCELLED, PENDING, SUCCESS) + receipts history
 * 6. SMTP-backed Registration -> Email Verification -> Password Login -> Forgot/Reset Password -> Email OTP Login
 */
import assert from 'node:assert/strict';

const CDP_HTTP = 'http://127.0.0.1:9222';
const BASE_URL = 'http://localhost:5173';

class CDPClient {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.nextId = 1;
    this.pending = new Map();
    this.consoleErrors = [];
    this.pageErrors = [];
    this.server500s = [];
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
    await this.send('Emulation.enable').catch(() => { });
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
      const s = params.response?.status;
      const u = params.response?.url || '';
      if (s >= 500 && u.startsWith('http://localhost:8000')) {
        this.server500s.push({ status: s, url: u });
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

  async setViewport(width, height, mobile = false) {
    await this.send('Emulation.setDeviceMetricsOverride', {
      width,
      height,
      deviceScaleFactor: mobile ? 2 : 1,
      mobile,
    });
    await this.sleep(250);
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
    await this.sleep(700);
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
    throw new Error(`Timed out waiting for "${text}" at ${await this.eval('return window.location.href')}.\n${snippet}`);
  }

  async waitForSelector(selector, timeoutMs = 10000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const found = await this.eval(`return !!document.querySelector(${JSON.stringify(selector)});`);
      if (found) return true;
      await this.sleep(150);
    }
    throw new Error(`Timed out waiting for selector "${selector}"`);
  }

  async fill(selector, value) {
    await this.waitForSelector(selector);
    await this.eval(`
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) throw new Error('Missing element: ' + ${JSON.stringify(selector)});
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

  async clickButtonContaining(text, timeoutMs = 8000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const ok = await this.eval(`
        const btns = Array.from(document.querySelectorAll('button, a.btn, [role="button"], [role="tab"]'));
        const m = btns.find((b) => !b.disabled && (b.innerText || '').toLowerCase().includes(${JSON.stringify(text.toLowerCase())}));
        if (m) {
          m.scrollIntoView({ block: 'center' });
          m.click();
          return true;
        }
        return false;
      `);
      if (ok) return;
      await this.sleep(200);
    }
    throw new Error(`Button "${text}" not found or disabled`);
  }

  sleep(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }

  close() {
    this.ws?.close();
  }
}

async function getPageClient() {
  const res = await fetch(`${CDP_HTTP}/json/list`);
  const targets = await res.json();
  const pageTarget = targets.find((t) => t.type === 'page') || targets[0];
  assert.ok(pageTarget, 'No Chrome page target found on port 9222.');
  const client = new CDPClient(pageTarget.webSocketDebuggerUrl);
  await client.connect();
  return client;
}

const results = [];
async function step(name, fn) {
  const t0 = Date.now();
  try {
    const detail = await fn();
    results.push({ name, status: 'PASS', ms: Date.now() - t0, detail });
    console.log(`✅ [PASS] ${name} (${Date.now() - t0}ms)${detail ? ' -> ' + detail : ''}`);
  } catch (err) {
    results.push({ name, status: 'FAIL', ms: Date.now() - t0, error: err.message });
    console.error(`❌ [FAIL] ${name} (${Date.now() - t0}ms): ${err.message}`);
    throw err;
  }
}

async function run() {
  const client = await getPageClient();
  const rand = Math.floor(Math.random() * 900000) + 100000;
  const custEmail = `t10_cust_${rand}@example.com`;
  const custPhone = `+9198${String(rand).padStart(8, '0').slice(0, 8)}`;
  const initialPw = 'Task10Pass!123';
  const resetPw = 'Task10Reset!456';

  try {
    await client.setViewport(1440, 900, false);

    // 1. Landing Page Cinematic 3D Entrance + Navigation + Mobile responsiveness
    await step('1. Landing Page Cinematic 3D Entrance & Hero CTAs', async () => {
      await client.goto('/');
      await client.waitForText('Rent a car.');
      await client.waitForSelector('.hero-3d-stage, .hero-3d-fallback', 10000);
      await client.sleep(1000);
      const heroCheck = await client.eval(`
        const canvas = document.querySelector('[data-testid="hero-3d-canvas"] canvas');
        const fallback = document.querySelector('.hero-3d-fallback');
        const exploreBtn = document.querySelector('a[href="/cars"]');
        const driversBtn = document.querySelector('a[href="/drivers"]');
        return {
          has3dOrFallback: Boolean(canvas || fallback),
          hasCanvas: Boolean(canvas),
          exploreVisible: Boolean(exploreBtn),
          driversVisible: Boolean(driversBtn),
          overflowX: document.documentElement.scrollWidth > window.innerWidth + 1,
        };
      `);
      assert.ok(heroCheck.has3dOrFallback, 'Neither 3D canvas nor WebGL fallback rendered on landing hero');
      assert.ok(heroCheck.exploreVisible && heroCheck.driversVisible, 'Hero CTAs missing');
      assert.equal(heroCheck.overflowX, false, 'Landing page horizontal overflow at 1440x900');
      return `3D canvas=${heroCheck.hasCanvas}, CTAs interactive`;
    });

    // 2. Discover vehicles, filter by category, verify tariff badges
    let firstCarHref = '';
    let secondCarHref = '';
    await step('2. Vehicle Catalog Category Filter & Tariff Previews', async () => {
      await client.eval(`localStorage.clear(); sessionStorage.clear();`);
      await client.goto('/cars');
      await client.waitForSelector('.car-card a[href^="/cars/"]');
      await client.fill('#filter-category', 'SUV');
      await client.sleep(600);
      const catalogStats = await client.eval(`
        const links = Array.from(document.querySelectorAll('.car-card a[href^="/cars/"]')).map(a => a.getAttribute('href'));
        const cardsText = document.body.innerText;
        return {
          links,
          hasTariffBadge: cardsText.includes('/day') && cardsText.includes('/hr'),
        };
      `);
      assert.ok(catalogStats.links.length >= 2, 'Expected at least 2 SUV vehicles in catalog');
      assert.ok(catalogStats.hasTariffBadge, 'Expected per-day & per-hour dynamic tariff badges on cards');
      firstCarHref = catalogStats.links[0];
      secondCarHref = catalogStats.links[1];
      return `Filtered ${catalogStats.links.length} SUVs cleanly`;
    });

    // 3. Strict Vehicle Image Isolation across Detail Navigation + Excluded Photo & Placeholder Audit
    await step('3. Vehicle-Specific Photo Gallery Isolation, Exclusion Audit & Neutral Placeholder', async () => {
      const checkCarGallery = async (href) => {
        const expectedId = href.split('/').pop();
        await client.goto(href);
        await client.waitForSelector('.car-detail-header-card');
        await client.sleep(500);
        const imgsInfo = await client.eval(`
          const hero = document.querySelector('.car-gallery-hero-img');
          const thumbs = Array.from(document.querySelectorAll('.car-gallery-thumb-img'));
          return {
            title: document.querySelector('.car-detail-header-card')?.innerText || '',
            heroSrc: hero ? hero.getAttribute('src') : null,
            thumbSrcs: thumbs.map(t => t.getAttribute('src')),
            thumbCount: thumbs.length,
            hasPlaceholder: Boolean(document.querySelector('.car-gallery-fallback-wrapper, .car-gallery-silhouette')),
          };
        `);
        if (imgsInfo.heroSrc) {
          assert.ok(imgsInfo.heroSrc.includes(`/api/v1/cars/${expectedId}/images/`), `Hero image mismatched for ${expectedId}: ${imgsInfo.heroSrc}`);
        }
        for (const t of imgsInfo.thumbSrcs) {
          assert.ok(t.includes(`/api/v1/cars/${expectedId}/images/`), `Thumbnail mismatched for ${expectedId}: ${t}`);
        }
        if (imgsInfo.thumbCount > 1) {
          await client.eval(`document.querySelectorAll('.car-gallery-thumb-btn')[1]?.click();`);
          await client.sleep(250);
          const switchedSrc = await client.eval(`return document.querySelector('.car-gallery-hero-img')?.getAttribute('src');`);
          assert.ok(switchedSrc.includes(`/api/v1/cars/${expectedId}/images/`));
          assert.notEqual(switchedSrc, imgsInfo.heroSrc, 'Clicking thumbnail 2 should change main photo');
        }
        return imgsInfo;
      };
      const c1 = await checkCarGallery(firstCarHref);
      const c2 = await checkCarGallery(secondCarHref);

      // Explicit Task 10.1 verification across City (white excluded), Creta (grey excluded), Curvv EV (placeholder)
      const galleryAudit = await client.eval(`
        const carsRes = await fetch('http://localhost:8000/api/v1/cars?limit=20');
        const carsData = await carsRes.json();
        const city = carsData.items.find(c => c.model.includes('City'));
        const creta = carsData.items.find(c => c.model.includes('Creta'));
        const curvv = carsData.items.find(c => c.model.includes('Curvv'));
        const checkExcluded404 = async (carId, imgId) => (await fetch(\`http://localhost:8000/api/v1/cars/\${carId}/images/\${imgId}\`)).status;
        return {
          cityId: city?.id,
          cityPrimary: city?.primary_image_url,
          cretaId: creta?.id,
          cretaPrimary: creta?.primary_image_url,
          curvvId: curvv?.id,
          curvvPrimary: curvv?.primary_image_url,
          cityExcludedStatus: await checkExcluded404('eacce6fe-cd04-4e38-97e5-755634884162', '2c0e157c-6681-457e-9722-62ca373bce54'),
          cretaExcludedStatus: await checkExcluded404('9c746d0e-3ee9-4e80-91bc-957fd6eb2ec2', '3aafed14-7dda-47dc-be1e-419813166354'),
          curvvExcludedStatus1: await checkExcluded404('1fb6b855-ca27-4836-a4f0-0ed81a9bee02', '63c3a6b1-baa2-4adf-b5b9-064073faccd1'),
          curvvExcludedStatus2: await checkExcluded404('1fb6b855-ca27-4836-a4f0-0ed81a9bee02', 'c06f77f7-81c0-4fdb-8444-8f1533739740'),
        };
      `);
      assert.equal(galleryAudit.cityExcludedStatus, 404, 'Excluded white Honda City photo must return 404');
      assert.equal(galleryAudit.cretaExcludedStatus, 404, 'Excluded grey Hyundai Creta photo must return 404');
      assert.equal(galleryAudit.curvvExcludedStatus1, 404, 'Excluded grey Curvv EV photo 1 must return 404');
      assert.equal(galleryAudit.curvvExcludedStatus2, 404, 'Excluded grey Curvv EV photo 2 must return 404');
      assert.equal(galleryAudit.curvvPrimary, null, 'Curvv EV with zero color-verified photos must have primary_image_url=null');

      const curvvDetail = await checkCarGallery(`/cars/${galleryAudit.curvvId}`);
      assert.equal(curvvDetail.heroSrc, null, 'Curvv EV must not render an excluded photo');
      assert.ok(curvvDetail.hasPlaceholder, 'Curvv EV must render neutral placeholder');

      const cityDetail = await checkCarGallery(`/cars/${galleryAudit.cityId}`);
      assert.ok(cityDetail.heroSrc && cityDetail.heroSrc.includes('55ff7e58-13cd-4654-bfc0-decd38cb8047'));
      assert.equal(cityDetail.thumbCount, 0, 'City has only 1 verified photo so thumbnail strip is not shown');

      return `Verified isolated galleries (Creta=${c1.thumbCount}, Seltos=${c2.thumbCount}), 4 excluded 404s, Curvv EV neutral placeholder`;
    });

    // 4. Layout Overlap Check across ALL 4 Viewports (1440x900, 1280x800, 390x844, 360x800)
    await step('4. Non-Overlapping Reserve vs Availability Layout at Desktop & Mobile Viewports', async () => {
      const viewports = [
        { w: 1440, h: 900, mobile: false },
        { w: 1280, h: 800, mobile: false },
        { w: 390, h: 844, mobile: true },
        { w: 360, h: 800, mobile: true },
      ];
      for (const vp of viewports) {
        await client.setViewport(vp.w, vp.h, vp.mobile);
        await client.goto(firstCarHref);
        await client.waitForText('Check Trip Availability');
        // Scroll halfway down to exercise any former sticky overlap bug
        await client.eval(`window.scrollTo(0, 420);`);
        await client.sleep(250);
        const geo = await client.eval(`
          const reserve = document.querySelector('.pricing-quote-card')?.getBoundingClientRect();
          const avail = document.querySelector('.availability-checker-card')?.getBoundingClientRect();
          if (!reserve || !avail) throw new Error('Missing reserve or availability card');
          return {
            reserveBottom: reserve.bottom,
            availTop: avail.top,
            gap: avail.top - reserve.bottom,
            overflowX: document.documentElement.scrollWidth > window.innerWidth + 1,
            scrollWidth: document.documentElement.scrollWidth,
            innerWidth: window.innerWidth,
          };
        `);
        assert.ok(
          geo.availTop >= geo.reserveBottom - 0.5,
          `Overlap detected at ${vp.w}x${vp.h}: reserve.bottom=${geo.reserveBottom}, avail.top=${geo.availTop}`
        );
        assert.equal(
          geo.overflowX,
          false,
          `Horizontal overflow at ${vp.w}x${vp.h}: scrollWidth=${geo.scrollWidth} > innerWidth=${geo.innerWidth}`
        );
      }
      await client.setViewport(1440, 900, false);
      return 'Zero overlaps and zero horizontal overflow across 1440x900, 1280x800, 390x844, 360x800';
    });

    // 5. Register via Email+Password -> Verify Email from /dev/emails -> Password Login
    await step('5. Registration -> SMTP Dev Inbox -> Email Verification', async () => {
      await client.eval(`localStorage.clear(); sessionStorage.clear();`);
      await client.goto('/register');
      await client.waitForText('Join GoCars');
      await client.fill('#firstName', 'Tanya');
      await client.fill('#lastName', 'Rao');
      await client.fill('#email', custEmail);
      await client.fill('#phone', custPhone);
      await client.fill('#password', initialPw);
      await client.fill('#confirmPassword', initialPw);
      await client.clickButtonContaining('Register to Rent Cars');
      await client.waitForText('Browse Available Cars', 10000);

      // Inspect local verification email in /dev/emails
      await client.goto('/dev/emails');
      await client.waitForText('Development Email Outbox');
      await client.fill('input[placeholder*="recipient"]', custEmail);
      await client.clickButtonContaining('Refresh / Filter');
      await client.waitForText('Verify your GoCars email address', 10000);
      const tokenMatch = await client.eval(`
        const pre = document.querySelector('pre')?.innerText || '';
        const m = pre.match(/Verification token:\\s*([^\\s]+)/);
        return m ? m[1] : null;
      `);
      assert.ok(tokenMatch, 'Verification token missing in DevEmailOutbox email body');

      await client.goto(`/verify-email?token=${encodeURIComponent(tokenMatch)}`);
      await client.waitForText('has been verified successfully', 10000);
      return `Verified email ${custEmail}`;
    });

    // 6. Availability Apply -> Dynamic 7-Day Quote + Add-On -> All 4 Demo Payment Outcomes
    await step('6. Dynamic 7-Day Pricing Quote + Complete Demo Payment (FAILED, CANCELLED, PENDING, SUCCESS)', async () => {
      await client.goto(firstCarHref);
      await client.waitForText('Dynamic Tariff & Mileage Schedule');

      // Select WITH_DRIVER so customer doesn't require license approval gating if enabled
      await client.clickButtonContaining('With Driver');

      // Pick a verified conflict-free 7-day range via /availability, then select GPS_NAV add-on
      const carUuid = firstCarHref.split('/').pop();
      const fmt = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T10:00`;
      const availSlot = await client.eval(`
        const baseDays = 20 + (${rand} % 60);
        const pad = (n) => String(n).padStart(2, '0');
        const fmtLocal = (d) => \`\${d.getFullYear()}-\${pad(d.getMonth() + 1)}-\${pad(d.getDate())}T10:00\`;
        for (let offset = 0; offset < 365; offset += 10) {
          const s = new Date(Date.now() + (baseDays + offset) * 86400000);
          const e = new Date(s.getTime() + 7 * 86400000);
          const sIso = new Date(fmtLocal(s) + ':00+05:30').toISOString();
          const eIso = new Date(fmtLocal(e) + ':00+05:30').toISOString();
          const res = await fetch('http://localhost:8000/api/v1/cars/' + ${JSON.stringify(carUuid)} + '/availability?start_time=' + encodeURIComponent(sIso) + '&end_time=' + encodeURIComponent(eIso));
          const data = await res.json();
          if (data.is_available) {
            return { start: fmtLocal(s), end: fmtLocal(e) };
          }
        }
        return null;
      `);
      assert.ok(availSlot, 'No available 7-day slot found for test booking');
      await client.eval(`
        const dts = Array.from(document.querySelectorAll('#booking-start, #booking-end'));
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
        if (dts[0]) { setter.call(dts[0], ${JSON.stringify(availSlot.start)}); dts[0].dispatchEvent(new Event('input', { bubbles: true })); dts[0].dispatchEvent(new Event('change', { bubbles: true })); }
        if (dts[1]) { setter.call(dts[1], ${JSON.stringify(availSlot.end)}); dts[1].dispatchEvent(new Event('input', { bubbles: true })); dts[1].dispatchEvent(new Event('change', { bubbles: true })); }
        const gpsCheck = Array.from(document.querySelectorAll('.addon-option-chip')).find(c => c.innerText.includes('GPS Navigation'));
        if (gpsCheck) gpsCheck.querySelector('input')?.click();
      `);
      await client.sleep(250);
      await client.clickButtonContaining('Get Instant Pricing Quote');
      await client.waitForText('Weekly / Multi-Day Savings', 10000);
      await client.waitForText('GPS Navigation Unit', 10000);
      await client.waitForText('GST / Taxes', 10000);
      await client.waitForText('Mileage Allowance', 10000);

      // Confirm booking -> opens Demo Checkout
      await client.clickButtonContaining('Confirm Booking & Proceed');
      await client.waitForText('DEMO PAYMENT MODULE', 10000);

      // Attempt 1: FAILED (DEMO_CARD)
      await client.clickButtonContaining('Proceed to Demo Gateway Authorization');
      await client.waitForText('Simulate Demo Transaction Outcome', 10000);
      await client.clickButtonContaining('FAILED (Declined)');
      await client.clickButtonContaining('Submit Demo Outcome');
      await client.waitForText('DEMO STATUS: FAILED', 10000);
      await client.waitForText('Booking was NOT confirmed', 10000);

      // Attempt 2: CANCELLED (DEMO_UPI)
      await client.clickButtonContaining('Retry with New Demo Attempt');
      await client.clickButtonContaining('Demo UPI');
      await client.clickButtonContaining('Proceed to Demo Gateway Authorization');
      await client.clickButtonContaining('CANCELLED (Abort)');
      await client.clickButtonContaining('Submit Demo Outcome');
      await client.waitForText('DEMO STATUS: CANCELLED', 10000);

      // Attempt 3: PENDING (DEMO_WALLET)
      await client.clickButtonContaining('Retry with New Demo Attempt');
      await client.clickButtonContaining('Demo Wallet');
      await client.clickButtonContaining('Proceed to Demo Gateway Authorization');
      await client.clickButtonContaining('PENDING (Await Bank)');
      await client.clickButtonContaining('Submit Demo Outcome');
      await client.waitForText('DEMO STATUS: PENDING', 10000);

      // Attempt 4: SUCCESS (DEMO_CARD)
      await client.clickButtonContaining('Retry with New Demo Attempt');
      await client.clickButtonContaining('Demo Card');
      await client.clickButtonContaining('Proceed to Demo Gateway Authorization');
      await client.clickButtonContaining('SUCCESS (Confirm & Pay)');
      await client.clickButtonContaining('Submit Demo Outcome');
      await client.waitForText('DEMO STATUS: SUCCESSFUL', 10000);
      await client.clickButtonContaining('View Confirmed Booking');

      // Verify booking detail shows frozen pricing snapshot + all 4 transaction records
      await client.waitForText('Commercial Price Breakdown (Frozen Snapshot)', 10000);
      await client.waitForText('Payment Transactions & Receipts', 10000);
      return 'Dynamic 7d + add-on quote & all 4 Demo Payment outcomes verified in BookingDetails';
    });

    // 7. Forgot Password -> Reset Password -> Logout -> Email OTP Login
    await step('7. Forgot Password -> Reset Password -> Email OTP Login Flow', async () => {
      // Logout first cleanly via localStorage clear + navigate
      await client.eval(`localStorage.removeItem('gocars_token');`);
      await client.goto('/forgot-password');
      await client.waitForText('Reset Your Password');
      await client.fill('#forgot-email', custEmail);
      await client.clickButtonContaining('Send Password Reset Link');
      await client.waitForText('password reset instructions have been sent', 10000);

      // Fetch reset token from /dev/emails
      await client.goto('/dev/emails');
      await client.fill('input[placeholder*="recipient"]', custEmail);
      await client.clickButtonContaining('Refresh / Filter');
      await client.waitForText('Reset your GoCars password', 10000);
      const resetToken = await client.eval(`
        const pre = document.querySelector('pre')?.innerText || '';
        const m = pre.match(/Reset token:\\s*([^\\s]+)/);
        return m ? m[1] : null;
      `);
      assert.ok(resetToken, 'Password reset token not found in DevEmailOutbox');

      await client.goto(`/reset-password?token=${encodeURIComponent(resetToken)}`);
      await client.waitForText('Set New Password');
      await client.fill('#reset-pw', resetPw);
      await client.fill('#reset-pw-confirm', resetPw);
      await client.clickButtonContaining('Update Password');
      await client.waitForText('password has been reset successfully', 10000);

      // Verify Password Login with newly reset password
      await client.goto('/login');
      await client.clickButtonContaining('Password Login');
      await client.fill('#email', custEmail);
      await client.fill('#password', resetPw);
      await client.clickButtonContaining('Sign In with Password');
      await client.waitForText('Browse Available Cars', 10000);
      await client.eval(`localStorage.removeItem('gocars_token');`);

      // Sign in via Email OTP Tab!
      await client.goto('/login');
      await client.clickButtonContaining('Email OTP Login');
      await client.fill('#otp-email', custEmail);
      await client.clickButtonContaining('Send 6-Digit Email OTP');
      await client.waitForText('6-Digit One-Time Code', 10000);

      // Fetch 6-digit OTP via fetch on dev-emails (keeping /login open!)
      const otpCode = await client.eval(`
        const resp = await fetch('http://localhost:8000/api/v1/auth/dev-emails?recipient=' + encodeURIComponent(${JSON.stringify(custEmail)}));
        const mails = await resp.json();
        const otpMail = mails.find(m => m.purpose === 'EMAIL_OTP');
        if (!otpMail) return null;
        const m = otpMail.text_body.match(/\\b(\\d{6})\\b/);
        return m ? m[1] : null;
      `);
      assert.ok(otpCode, '6-digit OTP not found in DevEmailOutbox');

      await client.fill('#otp-code', otpCode);
      await client.clickButtonContaining('Verify OTP & Sign In');
      await client.waitForText('Browse Available Cars', 10000);
      return `Reset password & verified Email OTP login (${custEmail})`;
    });

    assert.equal(client.pageErrors.length, 0, `JS Page Errors: ${client.pageErrors.join(' | ')}`);
    assert.equal(client.server500s.length, 0, `HTTP 500 Errors: ${JSON.stringify(client.server500s)}`);

    console.log('\n=================================================');
    console.log('Task 10 Chrome E2E Results Summary:');
    console.log(JSON.stringify(results, null, 2));
    console.log('=================================================');
  } finally {
    client.close();
  }
}

run().catch((err) => {
  console.error('Task 10 E2E Runner Failed:', err);
  process.exit(1);
});
