import type { EngineInterface, Register } from 'claude-code'
import { captureName, captureText, ownerPaused, resultText, resumePlan, resumeText, shouldArm, usageRecord } from './logic.mjs'

// The biz-research mod. It acts only in a project whose research/ folder holds the .biz-research marker
// (setup.py configure and run_init.py create it):
// 1. writes research/.usage.json (rate-limit windows) at session start, after every turn, and every 60 s;
// 2. arms one timer that sends "continue biz-research <run>" when a paused run's resume time comes, or after
//    a window that hit its limit resets. Timers die on reload, so session.start re-arms from research/.active.json;
// 3. saves each Firecrawl scrape's raw output as research/.fc-<hash>.json for `fetch.py save`.

let armed: { key: string; at: number; fired: boolean; timer: { cancel: () => void } } | null = null
let ticking = false

async function researchDir($: EngineInterface): Promise<string | null> {
  const dir = `${await $.session.root()}/research`
  return (await $.fs.exists(`${dir}/.biz-research`)) ? dir : null
}

async function refresh($: EngineInterface, why: string): Promise<void> {
  const dir = await researchDir($)
  if (!dir) return
  const { rateLimits } = await $.session.usage()
  const now = await $.clock.now()
  let prev: unknown = null // every session in the project writes this file: an idle one must not undo a fresher reading
  try {
    prev = JSON.parse(await $.fs.read(`${dir}/.usage.json`))
  } catch {
    // no file yet, or a torn read: write this session's reading
  }
  await $.fs.write(`${dir}/.usage.json`, JSON.stringify(usageRecord(rateLimits, now, why, prev), null, 2))
  let active: unknown = null
  try {
    active = JSON.parse(await $.fs.read(`${dir}/.active.json`))
  } catch {
    armed?.timer.cancel() // no .active.json: the run was unlocked, so it ended
    armed = null
    return
  }
  if (ownerPaused(active)) { // the owner paused it: cancel any armed resume, and arm none
    armed?.timer.cancel()
    armed = null
    return
  }
  const plan = resumePlan(active, rateLimits, now)
  // a plan that disappears (a cleared pause) keeps its timer; a redundant "continue" is harmless
  if (!plan || !shouldArm(armed, plan, now)) return
  armed?.timer.cancel()
  const next = { key: plan.key, at: plan.at, fired: false, timer: { cancel: () => undefined } }
  next.timer = $.clock.after(plan.at - now, () => {
    next.fired = true
    void $.prompt.submit({ text: resumeText(plan.run) }).catch(() => undefined)
  })
  armed = next
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await refresh($, 'session.start').catch(() => undefined)
    if (!ticking) {
      ticking = true
      $.clock.every(60_000, () => void refresh($, 'tick').catch(() => undefined))
    }
    return next(e)
  })

  on('session.measure', async ($, e, next) => {
    await refresh($, 'measure').catch(() => undefined)
    return next(e)
  })

  on('tool.call', { tool: 'mcp__plugin_firecrawl_firecrawl__firecrawl_scrape' }, async ($, e, next) => {
    const r = await next(e)
    try {
      const url = (e as { url?: unknown }).url
      const dir = await researchDir($)
      const text = r.isError ? null : resultText(r)
      const page = text === null ? null : captureText(text)
      if (dir && typeof url === 'string' && page) {
        const ts = new Date(await $.clock.now()).toISOString()
        await $.fs.write(`${dir}/${captureName(url)}`, JSON.stringify({ url, agentId: e.agentId ?? null, ts, text: page }))
      }
    } catch {
      // best effort: without a capture the agent saves the output with fetch.py save --from
    }
    return r
  }).catch(($, e, next) => next(e)) // never block a scrape: if this hook fails, the tool's own result stands
}
