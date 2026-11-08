// Pure decisions for the biz-research mod. register.ts does the I/O; tests/test_mod.py runs these in node.

export const RESUME_DELAY_MS = 5 * 60 * 1000 // after a window resets, before resuming
export const MIN_WAIT_MS = 5000
export const REFIRE_MS = 30 * 60 * 1000 // one resume prompt per plan, repeated at most every 30 minutes
export const SAFETY_NET_MS = 24 * 3600 * 1000 // older than this, a pause or a lock is a dead run's leftover: no resume
export const LIMIT_PCT = 99 // usage.py's LIMIT_PCT: a window this full hit its limit

// research/.usage.json: one key per rate-limit window, e.g. five_hour: { percentUsed, resetsAt }.
// Every session open in the project writes it, and an idle session's reading is its last response's: keep the
// later window (resetsAt), and within one window the higher reading (usage only rises until the reset).
export function usageRecord(rateLimits, nowMs, why, prev) {
  const rec = { ts: new Date(nowMs).toISOString(), why }
  for (const r of rateLimits || []) {
    if (r && typeof r.kind === 'string' && typeof r.percentUsed === 'number') {
      const mine = { percentUsed: r.percentUsed, resetsAt: r.resetsAt ?? null }
      const old = prev && typeof prev === 'object' ? prev[r.kind] : null
      const a = Date.parse(old?.resetsAt), b = Date.parse(mine.resetsAt)
      const keep = old && typeof old.percentUsed === 'number' &&
        (a > b + 60_000 || (Math.abs(a - b) <= 60_000 && old.percentUsed > mine.percentUsed))
      rec[r.kind] = keep ? { percentUsed: old.percentUsed, resetsAt: old.resetsAt } : mine
    }
  }
  return rec
}

// When to send "continue biz-research <run>", or null. `active` is research/.active.json.
// A paused run resumes at its resume_at. A run that hit a limit without a planned pause (unknown usage, or a
// wrong estimate) resumes 5 minutes after the full window resets: the safety net.
// .active.json is agent-writable and its run is submitted as a prompt: only an absolute path on one line is a run.
// A pause missed by up to a day (a lid closed overnight) still resumes on wake.
export function resumePlan(active, rateLimits, nowMs) {
  if (!active || typeof active.run !== 'string' || !/^\/[^\n\r\0]{1,500}$/.test(active.run)) return null
  if (active.paused) {
    const at = Date.parse(active.resume_at)
    if (Number.isNaN(at) || at < nowMs - SAFETY_NET_MS) return null
    return { key: `pause:${active.resume_at}`, at: Math.max(at, nowMs + MIN_WAIT_MS), run: active.run }
  }
  if (!(Date.parse(active.ts) > nowMs - SAFETY_NET_MS)) return null // a crashed run's leftover file
  const resets = (rateLimits || [])
    .filter(r => r && r.percentUsed >= LIMIT_PCT && r.resetsAt)
    .map(r => Date.parse(r.resetsAt))
    .filter(t => !Number.isNaN(t))
  if (!resets.length) return null
  const at = Math.max(...resets) + RESUME_DELAY_MS
  return { key: `limit:${at}`, at: Math.max(at, nowMs + MIN_WAIT_MS), run: active.run }
}

// The owner paused the run (usage.py pause --owner): no timer may resume it; only the owner's own "continue" does.
export const ownerPaused = a => !!(a && typeof a === 'object' && a.paused === true && a.owner === true)

export const resumeText = run => `continue biz-research ${run}`

// Arm a timer for `plan`, given the one already armed ({key, at, fired})? Not for the plan that is armed and due
// later, or that fired less than REFIRE_MS ago. An unfired timer that is overdue (it slept with the Mac) is replaced.
export const shouldArm = (armed, plan, nowMs) =>
  !!plan && !(armed && armed.key === plan.key && nowMs < armed.at + (armed.fired ? REFIRE_MS : 60_000))

// FNV-1a 32-bit over UTF-8; scripts/fetch.py computes the same name to find a capture.
export function fnv1a32(s) {
  let h = 0x811c9dc5
  for (const b of new TextEncoder().encode(s)) {
    h ^= b
    h = Math.imul(h, 0x01000193) >>> 0
  }
  return h.toString(16).padStart(8, '0')
}

export const captureName = url => `.fc-${fnv1a32(url)}.json`

// The tool's own output: an MCP result's text blocks (Claude Code may have shown the model only a "saved to a file"
// notice for a large page), else the text the model read.
export function resultText(r) {
  const blocks = Array.isArray(r?.result) ? r.result : Array.isArray(r?.result?.content) ? r.result.content : []
  const texts = blocks.filter(b => b && b.type === 'text' && typeof b.text === 'string').map(b => b.text)
  return texts.length ? texts.join('\n') : typeof r?.text === 'string' ? r.text : null
}

// Firecrawl answers JSON holding the page's markdown; keep the markdown, else the text as it came. A JSON object
// without markdown (formats json, summary, query) is a model's extraction, not the page: no capture (null).
export function captureText(text) {
  let o
  try {
    o = JSON.parse(text)
  } catch {
    return text // not JSON: already the page
  }
  const md = o?.markdown ?? o?.data?.markdown
  if (typeof md === 'string') return md
  return o && typeof o === 'object' && !Array.isArray(o) ? null : text // as fetch.py page_text: only an object
}
