export const meta = {
  name: 'biz-research-wave',
  description: 'biz-research engine: run one wave of job files, one role-card agent per job, and return ids and counts only',
  whenToUse: 'Launched by the biz-research conductor by scriptPath with the args status.py mark-launch prints',
  phases: [{ title: 'Wave', detail: 'one agent per job; each agent writes its own files' }],
}

// The wave dispatches exactly the jobs it is given. It reads no files and keeps no clock: the conductor's
// scripts decide what runs, and the agents write their results to disk. Same prompt shape and options for
// every job of a role, so the built-in same-prefix cache stagger works.
const ROLES = { c: 'researcher', v: 'verifier', w: 'writer', g: 'grader', f: 'gap-finder', e: 'estimator',
  a: 'analyst', r: 'red-teamer', p: 'pilot-reviewer',
  // analysis campaign (references/analysis-campaign.md)
  t: 'tagger', l: 'leaf-analyst', h: 'card-checker', u: 'reducer', s: 'synthesizer', i: 'integrator',
  o: 'strategist', j: 'judge', q: 'reader' }
const KNOWN = new Set([...Object.values(ROLES), 'smoke'])
// An untyped agent has web tools, so a campaign role (it reads the owner's internal figures) only runs typed.
const EFFORTS = new Set(['low', 'medium', 'high', 'xhigh', 'max']) // agent() effort levels (P7)
const CAMPAIGN = new Set(['tagger', 'leaf-analyst', 'card-checker', 'reducer', 'synthesizer', 'integrator', 'strategist',
  'judge', 'reader'])
// A run whose plan says **Firecrawl:** off: status.py mark-launch sets firecrawl "off" on every job of the wave, so every
// job of a role still gets the same prompt. The paragraph does not depend on the spec: a job whose spec or template
// lacks the off hint (one carried from a run with Firecrawl on) is still told.
const FIRECRAWL_OFF = '**Firecrawl off.** Firecrawl is off in this run: never call `firecrawl_search` or ' +
  '`firecrawl_scrape`, whatever your spec, its template or your card say, and skip the firecrawl rungs of the access ' +
  'ladder (WebSearch, WebFetch and fetch.py only): a row whose `route` is firecrawl is dropped when your result is ' +
  'validated.'

phase('Wave')
const A = typeof args === 'string' ? JSON.parse(args) : (args || {})
const TYPED = new Set(Array.isArray(A.typed) ? A.typed : []) // roles whose biz-research:<role> type this session lists
const skipped = []
const untyped = {} // skipped job id -> why
const work = []
for (const j of A.jobs || []) {
  const job = typeof j === 'string' ? { id: j } : j
  const role = job.role || ROLES[String(job.id || '').charAt(0)]
  if (!KNOWN.has(role) || !A.skill || !A.run) skipped.push(job.id)
  else if (CAMPAIGN.has(role) && !TYPED.has(role)) {
    skipped.push(job.id)
    untyped[job.id] = `untyped campaign role: needs biz-research:${role}`
  } else work.push({ ...job, role })
}
log(`wave ${A.wave} (${A.stamp}): ${work.length} jobs${skipped.length ? `, skipped ${skipped.join(' ')}` : ''}`)

const out = await parallel(work.map(job => () => {
  const card = job.role === 'smoke' ? `${A.skill}/engine/smoke.md` : `${A.skill}/agents/${job.role}.md`
  const opts = { label: `${job.id} ${job.role}`, phase: 'Wave' }
  if (TYPED.has(job.role) && job.role !== 'smoke') opts.agentType = `biz-research:${job.role}`
  if (typeof job.model === 'string' && job.model) opts.model = job.model
  if (EFFORTS.has(job.effort)) opts.effort = job.effort
  const prompt = `Read ${card} and follow it exactly. Run: ${A.run}. Job: ${job.id}. Skill folder: ${A.skill}.`
  return agent(job.firecrawl === 'off' ? `${prompt}\n\n${FIRECRAWL_OFF}` : prompt, opts)
}))

const ok = []
const failed = []
const refused = {}
work.forEach((job, i) => {
  const r = out[i]
  if (r === null || r === undefined) return failed.push(job.id)
  ok.push(job.id)
  // The one exception to "ids and counts only": a writer that could not save returns the memo (SKILL.md 3.8 step 2).
  if (typeof r === 'string' && r.trimStart().startsWith('SAVE_REFUSED')) refused[job.id] = r
})
return { run: A.run, wave: A.wave, stamp: A.stamp, launched: work.length, ok, failed, skipped, untyped, refused }
