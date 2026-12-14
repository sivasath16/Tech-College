// Layout check at phone, tablet and desktop widths: no horizontal scrolling, no clipped controls, no tiny tap targets.
// Needs a populated database (run full_flow.mjs first). See README.md.
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { join } from 'node:path'

const UI = process.env.UI || 'http://localhost:5173'
const API = process.env.API || 'http://localhost:8000'
const SHOTS = process.env.SHOTS
const PW = 'Passw0rdOK', ADMIN = ['admin@college.edu', 'Admin@12345']
const SIZES = [['phone', 375, 740], ['tablet', 768, 1024], ['desktop', 1280, 800]]

const call = async (path, token, init = {}) => (await fetch(`${API}/api/v1${path}`, { ...init, headers: { 'content-type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) } })).json()
const adminToken = (await call('/auth/login', null, { method: 'POST', body: JSON.stringify({ email: ADMIN[0], password: ADMIN[1] }) })).access_token
const student = (await call('/admin/students?placement_status=PLACED', adminToken))[0] || (await call('/admin/students', adminToken))[0]
const recruiter = (await call('/admin/recruiters?status_filter=APPROVED', adminToken))[0]

const PLAN = [
  ['public', null, [['/', null], ['/login', null], ['/register/student', null], ['/register/recruiter', null]]],
  ['student', [student.email, PW], [['/student', 'Overview'], ['/student', 'Profile'], ['/student', 'Documents'], ['/student', 'Jobs & Internships'], ['/student', 'My Applications'], ['/student', 'Drives & Updates'], ['/notifications', null], ['/account/password', null]]],
  ['recruiter', [recruiter.email, PW], [['/recruiter', 'Overview'], ['/recruiter', 'Company Profile'], ['/recruiter', 'Job Postings'], ['/recruiter', 'Find Candidates'], ['/recruiter', 'Applications']]],
  ['admin', ADMIN, [['/admin', 'Overview'], ['/admin', 'Students'], ['/admin', 'Recruiters'], ['/admin', 'Job Verification'], ['/admin', 'Placement Drives'], ['/admin', 'Announcements'], ['/admin', 'Applications'], ['/admin', 'Reports & Analytics'], ['/admin', 'Audit Log']]],
]

const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome' })
const failures = []
let checked = 0
for (const [label, w, h] of SIZES) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1, hasTouch: label !== 'desktop' })
  const page = await ctx.newPage()
  for (const [role, creds, pages] of PLAN) {
    if (creds) {
      await page.goto(`${UI}/login`)
      await page.fill('input[type=email]', creds[0]); await page.fill('input[type=password]', creds[1])
      await page.click('button:has-text("Sign in")')
      await page.waitForURL(/\/(student|recruiter|admin)$/)
    }
    for (const [path, tabName] of pages) {
      if (!tabName || path !== page.url().replace(UI, '')) await page.goto(UI + path)
      if (tabName) await page.locator('button', { hasText: tabName }).first().click()
      await page.waitForTimeout(450)
      const issues = await page.evaluate(() => {
        const out = [], vw = document.documentElement.clientWidth
        if (document.documentElement.scrollWidth > vw + 1) out.push(`page scrolls sideways (${document.documentElement.scrollWidth}px > ${vw}px)`)
        for (const el of document.querySelectorAll('body *')) {
          const r = el.getBoundingClientRect()
          if (!r.width || !r.height) continue
          // a scroll container (tables) may be wider than the screen on purpose; anything else must fit
          if (r.right > vw + 1 && !el.closest('.scroll')) { out.push(`<${el.tagName.toLowerCase()} class="${el.className}"> overflows to ${Math.round(r.right)}px`); break }
        }
        for (const b of document.querySelectorAll('button, a.btn, input, select, textarea')) {
          const r = b.getBoundingClientRect()
          if (r.width && (r.height < 28 && b.type !== 'checkbox' && b.type !== 'radio' && b.type !== 'file' && !b.classList.contains('link'))) { out.push(`${b.tagName.toLowerCase()} "${(b.textContent || b.placeholder || '').trim().slice(0, 24)}" is ${Math.round(r.height)}px tall`); break }
        }
        return out
      })
      const name = `${role} · ${tabName || path} · ${label}`
      checked++
      if (issues.length) failures.push(`${name}: ${issues.join('; ')}`)
      if (SHOTS) { mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: join(SHOTS, `${label}_${role}_${(tabName || path).replace(/[^a-z0-9]+/gi, '-')}.png`), fullPage: label !== 'desktop' }) }
    }
    if (creds) { await page.evaluate(() => localStorage.clear()) }
  }
  await ctx.close()
}
await browser.close()
console.log(`${checked} screens checked at ${SIZES.map(([l, w]) => `${l} ${w}px`).join(', ')}`)
if (failures.length) { console.log('\nLAYOUT PROBLEMS\n' + failures.join('\n')); process.exit(1) }
console.log('No layout problems found.')
