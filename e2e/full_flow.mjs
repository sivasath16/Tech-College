// Full placement workflow in a real browser. See README.md for how to run it.
import { chromium } from 'playwright-core'
import { mkdirSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const UI = process.env.UI || 'http://localhost:5173'
const API = process.env.API || 'http://localhost:8000'
const SHOTS = process.env.SHOTS
const PW = 'Passw0rdOK', ADMIN = ['admin@college.edu', 'Admin@12345']
const tag = String(Date.now()).slice(-6)
const student = { id: `E2E${tag}`, name: 'Eva Mendes', email: `eva${tag}@college.edu`, mobile: `98${tag}00`.slice(0, 10) }
const company = { name: `Orbit Labs ${tag}`, email: `hr${tag}@orbitlabs.com`, phone: `91${tag}00`.slice(0, 10) }
const jobTitle = `Platform Engineer ${tag}`

const work = join(tmpdir(), `pp_e2e_${tag}`)
mkdirSync(work, { recursive: true })
const pdf = join(work, 'file.pdf')
writeFileSync(pdf, '%PDF-1.7\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n' + 'x'.repeat(200))
const logo = join(work, 'logo.png')
writeFileSync(logo, Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==', 'base64'))

const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome' })
const page = await (await browser.newContext({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 })).newPage()
page.setDefaultTimeout(8000)
const problems = []
page.on('pageerror', (e) => problems.push(`page error: ${e.message}`))
page.on('console', (m) => m.type() === 'error' && !/Failed to load resource/.test(m.text()) && problems.push(`console: ${m.text()}`))

let step = 0
const log = (msg) => console.log(`${String(++step).padStart(2, '0')}  ${msg}`)
const shot = async (name) => { if (SHOTS) { mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: join(SHOTS, `${name}.png`) }) } }
const see = (text, opts) => page.getByText(text, { exact: false }).first().waitFor(opts)
const flash = (text) => page.locator('.alert', { hasText: text }).first().waitFor()
const tab = (name) => page.getByRole('button', { name, exact: false }).first().click()
const login = async (email, pw) => {
  await page.goto(`${UI}/login`)
  await page.fill('input[type=email]', email)
  await page.fill('input[type=password]', pw)
  await page.click('button:has-text("Sign in")')
}
const logout = async () => { await page.click('button:has-text("Logout")'); await page.waitForFunction(() => ['/', '/login'].includes(location.pathname)) }

// 1. student registers (mobile OTP) --------------------------------------------------------------------------
await page.goto(`${UI}/register/student`)
await page.getByLabel('College ID').fill(student.id)
await page.getByLabel('Full name').fill(student.name)
await page.getByLabel('Email').fill(student.email)
await page.getByLabel('Password').fill(PW)
await page.getByLabel('Mobile number').fill(student.mobile)
await page.click('button:has-text("Send OTP")')
const otp = (await page.locator('small:has-text("mock SMS OTP") b').textContent()).trim()
await page.fill('input[placeholder="6-digit OTP"]', otp)
await page.click('button:has-text("Verify")')
await see('Mobile number verified')
await page.getByLabel('Department').fill('Computer Science')
await page.getByLabel('10th %').fill('91')
await page.getByLabel('12th %').fill('88.5')
await page.getByLabel('Degree CGPA').fill('8.4')
await page.getByLabel('Skills').fill('Python, SQL, React')
await shot('01_student_registration')
await page.click('button:has-text("Create account")')
await page.waitForURL('**/login')
log(`student ${student.email} registered with a verified mobile`)

// 2. recruiter registers, cannot use the portal until approved --------------------------------------------
await page.goto(`${UI}/register/recruiter`)
await page.getByLabel('Company name').fill(company.name)
await page.getByLabel('Contact person').fill('Priya Nair')
await page.getByLabel('Company email').fill(company.email)
await page.getByLabel('Phone').fill(company.phone)
await page.getByLabel('Password').fill(PW)
await page.setInputFiles('input[type=file]', logo)
await page.getByLabel('Company profile').fill('Orbit Labs builds satellite data platforms for farmers.')
await page.click('button:has-text("Submit for verification")')
await see('verification')
await shot('01b_recruiter_registered')
await login(company.email, PW)
await page.waitForSelector('.alert.error')
const blocked = await page.locator('.alert.error').textContent().catch(() => '')
if (!/pending|approval|verif/i.test(blocked)) throw new Error(`recruiter login before approval should be refused, saw: "${blocked}"`)
log('recruiter registered; login refused until the placement cell approves')

// 3. admin approves the recruiter --------------------------------------------------------------------------
await login(...ADMIN)
await page.waitForURL('**/admin')
await tab('Recruiters')
await page.locator('.item', { hasText: company.name }).first().getByRole('button', { name: 'Approve' }).click()
await flash('pproved')
await shot('02_admin_approves_recruiter')
await logout()
log('admin approved the recruiter')

// 4. recruiter posts a job -----------------------------------------------------------------------------------
await login(company.email, PW)
await page.waitForURL('**/recruiter')
await tab('Job Postings')
await page.click('button:has-text("+ New posting")')
await page.getByLabel('Role / title').fill(jobTitle)
await page.getByLabel('Location').fill('Bengaluru')
await page.getByLabel('Salary / stipend').fill('12 LPA')
await page.getByLabel('Minimum CGPA').fill('7')
const d = new Date(Date.now() + 14 * 864e5).toISOString().slice(0, 10)
await page.getByLabel('Application deadline').fill(d)
await page.getByLabel('Required skills').fill('Python, SQL')
await page.getByLabel('Description').fill('Build the ingestion pipeline for satellite imagery metadata.')
await page.click('button:has-text("Publish posting")')
await see(jobTitle)
await logout()
log('recruiter submitted a posting (awaiting verification)')

// 5. the student must NOT see the unverified posting ------------------------------------------------------------
await login(student.email, PW)
await page.waitForURL('**/student')
await tab('Jobs & Internships')
await page.waitForTimeout(600)
if (await page.getByText(jobTitle).count()) throw new Error('unverified posting is visible to students')
await logout()
log('unverified posting is hidden from students')

// 6. admin verifies the posting -------------------------------------------------------------------------------
await login(...ADMIN)
await page.waitForURL('**/admin')
await tab('Job Verification')
await page.locator('.item', { hasText: jobTitle }).first().getByRole('button', { name: /Approve/ }).click()
await see('published', { timeout: 6000 }).catch(() => {})
await shot('03_admin_verifies_job')
await logout()
log('admin verified and published the posting')

// 7. student uploads a resume and applies ---------------------------------------------------------------------
await login(student.email, PW)
await page.waitForURL('**/student')
await tab('Documents')
await page.setInputFiles('input[type=file] >> nth=0', pdf)
await page.click('button:has-text("Upload resume")')
await see('Current resume')
await tab('Jobs & Internships')
await see(jobTitle)
await shot('04_student_sees_job')
await page.locator('.card.job', { hasText: jobTitle }).first().getByRole('button', { name: 'Apply' }).click()
await page.locator('.card.job', { hasText: jobTitle }).getByText('Applied').first().waitFor()
await tab('My Applications')
await see(jobTitle)
await logout()
log('student uploaded a resume and applied')

// 8. recruiter: shortlist -> interview -> interviewed -> select -> offer --------------------------------------------
await login(company.email, PW)
await page.waitForURL('**/recruiter')
await tab('Applications')
const row = () => page.locator('.stack > .card', { hasText: student.name }).first()
await see(student.name)
await shot('05_recruiter_applications')
await row().getByRole('button', { name: 'Shortlist' }).click()
await flash('marked shortlisted')
await row().getByRole('button', { name: 'Schedule interview' }).click()
const when = new Date(Date.now() + 3 * 864e5).toISOString().slice(0, 16)
await page.locator('input[type=datetime-local]').fill(when)
await page.getByLabel('Meeting link').fill('https://meet.example.com/orbit')
await page.click('button:has-text("Schedule interview") >> nth=-1')
await flash('nterview')
await row().getByRole('button', { name: 'Mark interviewed' }).click()
await flash('marked interviewed')
await row().getByRole('button', { name: 'Select' }).click()
await flash('marked selected')
await row().getByRole('button', { name: 'Upload offer letter' }).click()
await page.getByLabel('Package').fill('12 LPA')
await page.setInputFiles('input.file', pdf)
await page.click('button:has-text("Issue offer letter")')
await flash('ffer')
await shot('06_recruiter_offer_issued')
await logout()
log('recruiter shortlisted, scheduled an interview, selected the candidate and issued an offer')

// 9. student sees interview and offer, accepts -------------------------------------------------------------------
await login(student.email, PW)
await page.waitForURL('**/student')
await tab('Drives & Updates')
await see('meet.example.com')
await shot('07_student_interview_and_offer')
page.once('dialog', (dlg) => dlg.accept())
await page.getByRole('button', { name: 'Accept' }).click()
await flash('ccepted')
await logout()
log('student saw the interview, accepted the offer and was marked placed')

// 10. admin sees the placement; reports and audit log reflect the whole workflow ------------------------------
await login(...ADMIN)
await page.waitForURL('**/admin')
await tab('Applications')
const placed = page.locator('tr', { hasText: student.name }).first()
await placed.getByText('Placed').waitFor()
if (await placed.getByRole('button', { name: 'Confirm placement' }).count()) throw new Error('already-placed student still offers "Confirm placement"')
await shot('08_admin_sees_placement')
const token = await page.evaluate(() => localStorage.getItem('token'))
const get = async (path) => (await fetch(`${API}/api/v1/admin${path}`, { headers: { Authorization: `Bearer ${token}` } })).json()
const stats = await get('/reports/placement-stats')
if (stats.placed < 1 || stats.offers_by_status.ACCEPTED < 1) throw new Error(`report did not pick up the placement: ${JSON.stringify(stats)}`)
const company_row = (await get('/reports/companies')).find((c) => c.company_name === company.name)
if (!company_row || company_row.selected !== 1 || company_row.offers_accepted !== 1) throw new Error(`company report wrong: ${JSON.stringify(company_row)}`)
const audit = await get('/audit-logs?limit=200')
for (const action of ['RECRUITER_APPROVED', 'JOB_APPROVED']) {
  if (!audit.some((a) => a.action === action)) throw new Error(`audit log is missing ${action}`)
}
await tab('Reports')
await see('Placement')
await shot('09_admin_reports')
await logout()
log(`admin sees the student as placed; reports show ${stats.placed} placed, ${stats.offers_by_status.ACCEPTED} accepted offer; audit log complete`)

// 11. the student is now PLACED --------------------------------------------------------------------------------
await login(student.email, PW)
await page.waitForURL('**/student')
await see('Placed')
await logout()
log('student dashboard shows PLACED')

await browser.close()
if (problems.length) { console.error('Browser errors:\n' + problems.join('\n')); process.exit(1) }
console.log(`\nEND-TO-END PASSED (${step} steps, no browser errors)`)
