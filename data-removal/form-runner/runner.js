// Generic opt-out form runner (clean-room, inspired by auto-identity-remove, MIT).
// Reads jobs JSON, fills name/email/city/state/zip/phone and DOB only if a
// date-of-birth field is present AND identity provides it. CAPTCHA/attestation
// -> queued for human, never solved unless a CapSolver key is configured
// (key presence only enables the hook; solving call is left to operator policy).
// Dry-run: loads page, fills, screenshots nothing, does NOT submit.
const fs = require('fs');
let chromium;
try { ({ chromium } = require('playwright-core')); } catch (e) { chromium = null; }

const FIELDS = [
  [/first.?name/i, i => (i.full_name || '').split(' ')[0]],
  [/last.?name|surname/i, i => (i.full_name || '').split(' ').slice(1).join(' ')],
  [/full.?name|^name$/i, i => i.full_name],
  [/e-?mail/i, i => i.email],
  [/city/i, i => i.city],
  [/state/i, i => i.state],
  [/zip|postal/i, i => i.zip],
  [/phone|mobile/i, i => i.phone],
  [/address|street/i, i => i.address],
  [/birth|dob/i, i => i.date_of_birth], // only filled if field exists + value set
];

async function runJob(browser, job, identity, dryRun) {
  const page = await browser.newPage();
  try {
    await page.goto(job.opt_out_url, { waitUntil: 'domcontentloaded', timeout: 45000 });
    const text = (await page.textContent('body').catch(() => '')) || '';
    if (/captcha|are you a robot|verify you are human/i.test(text) ||
        await page.locator('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], .cf-turnstile').count()) {
      return { domain: job.domain, result: 'captcha', url: job.opt_out_url,
               detail: 'CAPTCHA present; complete manually' };
    }
    if (/penalty of perjury/i.test(text)) {
      return { domain: job.domain, result: 'attestation', url: job.opt_out_url,
               detail: 'Perjury attestation; human decision required' };
    }
    const inputs = await page.locator('input, textarea').all();
    let filled = 0, dobNeeded = false;
    for (const input of inputs) {
      const meta = ((await input.getAttribute('name')) || '') + ' ' +
                   ((await input.getAttribute('id')) || '') + ' ' +
                   ((await input.getAttribute('placeholder')) || '') + ' ' +
                   ((await input.getAttribute('aria-label')) || '');
      for (const [re, get] of FIELDS) {
        if (re.test(meta)) {
          const v = get(identity);
          if (/birth|dob/i.test(meta) && !v) dobNeeded = true;
          if (v) { await input.fill(String(v)).catch(() => {}); filled++; }
          break;
        }
      }
    }
    if (dobNeeded) return { domain: job.domain, result: 'needs_dob',
      url: job.opt_out_url, detail: 'Form requires date of birth; none configured' };
    if (dryRun) return { domain: job.domain, result: 'dry-run',
      detail: `Filled ${filled} fields, not submitted` };
    const btn = page.locator('button[type=submit], input[type=submit], button:has-text("Submit"), button:has-text("Opt out"), button:has-text("Remove")').first();
    if (!(await btn.count())) return { domain: job.domain, result: 'blocked',
      url: job.opt_out_url, detail: 'No submit button found' };
    await btn.click({ timeout: 15000 });
    await page.waitForTimeout(3000);
    return { domain: job.domain, result: 'submitted', detail: `Filled ${filled} fields` };
  } catch (e) {
    return { domain: job.domain, result: 'blocked', url: job.opt_out_url,
             detail: String(e.message || e).slice(0, 200) };
  } finally { await page.close().catch(() => {}); }
}

(async () => {
  const [jobsPath, outPath] = process.argv.slice(2);
  const { identity, jobs, dry_run } = JSON.parse(fs.readFileSync(jobsPath, 'utf8'));
  if (!chromium) {
    fs.writeFileSync(outPath, JSON.stringify(jobs.map(j => ({
      domain: j.domain, result: 'blocked', url: j.opt_out_url,
      detail: 'playwright-core/Chromium not available in image' }))));
    return;
  }
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH || '/usr/bin/chromium-browser',
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const results = [];
  for (const job of jobs) results.push(await runJob(browser, job, identity, dry_run));
  await browser.close();
  fs.writeFileSync(outPath, JSON.stringify(results, null, 1));
})();
