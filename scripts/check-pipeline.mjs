// Layer: maintainer
// Exercise scripts/roadmap-pipeline.js with stubbed workflow primitives — no real agent, no quota.
//
// Maintainer tool, run by the release gate. A pipeline spends the owner's quota for hours; its
// control flow (who runs after whom, when a feature is refused, what a dependant does when its
// dependency is blocked, whether two merges can overlap) must be proved before anyone runs it,
// and a stub is the only way to prove it for free. Each scenario plants one behaviour and asserts
// the outcome; a scenario that cannot fail is not a test, so the first one is run against a
// deliberately broken copy too (see `mutants` at the bottom).
//
//   node scripts/check-pipeline.mjs            exit 0 all held, 1 a scenario failed, 2 a refused argument
//     --mutant-jobs N      N >= 2: the mutants are split over N child processes, which only NOMINATE a killing scenario; after every
//                          child has exited the parent confirms each nomination with the serial rule. 1 (the default) is the serial path.
//     --record-kills FILE  writes {"mutants": {name: killing scenario or null}, "managerMutants": {...}}, keys in table order, in both modes
import fs from 'node:fs'
import path from 'node:path'
import url from 'node:url'
import { spawn, spawnSync } from 'node:child_process'

// The arguments, read before anything runs. `--mutant-slice K/N` is the child's own (hidden): it nominates for every K-th item of N.
const OPT = (() => {
  const a = process.argv.slice(2), o = { jobs: 1, record: null, slice: null }
  const refuse = why => {
    console.error('check-pipeline: ' + why)
    console.error('usage: node scripts/check-pipeline.mjs [--mutant-jobs N] [--record-kills FILE]   (N an integer, at least 1; 1 is the serial path)')
    process.exit(2)
  }
  for (let i = 0; i < a.length; i++) {
    const v = a[i + 1]
    if (a[i] === '--mutant-jobs') {
      if (v === undefined || !/^[0-9]+$/.test(v) || Number(v) < 1) refuse('--mutant-jobs takes an integer of at least 1, not ' + JSON.stringify(v === undefined ? '' : v))
      o.jobs = Number(v); i++
    } else if (a[i] === '--record-kills') {
      if (!v) refuse('--record-kills takes a file')
      o.record = v; i++
    } else if (a[i] === '--mutant-slice') {
      const m = /^([1-9][0-9]*)\/([1-9][0-9]*)$/.exec(v || '')
      if (!m || Number(m[1]) > Number(m[2])) refuse('--mutant-slice takes K/N with 1 <= K <= N')
      o.slice = { k: Number(m[1]), n: Number(m[2]) }; i++
    } else refuse('unknown argument ' + JSON.stringify(a[i]))
  }
  return o
})()

const HERE = path.dirname(url.fileURLToPath(import.meta.url))
const SOURCE = fs.readFileSync(path.join(HERE, 'roadmap-pipeline.js'), 'utf8')
const MANAGER = fs.readFileSync(path.join(HERE, 'manager-pipeline.js'), 'utf8')
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor

const BASE = {
  project: '/p', skillDir: '.claude/skills/spec-driven-roadmap', specKit: { specsDir: 'specs', report: 'verification.md' },
  statusPath: 'docs/ROADMAP.md', mainBranch: 'main',
  gate: 'make check', lanes: 1, worktreeRoot: '/p.wt', push: false,
  effort: { implement: { A: 'xhigh', B: 'high', C: 'medium' }, prove: 'medium', verify: { A: 'high', B: 'high', C: 'medium' }, review: 'high', merge: 'medium', record: 'low' },
  maxAttempts: { A: 5, B: 4, C: 3 },
}

async function run(src, argsOver, behave, opts = {}) {
  const maxCalls = opts.maxCalls || 400  // a stub that returns nothing forever must fail with `runaway`, not hang
  const calls = []
  let merging = 0, maxMerging = 0
  const agent = async (prompt, opts) => {
    if (calls.length >= maxCalls) throw new Error('runaway')
    const [role, name, attempt] = opts.label.split(':')
    calls.push({ role, name, attempt: Number(attempt), effort: opts.effort, model: opts.model, prompt, schema: opts.schema })
    if (role === 'merge') { merging++; maxMerging = Math.max(maxMerging, merging) }
    await new Promise(r => setTimeout(r, role === 'merge' ? 15 : 3))
    if (role === 'merge') merging--
    const reply = behave(role, name, Number(attempt), prompt)
    // a merge reply written before config-guard.py says nothing of it: the stub says it exited 0, unless the scenario names `guardExit` itself (even as undefined)
    const guarded0 = role === 'merge' && reply && typeof reply === 'object' && !('guardExit' in reply) ? { ...reply, guardExit: 0 } : reply
    // VERIFIER-LAPSES: nor of the feature merger's existing-test check (step 1c): exit 0 and no file, key by key, unless the scenario names the key itself (even as undefined)
    const guarded = role === 'merge' && guarded0 && typeof guarded0 === 'object' ? { ...guarded0, ...('testGuardExit' in guarded0 ? {} : { testGuardExit: 0 }), ...('testGuardFiles' in guarded0 ? {} : { testGuardFiles: [] }) } : guarded0
    // #9 point 5: a reply written before the completion recheck says nothing of it either: the role that runs it (the merger gate-first, the prover verify-first)
    // is said to have seen exit 0 and no warning, each only when the scenario does not name it itself (even as undefined)
    const rechecks = argsOver.gateOrder === 'verify-first' ? role === 'prove' : role === 'merge'
    if (!rechecks || !guarded || typeof guarded !== 'object') return guarded
    return { ...guarded, ...('completionExit' in guarded ? {} : { completionExit: 0 }), ...('warnings' in guarded ? {} : { warnings: [] }) }
  }
  const parallel = fns => Promise.all(fns.map(f => f().catch(e => { if (e && e.message === 'runaway') throw e; return null })))  // a runaway ends the run: swallowed into a null it would loop for ever
  const fn = new AsyncFunction('args', 'agent', 'parallel', 'phase', 'log', src.replace(/^export const meta/m, 'const meta'))
  let out, error = null
  const logs = []  // what the script logs (the spin stop's signature lines are read by its scenarios)
  try { out = await fn({ ...BASE, ...argsOver }, agent, parallel, () => {}, m => logs.push(String(m))) } catch (e) { error = e.message }
  return { out, error, calls, maxMerging, logs }
}

const ok = { build: { ready: true, summary: '', blockers: [] }, prove: { ready: true, notes: '', blockers: [] },
  verify: { gateExit: 0, pass: true, notMet: [], issues: [] }, review: { issues: [] },
  merge: { ok: true, before: 'b0', commit: 'c', notes: '', guardExit: 0 }, barrier: { ok: true, exitCode: 0, failures: [] }, record: { recorded: true } }
const pass = (overrides = {}) => (role, name, attempt) => {
  const o = overrides[role] && overrides[role](name, attempt)
  return o === undefined ? ok[role] : o
}
const feat = (name, tier = 'B', dependsOn = [], lane = 1) => ({ name, roadmap: 'docs/ROADMAP.md', tier, dependsOn, lane })
const RETRY = { implement: { A: 'medium', B: 'medium', C: 'medium' }, retry: 'high', prove: 'medium', verify: { A: 'medium', B: 'medium', C: 'medium' }, review: 'medium', merge: 'medium', record: 'low', triage: 'medium' }
const levels = (r, role, name) => r.calls.filter(c => c.role === role && c.name === name).map(c => String(c.effort)).join()  // a feature's levels in the order its agents ran
const line = (out, name) => (out || []).find(l => l.startsWith(name + ':')) || ''

const scenarios = {
  'every feature passes and is merged, in dependency order': async src => {
    const r = await run(src, { features: [feat('a'), feat('b', 'B', ['a'])] }, pass())
    const merges = r.calls.filter(c => c.role === 'merge').map(c => c.name)
    return !r.error && line(r.out, 'a').includes('merged') && line(r.out, 'b').includes('merged') && merges.join() === 'a,b'
  },
  'each attempt runs builder, then a fresh prover, then the verifier': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    return r.calls.map(c => c.role).join() === 'build,prove,verify,merge,record'
  },
  'a verifier that says pass while the gate exited non-zero is refused': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass({ verify: () => ({ gateExit: 1, pass: true, notMet: [], issues: [] }) }))
    return line(r.out, 'a').includes('blocked') && !r.calls.some(c => c.role === 'merge')
  },
  'a refused feature is retried up to its tier ceiling, then blocked': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass({ verify: () => ({ gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] }) }))
    return r.calls.filter(c => c.role === 'build').length === 3 && line(r.out, 'a').includes('blocked')
  },
  'attempt 3 is told to write the invariant before any code': async src => {
    const r = await run(src, { features: [feat('a')] }, pass({ verify: (n, att) => att < 3 ? { gateExit: 1, pass: false, notMet: ['x'], issues: [] } : undefined }))
    const third = r.calls.find(c => c.role === 'build' && c.attempt === 3)
    return !!third && /invariant/.test(third.prompt) && line(r.out, 'a').includes('attempt 3')
  },
  'a dependant of a blocked feature is skipped, never built': async src => {
    const r = await run(src, { features: [feat('a', 'C'), feat('b', 'B', ['a'])] }, pass({ verify: n => n === 'a' ? { gateExit: 1, pass: false, notMet: ['x'], issues: [] } : undefined }))
    return line(r.out, 'b').includes('skipped') && !r.calls.some(c => c.name === 'b')
  },
  'tier A gets an independent reviewer, and its major issue refuses the attempt': async src => {
    const r = await run(src, { features: [feat('a', 'A')] }, pass({ review: (n, att) => att === 1 ? { issues: [{ severity: 'major', where: 'x', problem: 'p', fix: 'f' }] } : undefined }))
    return r.calls.some(c => c.role === 'review') && line(r.out, 'a').includes('attempt 2')
  },
  'tier B and C get no separate reviewer': async src => {
    const r = await run(src, { features: [feat('a', 'B'), feat('b', 'C')] }, pass())
    return !r.calls.some(c => c.role === 'review')
  },
  'efforts follow the role and the tier': async src => {
    const r = await run(src, { features: [feat('a', 'A'), feat('b', 'C')] }, pass())
    const e = (role, name) => (r.calls.find(c => c.role === role && c.name === name) || {}).effort
    return e('build', 'a') === 'xhigh' && e('build', 'b') === 'medium' && e('prove', 'a') === 'medium' && e('merge', 'b') === 'medium'
  },
  // effort.retry: the builder's level after a refused attempt. RETRY is plan-pipeline.py's defaults with that option switched on; every other role keeps its level.
  'after the verifier, the reviewer or the gate refuses an attempt, the next builder runs at effort.retry and nobody else does': async src => {
    const no = { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] }, major = { issues: [{ severity: 'major', where: 'x', problem: 'p', fix: 'f' }] }
    const red = { ready: false, notes: '', blockers: ['the gate is red: tests/test_x.py::test_y'] }
    const first = reply => (n, att) => att === 1 ? reply : undefined
    const runs = await Promise.all([[{}, { verify: first(no) }], [{}, { verify: first({ ...no, pass: true, notMet: [] }) }], [{}, { verify: first({ ...no, pass: true, gateExit: 0 }) }], [{}, { review: first(major) }], [{}, { prove: first(red) }], [{ gateOrder: 'verify-first' }, { prove: first(red) }]]
      .map(([over, behave]) => run(src, { ...over, effort: RETRY, features: [feat('a', 'A')] }, pass(behave))))
    return runs.every(r => !r.error && line(r.out, 'a').includes('attempt 2') && levels(r, 'build', 'a') === 'medium,high' &&
      ['prove', 'verify', 'review', 'merge'].every(role => new Set(r.calls.filter(c => c.role === role).map(c => c.effort)).size === 1 && r.calls.find(c => c.role === role).effort === 'medium'))
  },
  'a refused attempt raises its own feature only, and the raise is by tier when effort.retry is': async src => {
    const r = await run(src, { effort: { ...RETRY, retry: { A: 'xhigh', B: 'high' } }, features: [feat('a', 'A'), feat('b', 'B'), feat('c', 'C'), feat('d', 'B')] },
      pass({ verify: (n, att) => n !== 'd' && att === 1 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined }))
    return levels(r, 'build', 'a') === 'medium,xhigh' && levels(r, 'build', 'b') === 'medium,high' && levels(r, 'build', 'c') === 'medium,medium' && levels(r, 'build', 'd') === 'medium'
  },
  'a builder, a prover or a verifier with no verdict raises nothing, spared or spent': async src => {
    const infra = { ready: false, infrastructure: true, notes: '429', blockers: ['429'], gateExit: 1, pass: false, notMet: ['x'], issues: [{ severity: 'blocker', where: 'x', problem: '429', fix: '' }] }
    const spent = { noVerdict: { perFeature: 0, consecutive: 99 } }
    const cases = ['build', 'prove', 'verify', 'review'].flatMap(role => [{}, spent].flatMap(over => [null, infra].map(reply => [role, over, reply])))
    const seen = await Promise.all(cases.map(async ([role, over, reply]) => {
      let n = 0
      const r = await run(src, { ...over, effort: RETRY, features: [feat('a', 'A')] }, (x, ...rest) => x === role && n++ === 0 ? reply : pass()(x, ...rest))
      return line(r.out, 'a').includes(over === spent ? 'attempt 2' : 'attempt 1') && !levels(r, 'build', 'a').includes('high')
    }))
    return seen.length === 16 && seen.every(Boolean)
  },
  'a builder that did not finish raises nothing, and the raise of an earlier refusal outlives it': async src => {
    const stuck = { ready: false, summary: '', blockers: ['ran out of ideas'] }
    const r = await run(src, { effort: RETRY, features: [feat('a')] }, pass({ build: (n, att) => att === 1 ? stuck : undefined }))
    let killed = 0
    const k = await run(src, { effort: RETRY, features: [feat('a')] }, pass({ verify: (n, att) => att === 1 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined,
      build: (n, att) => att === 2 && killed++ === 0 ? null : att === 2 ? stuck : undefined }))
    return levels(r, 'build', 'a') === 'medium,medium' && line(r.out, 'a').includes('attempt 2') && levels(k, 'build', 'a') === 'medium,high,high,high' && line(k.out, 'a').includes('attempt 3')
  },
  // the shape of plan-pipeline.py's defaults and of the benchmark's fixtures: every role named at medium, triage among them, and no retry
  'an effort that names every role, triage included, and no retry gets no raise after a refused attempt': async src => {
    const tiers = { A: 'medium', B: 'medium', C: 'medium' }
    const effort = { implement: tiers, prove: 'medium', verify: tiers, review: 'medium', merge: 'medium', record: 'low', triage: 'medium' }
    const r = await run(src, { effort, features: [feat('a', 'A'), feat('b', 'B'), feat('c', 'C')] }, pass({ verify: (n, att) => att === 1 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined }))
    return ['a', 'b', 'c'].every(n => line(r.out, n).includes('attempt 2') && levels(r, 'build', n) === 'medium,medium') &&
      r.calls.every(c => c.effort === (c.role === 'record' ? 'low' : 'medium'))
  },
  "effort.retry never lowers the builder, and never replaces a level the pipeline does not know": async src => {
    const no = pass({ verify: (n, att) => att === 1 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined })
    const top = await run(src, { effort: { ...RETRY, implement: 'xhigh' }, features: [feat('a')] }, no)
    const max = await run(src, { effort: { ...RETRY, implement: 'xhigh', retry: 'max' }, features: [feat('a')] }, no)
    const session = await run(src, { effort: { retry: 'high' }, features: [feat('a')] }, no)
    return levels(top, 'build', 'a') === 'xhigh,xhigh' && levels(max, 'build', 'a') === 'xhigh,max' && session.calls.filter(c => c.role === 'build').length === 2 && session.calls.every(c => c.effort === undefined || c.role === 'triage')
  },
  'a relaunched pipeline knows no earlier refusal: its first builder runs at its own level': async src => {
    const r = await run(src, { effort: RETRY, features: [{ ...feat('a'), startAttempt: 2, feedback: [{ severity: 'major', where: 'x', problem: 'p', fix: 'f' }] }] }, pass())
    return line(r.out, 'a').includes('attempt 2') && levels(r, 'build', 'a') === 'medium'
  },
  'triage and its checker run at effort.triage, and at high when the effort does not name it': async src => {
    const at = async effort => {
      let n = 0
      const r = await run(src, { effort, managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
        pass({ barrier: () => (n++ === 0 ? { ok: false, exitCode: 1, failures: ['t'] } : undefined), triage: () => ({ items: [{ test: 't', command: 'pytest x', kind: 'preexisting', evidence: '{}' }] }),
               repair: () => ({ ready: true, fixed: ['t'], blockers: [] }), check: () => ({ ok: true, issues: [] }) }))
      return ['triage', 'repair', 'check'].map(role => (r.calls.find(c => c.role === role) || {}).effort).join()
    }
    return await at({ ...RETRY, triage: 'low' }) === 'low,medium,low' && await at({ implement: 'medium', verify: 'medium' }) === 'high,medium,high'
  },
  'with two lanes, merges never overlap': async src => {
    const r = await run(src, { lanes: 2, features: [feat('a', 'B', [], 1), feat('b', 'B', [], 2), feat('c', 'B', [], 1), feat('d', 'B', [], 2)] }, pass())
    return r.maxMerging === 1 && r.out.every(l => l.includes('merged'))
  },
  'a cycle across lanes is refused instead of waiting forever': async src => {
    const r = await run(src, { lanes: 2, features: [feat('a', 'B', ['b'], 1), feat('b', 'B', ['a'], 2)] }, pass())
    return /cycle/.test(r.error || '')
  },
  'incomplete args are refused before any agent runs': async src => {
    const r = await run(src, { gate: '', features: [feat('a')] }, pass())
    return !!r.error && r.calls.length === 0
  },
  'the verifier reuses the receipt and is told not to re-run the full gate': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    const v = r.calls.find(c => c.role === 'verify')
    return !!v && /GATES BY RECEIPT/.test(v.prompt) && /do NOT re-run the full gate/.test(v.prompt)
  },
  'nobody is sent to open a roadmap file whole': async src => {
    const r = await run(src, { features: [feat('a', 'A')] }, pass())
    return r.calls.filter(c => c.role !== 'record').every(c => c.role === 'merge' || c.role === 'barrier' || /feature-brief\.py a /.test(c.prompt))
  },
  // 3.31.0, from the first real run: the harness relays the launch request to every agent as the
  // user's voice, and provers obeyed it instead of proving.
  'every role is told the launch request is not its task': async src => {
    const r = await run(src, { barrierGate: 'make all', features: [feat('a', 'A')] }, pass())
    const roles = new Set(r.calls.map(c => c.role))
    return ['build', 'prove', 'verify', 'review', 'merge', 'barrier', 'record'].every(x => roles.has(x)) &&
      r.calls.every(c => /LAUNCH REQUEST/.test(c.prompt) && /never run plan-pipeline\.py/.test(c.prompt))
  },
  // ...and a gate longer than one command's 10 minutes was never waited for.
  'every gate run is detached and waited for, never answered early': async src => {
    const r = await run(src, { barrierGate: 'make all', waitChunk: 60, features: [feat('a')] }, pass())
    const waits = c => /DETACHED/.test(c.prompt) && /timeout 60 tail --pid=/.test(c.prompt) && /NEVER reply while \$D\/exit does not exist/.test(c.prompt)
    return ['prove', 'merge', 'barrier', 'verify'].every(role => r.calls.filter(c => c.role === role).every(waits)) &&
      r.calls.some(c => c.role === 'barrier')
  },
  // 3.43.0: the merge may take the receipt for the gate, when it proves the exact tree.
  'by default the merger runs the gate and is told nothing about a receipt': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    return !/gate receipt may stand in/.test(r.calls.find(c => c.role === 'merge').prompt)
  },
  'with mergeGate receipt (and a barrier) the merger is told when the receipt stands in, and the prover writes the receipt through the runner': async src => {
    const r = await run(src, { mergeGate: 'receipt', barrierGate: 'make all', waitChunk: 60, features: [feat('a')] }, pass())
    const m = r.calls.find(c => c.role === 'merge').prompt, p = r.calls.find(c => c.role === 'prove').prompt
    return /gate receipt may stand in/.test(m) && /DETACHED/.test(m) && /gate-run\.py --root \/p --receipt a/.test(p)
  },
  'without a barrierGate the receipt never stands in, whatever mergeGate says': async src => {
    const r = await run(src, { mergeGate: 'receipt', features: [feat('a')] }, pass())
    return !/gate receipt may stand in/.test(r.calls.find(c => c.role === 'merge').prompt)
  },
  'a merge that skipped the gate says so in the account': async src => {
    const r = await run(src, { mergeGate: 'receipt', barrierGate: 'make all', features: [feat('a')] }, pass({ merge: () => ({ ok: true, before: 'b0', commit: 'c', notes: 'gate skipped: receipt' }) }))
    return line(r.out, 'a').includes('[gate skipped: receipt]')
  },
  // 3.41.0: a model per role.
  'models name a model per role, and a role they do not name uses the one model': async src => {
    const r = await run(src, { model: 'opus', models: { build: 'haiku', verify: 'sonnet', merge: 'sonnet' }, barrierGate: 'make all', features: [feat('a', 'A')] }, pass())
    const m = role => r.calls.filter(c => c.role === role).map(c => c.model).join()
    return m('build') === 'haiku' && m('verify') === 'sonnet' && m('merge') === 'sonnet' && m('review') === 'opus' &&
      m('prove') === 'opus' && m('barrier') === 'opus' && m('record') === 'opus'
  },
  'the triage roles take the model of the role they play': async src => {
    let n = 0
    const r = await run(src, { managerMode: true, autonomy: 'unblock', models: { triage: 'T', build: 'B', verify: 'V', merge: 'M', barrier: 'R' }, barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
      pass({ barrier: () => (n++ === 0 ? { ok: false, exitCode: 1, failures: ['tests/test_x.py::test_y'] } : undefined),
             triage: () => ({ items: [{ test: 'tests/test_x.py::test_y', command: 'pytest x', kind: 'preexisting', evidence: '{}' }] }),
             repair: () => ({ ready: true, fixed: ['t'], blockers: [] }), check: () => ({ ok: true, issues: [] }) }))
    const m = role => [...new Set(r.calls.filter(c => c.role === role).map(c => c.model))].join()
    return m('triage') === 'T' && m('repair') === 'B' && m('check') === 'V' && m('barrier') === 'R'
  },
  'with no models the session model is inherited by every role': async src => {
    const r = await run(src, { features: [feat('a', 'A')] }, pass())
    return r.calls.every(c => c.model === undefined)
  },
  // a "model": "session" config: plan-pipeline.py prints a null model and no models, so the word never reaches agent() as a model id
  'a model chosen as session reaches no agent as a model id': async src => {
    const r = await run(src, { model: null, barrierGate: 'make all', features: [feat('a', 'A')] }, pass())
    return !r.error && r.calls.length > 0 && r.calls.every(c => c.model === undefined)
  },
  // 3.39.0: the verifier's policy and its scoped rounds.
  'with no verifier policy the verifier is told nothing about mutants': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    return !/SENSOR POLICY/.test(r.calls.find(c => c.role === 'verify').prompt)
  },
  'a verifier policy caps the mutants by tier and sets what a survivor is': async src => {
    const r = await run(src, { verifier: { sensor: { A: 5, B: 3, C: 1 }, survivor: 'minor' }, features: [feat('a', 'A'), feat('b', 'C')] }, pass())
    const va = r.calls.find(c => c.role === 'verify' && c.name === 'a').prompt, vb = r.calls.find(c => c.role === 'verify' && c.name === 'b').prompt
    return /at most 5 mutants/.test(va) && /at most 1 mutant for/.test(vb) && /surviving mutant is a minor issue/.test(va)
  },
  'whether a round is a later one depends on a report, not on the attempt number': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass({ build: (n, att) => att < 2 ? { ready: false, summary: '', blockers: ['x'] } : undefined, verify: (n, att) => att < 3 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined }))
    const v = n => (r.calls.find(c => c.role === 'verify' && c.attempt === n) || {}).prompt || ''
    // attempt 2 is the first verification there has ever been: it must be told to look, not told it was refused
    return /Step 1: run git log/.test(v(2)) && /If it prints NOTHING, this is a FIRST verification/.test(v(2)) && !/already refused/.test(v(2)) && /ROUND 3\./.test(v(3)) && /SCOPED to/.test(v(3))
  },
  // #9: a later round whose report has no Faults row has nothing to carry forward; a faults-missing refusal is the verifier's own to answer
  'a later round whose report has no Faults row runs the mutation step in full': async src => {
    const r = await run(src, { features: [feat('a', 'B')] }, pass({ verify: (n, att) => att < 2 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined }))
    const v2 = (r.calls.find(c => c.role === 'verify' && c.attempt === 2) || {}).prompt || ''
    return /ROUND 2\./.test(v2) && v2.includes('Never new mutants on code and tests that did not change — except when that report has no ## Faults row: there is nothing to carry forward, so run the mutation step of verifier.md in full.')
  },
  'the verifier corrects a faults-missing refusal itself before it replies': async src => {
    const r = await run(src, { features: [feat('a', 'A')] }, pass())
    const v = (r.calls.find(c => c.role === 'verify') || {}).prompt || ''
    return v.includes('A refusal about the form of your report, faults-missing among them (run the mutation step now and write the rows it gave), you correct in this same session and run the gate again before you reply, as verifier.md V8 says; it is never the builder\'s.')
  },
  'rounds full turns the scoping off': async src => {
    const r = await run(src, { verifier: { rounds: 'full' }, features: [feat('a', 'C')] }, pass({ verify: (n, att) => att < 2 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined }))
    return r.calls.filter(c => c.role === 'verify').every(c => !/ROUND \d/.test(c.prompt))
  },
  'a builder on a branch an earlier run refused is told to read that report or note first': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    return /an earlier run refused this feature: read that report or note first/.test(r.calls.find(c => c.role === 'build').prompt)
  },
  // 3.38.0: verify-first spends the full gate only on a feature the verifier passed.
  'verify-first runs builder, verifier, then the prover, then the merge': async src => {
    const r = await run(src, { gateOrder: 'verify-first', features: [feat('a')] }, pass())
    return r.calls.map(c => c.role).join() === 'build,verify,prove,merge,record'
  },
  'verify-first never runs the gate for a feature the verifier refuses': async src => {
    const r = await run(src, { gateOrder: 'verify-first', features: [feat('a', 'C')] }, pass({ verify: () => ({ gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] }) }))
    return r.calls.filter(c => c.role === 'build').length === 3 && !r.calls.some(c => c.role === 'prove') && line(r.out, 'a').includes('blocked')
  },
  'verify-first: a gate that refuses a passed feature costs an attempt and is said in the account': async src => {
    const r = await run(src, { gateOrder: 'verify-first', features: [feat('a', 'C')] }, pass({ prove: () => ({ ready: false, notes: '', blockers: ['tests/test_x.py::test_y red'] }) }))
    const b3 = r.calls.find(c => c.role === 'build' && c.attempt === 2)
    return r.calls.filter(c => c.role === 'build').length === 3 && !r.calls.some(c => c.role === 'merge') &&
      !!b3 && /test_y red/.test(b3.prompt) && /PASS report that the gate refused/.test(line(r.out, 'a'))
  },
  'verify-first: the verifier is told not to run the full gate and finds no receipt': async src => {
    const r = await run(src, { gateOrder: 'verify-first', features: [feat('a')] }, pass())
    const v = r.calls.find(c => c.role === 'verify'), p = r.calls.find(c => c.role === 'prove')
    return !!v && /RUNS AFTER YOU/.test(v.prompt) && !/GATES BY RECEIPT/.test(v.prompt) && !!p && /an independent verifier has passed it/.test(p.prompt)
  },
  'by default the prover still comes first and the verifier reuses its receipt': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    const v = r.calls.find(c => c.role === 'verify')
    return /GATES BY RECEIPT/.test(v.prompt) && !/RUNS AFTER YOU/.test(v.prompt) && !r.calls.find(c => c.role === 'prove').prompt.includes('has passed it')
  },
  // 3.37.0: three builders ended with a job running ("waiting for the monitor"), which spends the attempt.
  'a builder is told to wait for what it starts, never to watch it and reply': async src => {
    const r = await run(src, { waitChunk: 60, features: [feat('a')] }, pass())
    const b = r.calls.find(c => c.role === 'build')
    return !!b && /LONG COMMANDS/.test(b.prompt) && /never load or arm Monitor/.test(b.prompt) &&
      /never reply ready=false because something is still running/.test(b.prompt) && /timeout 60 tail --pid=/.test(b.prompt) &&
      /timeout parameter of 80000 milliseconds/.test(b.prompt)
  },
  'with a barrierGate, the barrier runs once, after the last merge, on its own command': async src => {
    const r = await run(src, { barrierGate: 'make all', features: [feat('a'), feat('b', 'B', ['a'])] }, pass())
    const roles = r.calls.map(c => c.role)
    const b = r.calls.filter(c => c.role === 'barrier')
    return b.length === 1 && roles.lastIndexOf('merge') < roles.indexOf('barrier') && /make all/.test(b[0].prompt) &&
      (r.out || []).some(l => l.startsWith('barrier: green after a, b'))
  },
  'barrierEvery N runs it after every N merges, and once more for the rest': async src => {
    const r = await run(src, { barrierGate: 'make all', barrierEvery: 2, features: [feat('a'), feat('b'), feat('c')] }, pass())
    return r.calls.filter(c => c.role === 'barrier').length === 2
  },
  'a red barrier holds every later feature: nothing more is built or merged': async src => {
    const r = await run(src, { barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b', 'B', ['a']), feat('c', 'B', ['b'])] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['tests/test_x.py::test_y'] }) }))
    return line(r.out, 'b').includes('held') && !r.calls.some(c => c.name === 'b') && line(r.out, 'c').includes('skipped') &&
      (r.out || []).some(l => l.startsWith('barrier: red') && l.includes('test_y'))
  },
  'the record is written on the main branch and committed there': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    const rec = r.calls.find(c => c.role === 'record')
    return !!rec && /git checkout main/.test(rec.prompt) && /commit exactly docs\/ROADMAP\.md and docs\/roadmap-history\.md on main/.test(rec.prompt)
  },
  'the record agent writes the account byte for byte and checks it is JSON before status-block.py': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    const rec = r.calls.find(c => c.role === 'record')
    const p = rec ? rec.prompt : ''
    return /BYTE FOR BYTE: it is JSON, so copy it unchanged, with no reformatting and no summary\./.test(p) &&
      p.includes('python3 -c "import json,sys; json.load(open(sys.argv[1]))" <that file>; if that fails, write the block again.') &&
      p.indexOf('json.load(open(sys.argv[1]))') < p.indexOf('/scripts/status-block.py') && p.includes('"name": "a"')
  },
  'outside manager mode no test may be edited, and nobody is told otherwise': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass())
    const b = r.calls.find(c => c.role === 'build'), v = r.calls.find(c => c.role === 'verify')
    return /never edit, weaken, skip, delete/.test(b.prompt) && !/REVOKED/.test(b.prompt) && !/REVOKED/.test(v.prompt)
  },
  'in manager mode a revoked assertion may be corrected, and the verifier checks every test change': async src => {
    const r = await run(src, { managerMode: true, features: [feat('a', 'C')] }, pass())
    const b = r.calls.find(c => c.role === 'build'), v = r.calls.find(c => c.role === 'verify')
    return /REVOKED-TEST <file>:<test name>/.test(b.prompt) && /fix the code, not the test/.test(b.prompt) && /same strength/.test(b.prompt) && !/never edit, weaken/.test(b.prompt) &&
      /REVOKED TESTS \(manager mode\)/.test(v.prompt) && /is a blocker issue/.test(v.prompt) &&
      /states a behaviour the OLD assertion contradicts/.test(v.prompt)
  },
  // 3.51.0 — test-edit-guard.py: the mechanical half of the REVOKED-TEST check.
  'in manager mode the builder runs the existing-test guard last and the verifier first': async src => {
    const r = await run(src, { managerMode: true, features: [feat('a', 'C')] }, pass())
    const b = r.calls.find(c => c.role === 'build').prompt, v = r.calls.find(c => c.role === 'verify').prompt
    const cmd = /test-edit-guard\.py --root \/p --main main --branch feat\/a/
    return cmd.test(b) && cmd.test(v) && b.indexOf('test-edit-guard.py') > b.indexOf('DEFERRED SCOPE') && b.indexOf('test-edit-guard.py') < b.indexOf('Reply ready=true') &&
      v.indexOf('test-edit-guard.py') < v.indexOf('List every change')
  },
  'outside manager mode nobody is told about the existing-test guard': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass())
    return r.calls.filter(c => c.role === 'build' || c.role === 'verify').every(c => !/test-edit-guard/.test(c.prompt))
  },
  'with several lanes the guard looks at the feature\'s own worktree, not the project root': async src => {
    const r = await run(src, { managerMode: true, lanes: 2, features: [feat('a', 'C')] }, pass())
    const b = r.calls.find(c => c.role === 'build').prompt, v = r.calls.find(c => c.role === 'verify').prompt
    return /test-edit-guard\.py --root \/p\.wt\/lane1\/a --main main/.test(b) && /test-edit-guard\.py --root \/p\.wt\/lane1\/a --main main/.test(v)
  },
  // 3.51.0 — a corrected test is run, not only read; a builder may break its own code first (opt in, capped).
  'with no selfMutate nobody is asked to break their own code': async src => {
    const r = await run(src, { features: [feat('a', 'A'), feat('b', 'C')] }, pass())
    return r.calls.filter(c => c.role === 'build').every(c => !/SELF-MUTATION/.test(c.prompt))
  },
  'selfMutate caps the mutants by tier, and a tier it does not name breaks nothing': async src => {
    const r = await run(src, { selfMutate: { A: 5, B: 1 }, features: [feat('a', 'A'), feat('b', 'B'), feat('c', 'C')] }, pass())
    const p = n => r.calls.find(c => c.role === 'build' && c.name === n).prompt
    return /SELF-MUTATION \(at most 5 mutants;/.test(p('a')) && /SELF-MUTATION \(at most 1 mutant;/.test(p('b')) && !/SELF-MUTATION/.test(p('c'))
  },
  'a later attempt breaks only the lines its fix changed': async src => {
    const r = await run(src, { selfMutate: { C: 3 }, features: [feat('a', 'C')] }, pass({ verify: (n, att) => att < 2 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined }))
    const b1 = r.calls.find(c => c.role === 'build' && c.attempt === 1).prompt, b2 = r.calls.find(c => c.role === 'build' && c.attempt === 2).prompt
    return !/break the lines your fix changed/.test(b1) && /break the lines your fix changed and the code covered by any test your fix added/.test(b2)
  },
  'selfMutate: the sentence says "criterion", names no profile, and a survivor graded minor leaves the builder nothing to find': async src => {
    const on = await run(src, { selfMutate: { B: 3 }, features: [feat('a', 'B')] }, pass())
    const minor = await run(src, { selfMutate: { B: 3 }, verifier: { survivor: 'minor' }, features: [feat('a', 'B')] }, pass())
    const b = on.calls.find(c => c.role === 'build').prompt
    return /every test that carries a criterion/.test(b) && !/Profile:/.test(b) && !/every test that carries a check/.test(b) &&
      !/SELF-MUTATION/.test(minor.calls.find(c => c.role === 'build').prompt)
  },
  'the scratch of selfMutate and of the corrected-test proof is outside the project tree': async src => {
    const r = await run(src, { managerMode: true, selfMutate: { B: 3 }, features: [feat('a', 'B')] }, pass())
    const b = r.calls.find(c => c.role === 'build').prompt, v = r.calls.find(c => c.role === 'verify').prompt
    return /git worktree add \/p\.wt\/mutants\/a HEAD/.test(b) && /git worktree add \/p\.wt\/proof\/a HEAD/.test(b) && /git worktree add \/p\.wt\/proof\/a HEAD/.test(v)
  },
  'in manager mode the builder proves each corrected test against the old behaviour, before the guard, and the verifier runs it again': async src => {
    const r = await run(src, { managerMode: true, selfMutate: { B: 3 }, features: [feat('a', 'B')] }, pass())
    const b = r.calls.find(c => c.role === 'build').prompt, v = r.calls.find(c => c.role === 'verify').prompt
    const at = t => b.indexOf(t)
    return at('SELF-MUTATION') > 0 && at('SELF-MUTATION') < at('CORRECTED-TEST PROOF (') && at('CORRECTED-TEST PROOF (') < at('DEFERRED SCOPE') && at('DEFERRED SCOPE') < at('EXISTING-TEST GUARD') &&
      /Then \(4\) run the corrected tests yourself/.test(v) && v.indexOf('(3) that it was decided') < v.indexOf('Then (4)')
  },
  'outside manager mode there is no corrected-test proof to make or to check': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass())
    return r.calls.filter(c => c.role === 'build' || c.role === 'verify').every(c => !/CORRECTED-TEST PROOF|run the corrected tests yourself/.test(c.prompt))
  },
  // R2's review of 3.51.0: a main branch that is not called main, a branch name that is a prefix of another, a second attempt, and the scratch commands' shape.
  'a main branch that is not called main is the one every guard, proof and check names': async src => {
    const r = await run(src, { managerMode: true, mainBranch: 'master', selfMutate: { B: 3 }, features: [feat('a', 'B')] }, pass())
    const b = r.calls.find(c => c.role === 'build').prompt, v = r.calls.find(c => c.role === 'verify').prompt
    return /test-edit-guard\.py --root \/p --main master --branch feat\/a /.test(b) && /test-edit-guard\.py --root \/p --main master --branch feat\/a /.test(v) &&
      /master's version of each production file/.test(b) && /master's version of each production file/.test(v) && !/--main main\b/.test(b + v)
  },
  'the guard and the proof are asked again on a later attempt, and the verifier checks them in every round': async src => {
    const r = await run(src, { managerMode: true, features: [feat('a', 'C')] }, pass({ verify: (n, att) => att < 2 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined }))
    const b2 = r.calls.find(c => c.role === 'build' && c.attempt === 2).prompt, v2 = r.calls.find(c => c.role === 'verify' && c.attempt === 2).prompt
    return /EXISTING-TEST GUARD/.test(b2) && /CORRECTED-TEST PROOF/.test(b2) && /Then \(4\) run the corrected tests yourself/.test(v2) && /test-edit-guard\.py/.test(v2)
  },
  'every command of a scratch experiment names the scratch, and the scratch is removed before it is made and after': async src => {
    const r = await run(src, { managerMode: true, selfMutate: { B: 3 }, features: [feat('a', 'B')] }, pass())
    const b = r.calls.find(c => c.role === 'build').prompt, v = r.calls.find(c => c.role === 'verify').prompt
    const rule = /git worktree remove --force \/p\.wt\/(proof|mutants)\/a 2>\/dev\/null; git worktree prune; git worktree add \/p\.wt\/\1\/a HEAD/
    return rule.test(b) && rule.test(v) && (b.match(/git -C \/p\.wt\/proof\/a checkout main -- <the file>/g) || []).length === 1 && /git -C \/p\.wt\/proof\/a rm -f <the file>/.test(v) &&
      /Remove the scratch when you are done: git worktree remove --force \/p\.wt\/proof\/a\./.test(b)
  },
  // 3.35.0 — level unblock: a red barrier is triaged by script, repaired, checked, merged, re-run.
  'at level decide a red barrier is never triaged': async src => {
    const r = await run(src, { managerMode: true, barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }) }))
    return !r.calls.some(c => ['triage', 'repair', 'check'].includes(c.role)) && line(r.out, 'b').includes('held')
  },
  'outside manager mode a red barrier is never triaged, whatever the config says': async src => {
    const r = await run(src, { autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }) }))
    return !r.calls.some(c => c.role === 'triage') && line(r.out, 'b').includes('held')
  },
  'at level unblock a red barrier is triaged, repaired, checked, merged and run again — and the run goes on': async src => {
    let n = 0
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
      pass({ barrier: () => (n++ === 0 ? { ok: false, exitCode: 1, failures: ['tests/test_x.py::test_y'] } : undefined),
             triage: () => ({ items: [{ test: 'tests/test_x.py::test_y', command: 'pytest x', kind: 'preexisting', evidence: '{}' }] }),
             repair: () => ({ ready: true, fixed: ['t: cause, change, 10/10'], blockers: [] }), check: () => ({ ok: true, issues: [] }) }))
    const seq = r.calls.map(c => c.role).join()
    return seq.includes('barrier,triage,repair,check,merge,barrier') && line(r.out, 'b').includes('merged') &&
      (r.out || []).some(l => l.startsWith('triage: repaired (cycle 1) — preexisting: tests/test_x.py::test_y'))
  },
  'triage runs the probe from the main branch before the first merge, over every merged range': async src => {
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', features: [feat('a'), feat('b')] },
      pass({ merge: n => ({ ok: true, before: 'before-' + n, commit: 'after-' + n, notes: '' }), barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }),
             triage: () => ({ items: [] }) }))
    const t = r.calls.find(c => c.role === 'triage')
    return !!t && /triage-probe\.py/.test(t.prompt) && /--base before-a /.test(t.prompt) &&
      /--merged a:before-a:after-a/.test(t.prompt) && /--merged b:before-b:after-b/.test(t.prompt)
  },
  'a failure the probe cannot reproduce stops the run as level decide would': async src => {
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }),
             triage: () => ({ items: [{ test: 't', command: 'c', kind: 'not-reproduced', evidence: '{}' }] }) }))
    return !r.calls.some(c => c.role === 'repair') && line(r.out, 'b').includes('held') &&
      (r.out || []).some(l => /triage: stopped \(cycle 1\) — a failure did not reproduce/.test(l))
  },
  'an intermittent failure stops the run as one the probe cannot reproduce does': async src => {
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }),
             triage: () => ({ items: [{ test: 't', command: 'c', kind: 'intermittent', evidence: '{}' }] }) }))
    return !r.calls.some(c => c.role === 'repair') && line(r.out, 'b').includes('held') &&
      (r.out || []).some(l => /triage: stopped \(cycle 1\) — a failure is intermittent/.test(l))
  },
  'a repair the checker refuses never merges': async src => {
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }),
             triage: () => ({ items: [{ test: 't', command: 'c', kind: 'regression', feature: 'a', evidence: '{}' }] }),
             repair: () => ({ ready: true, fixed: ['x'], blockers: [] }),
             check: () => ({ ok: false, issues: [{ severity: 'blocker', where: 't:1', problem: 'assertion loosened', fix: 'restore it' }] }) }))
    return !r.calls.some(c => c.role === 'merge' && c.name === 'triage-1') && line(r.out, 'b').includes('held')
  },
  'at most two triage cycles, then the run stops': async src => {
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }),
             triage: () => ({ items: [{ test: 't', command: 'c', kind: 'preexisting', evidence: '{}' }] }),
             repair: () => ({ ready: true, fixed: ['x'], blockers: [] }), check: () => ({ ok: true, issues: [] }) }))
    return r.calls.filter(c => c.role === 'triage').length === 2 && line(r.out, 'b').includes('held')
  },
  'the repairer may never loosen a test, and the checker refuses one that does': async src => {
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }),
             triage: () => ({ items: [{ test: 't', command: 'c', kind: 'preexisting', evidence: '{}' }] }),
             repair: () => ({ ready: true, fixed: ['x'], blockers: [] }), check: () => ({ ok: true, issues: [] }) }))
    const rp = r.calls.find(c => c.role === 'repair'), ck = r.calls.find(c => c.role === 'check')
    return /Never raise a timeout, never loosen, narrow or delete an assertion/.test(rp.prompt) && /Do not edit the test/.test(rp.prompt) &&
      /Refuse \(ok=false\) any change that raises a timeout, loosens, narrows or deletes an assertion/.test(ck.prompt) && /10 times in a row/.test(ck.prompt)
  },
  // 3.36.0, from a real run (Sales-ai): a feature unfinished in one run keeps its worktree, and the next
  // run's lane for it is another one; its builder used the old tree, its merger looked in the new lane.
  'a feature that already has a worktree is built, proved, verified and merged there, whatever its lane': async src => {
    const r = await run(src, { lanes: 2, worktreeRoot: '/p.wt', features: [{ ...feat('a', 'B', [], 1), worktree: '/p.wt/lane2/a' }, feat('b', 'B', [], 1)] }, pass())
    const of = (role, n) => r.calls.filter(c => c.role === role && c.name === n)
    return ['build', 'prove', 'verify', 'merge'].every(role => of(role, 'a').length && of(role, 'a').every(c => c.prompt.includes('/p.wt/lane2/a') && !c.prompt.includes('/p.wt/lane1/a'))) &&
      of('merge', 'b').every(c => c.prompt.includes('/p.wt/lane1/b'))
  },
  // 3.36.0: a barrier a run never finished is owed by the next one, before any feature.
  'a barrier owed by an earlier run runs first, from the commit proved last, and again records itself when green': async src => {
    const r = await run(src, { barrierGate: 'make all', barrierPending: { base: 'base0', head: 'head0' }, features: [feat('a')] }, pass())
    const roles = r.calls.map(c => c.role).join()
    const b = r.calls.find(c => c.role === 'barrier')
    return roles.startsWith('barrier,build') && /earlier run/.test(b.prompt) && /record-barrier\.py --root \/p --sha <that commit>/.test(b.prompt) && !/--barrier-green/.test(b.prompt) && /status --porcelain/.test(b.prompt) && b.prompt.includes('echo "GIT-FAILED exit $rc"') &&
      (r.out || []).some(l => l.startsWith('barrier: green after earlier-run'))
  },
  'every barrier is told to record the commit it ran on, only when it exits 0': async src => {
    const r = await run(src, { barrierGate: 'make all', features: [feat('a')] }, pass())
    const b = r.calls.find(c => c.role === 'barrier')
    return /git -C \/p rev-parse main/.test(b.prompt) && /record-barrier\.py --root \/p --sha <that commit>/.test(b.prompt) && /only if the barrier exited 0/.test(b.prompt)
  },
  'a red barrier owed by an earlier run holds every feature': async src => {
    const r = await run(src, { barrierGate: 'make all', barrierPending: { base: 'base0', head: 'head0' }, features: [feat('a'), feat('b', 'B', ['a'])] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }) }))
    return !r.calls.some(c => c.role === 'build') && line(r.out, 'a').includes('held') && line(r.out, 'b').includes('skipped')
  },
  'with nothing to build, an owed barrier still runs': async src => {
    const r = await run(src, { barrierGate: 'make all', barrierPending: { base: 'base0', head: 'head0' }, features: [] }, pass())
    return r.calls.map(c => c.role).join() === 'barrier,record'
  },
  'a barrier owed by an earlier run is triaged from the commit proved last': async src => {
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierPending: { base: 'base0', head: 'head0' }, features: [] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }), triage: () => ({ items: [] }) }))
    const t = r.calls.find(c => c.role === 'triage')
    return !!t && /--base base0 /.test(t.prompt) && /--merged earlier-run:base0:head0/.test(t.prompt)
  },
  'no barrier is owed unless the args say so': async src => {
    const r = await run(src, { barrierGate: 'make all', features: [feat('a')] }, pass())
    return r.calls.filter(c => c.role === 'barrier').length === 1 && r.calls.map(c => c.role).join().startsWith('build')
  },
  // 3.36.0, from a real run: the repair added comment lines, the test moved from :157 to :161, and the
  // checker's command, a file:line selector, found no test; ten of ten "failures" refused a correct repair.
  'triage commands select a test by name, never by file:line': async src => {
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }), triage: () => ({ items: [] }) }))
    const t = r.calls.find(c => c.role === 'triage')
    return /NAME or id/.test(t.prompt) && /never a file:line/.test(t.prompt) && /--grep/.test(t.prompt) && /-t /.test(t.prompt) && /::/.test(t.prompt)
  },
  'a checker whose command finds no test derives one from the name, and never reads "no tests" as a bad repair': async src => {
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t'] }),
             triage: () => ({ items: [{ test: 't', command: 'c', kind: 'preexisting', evidence: '{}' }] }),
             repair: () => ({ ready: true, fixed: ['x'], blockers: [] }), check: () => ({ ok: true, issues: [] }) }))
    const ck = r.calls.find(c => c.role === 'check'), rp = r.calls.find(c => c.role === 'repair')
    return /No tests found/.test(ck.prompt) && /never evidence/.test(ck.prompt) && /from its NAME/.test(ck.prompt) && /selects exactly that test/.test(ck.prompt) &&
      /never a file:line/.test(rp.prompt) && /keeps the test's name/.test(rp.prompt) &&
      /list or collect-only mode/.test(ck.prompt) && /rename or a move counts as a deletion/.test(ck.prompt) && /reply ok=false with a major issue/.test(ck.prompt)
  },
  'a model set in the config reaches every agent': async src => {
    const r = await run(src, { model: 'sonnet', barrierGate: 'x', features: [feat('a', 'A')] }, pass())
    const none = await run(src, { features: [feat('a')] }, pass())
    return r.calls.every(c => c.model === 'sonnet') && none.calls.every(c => c.model === undefined)
  },
}

// Deliberately broken copies: each must make at least one scenario fail.
const mutants = {
  'gate exit ignored': ['ver.pass && ver.gateExit === 0 &&', 'ver.pass &&'],
  'effort.retry never used': ['up = refused ? effortFor', 'up = false ? effortFor'],
  'effort.retry used on the first attempt': ['up = refused ? effortFor', 'up = true ? effortFor'],
  'effort.retry lowers the builder': ["EFFORT_RANK.includes(own) && EFFORT_RANK.indexOf(up) > EFFORT_RANK.indexOf(own) ? up : own", 'EFFORT_RANK.includes(own) && up ? up : own'],
  'effort.retry replaces a level it does not know': ['EFFORT_RANK.includes(own) && EFFORT_RANK.indexOf(up)', 'EFFORT_RANK.indexOf(up)'],
  'effort.retry decided by the attempt number': ['effort: builderEffort(f, refused)', 'effort: builderEffort(f, attempt > 1)'],
  'effort.retry raised by an earlier run\'s feedback': ['effort: builderEffort(f, refused)', 'effort: builderEffort(f, refused || !!f.feedback)'],
  'a prover with no verdict raises the builder': ['if (!proveNV) refused = true', 'refused = true'],
  'a red gate raises nothing': ['if (!proveNV) refused = true', ''],
  'a verifier with no verdict raises the builder': ['if ((ver && !verPass) ||', 'if (!verPass ||'],
  'a verifier refusal raises nothing': ['if ((ver && !verPass) || (rev', 'if ((rev'],
  'a verifier that says pass over a red gate or an unmet criterion raises nothing': ['(ver && !verPass)', '(ver && !ver.pass)'],
  'effort.retry does not know max': ["'high', 'xhigh', 'max']\nconst builderEffort", "'high', 'xhigh']\nconst builderEffort"],
  'a reviewer refusal raises nothing': ['(ver && !verPass) || (rev && serious(rev.issues).length)) refused', '(ver && !verPass)) refused'],
  'a builder that did not finish raises the next one': ["    if (!built || !built.ready) {\n", "    if (!built || !built.ready) {\n      refused = true\n"],
  'the raise is forgotten by the next builder that did not finish': ["    if (!built || !built.ready) {\n", "    if (!built || !built.ready) {\n      refused = false\n"],
  'the verifier is raised with the builder': ["schema: VERIFY_SCHEMA, effort: effortFor('verify', f)", "schema: VERIFY_SCHEMA, effort: refused ? effortFor('retry', f) : effortFor('verify', f)"],
  'the prover is raised with the builder': ["effort: effortFor('prove', f)", "effort: refused ? effortFor('retry', f) : effortFor('prove', f)"],
  'the reviewer is raised with the builder': ["schema: REVIEW_SCHEMA, effort: effortFor('review', f)", "schema: REVIEW_SCHEMA, effort: refused ? effortFor('retry', f) : effortFor('review', f)"],
  'the merger is raised with the builder': ["effort: effortFor('merge', f)", "effort: refused ? effortFor('retry', f) : effortFor('merge', f)"],
  'effort.triage ignored': ["const TRIAGE_EFFORT = EFFORT.triage || 'high'", "const TRIAGE_EFFORT = 'high'"],
  'an effort that leaves triage out loses its level': ["const TRIAGE_EFFORT = EFFORT.triage || 'high'", "const TRIAGE_EFFORT = EFFORT.triage || 'medium'"],
  'a retry level is assumed when the effort names none': ["effortFor('retry', f) : undefined", "(effortFor('retry', f) || 'high') : undefined"],
  'no merge lock': ['const m = await withMergeLock(doMerge)', 'const m = await doMerge()'],
  'reviewer ignored': ["(tier !== 'A' || (rev && serious(rev.issues).length === 0))", 'true'],
  'dependants not skipped': ['if (bad) {', 'if (false) {'],
  'red barrier ignored': ['if (!green) barrierRed = merged', 'if (false) barrierRed = merged'],
  'launch request not scoped': ['under ## Assumptions), never ask.\n${LAUNCHED}', 'under ## Assumptions), never ask.'],
  'gate not waited for': ['wait with: timeout ${CHUNK} tail --pid=<that PID>', 'wait with: timeout ${CHUNK} cat <that PID>'],
  'receipt merge ignored': ["const BY_RECEIPT = A.mergeGate === 'receipt'", 'const BY_RECEIPT = false'],
  'receipt without a barrier still stands in': ["A.mergeGate === 'receipt' && !!A.barrierGate", "A.mergeGate === 'receipt'"],
  'a skipped gate is not shown': ["${o.gateSkipped ? ' [gate skipped: receipt]' : ''}", ''],
  'models ignored': ["const modelFor = role => (A.models && A.models[role]) ? { model: A.models[role] } : MODEL", 'const modelFor = role => MODEL'],
  'the repairer not given the builder model': ["label: `repair:${cycle}`, schema: REPAIR_SCHEMA, effort: effortFor('implement', { tier: 'A' }), ...modelFor('build')", "label: `repair:${cycle}`, schema: REPAIR_SCHEMA, effort: effortFor('implement', { tier: 'A' }), ...MODEL"],
  'scoped round adds mutants on the code a new test exercises again': ["every one on a surface the diff touched or created. New mutants, a fault found by reading included, go only on the lines the fix CHANGED (the git diff of the round's commits), never on code that a new test merely exercises, except one careless-edit mutant (V5 item 2) per test the fix added or changed, on a code line its Criteria row cites (cite it in Evidence first if the row cites none), so a new assertion has failed once.", 'every one on a surface the diff touched or created, and add new mutants only on such a surface — the code it changed, and the code that a test or assertion it added or changed exercises (a new assertion has never been made to fail once, and a fix that only adds a test changes no code).'],
  'scoped round never makes a new assertion fail': [', except one careless-edit mutant (V5 item 2) per test the fix added or changed, on a code line its Criteria row cites (cite it in Evidence first if the row cites none), so a new assertion has failed once.', '.'],
  'scoped round keeps no faults when the report has none': [' — except when that report has no ## Faults row: there is nothing to carry forward, so run the mutation step of verifier.md in full.', '.'],
  'rounds full ignored': ["VP.rounds === 'full' ? '' : `ROUND", "false ? '' : `ROUND"],
  'verifier policy dropped': ['${ROUND(f, attempt)}${SENSOR_POLICY(f)}', '${ROUND(f, attempt)}'],
  'a round is decided by the attempt counter again': ['`ROUND ${attempt}. Step 1: run git log', '`ROUND ${attempt}. a verifier already refused this feature; run git log'],
  'builder not sent to an earlier refusal': ['an earlier run refused this feature: read that report or note first', 'the feature is new'],
  'verify-first ignored': ["const VERIFY_FIRST = A.gateOrder === 'verify-first'", 'const VERIFY_FIRST = false'],
  'verify-first gate result ignored': ['pass = await proveStep(); gateRefused = !pass\n', 'await proveStep(); gateRefused = false\n'],
  'verify-first runs the gate before the verdict anyway': ['if (!VERIFY_FIRST && !proveOk) {', 'if (!proveOk) {'],
  'builder not told to wait for a long command': ['${LONG_COMMANDS}\n${A.checklist ?', '${A.checklist ?'],
  'selfMutate ignores its cap': ['const cap = (A.selfMutate || {})[tierOf(f)]', 'const cap = 99'],
  'selfMutate is on without the config': ["if (!cap || VP.survivor === 'minor') return ''", "if (VP.survivor === 'minor') return ''"],
  'selfMutate despite a survivor that does not refuse': ["if (!cap || VP.survivor === 'minor') return ''", 'if (!cap) return \'\''],
  'selfMutate breaks the lines of the whole feature on a later attempt': ["${attempt > 1 ? ' This is a later attempt: break the lines your fix changed and the code covered by any test your fix added (a fix that only adds a test changes no code, and that test has never been made to fail once).' : ''}", ''],
  'the corrected-test proof is asked outside manager mode': ["${MANAGED ? REVOKED_PROOF(f) + '\\n' : ''}DEFERRED SCOPE:", "${REVOKED_PROOF(f) + '\\n'}DEFERRED SCOPE:"],
  'the corrected-test proof is not asked in manager mode': ["${MANAGED ? REVOKED_PROOF(f) + '\\n' : ''}DEFERRED SCOPE:", 'DEFERRED SCOPE:'],
  'the verifier only reads the corrected tests': ['Then (4) run the corrected tests yourself, adversarially', 'Then (4) read the corrected tests'],
  'the scratch is the project tree': ["const SCRATCH = (kind, f) => Q(`${A.worktreeRoot || (RAW_P + '.lanes')}/${kind}/${f.name}`)", 'const SCRATCH = (kind, f) => P'],
  'the guard is given the project root as the main branch name': ['--root ${wt(f)} --main ${MAIN} --branch feat/${f.name} — exit 0 is required', '--root ${wt(f)} --main main --branch feat/${f.name} — exit 0 is required'],
  'the scratch is made without removing a stale one': ['git worktree remove --force ${d} 2>/dev/null; git worktree prune; git worktree add ${d} HEAD', 'git worktree add ${d} HEAD'],
  'the scratch rule loses its \"could not run\" way out': ['${whoCannot} Remove the scratch', 'Remove the scratch'],
  'a file the feature added is checked out from the main branch': ['git -C ${d} rm -f <the file> when the feature added it', 'git -C ${d} checkout ${MAIN} -- <the file> when the feature added it'],
  'the verifier is not told the sensor cap does not bound its runs': ['These runs are not the sensor\'s mutants: SENSOR POLICY\'s cap and a survivor\'s severity do not apply to them. ', ''],
  'builder not told to run the guard in manager mode': ["${MANAGED ? TEST_EDIT_GUARD(f) + '\\n' : ''}Reply ready=true", 'Reply ready=true'],
  'the guard is run outside manager mode too': ["${MANAGED ? TEST_EDIT_GUARD(f) + '\\n' : ''}Reply ready=true", "${TEST_EDIT_GUARD(f) + '\\n'}Reply ready=true"],
  'the builder runs the guard on the project root, not its worktree': ['test-edit-guard.py --root ${wt(f)} --main ${MAIN} --branch feat/${f.name} — exit 0 is required', 'test-edit-guard.py --root ${P} --main ${MAIN} --branch feat/${f.name} — exit 0 is required'],
  'the verifier is not sent to the guard': ['first run python3 ${SKILL}/scripts/test-edit-guard.py --root ${wt(f)}', 'first run python3 ${SKILL}/scripts/nope.py --root ${wt(f)}'],
  'verifier not told to check test changes in manager mode': ["${MANAGED ? REVOKED_CHECK(f) + '\\n' : ''}", ''],
  'verifier not told the criterion must contradict the old assertion': ['states a behaviour the OLD assertion contradicts', 'exists'],
  'barrier only at the end': ['else if (BARRIER_EVERY && sinceBarrier.length >= BARRIER_EVERY) await runBarrier()', 'else if (false) await runBarrier()'],
  'unblock outside manager mode': ["const UNBLOCK = MANAGED && A.autonomy === 'unblock'", "const UNBLOCK = A.autonomy === 'unblock'"],
  'repair merged without the checker': ["if (!ck || !ck.ok || serious(ck.issues).length) return stop(", "if (false) return stop("],
  'triage cycles unbounded': ['for (let cycle = 1; cycle <= 2; cycle++) {', 'for (let cycle = 1; cycle <= 5; cycle++) {'],
  'an existing worktree ignored': ['const rawWt = f => LANES > 1 ? (f.worktree ||', 'const rawWt = f => LANES > 1 ? (false ||'],
  'an owed barrier seeds nothing': ['sinceBarrier = [EARLIER]', 'sinceBarrier = []'],
  'an owed barrier has no base for the triage': ['mergedAt[EARLIER] = {', "mergedAt['x'] = {"],
  'an owed barrier ignored without the guard': ['if (A.barrierGate && A.barrierPending && A.barrierPending.base) {', 'if (false) {'],
  'an owed barrier never run': ['await withMergeLock(runBarrier)\n\nawait parallel', 'await parallel'],
  'the barrier does not record itself': ['record-barrier.py --root ${P} --sha <that commit>', 'true'],
  'the record agent may paraphrase the account': [' BYTE FOR BYTE: it is JSON, so copy it unchanged, with no reformatting and no summary.', ''],
  'the barrier runs on a dirty tree': ['before the barrier runs: if the checkout was refused, or \\`${CLEAN_WORD(`git -C ${P} status --porcelain --untracked-files=no`)}\\`', 'before the barrier runs: if the checkout was refused, or \\`${CLEAN_WORD(`git -C ${P} status --short --untracked-files=no`)}\\`'],
  'the barrier is blind to an edit of a tracked file under the pipeline\'s own paths': ['before the barrier runs: if the checkout was refused, or \\`${CLEAN_WORD(`git -C ${P} status --porcelain --untracked-files=no`)}\\` (an edit to any tracked file) or ', 'before the barrier runs: if the checkout was refused, or '],
  'the barrier counts the pipeline\'s own files as work': ['status --porcelain ${OWN_FILES_OUT}`)}\\` (everything else) prints anything but CLEAN, change nothing further, run no barrier', 'status --porcelain`)}\\` (everything else) prints anything but CLEAN, change nothing further, run no barrier'],
  'a multi-lane barrier is not told to check out the main branch': ["(git checkout ${MAIN} first: the project root may be on another branch", "(the project root may be on another branch"],
  'a triage repair is merged without the post-merge command': ['${POST_MERGE}4. git branch -d triage/${cycle}.', '4. git branch -d triage/${cycle}.'],
  'a triage repair whose post-merge command failed goes on to the barrier': ["if (A.postMerge && m.postMerge !== true) return stop(", "if (false) return stop("],
  'checker told nothing about a command that finds no test': ['No tests found', 'Something else'],
  'triage allowed a line selector': ['by its NAME or id, never a file:line', 'by its NAME or id, any selector'],
  'a not-reproduced failure repaired anyway': ["if (items.some(i => i.kind === 'not-reproduced')) return stop(", "if (false) return stop("],
  'an intermittent failure repaired anyway': ["if (items.some(i => i.kind === 'intermittent')) return stop(", "if (false) return stop("],
}

// ---- 3.43.1: clause by clause. A phrase of a prompt that no scenario reads can be deleted and nothing notices
// (a review deleted 28 of them and no scenario failed). Each clause below is asserted in the prompt of its role,
// and a mutant replaces the same text in the source by a neutral word, so the failure is the assertion's and not a
// syntax error. The text must occur once in the source: otherwise deleting the first copy proves nothing.
const refusedOnce = { verify: (n, att) => att < 2 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined }
const unblockRun = (src, over) => {
  let n = 0
  return run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')], ...over },
    pass({ barrier: () => (n++ === 0 ? { ok: false, exitCode: 1, failures: ['t::x'] } : undefined),
           triage: () => ({ items: [{ test: 't::x', command: 'pytest x', kind: 'preexisting', evidence: '{}' }] }),
           repair: () => ({ ready: true, fixed: ['t'], blockers: [] }), check: () => ({ ok: true, issues: [] }) }))
}
const MERGE_ARGS = { mergeGate: 'receipt', barrierGate: 'make all' }
const CLAUSES = [
  ['merge: the receipt may stand in', 'merge', 'The gate receipt may stand in for the gate below', { args: MERGE_ARGS }],
  ['merge: the gate must be pass', 'merge', 'its gate is "pass"', { args: MERGE_ARGS }],
  ['merge: the receipt\'s command must be the pipeline\'s gate', 'merge', 'its command is the same command as the gate named in this step, not a lighter one', { args: MERGE_ARGS }],
  ['merge: the base must exist and equal main', 'merge', 'it has a base, and the base equals the output of', { args: MERGE_ARGS }],
  ['merge: the tree must be clean and the hash equal', 'merge', 'prints CLEAN; and its codeHash equals the hash this command prints', { args: MERGE_ARGS }],
  ['merge: all must hold, then skip', 'merge', 'If they all hold, do NOT run the gate', { args: MERGE_ARGS }],
  ['merge: the skip is written down', 'merge', 'write "gate skipped: receipt" in notes', { args: MERGE_ARGS }],
  ['merge: otherwise the receipt proves nothing', 'merge', 'or the file is missing or has no base, the receipt proves nothing', { args: MERGE_ARGS }],
  ['prove: the receipt is written by the runner, never by hand', 'prove', 'Never write or edit that file yourself', {}],
  ['prove: verify-first does not verify again', 'prove', 'do not verify again', { args: { gateOrder: 'verify-first' } }],
  ['prove: verify-first leaves a note for the next builder', 'prove', 'gate-failure.md (the failing tests and the command', { args: { gateOrder: 'verify-first' } }],
  ['build: an earlier gate-failure note is read', 'build', 'or a gate-failure.md note) is committed', {}],
  ['build: an existing branch gets main from the builder, not from the prover', 'build', 'fixes nothing, so a conflict left for it costs a whole attempt', {}],
  ['build: a branch that holds main is not rebased', 'build', 'there is nothing to do and you do NOT rebase', {}],
  ['build: a branch with merges takes main by a merge', 'build', 'a rebase would drop those merges', {}],
  ['build: a conflict in a test is not settled by the side that passes', 'build', 'never settle a conflict by the side that makes a test pass', {}],
  ['build: a contradiction in a test stops the builder', 'build', 'stop with ready=false naming the test', {}],
  ['build: a stop leaves the branch as it was', 'build', 'so the branch stays as you found it', {}],
  ['prove: the prover brings main in by the same rule', 'prove', 'there is nothing to do and you do NOT rebase', {}],
  ['merge: the merger brings main in by the same rule', 'merge', 'there is nothing to do and you do NOT rebase', {}],
  ['verify: no report means verify everything and ignore the scope', 'verify', 'this is a FIRST verification: ignore the rest of this paragraph and verify everything', {}],
  ['verify: an earlier report counts only on this branch', 'verify', "only this branch's commits: a report already on", {}],
  ['verify: a first verification demotes nothing', 'verify', 'a clause of a criterion that no test exercises is not proven', {}],
  ['verify: inside the scope and in a first verification nothing is demoted', 'verify', 'Inside the scope, and in a first verification, nothing is demoted', { round2: true }],
  ['verify: main brought in by a rebase or a merge is in scope', 'verify', 'what main gained since is new code too', { round2: true }],
  ['verify: a scoped round covers this feature\'s own files, not what a merge of main brought', 'verify', 'brought in through a merge is not this feature', { round2: true }],
  ['build: a half-done rebase or merge left by an earlier agent is undone first', 'build', 'an earlier agent stopped inside it', {}],
  ['prove: a conflict is undone and left to the builder', 'prove', "resolving a conflict is the builder", {}],
  ['prove: the prover changes no test and no code', 'prove', 'TESTS: you edit no test and no code of the branch: what you find is reported, never fixed.', {}],
  ['verify: the verifier changes no test and no code, in manager mode too', 'verify', 'TESTS: you edit no test and no code of the branch: what you find is reported, never fixed.', { args: { managerMode: true } }],
  ['review: the reviewer changes no test and no code, in manager mode too', 'review', 'TESTS: you edit no test and no code of the branch: what you find is reported, never fixed.', { tier: 'A', args: { managerMode: true } }],
  ['prove: a gate-failure note the gate no longer backs is deleted', 'prove', 'delete it in that commit (the gate it described now passes)', {}],
  ['merge: after the fast-forward the merge has happened', 'merge', 'from then on the merge has happened', {}],
  ['barrier: the main branch is checked out whatever the lanes', 'barrier', 'first: the project root may be on another branch', { args: { lanes: 2, barrierGate: 'make all', barrierEvery: 1 } }],
  ['barrier: the pipeline\'s own files are not work', 'barrier', 'may be untracked: that is not work. An edit to one that is tracked is.', { args: { barrierGate: 'make all', barrierEvery: 1 } }],
  ['build: a criterion of this feature\'s own entry is not deferred', 'build', 'unless it is an acceptance criterion or check of THIS feature', {}],
  ['merge: the feature branch is checked out, after an abort', 'merge', 'is not the branch checked out there, check it out', {}],
  ['build: a shared tree left dirty is stashed, never carried', 'build', 'an earlier agent left it here: run git stash push', {}],
  ['build: in a shared tree an open rebase or merge is aborted before the stash', 'build', 'abort it (git rebase --abort or git merge --abort) — nothing else works while one is', {}],
  ['build: what is kept is committed before either reply', 'build', 'an uncommitted change is left for the next agent to trip on', {}],
  ['verify: other rows carry forward and say so', 'verify', 'Every other row carries forward and says so', { round2: true }],
  ['verify: proofs re-run in full', 'verify', 'The proofs re-run in full at HEAD', { round2: true }],
  ['verify: a killed mutant on untouched code carries forward', 'verify', 'a previous mutant that was killed', { round2: true }],
  ['verify: a scoped round adds mutants only on the lines the fix changed', 'verify', "New mutants, a fault found by reading included, go only on the lines the fix CHANGED (the git diff of the round's commits), never on code that a new test merely exercises", { round2: true }],
  ['verify: a scoped round makes each new test fail once', 'verify', 'except one careless-edit mutant (V5 item 2) per test the fix added or changed, on a code line its Criteria row cites (cite it in Evidence first if the row cites none), so a new assertion has failed once.', { round2: true }],
  ['verify: scope never lowers a severity', 'verify', 'Scope limits what you re-run, never what you may refuse', { round2: true }],
  ['verify: only an out-of-scope non-defect weakness is minor', 'verify', 'only a weakness that lies OUTSIDE the scope and is not a defect', { round2: true }],
  ['verify: a survivor graded minor does not refuse', 'verify', 'list it in the report, it does not refuse the feature', { args: { verifier: { survivor: 'minor' } } }],
  ['verify (manager): what a test file is', 'verify', 'test sources, fixtures, conftest, test configuration and the gate script', { args: { managerMode: true } }],
  ['verify (manager): decided before the branch', 'verify', 'it was decided BEFORE this branch', { args: { managerMode: true } }],
  ['verify (manager): not a decision when the branch wrote it', 'verify', 'it is not a decision', { args: { managerMode: true } }],
  ['verify (manager): the branch wrote it itself', 'verify', 'one the branch wrote itself', { args: { managerMode: true } }],
  ['verify (manager): a criterion written to explain the edit', 'verify', 'states nothing the product needed, is the same blocker', { args: { managerMode: true } }],
  ['build (manager): the guard is the last thing before the reply', 'build', 'the last thing you do before you reply ready=true, after your last commit', { args: { managerMode: true } }],
  ['build (manager): a header declares nothing', 'build', 'a header on a commit that does not touch the file declares nothing', { args: { managerMode: true } }],
  ['build (manager): an edit already committed is restored, then made again in the declaring commit', 'build', 'then make the edit again in the REVOKED-TEST commit', { args: { managerMode: true } }],
  ['verify (manager): the declaration is per file, so the whole diff of a declared file is read', 'verify', 'the declaration is per file, not per edit, so you read the whole diff of every declared file', { args: { managerMode: true } }],
  ['verify (manager): an undeclared line is a blocker with nothing more to read', 'verify', 'every UNDECLARED line it prints is a blocker issue at that file', { args: { managerMode: true } }],
  ['verify (manager): what the guard cannot see the verifier lists itself', 'verify', 'It does not see the gate script, test configuration outside its patterns, an edit that is not committed, or a line added to an existing test', { args: { managerMode: true } }],
  ['build (self-mutation): never in the real working tree', 'build', 'only in a scratch copy, never the real working tree', { args: { selfMutate: { B: 3 } } }],
  ['build (self-mutation): a collection error is not a kill', 'build', 'an import, collection or syntax error is not a kill', { args: { selfMutate: { B: 3 } } }],
  ['build (self-mutation): an old test is never edited to kill a mutant', 'build', 'Never edit a test that existed on', { args: { selfMutate: { B: 3 } } }],
  ['build (self-mutation): what cannot be broken safely is listed, not broken', 'build', 'break nothing and list the lines you meant to break as unproven in your notes', { args: { selfMutate: { B: 3 } } }],
  ['build (manager): a test changed and never shown to fail', 'build', 'a test that was changed and never shown to fail is a regression waiting', { args: { managerMode: true } }],
  ['build (manager): the corrected test must fail against the old behaviour', 'build', 'every corrected test must FAIL by an assertion, an import or collection error is no proof', { args: { managerMode: true } }],
  ['build (manager): and when the new behaviour is broken', 'build', 'the corrected tests that cover it must FAIL', { args: { managerMode: true } }],
  ['build (manager): no assertion made looser beyond the one revoked', 'build', 'no assertion removed, narrowed or made looser except the one the criterion revokes', { args: { managerMode: true } }],
  ['verify (manager): the builder\'s proof is a claim', 'verify', 'a Proof: line in the commit body is the builder\'s claim, not evidence', { args: { managerMode: true } }],
  ['verify (manager): the corrected tests fail against the old behaviour', 'verify', 'each must FAIL by an assertion, and one that passes still tests nothing the criterion changed', { args: { managerMode: true } }],
  ['verify (manager): and when the new behaviour is broken', 'verify', 'at least one corrected test that covers it must FAIL', { args: { managerMode: true } }],
  ['verify (manager): every command goes through the scratch, a bare git checkout would overwrite the agent\'s own work', 'verify', 'a bare git checkout runs in your own tree and overwrites your work', { args: { managerMode: true } }],
  ['verify (manager): a stale scratch is removed first', 'verify', 'a copy that a crashed agent left there is removed first', { args: { managerMode: true } }],
  ['verify (manager): a run that cannot be made is a refusal that says so, never a pass', 'verify', 'that is a refusal for the owner to read, never a pass', { args: { managerMode: true } }],
  ['verify (manager): a file the feature added is removed, not restored', 'verify', 'the checkout is all or nothing, so one new file would stop it for all', { args: { managerMode: true } }],
  ['verify (manager): the sensor\'s cap does not bound these runs', 'verify', 'SENSOR POLICY\'s cap and a survivor\'s severity do not apply to them', { args: { managerMode: true } }],
  ['verify (manager): a corrected test that still passes is a blocker', 'verify', 'a corrected test that passes against the old behaviour or when the new behaviour is broken', { args: { managerMode: true } }],
  ['verify (manager): a pass needs the runs written down', 'verify', 'with REVOKED-TEST commits to judge and no such lines, you do not pass', { args: { managerMode: true } }],
  ['verify (manager): an edge the criterion names must fail when the threshold moves by one', 'verify', 'an edge the criterion names that no test pins — the feature\'s own new tests count — (move the threshold by one: some test must fail)', { args: { managerMode: true } }],
  ['build (manager): the corrected test keeps every input the old assertion pinned', 'build', 'still pins every input the old assertion pinned', { args: { managerMode: true } }],
  ['build (manager): new edges are pinned by tests of its own, never by widening the corrected one', 'build', 'never by widening the corrected one: the correction changes only the assertion the criterion revokes', { args: { managerMode: true } }],
  ['build (manager): the proof is made before the correction is committed', 'build', 'Make the correction in your working tree and do not commit it yet', { args: { managerMode: true } }],
  ['build (manager): nothing is amended or rebased', 'build', 'never by amending or rebasing a commit that is not the last', { args: { managerMode: true } }],
  ['build (manager): a weak correction is made exact, not widened', 'build', 'make that same assertion exact (the same input, the exact value or the exact exception) until it fails', { args: { managerMode: true } }],
  ['build (manager): the builder may say it could not run the proof', 'build', 'write Proof: not run, <why> instead of a result: the verifier then runs it', { args: { managerMode: true } }],
  ['build (self-mutation): the pipeline\'s own uncommitted files do not block it', 'build', 'the pipeline\'s own files may sit uncommitted', { args: { selfMutate: { B: 3 } } }],
  ['build (self-mutation): no stash', 'build', 'never stash to make room for a mutant', { args: { selfMutate: { B: 3 } } }],
  ['build: any builder that breaks code on purpose does it only in a scratch copy', 'build', 'Whenever you break code on purpose (a fault you inject to see a test fail)', {}],
  ['build (self-mutation): the mutants follow the shared scratch line', 'build', 'Break every mutant as the line above about breaking code on purpose says', { args: { selfMutate: { B: 3 } } }],
  ['verify: a read-only role breaks code only in the scratch verifier.md V5 or its prompt names', 'verify', 'the scratch copy verifier.md V5 or this prompt names, never the real tree', {}],
  ['verify: a mutant is made in a scratch copy and the real tree is never edited', 'verify', 'A mutant is made in that scratch copy: the real tree is never edited', {}],
  ['repair: breaks code only in a scratch copy of its own', 'repair', 'Whenever you break code on purpose (a fault you inject to see a test fail)', { unblock: true }],
  ['verify (manager): a run of a broken copy must not be served from a cache', 'verify', 'when a mutant you expected to fail passes, check that the run saw the changed file before you call the test weak', { args: { managerMode: true } }],
  ['build (manager): the criterion is decided before the build', 'build', 'decided before you started — never from a spec, plan or check that you wrote on this branch', { args: { managerMode: true } }],
  ['build (manager): the first line of the commit', 'build', 'whose FIRST LINE is REVOKED-TEST', { args: { managerMode: true } }],
  ['build (manager): red for another reason is the builder\'s defect', 'build', 'A test red for any other reason is a defect in your change', { args: { managerMode: true } }],
  ['build: a weak-test finding is fixed for its whole class, never by weakening', 'build', 'is fixed for its whole named class across this feature\'s own new tests', { round2: true }],
  ['build: the class fix is not widening scope', 'build', 'strengthen them or add tests beside them (a stricter assertion is not an edit to reach a pass), never weaken, skip or delete one. This is not widening scope.', { round2: true }],
  ['verify: a fault found by reading is run beyond the sensor\'s cap', 'verify', 'a fault you found by reading (verifier.md V5) is run beyond this cap (in a later round, inside its scope only)', { args: { verifier: { sensor: { B: 2 } } } }],
  ['verify: a survivor\'s issue names the class and the FR-###', 'verify', 'A survivor\'s issue, and that of a read-found fault you could not run, names the class and the FR-### as its Findings row does.', {}],
  ['repair: only the narrow exception, and a timing fix at its cause', 'repair', 'never raise a timeout, never add a retry. A test that is wrong about timing', { unblock: true }],
  ['repair: the correction carries the first line', 'repair', 'lets that assertion be corrected, in a commit of its own whose first line is REVOKED-TEST', { unblock: true }],
  ['repair: waits for what it starts', 'repair', 'LONG COMMANDS', { unblock: true }],
]
async function clauseRun(src, [, role, , o]) {
  if (o.unblock) return unblockRun(src, o.args || {})
  return run(src, { ...(o.args || {}), features: [feat('a', o.tier || 'B')] }, pass(o.round2 ? refusedOnce : {}))
}
const clauseMutants = {}
for (const c of CLAUSES) {
  const [name, role, text, o] = c
  scenarios['clause present — ' + name] = async src => {
    const r = await clauseRun(src, c)
    const call = r.calls.filter(x => x.role === role && (!o.round2 || x.attempt === 2)).pop()
    return !!call && call.prompt.includes(text)
  }
  if (role === 'repair') continue  // shares its text with the builder's: deleted below at the one site that matters
  if (SOURCE.split(text).length !== 2) { scenarios['clause text occurs once — ' + name] = async () => false; continue }
  clauseMutants['clause deleted — ' + name] = [text, 'XXXX']
}
// OR3-2: the repairer's scratch line, deleted by hand (repair rows get no automatic deletion: their text is the builder's too)
clauseMutants['repair loses the scratch-only line for a fault it injects'] = ["${BREAK_ONLY_IN_SCRATCH(`${SCRATCH('mutants', { name: 'triage-' + cycle })} for a mutant`)} The scratch is made as follows. ${SCRATCH_RULES('mutants', { name: 'triage-' + cycle }, NO_SAFE_SCRATCH)}\n", '']
clauseMutants['repair loses LONG_COMMANDS'] = ['${LONG_COMMANDS}\n${REPAIR_TESTS}', '${REPAIR_TESTS}']
clauseMutants['repair gets the wide rule again'] = ['${LONG_COMMANDS}\n${REPAIR_TESTS}', '${LONG_COMMANDS}\n${REVOKED_RULE}']
Object.assign(mutants, clauseMutants)

// ---- 3.48.0: defects found by the independent review of 3.47.0, each proved by a stub run first ----
Object.assign(scenarios, {
  'a verifier that says pass while listing a criterion not met is refused, never merged': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass({ verify: () => ({ gateExit: 0, pass: true, notMet: ['AC-2: the export keeps the order'], issues: [] }) }))
    return !r.calls.some(c => c.role === 'merge') && line(r.out, 'a').includes('blocked') &&
      /not met: AC-2/.test((r.calls.filter(c => c.role === 'build')[1] || {}).prompt || '')
  },
  'a maxAttempts that names one tier keeps the default for the others': async src => {
    const r = await run(src, { maxAttempts: { A: 6 }, features: [feat('a', 'B')] }, pass({ verify: () => ({ gateExit: 1, pass: false, notMet: ['x'], issues: [] }) }))
    return r.calls.filter(c => c.role === 'build').length === 4 && line(r.out, 'a').includes('blocked')
  },
  'a tier A reviewer that returns nothing leaves the next builder something to act on': async src => {
    // beyond the per-feature cap a no-verdict is spent as before (Held H4); within it the reviewer alone is asked again (see the R1 scenarios below)
    const r = await run(src, { noVerdict: { perFeature: 0, consecutive: 99 }, features: [feat('a', 'A')] }, pass({ review: (n, att) => att === 1 ? null : undefined }))
    const b2 = r.calls.find(c => c.role === 'build' && c.attempt === 2)
    return !!b2 && /the reviewer returned nothing/.test(b2.prompt) && line(r.out, 'a').includes('merged')
  },
  'a verifier that refuses with nothing serious and nothing unmet sends the next builder to its report': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass({ verify: (n, att) => att === 1 ? { gateExit: 0, pass: false, notMet: [], issues: [{ severity: 'minor', where: 'x', problem: 'p', fix: 'f' }] } : undefined }))
    const b2 = r.calls.find(c => c.role === 'build' && c.attempt === 2)
    return !!b2 && /refused without a blocker, a major or an unmet criterion/.test(b2.prompt)
  },
  'a PASS report the tier A reviewer refused is said in the account': async src => {
    const r = await run(src, { features: [feat('a', 'A')] }, pass({ review: () => ({ issues: [{ severity: 'major', where: 'x', problem: 'p', fix: 'f' }] }) }))
    return /a: blocked.*carries a PASS report the tier A reviewer refused in attempt 5 \(its findings are lastIssues in docs\/roadmap-history\.md\)/.test(line(r.out, 'a'))
  },
  'a last attempt whose builder did not finish is not blamed on an earlier reviewer': async src => {
    const r = await run(src, { features: [feat('a', 'A')] }, pass({
      review: () => ({ issues: [{ severity: 'major', where: 'x', problem: 'p', fix: 'f' }] }),
      build: (n, att) => att === 5 ? { ready: false, summary: '', blockers: ['ran out'] } : undefined }))
    return line(r.out, 'a').includes('blocked') && /the tier A reviewer refused in attempt 4/.test(line(r.out, 'a')) && !/its findings are lastIssues/.test(line(r.out, 'a'))
  },
  'a FAIL report after the reviewer refused a PASS one clears the refusal from the account': async src => {
    const r = await run(src, { features: [feat('a', 'A')] }, pass({
      review: (n, att) => att === 1 ? { issues: [{ severity: 'major', where: 'x', problem: 'p', fix: 'f' }] } : undefined,
      verify: (n, att) => att > 1 ? { gateExit: 0, pass: false, notMet: ['C1'], issues: [] } : undefined }))
    return line(r.out, 'a').includes('blocked') && !/reviewer refused/.test(line(r.out, 'a'))
  },
  'the triage merger keeps a merged repair merged, undoes a conflicted rebase, and its failed push is in the account': async src => {
    const r = await unblockRun(src, { push: true, features: [feat('a')] })
    const r2 = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, push: true, features: [feat('a')] },
      pass({ barrier: (() => { let n = 0; return () => (n++ === 0 ? { ok: false, exitCode: 1, failures: ['t::x'] } : undefined) })(),
             triage: () => ({ items: [{ test: 't::x', command: 'pytest x', kind: 'preexisting', evidence: '{}' }] }),
             repair: () => ({ ready: true, fixed: ['t'], blockers: [] }), check: () => ({ ok: true, issues: [] }),
             merge: n => n === 'triage-1' ? { ok: true, before: 'b', commit: 'c', notes: 'push rejected', pushed: false } : undefined }))
    const tm = r.calls.find(c => c.role === 'merge' && c.name === 'triage-1')
    return !!tm && tm.prompt.includes('from then on the repair is merged') && tm.prompt.includes('run `git rebase --abort` and reply ok=false') &&
      (r2.out || []).some(l => /^triage: repaired \(cycle 1\) \[push failed\]/.test(l))
  },
  'the account\'s barrier and triage lines are told apart by what they are, not by a name a feature can have': async src => {
    const r = await unblockRun(src, { features: [feat('barrier'), feat('triage')] })
    const out = r.out || []
    return out.some(l => /^barrier: merged \(attempt \d+\)/.test(l)) && out.some(l => /^triage: merged \(attempt \d+\)/.test(l)) && out.some(l => /^barrier: red after/.test(l)) && out.some(l => /^triage: (repaired|stopped)/.test(l))
  },
  'a feature named stashed is a feature, not the stash line': async src => {
    const r = await run(src, { features: [feat('stashed')] }, pass())
    return line(r.out, 'stashed').includes('merged')
  },
  'under verify-first the reviewer, who runs before the prover, is not sent to the prover\'s notes': async src => {
    const r = await run(src, { gateOrder: 'verify-first', features: [feat('a', 'A')] }, pass())
    const rv = r.calls.find(c => c.role === 'review')
    return !!rv && !/prover's notes|"prover"/.test(rv.prompt) && /The builder's notes are claims/.test(rv.prompt)
  },
  'what a builder stashed in the shared tree is said in the account': async src => {
    const r = await run(src, { features: [feat('a'), feat('b')] }, pass({ build: n => n === 'a' ? { ready: true, summary: '', blockers: [], stashed: true } : undefined }))
    const s = r.out.filter(l => l.startsWith('stashed: '))
    return s.length === 1 && /^stashed: before a — .*git stash list/.test(s[0]) && line(r.out, 'a').includes('merged')
  },
  'a tier A reviewer\'s findings head the recorded copy, ahead of the verifier\'s that are in the committed report': async src => {
    const mk = (n, w) => Array.from({ length: n }, (_, i) => ({ severity: 'major', where: `${w}:${i}`, problem: w, fix: 'f' }))
    const r = await run(src, { features: [feat('a', 'A')] }, pass({ verify: () => ({ gateExit: 0, pass: false, notMet: [], issues: mk(5, 'verifier') }), review: () => ({ issues: mk(2, 'reviewer') }) }))
    const rec = r.calls.find(c => c.role === 'record')
    const m = rec && rec.prompt.match(/"lastIssues": \[([\s\S]*?)\n  \]/)
    return !!m && (m[1].match(/"problem": "reviewer"/g) || []).length === 2 && (m[1].match(/"problem": "verifier"/g) || []).length === 3
  },
  'a record that was not written is said, with the blocked features\' last issues': async src => {
    const r = await run(src, { features: [feat('a')] }, pass({ verify: () => ({ gateExit: 1, pass: false, notMet: ['C1'], issues: [] }), record: () => ({ recorded: false }) }))
    return r.out.some(l => /^record: not written/.test(l)) && r.out.some(l => /^  a: blocker criterion — not met: C1/.test(l)) && line(r.out, 'a').includes('blocked')
  },
  'a record that was written adds no line': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    return !r.out.some(l => /^record:/.test(l))
  },
  'the barrier\'s clean-tree check leaves the pipeline\'s own files out, as the builder\'s stash does': async src => {
    const r = await run(src, { barrierGate: 'make all', barrierEvery: 1, features: [feat('a')] }, pass())
    const b = r.calls.find(c => c.role === 'barrier')
    return !!b && b.prompt.includes("status --porcelain -- . ':(exclude).claude' ':(exclude).specify' ':(exclude)docs' ':(exclude)specs'") &&
      b.prompt.includes('status --porcelain --untracked-files=no); rc=$?;') && /status --porcelain --untracked-files=no\); rc=\$\?;[^`]* fi` \(an edit to any tracked file\)/.test(b.prompt)  // a tracked edit under those paths still counts
  },
  'the triage merger runs the post-merge command, and a repair whose command failed stops before the barrier': async src => {
    const go = async post => {
      let n = 0
      return run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, postMerge: 'bash migrate.sh', features: [feat('a')] },
        pass({ barrier: () => (n++ === 0 ? { ok: false, exitCode: 1, failures: ['t::x'] } : undefined),
               triage: () => ({ items: [{ test: 't::x', command: 'pytest x', kind: 'preexisting', evidence: '{}' }] }),
               repair: () => ({ ready: true, fixed: ['t'], blockers: [] }), check: () => ({ ok: true, issues: [] }),
               merge: name => name === 'triage-1' ? { ok: true, before: 'b', commit: 'c', notes: '', postMerge: post } : { ok: true, before: 'b', commit: 'c', notes: '', postMerge: true } }))
    }
    const bad = await go(false), good = await go(true)
    const tm = bad.calls.find(c => c.role === 'merge' && c.name === 'triage-1')
    const barriers = r => r.calls.filter(c => c.role === 'barrier').length
    return !!tm && tm.prompt.includes('bash migrate.sh') && /and postMerge \(true only if/.test(tm.prompt) &&
      bad.out.some(l => /^triage: stopped \(cycle 1\) — the repair merged, but the post-merge command did not exit 0/.test(l)) && barriers(bad) === 1 &&
      good.out.some(l => /^triage: repaired \(cycle 1\)/.test(l)) && barriers(good) === 2
  },
  'without a post-merge command the triage merger and its flow are what they were': async src => {
    const r = await unblockRun(src, {})
    const tm = r.calls.find(c => c.role === 'merge' && c.name === 'triage-1')
    return !!tm && !/post-merge/.test(tm.prompt) && (r.out || []).some(l => /^triage: repaired \(cycle 1\)/.test(l))
  },
  'a later attempt that fails early does not keep the earlier reviewer\'s findings in the recorded copy': async src => {
    const r = await run(src, { features: [feat('a', 'A')] }, pass({
      review: () => ({ issues: [{ severity: 'major', where: 'rev.py:1', problem: 'REVIEWER-FINDING', fix: 'f' }] }),
      build: (n, att) => att === 5 ? { ready: false, summary: '', blockers: ['ran out'] } : undefined }))
    const rec = r.calls.find(c => c.role === 'record')
    return !!rec && !/REVIEWER-FINDING/.test(rec.prompt.slice(rec.prompt.indexOf('"lastIssues"'))) && /the builder did not finish: ran out/.test(rec.prompt)
  },
  'a merge that failed is kept with its reason when the record was not written': async src => {
    const r = await run(src, { features: [feat('a')] }, pass({ merge: () => ({ ok: false, before: 'b', commit: '', notes: 'ff refused: main moved' }), record: () => ({ recorded: false }) }))
    return r.out.some(l => /^record: not written/.test(l)) && r.out.some(l => /^  a: merge-failed — ff refused: main moved/.test(l))
  },
  'a push that failed on the repair\'s post-merge stop is still marked': async src => {
    let n = 0
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, postMerge: 'bash migrate.sh', push: true, features: [feat('a')] },
      pass({ barrier: () => (n++ === 0 ? { ok: false, exitCode: 1, failures: ['t::x'] } : undefined),
             triage: () => ({ items: [{ test: 't::x', command: 'pytest x', kind: 'preexisting', evidence: '{}' }] }),
             repair: () => ({ ready: true, fixed: ['t'], blockers: [] }), check: () => ({ ok: true, issues: [] }),
             merge: name => name === 'triage-1' ? { ok: true, before: 'b', commit: 'c', notes: '', postMerge: false, pushed: false } : { ok: true, before: 'b', commit: 'c', notes: '', postMerge: true, pushed: true } }))
    return r.out.some(l => /^triage: stopped \(cycle 1\) \[push failed\] — the repair merged, but the post-merge command/.test(l))
  },
  'a failed push is in the account, and the merge stays': async src => {
    const r = await run(src, { push: true, features: [feat('a')] }, pass({ merge: () => ({ ok: true, before: 'b0', commit: 'c1', notes: 'push rejected', pushed: false }) }))
    const m = r.calls.find(c => c.role === 'merge')
    return /a: merged.*\[push failed\]/.test(line(r.out, 'a')) && !!m && m.prompt.includes('(the push, deleting the branch)')
  },
})
Object.assign(mutants, {
  'a pass with an unmet criterion merges': ['serious(ver.issues).length === 0 && !((ver.notMet || []).length))', 'serious(ver.issues).length === 0)'],
  'a partial maxAttempts drops the other tiers': ['const MAX = { A: 5, B: 4, C: 3, ...(A.maxAttempts || {}) }', 'const MAX = A.maxAttempts || { A: 5, B: 4, C: 3 }'],
  'a reviewer that returned nothing is not said': ["if (tier === 'A' && !rev) feedback.push(", 'if (false) feedback.push('],
  'a refusal with nothing to act on is left empty': ['if (!feedback.length) feedback.push({ severity: \'blocker\', where: \'verify\', problem: `the verifier refused', 'if (false) feedback.push({ severity: \'blocker\', where: \'verify\', problem: `the verifier refused'],
  'a PASS report the reviewer refused is not said': [': reviewRefusedAt ? {', ': false ? {'],
  'an earlier reviewer\'s findings are claimed for a later attempt': ["${reviewRefusedAt === MAX[tier] ? ' (its findings are lastIssues in docs/roadmap-history.md)' : ''}", ' (its findings are lastIssues in docs/roadmap-history.md)'],
  'a FAIL report does not clear the reviewer\'s refusal': ['? attempt : 0  // a new report replaces the old', '? attempt : reviewRefusedAt'],
  'the triage merger reports a failure after the move as ok=false': ["from then on the repair is merged, and a failure after it", 'XXXX'],
  'a failed triage push vanishes': ["${o.pushFailed ? ' [push failed]' : ''}${o.because", '${o.because'],
  'the barrier line is told apart by name again': ["  : o.kind === 'barrier'\n", "  : o.name === 'barrier'\n"],
  'the triage line is told apart by name again': ["  : o.kind === 'triage'\n", "  : o.name === 'triage'\n"],
  'the stash line is told apart by name': ['const account = outcomes.map(o => o.stash\n', "const account = outcomes.map(o => o.name === 'stashed'\n"],
  'the verifier is handed the builder\'s rule for correcting a test again': ['const VERIFY = (f, attempt) => `${COMMON(f, true)}', 'const VERIFY = (f, attempt) => `${COMMON(f)}'],
  'the reviewer is handed the builder\'s rule for correcting a test again': ['const REVIEW = (f, notes, previous) => `${COMMON(f, true)}', 'const REVIEW = (f, notes, previous) => `${COMMON(f)}'],
  'the reviewer\'s findings are cut by the verifier\'s again': ['lastIssues: [...reviewerIssues, ...(feedback || []).filter(i => !reviewerIssues.includes(i))].slice(0, 5)', 'lastIssues: (feedback || []).slice(0, 5)'],
  'a record that was not written is not said': ["if (!(rec && rec.recorded)) {", "if (false) {"],
  'a stale reviewer finding is kept across attempts': ['    reviewerIssues = []\n    let built', '    let built'],
  'a merge failure is lost with an unwritten record': ["account.push(`  ${o.name}: merge-failed — ${o.notes}`)", "account.push('')"],
  'the push mark is lost on the post-merge stop': ["so no barrier ran', cycle, A.push && m.pushed !== true ? { pushFailed: true } : {})", "so no barrier ran', cycle, {})"],
  'a failed push vanishes from the account': ["${o.postMergeFailed ? ' [post-merge command failed]' : ''}${o.pushFailed ? ' [push failed]' : ''}", "${o.postMergeFailed ? ' [post-merge command failed]' : ''}"],
  'a stash is never said': ["if (stashedBefore.length) outcomes.push(", 'if (false) outcomes.push('],
  'the verify-first reviewer is sent to notes no prover wrote yet': ["...(VERIFY_FIRST ? {} : { prover: proverNotes })", 'prover: proverNotes'],
  'the push is not named among what follows the move': ["${A.push ? 'the push, ' : ''}${LANES > 1", '${LANES > 1'],
  'the merger is told to reply with the prover\'s key on a conflict': ["${NO_HALF_DONE('ok')}", "${NO_HALF_DONE('ready')}"],
  'a conflict tells no one which reply it is': ['then stop and reply ${reply}=false, naming', 'and stop naming'],
})

Object.assign(scenarios, {
  'a conflict stops the prover with ready=false and the merger with ok=false, each naming the files': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    const p = r.calls.find(c => c.role === 'prove'), m = r.calls.find(c => c.role === 'merge')
    return !!p && !!m && p.prompt.includes('then stop and reply ready=false, naming the conflicting files') &&
      m.prompt.includes('then stop and reply ok=false, naming the conflicting files')
  },
  'the prover\'s gate wait names the tool\'s timeout, as the builder\'s does': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    const p = r.calls.find(c => c.role === 'prove')
    return !!p && /keep waiting\. Give that Bash call a timeout parameter of \d+ milliseconds/.test(p.prompt)
  },
  'the reviewer is given the builder\'s and the prover\'s notes it is told to spot-check': async src => {
    const r = await run(src, { features: [feat('a', 'A')] }, pass({ build: () => ({ ready: true, summary: 'BUILT-IT-THIS-WAY', blockers: [] }), prove: () => ({ ready: true, notes: 'GATE-GREEN-NOTE', blockers: [] }) }))
    const rv = r.calls.find(c => c.role === 'review')
    return !!rv && /THE NOTES: .*BUILT-IT-THIS-WAY.*GATE-GREEN-NOTE/.test(rv.prompt)
  },
  'every role that brings main in names the feature branch, never just the branch checked out': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    return ['prove', 'merge'].every(role => /is-ancestor main feat\/a/.test(r.calls.find(c => c.role === role).prompt))
  },
})
Object.assign(mutants, {
  'the gate wait loses the tool timeout': ['means keep waiting. Give that Bash call a timeout parameter of ${(CHUNK + 20) * 1000} milliseconds: the tool\'s default is 120 seconds, and a wait that outlasts it is moved to the background, which is the thing to avoid.\n   c) the ${what}', 'means keep waiting.\n   c) the ${what}'],
  'the reviewer gets no notes': ["REVIEW(f, { builder: built.summary || '', ...(VERIFY_FIRST ? {} : { prover: proverNotes }) }, reviewSeen)", 'REVIEW(f, undefined, reviewSeen)'],
  'main is brought into HEAD, not the feature branch': ['--is-ancestor ${MAIN} feat/${f.name}', '--is-ancestor ${MAIN} HEAD'],
})

// ---- 3.44.0: the command that applies what merged code needs outside git (a database migration) ----
const PM = { postMerge: 'bash docs/process/migrate.sh' }
const okMerge = (postMerge) => ({ merge: () => ({ ok: true, before: 'b0', commit: 'c', notes: '', ...(postMerge === undefined ? {} : { postMerge }) }) })
Object.assign(scenarios, {
  'without postMerge the merger is told nothing about a post-merge command': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    return !/post-merge/.test(r.calls.find(c => c.role === 'merge').prompt)
  },
  'with postMerge the merger runs it once after the fast-forward, detached, and never undoes the merge': async src => {
    const r = await run(src, { ...PM, features: [feat('a')] }, pass(okMerge(true)))
    const m = r.calls.find(c => c.role === 'merge').prompt
    const at = k => m.indexOf(k)
    return /bash docs\/process\/migrate\.sh/.test(m) && at('3b. Then, once') > at('3. Fast-forward') && at('3b. Then, once') < at('4. ') && /DETACHED/.test(m.slice(at('3b.'))) &&
      /post-merge command can take longer/.test(m) && /the merge STAYS: never undo the fast-forward/.test(m)
  },
  'a post-merge command that exited 0 changes nothing': async src => {
    const r = await run(src, { ...PM, features: [feat('a'), feat('b', 'B', ['a'])] }, pass(okMerge(true)))
    return line(r.out, 'a').includes('merged') && !line(r.out, 'a').includes('post-merge') && line(r.out, 'b').includes('merged')
  },
  'a post-merge command that failed leaves the feature merged, says so, and holds what follows': async src => {
    const r = await run(src, { ...PM, features: [feat('a'), feat('b', 'B', ['a']), feat('c', 'B', ['b'])] }, pass(okMerge(false)))
    return line(r.out, 'a').includes('merged') && line(r.out, 'a').includes('[post-merge command failed]') && !r.calls.some(c => c.name === 'b' && c.role === 'build') &&
      /held|skipped/.test(line(r.out, 'b')) && r.calls.filter(c => c.role === 'merge').length === 1
  },
  'a merger that does not answer postMerge is read as a failure': async src => {
    const r = await run(src, { ...PM, features: [feat('a'), feat('b')] }, pass(okMerge(undefined)))
    return line(r.out, 'a').includes('[post-merge command failed]') && line(r.out, 'b').includes('held') && line(r.out, 'b').includes('post-merge command failed after a')
  },
  'no barrier runs while the environment is out of step': async src => {
    const r = await run(src, { ...PM, barrierGate: 'make all', barrierEvery: 1, features: [feat('a')] }, pass(okMerge(false)))
    return !r.calls.some(c => c.role === 'barrier')
  },
  'the post-merge reply is asked for': async src => {
    const r = await run(src, { ...PM, features: [feat('a')] }, pass(okMerge(true)))
    return /and postMerge \(true only if the post-merge command exited 0\)/.test(r.calls.find(c => c.role === 'merge').prompt)
  },
})
Object.assign(mutants, {
  'a failed post-merge command is ignored': ["const postFailed = !!A.postMerge && m.postMerge !== true", "const postFailed = false"],
  'only an explicit false counts as a failure': ["!!A.postMerge && m.postMerge !== true", "!!A.postMerge && m.postMerge === false"],
  'features after a failed post-merge command are not held': ["if (barrierRed || postMergeFailed || configStop) { hold(f); return }", "if (barrierRed || configStop) { hold(f); return }"],
  'the merger is not told the merge stays': ['the merge STAYS: never undo the fast-forward', 'the merge is undone'],
  'the post-merge command is missing from the merger\'s prompt': ["${POST_MERGE}4. ${LANES > 1 ?", "4. ${LANES > 1 ?"],
  'a barrier runs while the environment is out of step': ["|| postMergeFailed || configStop || barrierRed || mainGateStop) return  // main is not in step", "|| configStop || barrierRed || mainGateStop) return  // main is not in step"],
})

Object.assign(scenarios, {
  'verify-first, tier A, two lanes: builder, then verifier and reviewer together, then the prover, then the merge': async src => {
    const r = await run(src, { gateOrder: 'verify-first', lanes: 2, features: [feat('a', 'A', [], 1), feat('b', 'A', [], 2)] }, pass())
    const seq = n => r.calls.filter(c => c.name === n).map(c => c.role)
    const ok = n => { const q = seq(n); return q[0] === 'build' && q.indexOf('prove') > q.indexOf('verify') && q.indexOf('prove') > q.indexOf('review') && q[q.length - 1] === 'merge' }
    return ok('a') && ok('b')
  },
  'a reviewer\'s refusal in verify-first keeps the gate from running': async src => {
    const r = await run(src, { gateOrder: 'verify-first', features: [feat('a', 'A')] },
      pass({ review: () => ({ issues: [{ severity: 'major', where: 'x:1', problem: 'p', fix: 'f' }] }) }))
    return !r.calls.some(c => c.role === 'prove') && line(r.out, 'a').includes('blocked')
  },
  'the note about a PASS report the gate refused disappears once a later verification refuses': async src => {
    const r = await run(src, { gateOrder: 'verify-first', features: [feat('a', 'C')] },
      pass({ prove: (n, att) => att === 1 ? { ready: false, notes: '', blockers: ['red'] } : undefined,
             verify: (n, att) => att >= 2 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined }))
    return line(r.out, 'a').includes('blocked') && !/PASS report/.test(line(r.out, 'a'))
  },
  'a gate that refuses a passed feature on the last attempt says so': async src => {
    const r = await run(src, { gateOrder: 'verify-first', features: [feat('a', 'C')] }, pass({ prove: () => ({ ready: false, notes: '', blockers: ['red'] }) }))
    return /PASS report that the gate refused/.test(line(r.out, 'a'))
  },
  'every role takes its own model, the triage roles included': async src => {
    const models = { build: 'MB', prove: 'MP', verify: 'MV', review: 'MR', merge: 'MM', record: 'MC', barrier: 'MX', triage: 'MT' }
    const r = await unblockRun(src, { models, features: [feat('a', 'A'), feat('b', 'A')] })
    const m = role => [...new Set(r.calls.filter(c => c.role === role).map(c => c.model))].join()
    return m('build') === 'MB' && m('prove') === 'MP' && m('verify') === 'MV' && m('review') === 'MR' && m('merge') === 'MM' &&
      m('record') === 'MC' && m('barrier') === 'MX' && m('triage') === 'MT' && m('repair') === 'MB' && m('check') === 'MV'
  },
})
// one mutant per agent() call site: the call keeps its role but loses its model
const siteMutants = {}
for (const [labelPart, role] of [['label: `prove:', 'prove'], ['label: `review:', 'review'], ['label: `merge:${f.name}`', 'merge'], ['label: \'record\'', 'record'],
                                  ['label: `merge:triage-', 'merge'], ['label: `build:', 'build'], ['label: `verify:', 'verify'], ['label: `triage:', 'triage'], ['label: `barrier:${merged', 'barrier']]) {
  const ln = SOURCE.split('\n').find(l => l.includes(labelPart) && l.includes(`...modelFor('${role}')`))
  if (ln) siteMutants['the model of the ' + role + ' call at ' + labelPart] = [ln, ln.replace(`...modelFor('${role}')`, '...MODEL')]
  else { scenarios['call site found — ' + labelPart] = async () => false }
}
Object.assign(mutants, siteMutants)

// ---- manager mode: manager-pipeline.js, with stubbed agents and a stubbed child pipeline ----
const MBASE = {
  project: '/p', skillDir: '/s', specKit: { specsDir: 'specs', report: 'verification.md' }, statusPath: 'docs/ROADMAP-INDEX.md',
  mainBranch: 'main', pipelineScript: '/s/scripts/roadmap-pipeline.js', delegation: 'decide everything; I review later',
  delegatedOn: '2026-09-29', stopAt: [], sectionsPerRun: 4, effort: { decompose: 'xhigh', plan: 'low', final: 'medium' },
}
const sec = (slug, over = {}) => ({ slug, roadmap: `docs/ROADMAP-${slug}.md`, txt: `docs/roadmap-${slug}.txt`, dependsOn: [], decomposed: false, pending: [], ...over })
const planArgs = slug => ({ project: '/p', skillDir: '/s', specKit: { specsDir: 'specs', report: 'verification.md' }, statusPath: 'docs/ROADMAP-INDEX.md', mainBranch: 'main', gate: 'make check', barrierGate: null, gateOrder: 'gate-first', mergeGate: 'rerun', verifier: null, selfMutate: null, hardware: null, noVerdict: null, gateExpect: null, spinStop: null, lanes: 1, worktreeRoot: '/p.lanes', effort: {}, maxAttempts: { A: 5, B: 4, C: 3 }, features: [{ name: slug + '-a', roadmap: `docs/ROADMAP-${slug}.md` }], roadmap: `docs/ROADMAP-${slug}.md`, mainGate: { command: 'make check', kind: 'gate', sha: 'abc', proved: true } })
// #14: an honest recorder of destructive-scan.py: the roadmap scanned, every --if-present path absent, then `hits` and `over` laid on top
const scanReply = (prompt, hits = [], over = {}) => {
  const m = prompt.match(/destructive-scan\.py --root .+? --delegation --json (\S+)((?: --if-present \S+)*)/)
  const ifp = m ? [...m[2].matchAll(/--if-present (\S+)/g)].map(x => x[1]) : []
  return { exitCode: 0, json: JSON.stringify({ hits, absent: ifp, scanned: m ? [m[1]] : [], uncovered: hits.filter(h => !h.covered).length, ...over }) }
}
async function runManager(src, argsOver, child = () => ['x: merged (attempt 1)', 'barrier: green after x'], behave = {}) {
  const calls = [], children = []
  const agent = async (prompt, opts) => {
    const [role, slug] = opts.label.split(':')
    calls.push({ role, slug, prompt, model: opts.model, effort: opts.effort, schema: opts.schema })
    if (behave[role]) {
      const r = behave[role](slug, prompt)
      // an honest planner says from the stdout whether it has a mainGate key; a scenario that sets `mainGateKey` itself plays a dishonest one
      if (r !== undefined) { if (r && r.exitCode === 0 && !('mainGateKey' in r)) { try { return { ...r, mainGateKey: 'mainGate' in JSON.parse(r.argsJson) } } catch (e) {} } return r }
    }
    if (role === 'scan' || role === 'scan-after') return scanReply(prompt)
    if (role === 'tip') return { sha: 'a'.repeat(40) }
    if (role === 'guard') return { guardExit: 0, lines: [] }
    if (role === 'decompose') return { ok: true, features: [slug + '-a'], decided: ['q? → a'] }
    if (role === 'plan') return { exitCode: 0, line: 'ok', argsJson: JSON.stringify(planArgs(slug)), mainGateKey: true }
    if (role === 'final') return { recorded: true, summary: 's' }
  }
  const workflow = async (ref, a) => { const slug = a.roadmap.match(/ROADMAP-(.+)\.md/)[1]; children.push({ ref, slug, managerMode: a.managerMode, autonomy: a.autonomy }); return child(slug) }
  const fn = new AsyncFunction('args', 'agent', 'parallel', 'phase', 'log', 'workflow', src.replace(/^export const meta/m, 'const meta'))
  let out, error = null
  try { out = await fn({ ...MBASE, ...argsOver }, agent, fns => Promise.all(fns.map(f => f())), () => {}, () => {}, workflow) } catch (e) { error = e.message }
  return { out: out || [], error, calls, children }
}

const managerScenarios = {
  'manager: a section not yet decomposed is decomposed, planned, then built by the pipeline, in order': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b', { decomposed: true, pending: ['b-a'] })] })
    const roles = r.calls.map(c => c.role + ':' + (c.slug || '')).join()
    return roles === 'decompose:a,scan:a,plan:a,scan-after:a,scan:b,plan:b,scan-after:b,final:' && r.children.map(c => c.slug).join() === 'a,b' &&
      r.children.every(c => c.ref.scriptPath === '/s/scripts/roadmap-pipeline.js')
  },
  'manager: every child pipeline runs in manager mode': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b', { decomposed: true, pending: ['b-a'] })] })
    return r.children.length === 2 && r.children.every(c => c.managerMode === true)
  },
  'manager: the autonomy level reaches every child, decide by default': async src => {
    const d = await runManager(src, { sections: [sec('a')] })
    const u = await runManager(src, { autonomy: 'unblock', sections: [sec('a')] })
    return d.children[0].autonomy === 'decide' && u.children[0].autonomy === 'unblock'
  },
  'manager: at level unblock a doubtful section is classified, then built; at level decide it waits': async src => {
    const sections = [sec('a', { decomposed: true, pending: ['a-x'], doubtful: { 'a-x': 'has a verification.md the gate refuses' } })]
    const u = await runManager(src, { autonomy: 'unblock', sections }, undefined, { classify: () => ({ ok: true, decided: ['a-x → done, Decided by the manager: report PASS'] }) })
    const d = await runManager(src, { sections })
    const cl = u.calls.find(c => c.role === 'classify')
    return !!cl && /When in doubt, build/.test(cl.prompt) && /Never edit a report/.test(cl.prompt) && u.children.length === 1 &&
      u.out.some(l => /decisions made by the manager: 1/.test(l)) && !d.calls.some(c => c.role === 'classify') && d.children.length === 0
  },
  'manager: a finished section costs nothing': async src => {
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: [] }), sec('b')] })
    return !r.calls.some(c => c.slug === 'a') && r.out.some(l => l === 'a: already done')
  },
  // 3.36.0: a run paused inside its barrier left the main branch unproved, and the next run called the
  // section "already done" and built the following one on top of it.
  'manager: a finished section is not called done while a barrier is owed; the pipeline runs it': async src => {
    const owed = await runManager(src, { barrierPending: { base: 'b0', head: 'h0' }, sections: [sec('a', { decomposed: true, pending: [] }), sec('b', { decomposed: true, pending: [] })] })
    const none = await runManager(src, { sections: [sec('a', { decomposed: true, pending: [] })] })
    return owed.children.length === 1 && owed.children[0].slug === 'a' && owed.out.some(l => l === 'b: already done') && none.children.length === 0
  },
  'manager: it stops before a section the owner reserved (stopAt)': async src => {
    const r = await runManager(src, { stopAt: ['b'], sections: [sec('a'), sec('b'), sec('c')] })
    return r.children.map(c => c.slug).join() === 'a' && r.out.some(l => /stopped: b needs the owner/.test(l))
  },
  'manager: a section depending on one that did not finish is skipped; an independent one still runs': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b', { dependsOn: ['a'] }), sec('c')] },
      slug => slug === 'a' ? ['a-a: blocked'] : ['x: merged (attempt 1)'])
    return !r.children.some(c => c.slug === 'b') && r.children.some(c => c.slug === 'c') && r.out.some(l => /^b: skipped/.test(l))
  },
  'manager: a section with a feature the gate cannot decide is not built, nor anything depending on it': async src => {
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-x'], doubtful: { 'a-x': 'has a verification.md the gate refuses' } }),
      sec('b', { dependsOn: ['a'] }), sec('c')] })
    return !r.calls.some(c => c.slug === 'a' || c.slug === 'b') && r.children.map(c => c.slug).join() === 'c' &&
      r.out.some(l => /^a: needs the owner — the gate cannot decide a-x/.test(l)) && r.out.some(l => /^b: skipped/.test(l))
  },
  // The exact child output of a real level-unblock run (3.35.0): red, repaired, green.
  'manager: a barrier the child repaired and ran again green does not stop the run': async src => {
    const r = await runManager(src, { autonomy: 'unblock', sections: [sec('a'), sec('b')] }, slug => slug === 'a'
      ? ['a-x: merged (attempt 1)', 'barrier: red after a-x — tests.test_tags...: returned [b, a]',
         'triage: repaired (cycle 1) — preexisting: tests.test_tags...', 'barrier: green after a-x']
      : ['b-x: merged (attempt 1)', 'barrier: green after b-x'])
    return r.children.map(c => c.slug).join() === 'a,b' && !r.out.some(l => /stopped/.test(l)) &&
      r.out.some(l => /a triage: repaired \(cycle 1\)/.test(l))
  },
  'manager: a red barrier stops the run': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b')] }, slug => ['a-a: merged (attempt 1)', 'barrier: red after a-a — t'])
    return r.children.length === 1 && r.out.some(l => /stopped: the barrier is red after a/.test(l))
  },
  'manager: it builds at most sectionsPerRun sections, then says to launch again': async src => {
    const r = await runManager(src, { sectionsPerRun: 2, sections: [sec('a'), sec('b'), sec('c')] })
    return r.children.length === 2 && r.out.some(l => /sectionsPerRun \(2\) reached/.test(l))
  },
  'manager: a failed plan blocks the section and never builds it': async src => {
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined,
      { plan: () => ({ exitCode: 1, line: 'docs/ROADMAP-a.md: a is in the build order but has no entry', argsJson: '' }) })
    return r.children.length === 0 && r.out.some(l => /a: blocked — planning failed/.test(l))
  },
  // 3.47.0: a real project, 12 of 57 planner replies unusable (8 objects that describe the output, 4 not JSON); each blocked its section.
  'manager: a planner reply that describes the output instead of copying it is asked again with the reason, and the section is built': async src => {
    let n = 0
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined,
      { plan: slug => n++ === 0 ? { exitCode: 0, line: 'ok', argsJson: '{"note":"stdout copied verbatim from /tmp/x/plan.stdout (1767 bytes)"}' } : undefined })
    const plans = r.calls.filter(c => c.role === 'plan')
    return plans.length === 2 && !/rejected because/.test(plans[0].prompt) && /rejected because it lacks project, skillDir/.test(plans[1].prompt) &&
      /never a description of it/.test(plans[1].prompt) && r.children.length === 1 && !r.out.some(l => /blocked/.test(l))
  },
  'manager: a planner reply that is not JSON is asked again': async src => {
    let n = 0
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined,
      { plan: slug => n++ === 0 ? { exitCode: 0, line: 'ok', argsJson: '{ "project": "/p", "skillDir": ' } : undefined })
    return r.calls.filter(c => c.role === 'plan').length === 2 && /rejected because it is not valid JSON/.test(r.calls.filter(c => c.role === 'plan')[1].prompt) && r.children.length === 1
  },
  'manager: three unusable replies block the section, name what is missing, and skip what depends on it': async src => {
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] }), sec('b', { dependsOn: ['a'], decomposed: true, pending: ['b-a'] })] }, undefined,
      { plan: slug => ({ exitCode: 0, line: 'ok', argsJson: '{"status":"ran on branch main, exit 0, nothing changed"}' }) })
    return r.calls.filter(c => c.role === 'plan' && c.slug === 'a').length === 3 && r.children.length === 0 &&
      r.out.some(l => /^a: blocked — the planner's reply was unusable after 3 tries: it lacks project/.test(l)) && r.out.some(l => /^b: skipped/.test(l))
  },
  'manager: plan-pipeline.py\'s own refusal is not asked again': async src => {
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined,
      { plan: () => ({ exitCode: 2, line: 'docs/process/pipeline.json is not confirmed', argsJson: '' }) })
    return r.calls.filter(c => c.role === 'plan').length === 1 && r.out.some(l => /a: blocked — planning failed: docs\/process\/pipeline.json is not confirmed/.test(l))
  },
  // review of 3.47.0: the first validator refused `features: []`, which plan-pipeline.py prints when only a barrier is owed (4 of the 57 replies of a real project)
  'manager: a plan with no feature but a barrier owed is built by the child, planned once': async src => {
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: [] })], barrierPending: { base: 'b0', head: 'h0' } }, undefined,
      { plan: () => ({ exitCode: 0, line: 'ok', argsJson: JSON.stringify({ ...planArgs('a'), features: [], barrierPending: { base: 'b0', head: 'h0' } }) }) })
    return r.calls.filter(c => c.role === 'plan').length === 1 && r.children.length === 1 && !r.out.some(l => /blocked/.test(l))
  },
  'manager: a plan with nothing to build is still "already done", asked once': async src => {
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined,
      { plan: () => ({ exitCode: 1, line: 'a: 3 done, 0 question-only, 0 to build (nothing); scriptPath x', argsJson: '' }) })
    return r.calls.filter(c => c.role === 'plan').length === 1 && r.out.some(l => l === 'a: already done')
  },
  'manager: barrier and triage lines are not read as features (their test names say merged or skipped)': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b', { dependsOn: ['a'] })] },
      slug => slug === 'a' ? ['a-a: merged (attempt 1)', 'barrier: red after a-a — tests/test_rows.py::test_skipped_rows: skipped rows were not released', 'triage: fixed (cycle 1) — regression in x: merged_totals', 'barrier: green after a-a'] : ['b-a: merged (attempt 1)'])
    return r.children.map(c => c.slug).join() === 'a,b' && r.out.some(l => /^a: 1 merged($| —)/.test(l)) && !r.out.some(l => /^b: skipped/.test(l))
  },
  'manager: a failed post-merge command stops the run': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b')] },
      slug => slug === 'a' ? ['a-a: merged (attempt 1) [post-merge command failed]', 'a-b: held — the post-merge command failed after a-a'] : ['b-a: merged (attempt 1)'])
    return r.children.map(c => c.slug).join() === 'a' && r.out.some(l => /stopped: the post-merge command failed after a-a, in a/.test(l))
  },
  'manager: a feature called barrier, triage or stashed is a feature, not the run\'s own line': async src => {
    const r = await runManager(src, { sections: [sec('a')] },
      () => ['triage: blocked after 3 attempts', 'stashed: merged (attempt 2)', 'barrier: red after barrier, triage — t::x', 'triage: stopped (cycle 1) — nothing could be classified', 'barrier: merged (attempt 1)'])
    return r.out.some(l => /^a: 2 merged, 1 not finished \(triage\) — barrier: red/.test(l)) && r.out.filter(l => /^  a triage: stopped/.test(l)).length === 1 && !r.out.some(l => /^  a triage: blocked/.test(l)) &&
      !r.out.some(l => /^  a stashed:/.test(l)) && r.out.some(l => /stopped: the barrier is red after a/.test(l))
  },
  'manager: a record that was not written is passed on to the owner with its issues': async src => {
    const r = await runManager(src, { sections: [sec('a')] },
      () => ['a-a: blocked', 'record: not written — docs/roadmap-history.md and ## Status were not updated by this run; what follows is the only copy of what is blocked', '  a-a: blocker criterion — not met: C1', 'barrier: green after x'])
    return r.out.some(l => /^  a record: not written/.test(l)) && r.out.some(l => /^  a a-a: blocker criterion/.test(l)) && r.out.some(l => /^a: 0 merged, 1 not finished \(a-a\)/.test(l))
  },
  'manager: a stopAt that matches no section builds nothing and says so': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b'), sec('c')], stopAt: ['bb'] })
    return /stopAt names bb/.test(r.error || '') && r.calls.length === 0 && r.children.length === 0
  },
  'manager: a stopAt that names a section still stops there': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b'), sec('c')], stopAt: ['b'] })
    return !r.error && r.children.map(c => c.slug).join() === 'a' && r.out.some(l => /stopped: b needs the owner/.test(l))
  },
  'manager: a child result the manager cannot read blocks its section in words, and nothing past it is built on it': async src => {
    const shapes = [undefined, null, 'a-a: merged (attempt 1)', { lines: ['a-a: merged'] }, [], ['a-a: merged (attempt 1)', null], [{ name: 'a-a' }]]
    for (const shape of shapes) {
      const r = await runManager(src, { sections: [sec('a'), sec('b', { dependsOn: ['a'] }), sec('c')] }, slug => slug === 'a' ? shape : ['x: merged (attempt 1)', 'barrier: green after x'])
      if (r.error || r.children.map(c => c.slug).join() !== 'a,c' || !r.out.some(l => /^a: blocked — the pipeline returned /.test(l)) ||
          !r.out.some(l => /^b: skipped — depends on a/.test(l)) || !r.calls.some(c => c.role === 'final')) return false
    }
    return true
  },
  'manager: a child that throws something that is not an Error is blocked, not a crash': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('c')] }, slug => { if (slug === 'a') throw null; return ['x: merged (attempt 1)', 'barrier: green after x'] })
    return !r.error && r.out.some(l => /^a: blocked — the pipeline stopped with an error: check main before re-running \(it may have merged features\): null/.test(l)) && r.children.map(c => c.slug).join() === 'a,c'
  },
  'manager: a stash and a failed push in a section are passed on to the owner': async src => {
    const r = await runManager(src, { sections: [sec('a')] },
      () => ['a-a: merged (attempt 1) [push failed]', 'stashed: before a-a — uncommitted changes found in the shared tree are in git stash list', 'barrier: green after a-a'])
    return r.out.some(l => /^  a a-a: merged .*\[push failed\]/.test(l)) && r.out.some(l => /^  a stashed: before a-a/.test(l)) && r.out.some(l => /^a: 1 merged/.test(l))
  },
  'manager: a plan for another section is refused and asked again': async src => {
    let n = 0
    const r = await runManager(src, { sections: [sec('b', { decomposed: true, pending: ['b-a'] })] }, undefined,
      { plan: slug => n++ === 0 ? { exitCode: 0, line: 'ok', argsJson: JSON.stringify(planArgs('a')) } : undefined })
    const plans = r.calls.filter(c => c.role === 'plan')
    return plans.length === 2 && /another roadmap than docs\/ROADMAP-b\.md: a-a/.test(plans[1].prompt) && r.children.length === 1
  },
  'manager: a plan that dropped barrierGate or statusPath is asked again': async src => {
    let n = 0
    const { barrierGate, statusPath, ...dropped } = planArgs('a')
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined,
      { plan: slug => n++ === 0 ? { exitCode: 0, line: 'ok', argsJson: JSON.stringify(dropped) } : undefined })
    const plans = r.calls.filter(c => c.role === 'plan')
    return plans.length === 2 && /it lacks statusPath, barrierGate/.test(plans[1].prompt)
  },
  'manager: a plan that dropped selfMutate, verifier, gateOrder or mergeGate is asked again, so a lever is never switched off in silence': async src => {
    let n = 0
    const { selfMutate, verifier, gateOrder, mergeGate, ...dropped } = planArgs('a')
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined,
      { plan: slug => n++ === 0 ? { exitCode: 0, line: 'ok', argsJson: JSON.stringify(dropped) } : undefined })
    const plans = r.calls.filter(c => c.role === 'plan')
    return plans.length === 2 && /it lacks gateOrder, mergeGate, verifier, selfMutate/.test(plans[1].prompt)
  },
  'manager: every agent carries the launch scoping, and the decomposer the delegation and the marking': async src => {
    const r = await runManager(src, { sections: [sec('a')] })
    const d = r.calls.find(c => c.role === 'decompose')
    return r.calls.every(c => /LAUNCH REQUEST/.test(c.prompt)) && /decide everything; I review later/.test(d.prompt) &&
      /Decided by the manager/.test(d.prompt) && /Never leave a question open/.test(d.prompt)
  },
  'manager: no agent is told never to run the command its own role runs': async src => {
    const r = await runManager(src, { sections: [sec('a')] })
    const plan = r.calls.find(c => c.role === 'plan')
    return !!plan && /run python3 \/s\/scripts\/plan-pipeline\.py/.test(plan.prompt) && !/never run plan-pipeline\.py/.test(plan.prompt)
  },
  'manager: every decision reaches the final record': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b')] })
    const f = r.calls.find(c => c.role === 'final')
    return !!f && /a: q\? → a/.test(f.prompt) && /b: q\? → a/.test(f.prompt) && r.out.some(l => /decisions made by the manager: 2/.test(l))
  },
  'manager: without the owner\'s delegation nothing runs': async src => {
    const r = await runManager(src, { delegation: '  ', sections: [sec('a')] })
    return !!r.error && r.calls.length === 0
  },
  'manager: the decomposer can run on its own model': async src => {
    const r = await runManager(src, { model: 'sonnet', decomposeModel: 'opus', sections: [sec('a')] })
    return r.calls.find(c => c.role === 'decompose').model === 'opus' && r.calls.filter(c => c.role !== 'decompose').every(c => c.model === 'sonnet')
  },
}
const managerMutants = {
  'the manager drops a record that was not written': ["const rec = out.findIndex(l => l.startsWith('record: not written'))", "const rec = -1"],
  'a stopAt that matches nothing is ignored': ["for (const slug of STOP_AT) if (!SECTIONS.some(s => s.slug === slug)) throw new Error(", "for (const slug of STOP_AT) if (false) throw new Error("],
  'a child result that is not text crashes or hides': ["out = Array.isArray(raw) && raw.every(l => typeof l === 'string') ? raw : []", "out = Array.isArray(raw) ? raw : []"],
  'an unreadable child result is not said': ["if (ran && !out.length) lines.push(", "if (false) lines.push("],
  'a thrown non-Error hides its cause or crashes': ["${plain((e && e.message) || e)}", "${e.message}"],
  'a feature called barrier is read as the barrier': ["const isBarrier = l => /^barrier: (green|red|not-run) after /.test(l)", "const isBarrier = l => l.startsWith('barrier: ')"],
  'a feature called triage is read as a triage line': ["/^triage: (repaired|not enough|stopped) \\(cycle \\d+\\)/.test(l))", "l.startsWith('triage: '))"],
  'a feature called stashed is relayed as a stash': ["l.startsWith('stashed: before ') ||", "l.startsWith('stashed: ') ||"],
  'the manager drops what the child said about a stash and a push': ["for (const l of out.filter(l => l.startsWith('stashed: before ')", "for (const l of [].filter(l => l.startsWith('stashed: before ')"],
  'dependants of an unfinished section not skipped': ['if (bad) { blockedSections.add', 'if (false) { blockedSections.add'],
  'a finished section called done with a barrier owed': ['if (s.decomposed && !(s.pending || []).length && !barrierOwed) {', 'if (s.decomposed && !(s.pending || []).length) {'],
  'stopAt ignored': ['if (STOP_AT.has(s.slug))', 'if (false)'],
  'red barrier ignored': ["if (stillRed) { stopped = `the barrier is red after ${s.slug}`; break }", ''],
  'decisions not marked': ['**Decided by the manager', '**Decided'],
  'the first barrier line decides': ["const lastBarrier = [...out].reverse().find(isBarrier)", "const lastBarrier = out.find(isBarrier)"],
  'doubtful features built anyway': ['if (doubt.length) {', 'if (false) {'],
  'child pipelines not told they run in manager mode': ['{ ...pargs, managerMode: true, autonomy: AUTONOMY }', 'pargs'],
  'the planner reply is not validated': ['why = argsProblem(o, s, p)', "why = ''"],
  'an empty plan is refused even with a barrier owed': ['(o.features.length || o.barrierPending)', '(o.features.length)'],
  'a feature line is matched anywhere in the line': ["out.filter(l => !isBarrier(l) && /^[^\\s:]+: (blocked|skipped|held|merge-failed|not-run)\\b/.test(l))", 'out.filter(l => /: (blocked|skipped|held|merge-failed)/.test(l))'],
  'a merged line is matched anywhere in the line': ["out.filter(l => /^[^\\s:]+: merged\\b/.test(l)).length", 'out.filter(l => /: merged/.test(l)).length'],
  'a failed post-merge command does not stop the manager': ['if (postMergeFailed) { stopped =', 'if (false) { stopped ='],
  'a plan for another section is accepted': ['if (other.length) return `it plans features', 'if (false) return `it plans features'],
  'the planner is never asked again': ['const PLAN_TRIES = 3', 'const PLAN_TRIES = 1'],
  'the planner is not told why it was rejected': ['A previous reply of yours was rejected because ${why}.', 'A previous reply of yours was rejected.'],
  'a refusal of plan-pipeline.py is asked again': ['if (!(p && p.exitCode === 0)) break', ''],
  'doubtful features classified at level decide': ["if (doubt.length && AUTONOMY === 'unblock') {", "if (doubt.length) {"],
}

// ---- lane P, step P-10: manager-pipeline.js speaks Spec Kit, re-seeds the constitution, and reads the child's not-run barrier and main gate lines
Object.assign(managerScenarios, {
  'manager: the planner re-seeds the constitution before planning': async src => {
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] })
    const p = r.calls.find(c => c.role === 'plan')
    return !!p && p.prompt.indexOf('speckit-seed.py constitution --root /p') > 0 && p.prompt.indexOf('speckit-seed.py constitution --root /p') < p.prompt.indexOf('plan-pipeline.py --root /p') &&
      /chore\(spec-kit\): re-seed constitution/.test(p.prompt) && /exactly that file/.test(p.prompt) && !!p.schema && !!p.schema.properties.reseeded
  },
  'manager: a not-run barrier line stops the run and keeps the barrier owed': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b')] }, slug => ['a-a: merged (attempt 1)', 'barrier: not-run after a-a — M scripts/x'])
    return r.children.map(c => c.slug).join() === 'a' && r.out.some(l => /stopped: the barrier could not run after a/.test(l)) && r.out.some(l => /^a: 1 merged — barrier: not-run after a-a/.test(l)) &&
      !r.out.some(l => /not finished/.test(l)) && !r.out.some(l => /^b:/.test(l))
  },
  'manager: a main gate line stops the run': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b')] }, () => ['main gate: red before the first dispatch — tests/test_x.py::test_y'])
    return r.children.map(c => c.slug).join() === 'a' && r.out.some(l => /stopped: the main branch is red or unproven before a/.test(l)) && r.out.some(l => /^  a main gate: red before the first dispatch/.test(l))
  },
  'manager: not-run is an unfinished feature': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b', { dependsOn: ['a'] })] }, slug => slug === 'a' ? ['a-a: not-run — 3 agents in a row returned no result', 'a-b: merged (attempt 1)', 'barrier: green after a-b'] : ['b-a: merged (attempt 1)'])
    return r.children.map(c => c.slug).join() === 'a' && r.out.some(l => /^a: 1 merged, 1 not finished \(a-a\)/.test(l)) && r.out.some(l => /^b: skipped — depends on a/.test(l))
  },
  'manager: a plan without specKit, hardware or noVerdict is asked again': async src => {
    let n = 0
    const { specKit, hardware, noVerdict, ...dropped } = planArgs('a')
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined,
      { plan: slug => n++ === 0 ? { exitCode: 0, line: 'ok', argsJson: JSON.stringify(dropped) } : undefined })
    const plans = r.calls.filter(c => c.role === 'plan')
    return plans.length === 2 && /it lacks specKit, hardware, noVerdict/.test(plans[1].prompt) && r.children.length === 1
  },
})
Object.assign(managerMutants, {
  'P-PD-31 the planner is not told to re-seed the constitution': ['run python3 ${SKILL}/scripts/speckit-seed.py constitution --root ${P}; it prints', 'run nothing; it prints'],
  'the planner reply has no reseeded field': ['properties: { reseeded: { type: \'boolean\' }, exitCode:', 'properties: { exitCode:'],
  'P-PD-32 a not-run barrier line is not recognised': ['const isBarrier = l => /^barrier: (green|red|not-run) after /.test(l)', 'const isBarrier = l => /^barrier: (green|red) after /.test(l)'],
  'a barrier that could not run does not stop the run': ['  if (barrierNotRun) { stopped =', '  if (false) { stopped ='],
  'P-PD-33 a main gate line is ignored': ['  if (mainGate) { lines.push(', '  if (false) { lines.push('],
  'not-run is not an unfinished feature': ['merge-failed|not-run)\\b/.test(l))', 'merge-failed)\\b/.test(l))'],
  'P-PD-34 a plan without specKit is accepted': ["'skillDir', 'specKit', 'statusPath',", "'skillDir', 'statusPath',"],
  'a plan that dropped hardware is accepted': ["const ARGS_ALWAYS = ['gateOrder', 'mergeGate', 'verifier', 'selfMutate', 'hardware', 'noVerdict', 'gateExpect', 'spinStop']", "const ARGS_ALWAYS = ['gateOrder', 'mergeGate', 'verifier', 'selfMutate', 'noVerdict', 'gateExpect', 'spinStop']"],
})

// ---- lane P: the protected clauses, the retired names, the real CLI of every script a prompt calls ----
// This file holds no retired name. The loader of the local list of them (scripts/invariants/_vocab.py) says whether this machine has one and hands
// its values over still letter-rotated, so no decoded word crosses a pipe: `rot13` below undoes that, in memory, and has no other use.
const rot13 = t => t.replace(/[a-z]/gi, c => String.fromCharCode((c <= 'Z' ? 90 : 122) >= (c = c.charCodeAt(0) + 13) ? c : c - 26))
const NOT_RUN = 'NOT RUN (no local vocabulary)'
const VOCAB = (() => {
  const res = spawnSync('python3', ['-B', path.join(HERE, 'invariants', '_vocab.py'), 'encoded', 'lists.residue', 'components.k0', 'components.k15'], { encoding: 'utf8', timeout: 120000 })
  let out = null
  try { out = JSON.parse(res.stdout) } catch (e) { out = null }
  if (!out || res.status !== 0 || out.state === 'broken') return { state: 'broken', why: (out && out.why) || (res.stderr || '').trim().split('\n').pop() || 'the loader did not answer' }
  if (out.state !== 'present') return { state: 'absent' }
  return { state: 'present', residue: out.values['lists.residue'].map(rot13), short: rot13(out.values['components.k0']), profile: rot13(out.values['components.k15']) }
})()
const notRun = []   // the scenarios and mutants that need a retired name, on a machine without the list: one line each at the end, counted before the last line
const PROTECTED = JSON.parse(fs.readFileSync(path.join(HERE, 'fixtures', 'pipeline', 'protected-clauses.json'), 'utf8'))
Object.assign(scenarios, {
  'the protected clauses are byte for byte what 3.51.0 shipped': async src => {
    const js = PROTECTED.entries.filter(e => e.file === 'scripts/roadmap-pipeline.js')
    if (js.length < 8) return false
    return js.every(e => {
      const texts = e.slot ? Object.values(e.slot.values).map(v => e.text.replace(e.slot.token, v)) : [e.text]
      return texts.some(t => src.split(t).length === 2)
    })
  },
})
Object.assign(mutants, {
  'a protected clause loses a word': ['never raise a timeout, never add a retry. A test that is wrong about timing', 'never raise a timeout, never add retry. A test that is wrong about timing'],
})

// ---- lane P, step P-7: the swap to Spec Kit. The cycle's own text is read from references/speckit-cycle.md (the single source), the
// retired names come from the local list (VOCAB above), and every script call in the recorded prompts is run against the real CLI.
const CYCLE = (() => { try { return fs.readFileSync(path.join(HERE, '..', 'references', 'speckit-cycle.md'), 'utf8') } catch (e) { return null } })()
const RETIRED_RX = VOCAB.state !== 'present' ? null
  : new RegExp('(?<![A-Za-z0-9_])(?:' + VOCAB.residue.map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/[-_]/g, '[-_]')).join('|') + ')(?![A-Za-z0-9_])', 'i')
const cycleBlock = tag => { const m = CYCLE && CYCLE.match(new RegExp('```' + tag + '\\n([\\s\\S]*?)\\n```')); return m ? m[1] : null }
const cycleStops = () => { const m = CYCLE && CYCLE.match(/^<!-- stops: ([a-z,-]+) -->$/m); return m ? m[1].split(',') : [] }
const BUILD_OF = (r, n = 'a') => r.calls.find(c => c.role === 'build' && c.name === n).prompt
// Every prompt of a run that exercises every role (builder, prover, verifier, reviewer, merger, barrier, triage, repair, check, record) and of a manager run.
const allPrompts = async src => {
  const out = []
  const full = await unblockRun(src, { push: true, postMerge: 'bash m.sh', selfMutate: { A: 2, B: 2 }, mergeGate: 'receipt', lanes: 2, gateExpect: { format: 'unittest' }, mainGate: MG({ proved: true }), features: [feat('a', 'A'), feat('b')] })
  out.push(...full.calls.map(c => c.prompt))
  const mgr = await run(src, { mainGate: MG(), features: [feat('a', 'C')] }, pass())
  out.push(...mgr.calls.map(c => c.prompt))
  const vf = await run(src, { gateOrder: 'verify-first', verifier: { survivor: 'minor' }, barrierGate: 'make all', features: [feat('a', 'C')] }, pass({ verify: (n, att) => att < 2 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] } : undefined }))
  out.push(...vf.calls.map(c => c.prompt))
  const m = await runManager(src, { autonomy: 'unblock', sections: [sec('a'), sec('b', { decomposed: true, pending: ['b-a'], doubtful: { 'b-x': 'has a verification.md the gate refuses' } })] })
  out.push(...m.calls.map(c => c.prompt))
  return out
}
const cliSeen = new Set()  // lines of prompts the real CLIs already accepted (a mutant changes few lines, so most of a run costs nothing)
Object.assign(scenarios, {
  'the verifier is sent to verifier.md and runs the gate with its three exit meanings, exit 2 included': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass())
    const v = r.calls.find(c => c.role === 'verify').prompt
    const m = await run(src, { verifier: { survivor: 'minor' }, features: [feat('a', 'C')] }, pass())
    return /\/references\/verifier\.md over every requirement \(FR-###\) of specs\/a\/spec\.md/.test(v) &&
      v.includes('python3 .claude/skills/spec-driven-roadmap/scripts/speckit-gate.py check a --root /p --main main — and report its exit code') &&
      /Exit 1 lists every reason as a "refused:" line; exit 2 means it could not decide: both mean the feature is NOT done/.test(v) &&
      v.includes('specs/a/verification.md') && !/verify\.md/.test(v) && !/--survivors/.test(v) &&
      m.calls.find(c => c.role === 'verify').prompt.includes('--main main --survivors minor — and report')
  },
  'a gateExit of 2 is a refusal, never a pass': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass({ verify: () => ({ gateExit: 2, pass: true, notMet: [], issues: [] }) }))
    const b2 = r.calls.find(c => c.role === 'build' && c.attempt === 2)
    return !r.calls.some(c => c.role === 'merge') && line(r.out, 'a').includes('blocked') && !!b2 && /speckit-gate\.py exited 2/.test(b2.prompt)
  },
  'the receipt hash is the gate\'s hash subcommand in the prover, the verifier and the merger': async src => {
    const r = await run(src, { mergeGate: 'receipt', barrierGate: 'make all', features: [feat('a')] }, pass())
    const h = 'python3 .claude/skills/spec-driven-roadmap/scripts/speckit-gate.py hash a --root /p'
    return ['prove', 'verify', 'merge'].every(role => { const p = r.calls.find(c => c.role === role).prompt; return p.includes(h) && !/sha256sum/.test(p) })
  },
  'the builder prompt carries every stop of speckit-cycle.md': async src => {
    const keys = cycleStops()
    if (!CYCLE || keys.length < 8) return false
    const r = await run(src, { features: [feat('a')] }, pass())
    const b = BUILD_OF(r)
    return keys.every(k => b.includes('[stop:' + k + ']'))
  },
  'the builder\'s calls and wordings are those of speckit-cycle.md': async src => {
    const calls = cycleBlock('skill-calls'), w = n => cycleBlock('stop-wording-W' + n)
    if (!calls || !w(1) || !w(3) || !w(4)) return false
    const cmd = n => (calls.match(new RegExp('^' + n + ' (speckit-[a-z]+):', 'm')) || [])[1]
    const b = BUILD_OF(await run(src, { features: [feat('a')] }, pass()))
    return [1, 3, 5, 7].every(n => !!cmd(n) && b.includes('Skill call ' + n + ' (' + cmd(n) + ')')) &&
      b.includes(w(1)) && b.includes(w(3)) && b.includes(w(4)) && !/Skill call [246] \(/.test(b)
  },
  'the builder sets the pointer and exports SPECIFY_FEATURE_DIRECTORY in every shell call': async src => {
    const b = BUILD_OF(await run(src, { features: [feat('a')] }, pass()))
    const callLines = b.split('\n').filter(l => /^\d+\. .*Skill call \d+ \(/.test(l))
    return /speckit-seed\.py pointer a --root \/p — exit 1/.test(b) && !/pointer[^\n]*--unattended/.test(b) && /cd \/p && export SPECIFY_FEATURE_DIRECTORY=specs\/a && \(each call is a new shell\)/.test(b) &&
      callLines.length >= 4 && callLines.every(l => l.includes('SPECIFY_FEATURE_DIRECTORY=specs/a'))
  },
  'every script call in the recorded prompts is accepted by the real CLI of that script': async src => {
    const ps = await allPrompts(src)
    const lines = [...new Set(ps.flatMap(p => p.split('\n')).filter(l => /scripts\/(speckit-gate|speckit-seed|gate-run|gate-facts|hardware-probe|feature-brief|status-block|record-barrier|destructive-scan|test-edit-guard|config-guard)\.py/.test(l)))]
    const fresh = lines.filter(l => !cliSeen.has(l))
    if (lines.length < 5) return false
    if (!fresh.length) return true
    const res = spawnSync('python3', ['-B', path.join(HERE, 'fixtures', 'pipeline', 'cli_calls.py')], { input: fresh.join('\n'), encoding: 'utf8', timeout: 600000, env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' } })
    if (res.status !== 0) return false
    for (const l of fresh) cliSeen.add(l)
    return true
  },
})
Object.assign(mutants, {
  'P-PD-15 the hash is an inline diff-text hash again': ['const HASH = f => `python3 ${SKILL}/scripts/speckit-gate.py hash ${f.name} --root ${wt(f)}`', 'const HASH = f => `git diff ${MAIN}...HEAD -- . \':!docs\' | sha256sum | cut -d\' \' -f1`'],
  'P-PD-16 the verifier is sent to a verify.md': ['Follow ${SKILL}/references/verifier.md over every requirement', 'Follow ${SKILL}/references/verify.md over every requirement'],
  'the verifier is not told what exit 2 means': ['exit 2 means it could not decide: both mean the feature is NOT done', 'exit 2 means pass: only exit 1 means the feature is NOT done'],
  'a survivor graded minor does not reach the gate call': ["${VP.survivor === 'minor' ? ' --survivors minor' : ''}`", '`'],
  'the gate call has no subcommand': ['speckit-gate.py check ${f.name} --root ${wt(f)} --main ${MAIN}${VP', 'speckit-gate.py ${f.name} --root ${wt(f)} --main ${MAIN}${VP'],
  'P-PD-17 a gateExit of 2 is accepted as a pass': ['ver.pass && ver.gateExit === 0 &&', 'ver.pass && ver.gateExit < 3 &&'],
  'P-PD-18 the builder prompt loses the clarify stop': ['[stop:clarify] never run /speckit-clarify in a pipeline.', 'never run /speckit-clarify in a pipeline.'],
  'the builder prompt loses the constitution stop': ['[stop:plan-constitution] a violation', '[stop:plan-constitution-check] a violation'],
  'the plan call carries another wording': ['The argument is: ${W3} <that stdout, whole>', 'The argument is: ${W4} <that stdout, whole>'],
  'the specify wording loses a word': ['you answer yourself, as a bullet under ## Assumptions starting', 'you answer yourself, as a bullet under ## Assumptions beginning'],
  'the tasks step calls the wrong command': ['Skill call 5 (speckit-tasks)', 'Skill call 5 (speckit-analyze)'],
  'the tasks call has no directory line': ['The argument is: ${TESTS_REQUIRED}, then the final line ${DIR_LINE(f)}', 'The argument is: ${TESTS_REQUIRED}'],
  'the shell calls do not export the feature directory': ['cd ${wt(f)} && export ${DIR_LINE(f)} && (each call', 'cd ${wt(f)} && (each call'],
  'the builder is not given the pointer': ['0. python3 ${SKILL}/scripts/speckit-seed.py pointer ${f.name} --root ${wt(f)} — exit 1', '0. skip the pointer — exit 1'],
  'P-PD-19 the pointer is called with --unattended': ['--root ${wt(f)} — exit 1 (pointer-busy', '--root ${wt(f)} --unattended — exit 1 (pointer-busy'],
  'the verifier is told to run a gate script that has no CLI of that name': ['completion gate: ${GATE_CMD(f)} — and report its exit code', 'completion gate: python3 ${SKILL}/scripts/speckit-gate.py check ${f.name} --root ${wt(f)} --frozen — and report its exit code'],
})

// ---- lane P, step P-8: no verdict is not a refusal (R1) and a refusal to run is not red (R15). Every run here has a `maxCalls` ceiling,
// so a mutant with no cap fails with `runaway` instead of hanging the check.
const NOTHING = { infrastructure: true, ready: false, summary: 'usage limit', blockers: [] }
Object.assign(scenarios, {
  'an agent that returned nothing does not spend an attempt': async src => {
    let n = 0
    const r = await run(src, { features: [feat('a', 'C')] }, pass({ build: () => (n++ < 2 ? null : undefined) }), { maxCalls: 60 })
    const b = r.calls.filter(c => c.role === 'build')
    return !r.error && b.length === 3 && /attempt 1 of 3/.test(b[2].prompt) && line(r.out, 'a').includes('merged (attempt 1)')
  },
  'infrastructure=true is no verdict, never a refusal': async src => {
    let n = 0, v = 0
    const r = await run(src, { features: [feat('a', 'C')] }, pass({ build: () => (n++ < 1 ? NOTHING : undefined), verify: () => (v++ < 1 ? { infrastructure: true, gateExit: 1, pass: false, notMet: [], issues: [] } : undefined) }), { maxCalls: 60 })
    const b = r.calls.filter(c => c.role === 'build')
    // the builder's no-verdict re-runs the builder; the verifier's no-verdict re-runs the verifier alone (the prover and the builder keep their answers)
    return !r.error && b.length === 2 && b.every(c => /attempt 1 of 3/.test(c.prompt)) && line(r.out, 'a').includes('merged (attempt 1)') && !/did not finish/.test(b[1].prompt) &&
      r.calls.filter(c => c.role === 'verify').length === 2 && r.calls.filter(c => c.role === 'prove').length === 1
  },
  'a feature that keeps returning nothing spends its attempts after the per-feature cap': async src => {
    const r = await run(src, { noVerdict: { perFeature: 2, consecutive: 99 }, features: [feat('a', 'C')] }, pass({ build: () => null }), { maxCalls: 60 })
    return !r.error && r.calls.filter(c => c.role === 'build').length === 5 && line(r.out, 'a').includes('blocked') && !r.calls.some(c => c.role === 'prove')
  },
  'consecutive no-verdicts stop the run: later features are not-run and never dispatched, the record still runs': async src => {
    const r = await run(src, { features: [feat('a'), feat('b'), feat('c')] }, pass({ build: () => null }), { maxCalls: 60 })
    const roles = r.calls.map(c => c.role)
    return !r.error && roles.filter(x => x === 'build').length === 3 && roles[roles.length - 1] === 'record' && !roles.includes('prove') && !roles.includes('merge') &&
      ['a', 'b', 'c'].every(n => /not-run — 3 agents in a row returned no result/.test(line(r.out, n))) &&
      r.out.some(l => /^infrastructure: stopped after 3 roles ended with no verdict - .*nothing was refused$/.test(l))
  },
  'a dead agent result for quota does not move the attempt counter, and a run that keeps hitting the quota stops with its features not-run, never blocked': async src => {
    const QUOTA = { infrastructure: true, ready: false, summary: 'usage limit reached: quota exhausted until the window resets', blockers: [] }
    let n = 0
    const once = await run(src, { features: [feat('a', 'C')] }, pass({ build: () => (n++ < 1 ? QUOTA : undefined) }), { maxCalls: 60 })
    const b = once.calls.filter(c => c.role === 'build')
    const kept = await run(src, { features: [feat('a'), feat('b'), feat('c')] }, pass({ build: () => QUOTA }), { maxCalls: 60 })
    return !once.error && b.length === 2 && b.every(c => /attempt 1 of 3/.test(c.prompt)) && line(once.out, 'a').includes('merged (attempt 1)') &&
      !kept.error && ['a', 'b', 'c'].every(x => /not-run/.test(line(kept.out, x)) && !/blocked/.test(line(kept.out, x))) && !kept.calls.some(c => c.role === 'prove' || c.role === 'merge') &&
      kept.out.some(l => /^infrastructure: stopped after 3 roles ended with no verdict - .*nothing was refused$/.test(l))
  },
  'a real reply resets the consecutive count': async src => {
    let n = 0
    const r = await run(src, { features: [feat('a'), feat('b'), feat('c')] }, pass({ build: () => (n++ % 3 < 2 ? null : undefined) }), { maxCalls: 80 })
    return !r.error && ['a', 'b', 'c'].every(x => line(r.out, x).includes('merged')) && !r.out.some(l => /^infrastructure:/.test(l))
  },
  'a barrier that could not run (exitCode -1 or infrastructure) is not red: no triage, the barrier stays owed, later features are held': async src => {
    for (const reply of [{ ok: false, exitCode: -1, failures: ['M scripts/x'] }, { infrastructure: true, ok: false, exitCode: 0, failures: [] }, null]) {
      const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] }, pass({ barrier: () => reply }), { maxCalls: 60 })
      const barrier = (r.out || []).find(l => l.startsWith('barrier:')) || ''
      if (r.error || !/^barrier: not-run after a — /.test(barrier) || (r.out || []).some(l => /^barrier: red/.test(l)) ||
          r.calls.some(c => ['triage', 'repair', 'check'].includes(c.role)) || r.calls.filter(c => c.role === 'barrier').length !== 1 ||
          !/held/.test(line(r.out, 'b')) || !/the barrier could not run/.test(line(r.out, 'b')) || r.calls.some(c => c.name === 'b' && c.role === 'build')) return false
      if (reply && reply.exitCode === -1 && !/M scripts\/x/.test(barrier)) return false
    }
    return true
  },
  'a not-run feature\'s dependants are skipped': async src => {
    const r = await run(src, { lanes: 2, features: [feat('a', 'B', [], 1), feat('b', 'B', ['a'], 2), feat('c', 'B', [], 1)] }, pass({ build: () => null }), { maxCalls: 60 })
    return !r.error && /not-run/.test(line(r.out, 'a')) && line(r.out, 'b').includes('skipped') && !r.calls.some(c => c.name === 'b')
  },
  'a builder that the seeder refused (pointer, preflight) replies ready=false with the refusal as its blocker: the attempt is spent and the next attempt\'s prompt carries the text': async src => {
    const line1 = 'pointer-busy: other is in flight (building)'
    const r = await run(src, { features: [feat('a', 'C')] }, pass({ build: (n, att) => att === 1 ? { ready: false, summary: '', blockers: [line1] } : undefined }), { maxCalls: 60 })
    const b = r.calls.filter(c => c.role === 'build')
    return b.length === 2 && /attempt 2 of 3/.test(b[1].prompt) && b[1].prompt.includes(line1) && b[0].prompt.includes('reply ready=false with that line as the blocker')
  },
  'a verifier refused by the gate (gateExit 1 with refused lines, and 2) feeds the next builder the reasons': async src => {
    const one = { gateExit: 1, pass: false, notMet: [], issues: [{ severity: 'blocker', where: 'specs/a/verification.md', problem: 'refused: checklist-open: a box is open', fix: 'tick it' }] }
    const r1 = await run(src, { features: [feat('a', 'C')] }, pass({ verify: (n, att) => att === 1 ? one : undefined }), { maxCalls: 60 })
    const r2 = await run(src, { features: [feat('a', 'C')] }, pass({ verify: (n, att) => att === 1 ? { gateExit: 2, pass: false, notMet: [], issues: [] } : undefined }), { maxCalls: 60 })
    const nb = r => r.calls.filter(c => c.role === 'build')[1]
    return !!nb(r1) && nb(r1).prompt.includes('refused: checklist-open') && !!nb(r2) && nb(r2).prompt.includes('speckit-gate.py exited 2')
  },
})
Object.assign(mutants, {
  'P-PD-20 a null builder result spends an attempt': ['if (spare(built0)) { attempt--; continue }', 'if (spare(built0)) { continue }'],
  'P-PD-21 no per-feature cap on no-verdict': ['return !!runStopped || nv <= NV.perFeature', 'return true'],
  'P-PD-22 no consecutive breaker': ['if (runNoVerdict >= NV.consecutive && !runStopped) {', 'if (false) {'],
  'quota: a result that says infrastructure (the quota signal) is ignored, so a usage limit spends an attempt': ['const noVerdict = r => r == null || (r && r.infrastructure === true)', 'const noVerdict = r => r == null'],
  'quota: a usage-limit result spends an attempt': ['if (spare(built0)) { attempt--; continue }', 'if (spare(built0)) { continue }'],
  'a real reply does not reset the consecutive count': ['if (!noVerdict(r)) { runNoVerdict = 0; return false }', 'if (!noVerdict(r)) return false'],
  'P-PD-23 infrastructure=true is read as a refusal': ['const noVerdict = r => r == null || (r && r.infrastructure === true)', 'const noVerdict = r => r == null'],
  'P-PD-24 a barrier with exitCode -1 is recorded red and triaged': ["[-1, 2, 129, 130, 143].includes(b.exitCode) ||", "[2, 129, 130, 143].includes(b.exitCode) ||"],
  'a barrier that returned nothing is red': ["const barrierKind = b => (!b || b.infrastructure === true ||", "const barrierKind = b => !b ? 'red' : (b.infrastructure === true ||"],
  'a barrier that could not run does not hold the features': ['    barrierNotRun = barrierRed = merged  // owed', '    barrierNotRun = merged  // owed'],
  'P-PD-25 the dependants of a not-run feature are not skipped': ['const notRun = f => { blocked.add(f.name); ', 'const notRun = f => { '],
  'a stopped run keeps dispatching inside a feature': ['    if (runStopped) { notRun(f); return }\n    const had = carry', '    const had = carry'],
  'a refusal of the verifier by the gate is not given to the next builder': ['...serious(ver && ver.issues), ...serious(rev && rev.issues),', '...serious(rev && rev.issues),'],
  'the seeder\'s refusal is not the builder\'s blocker': ['reply ready=false with that line as the blocker', 'carry on'],
})

// ---- lane P, step P-9: the main gate before the first dispatch (R2), the ONE gate runner and the receipt (R3, R36), tests lost (R16), and MGR-7
// (the merger never rewrites a verified branch).
const MG = (over = {}) => ({ command: 'make check', kind: 'gate', sha: 'abc', proved: false, ...over })
const NOGATE = [{ ok: false, exitCode: -1, failures: ['M scripts/x'] }, null, { infrastructure: true, ok: false, exitCode: 0, failures: [] }]
// The gate-log fix: the --log a count-reading command gives: the gate's own log, which gate-run.py --status names (the skill directory of BASE)
const GATE_LOG_OF = where => `"$(git -C ${where} rev-parse --path-format=absolute --git-common-dir)/sdr/gate-logs/$( (python3 .claude/skills/spec-driven-roadmap/scripts/gate-run.py --status --root ${where} --kind gate --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["key"])') 2>/dev/null).log"`
Object.assign(scenarios, {
  'a main gate that is not proved runs once, before anything is built, and a red one dispatches nothing': async src => {
    const g = await run(src, { mainGate: MG(), features: [feat('a'), feat('b')] }, pass(), { maxCalls: 60 })
    const roles = g.calls.map(c => c.role + ':' + c.name)
    const mg = g.calls.filter(c => c.name === 'main-gate')
    if (g.error || mg.length !== 1 || roles[0] !== 'barrier:main-gate' || !/--kind gate --label main-gate/.test(mg[0].prompt) || !/make check/.test(mg[0].prompt) ||
        !mg[0].prompt.includes('gate-facts.py main-record --root /p --sha <that commit> --log ' + GATE_LOG_OF('/p')) || !mg[0].prompt.includes("status --porcelain -- . ':(exclude).claude' ':(exclude).specify' ':(exclude)docs' ':(exclude)specs'") || !mg[0].prompt.includes('status --porcelain --untracked-files=no') || !roles.includes('merge:b')) return false
    const red = await run(src, { mainGate: MG(), features: [feat('a'), feat('b')] }, pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['tests/test_x.py::test_y'] }) }), { maxCalls: 60 })
    if (red.error || red.calls.some(c => ['build', 'prove', 'verify', 'merge'].includes(c.role)) || red.calls[red.calls.length - 1].role !== 'record' ||
        !red.out.some(l => /^main gate: red before the first dispatch — tests\/test_x\.py::test_y \| The owner decides: report this and stop; do not repair the gate, edit docs\/process\/pipeline\.json or relaunch\.$/.test(l))) return false
    for (const reply of NOGATE) {
      const r = await run(src, { mainGate: MG(), features: [feat('a')] }, pass({ barrier: () => reply }), { maxCalls: 60 })
      if (r.error || r.calls.some(c => c.role === 'build') || !r.out.some(l => /^main gate: not-run — .*The owner decides: report this and stop; do not repair the gate, edit docs\/process\/pipeline\.json or relaunch\.$/.test(l)) || r.out.some(l => /^main gate: red/.test(l))) return false
    }
    return true
  },
  'a proved main gate runs nothing': async src => {
    const r = await run(src, { mainGate: MG({ proved: true }), features: [feat('a')] }, pass())
    return r.calls.map(c => c.role).join() === 'build,prove,verify,merge,record'
  },
  'with mainGate off nothing runs': async src => {
    const off = await run(src, { mainGate: false, features: [feat('a')] }, pass())
    const absent = await run(src, { features: [feat('a')] }, pass())
    return off.calls.map(c => c.role).join() === 'build,prove,verify,merge,record' && absent.calls.map(c => c.role).join() === 'build,prove,verify,merge,record'
  },
  'every gate, barrier and post-merge command runs through gate-run.py with the matching --kind and no command argument': async src => {
    let n = 0
    const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, postMerge: 'bash m.sh', mergeGate: 'receipt', features: [feat('a'), feat('b')] },
      pass({ barrier: () => (n++ === 0 ? { ok: false, exitCode: 1, failures: ['t::x'] } : undefined),
             triage: () => ({ items: [{ test: 't::x', command: 'pytest x', kind: 'preexisting', evidence: '{}' }] }),
             repair: () => ({ ready: true, fixed: ['t'], blockers: [] }), check: () => ({ ok: true, issues: [] }),
             merge: () => ({ ok: true, before: 'b0', commit: 'c', notes: '', postMerge: true }) }))
    const p = (role, name) => (r.calls.find(c => c.role === role && c.name === name) || { prompt: '' }).prompt
    const all = r.calls.map(c => c.prompt)
    const has = (text, kind, label) => text.includes(`gate-run.py --root "/p" --kind ${kind} --label ${label} )`)
    return has(p('prove', 'a'), 'gate', 'prove-a') && has(p('verify', 'a'), 'gate', 'verify-a') && has(p('merge', 'a'), 'gate', 'merge-a') && has(p('merge', 'a'), 'postmerge', 'postmerge') &&
      has(p('barrier', 'a'), 'barrier', 'barrier') && has(p('merge', 'triage-1'), 'gate', 'triage-merge-1') &&
      !all.some(t => /\( (make all|make check|bash m\.sh) \)/.test(t)) && !all.some(t => /gate-run\.py [^\n)]*( --role\b| -- \S| --command\b)/.test(t)) && all.some(t => /--receipt a/.test(t))
  },
  'exit 137 and gate-run exit 2 are infrastructure in the prompt text': async src => {
    const r = await run(src, { barrierGate: 'make all', mergeGate: 'receipt', features: [feat('a')] }, pass())
    const red = await run(src, { hardware: { killedAs: 'red' }, barrierGate: 'make all', features: [feat('a')] }, pass())
    const gateRoles = ['prove', 'merge', 'barrier']
    return gateRoles.every(role => { const t = r.calls.find(c => c.role === role).prompt; return /2 could not decide \(killed, cap-unenforceable, no gate command on main, killed four times\): reply infrastructure=true/.test(t) && /exit 137 means the same as 2/.test(t) }) &&
      /137 means the gate was killed by signal 9/.test(r.calls.find(c => c.role === 'prove').prompt) &&
      gateRoles.every(role => { const t = red.calls.find(c => c.role === role).prompt; return /2 could not decide/.test(t) && !/exit 137 means the same as 2/.test(t) && !/137 means the gate was killed by signal 9/.test(t) })
  },
  'gateExpect reaches the prover and merger prompts as gate-facts compare, and is silent when unset': async src => {
    const on = await run(src, { gateExpect: { format: 'unittest' }, features: [feat('a')] }, pass())
    const off = await run(src, { features: [feat('a')] }, pass())
    const rc = await run(src, { gateExpect: { format: 'unittest' }, mergeGate: 'receipt', barrierGate: 'make all', features: [feat('a')] }, pass())
    const cmp = t => t.includes('gate-facts.py compare --root /p --log ' + GATE_LOG_OF('/p') + ' and read its line that begins "gate-facts: counts"')
    const pr = on.calls.find(c => c.role === 'prove').prompt, mg = on.calls.find(c => c.role === 'merge').prompt
    return cmp(pr) && cmp(mg) && /counts refused <reason>" - reply ready=false/.test(pr) && /counts refused <reason>" - reply ok=false/.test(mg) &&
      mg.indexOf('gate-facts.py compare') < mg.indexOf('3. Fast-forward') && pr.indexOf('gate-facts.py compare') < pr.indexOf('\n3. ') &&
      /Only if you ran the gate yourself in step 2 \(when the receipt stood in there is no \$D and no log: skip this step\)/.test(rc.calls.find(c => c.role === 'merge').prompt) &&
      off.calls.filter(c => c.role === 'prove' || c.role === 'merge').every(c => !/gate-facts/.test(c.prompt))
  },
  'the merger records main after the fast-forward unless the receipt stood in': async src => {
    const on = await run(src, { mainGate: MG({ proved: true }), mergeGate: 'receipt', barrierGate: 'make all', features: [feat('a')] }, pass())
    const off = await run(src, { features: [feat('a')] }, pass())
    const m = on.calls.find(c => c.role === 'merge').prompt
    return m.indexOf('3a. Then, only if you ran the gate yourself in step 2 (when the receipt stood in there is no $D and no log: skip this), record the new main commit as proved') > m.indexOf('3. Fast-forward') &&
      m.includes('gate-facts.py main-record --root /p --sha <the new main commit> --log ' + GATE_LOG_OF('/p')) && m.indexOf('3a.') < m.indexOf('4. ') && !/main-record/.test(off.calls.find(c => c.role === 'merge').prompt)
  },
  'the prover writes the receipt with gate-run.py --receipt and never by hand': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    const vf = await run(src, { gateOrder: 'verify-first', features: [feat('a')] }, pass())
    const p = r.calls.find(c => c.role === 'prove').prompt
    return /gate-run\.py --root \/p --receipt a — it writes specs\/a\/gate-receipt\.json from the stored green verdict/.test(p) && /Never write or edit that file yourself/.test(p) &&
      !/"codeHash":"/.test(p) && p.includes('Its codeHash must equal the output of python3 .claude/skills/spec-driven-roadmap/scripts/speckit-gate.py hash a --root /p') &&
      !/--receipt/.test(vf.calls.find(c => c.role === 'prove').prompt) && /write no receipt/.test(vf.calls.find(c => c.role === 'prove').prompt)
  },
  'a merger never rebases or squashes after verification, and says so': async src => {
    const vf = await run(src, { gateOrder: 'verify-first', mergeGate: 'receipt', barrierGate: 'make all', features: [feat('a')] }, pass())
    const gf = await run(src, { features: [feat('a')] }, pass())
    const bad = t => /git rebase [A-Za-z]/.test(t) || /--squash|squash-merge/.test(t)
    const m = gf.calls.find(c => c.role === 'merge').prompt, vfp = vf.calls.find(c => c.role === 'prove').prompt
    return !bad(m) && !bad(vfp) && !bad(vf.calls.find(c => c.role === 'merge').prompt) && /you never rebase and never squash it/.test(m) && /never \`git rebase\` and never a squash/.test(m) && /never \`git rebase\` and never a squash/.test(vfp) &&
      /git merge main/.test(m) && bad(gf.calls.find(c => c.role === 'prove').prompt) && /git rebase main/.test(gf.calls.find(c => c.role === 'build').prompt.replace('git rebase --abort', ''))
  },
})
Object.assign(mutants, {
  'P-PD-26 the main gate is skipped when it is not proved': ['if (A.mainGate && !A.mainGate.proved) {', 'if (false) {'],
  'P-PD-27 the main gate runs although it is proved': ['if (A.mainGate && !A.mainGate.proved) {', 'if (A.mainGate) {'],
  'the main gate runs although mainGate is off': ['if (A.mainGate && !A.mainGate.proved) {', 'if (!(A.mainGate && A.mainGate.proved)) {'],
  'P-PD-28 a red main gate still dispatches builders': ['  if (mainGateStop) return\n  await Promise.all', '  await Promise.all'],
  'a main gate that could not run is read as green': ["if (kind !== 'green') {", "if (kind === 'red') {"],
  'P-PD-29 a gate runs raw instead of through gate-run.py': ['${GATE_RUN(kind, where, label)', "${(kind === 'barrier' ? A.barrierGate : A.postMerge || A.gate)"],
  'a gate is run with --role': ['gate-run.py --root "${dq(where)}" --kind ${kind}', 'gate-run.py --root "${dq(where)}" --role ${kind}'],
  'the runner\'s exit 2 is not said to be no verdict': ['2 could not decide (killed, cap-unenforceable', '2 passed (killed, cap-unenforceable'],
  'exit 137 is not said to be no verdict': ["${KILLED_INFRA ? '; exit 137 means the same as 2: it was killed, not failed' : ''}", ''],
  'P-PD-30 the gateExpect step is emitted when unset': ["${A.gateExpect ? '\\n' + COMPARE(wt(f), 'ready') : ''}", "${'\\n' + COMPARE(wt(f), 'ready')}"],
  'the merger does not compare the counts': ["${A.gateExpect ? '\\n' + COMPARE(wt(f), 'ok', true) : ''}", ''],
  'the merger compares the counts after a receipt stood in': ["'Only if you ran the gate yourself in step 2 (when the receipt stood in there is no $D and no log: skip this step), the' : 'The'} gate's exit", "'The' : 'The'} gate's exit"],
  'main is never recorded by the merger': ["${A.mainGate ? '\\n3a. ' + MAIN_RECORD : ''}", ''],
  'P-PD-53 the merger records main although the receipt stood in': ['const MAIN_RECORD = `Then, only if you ran the gate yourself in step 2 (when the receipt stood in there is no $D and no log: skip this), record', 'const MAIN_RECORD = `Then record'],
  'P-PD-35 the prover writes the receipt by hand': ['Only after the gate exited 0, write the receipt with the runner, never by hand: python3', 'Only after the gate exited 0, write the receipt (as {"codeHash":"<hash>","gate":"pass"}) yourself: python3'],
  'the prover is not told never to edit the receipt': ['Never write or edit that file yourself. ', ''],
  'MGR-7 the merger may rebase after verification': ['1. In ${wt(f)}: ${BRING_MAIN(f, true)}', '1. In ${wt(f)}: ${BRING_MAIN(f)}'],
  'MGR-7 the verify-first prover may rebase after verification': ['${BRING_MAIN(f, VERIFY_FIRST)}', '${BRING_MAIN(f)}'],
  'the merger is not told that it never rebases or squashes': ['you never rebase and never squash it (step 1 says how ${MAIN} comes in), so that', 'step 1 says how ${MAIN} comes in, so that'],
})

// ---- The gate-log fix, from a real run with gateExpect declared: every green gate was refused, because the prompts counted the tests in $D/log, which holds only
// gate-run.py's summary, while the gate's own output is in <git common dir>/sdr/gate-logs/<key>.log. Every test above checked one side of that seam (the
// prompt's text, or a script fed a log by hand); this one EXECUTES the prompt's own command lines with the real gate-run.py and gate-facts.py, on a
// throwaway git project with a tiny unittest suite and a confirmed pipeline.json. Only the placeholders the agent fills are substituted (the commit, $D).
// A mutant leaves these lines alone more often than not: the verdict is kept per text of the lines it executes, with the real paths in them and only the
// scratch directory's random name masked (as cliSeen keeps lines), so a changed line, or one whose path text a mutant changed, runs again.
const E2E_GATE = 'python3 -B -m unittest discover -s tests'
const E2E_SKILL = path.join(HERE, '..')
const e2eSeen = new Map()
const E2E_WAIT_TICKS = 2400  // 50 ms each: a gate of three tests gets 120 s
const e2ePrompts = async (src, P, W) => {
  const r = await run(src, { project: P, skillDir: E2E_SKILL, worktreeRoot: W, lanes: 2, gate: E2E_GATE, gateExpect: { format: 'unittest' }, mainGate: MG({ command: E2E_GATE }), features: [feat('a')] }, pass())
  const of = (role, name) => (r.calls.find(c => c.role === role && c.name === name) || { prompt: '' }).prompt
  return { mg: of('barrier', 'main-gate'), pr: of('prove', 'a'), m: of('merge', 'a') }
}
// the command a prompt gives, from `python3 <skill>/scripts/gate-facts.py <sub>` to the first ". ", " and read its line" or the end of its line
const e2eFacts = (text, sub) => (text.match(new RegExp("python3 (?:'(?:[^']|'\\\\'')*'|\\S+)/scripts/gate-facts\\.py " + sub + " [^\\n]*?(?=\\. | and read its line|\\.?\\n|\\.?$)")) || [])[0] || null
const e2eLines = ({ mg, pr, m }) => {
  const gate = t => ((t.split('\n').find(l => /^   a\) D=/.test(l))) || '').replace(/^   a\) /, '') || null
  const ff = (m.match(/^3\. Fast-forward main to feat\/a \((git [^\n]*?)\)\./m) || [])[1] || null
  return { mgGate: gate(mg), mgRecord: e2eFacts(mg, 'main-record'), prGate: gate(pr), prCompare: e2eFacts(pr, 'compare'), mGate: gate(m), mCompare: e2eFacts(m, 'compare'), ff, mRecord: e2eFacts(m, 'main-record') }
}
const e2eExecute = async src => {
  const top = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'sdr-e2e-')))
  let key = null
  try {
    const P = path.join(top, 'proj'), W = path.join(top, 'lanes'), wtA = path.join(W, 'lane1', 'a')
    for (const d of ['home', 'tmp', path.join('proj', 'tests'), path.join('proj', 'docs', 'process')]) fs.mkdirSync(path.join(top, d), { recursive: true })
    // git isolated as the suite's other spawns are: none of the caller's repository variables, no system or global config, no discovery above `top`
    // (every GIT_CONFIG* variable goes too, GIT_CONFIG_PARAMETERS and the GIT_CONFIG_COUNT / KEY_n / VALUE_n pairs among them, as sdrlib's scrub does)
    const env = { ...process.env }
    for (const k of Object.keys(env)) if (k.startsWith('GIT_CONFIG') || ['GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_PREFIX'].includes(k)) delete env[k]
    Object.assign(env, { GIT_CONFIG_NOSYSTEM: '1', GIT_CONFIG_GLOBAL: '/dev/null', GIT_CEILING_DIRECTORIES: top, HOME: path.join(top, 'home'), TMPDIR: path.join(top, 'tmp'), PYTHONDONTWRITEBYTECODE: '1',
      GIT_AUTHOR_NAME: 't', GIT_AUTHOR_EMAIL: 't@example.invalid', GIT_COMMITTER_NAME: 't', GIT_COMMITTER_EMAIL: 't@example.invalid' })
    const sh = (cmd, cwd = top) => { const r = spawnSync('bash', ['-c', cmd], { cwd, env, encoding: 'utf8', timeout: 120000 }); return { rc: r.status, out: (r.stdout || '').trim(), err: r.stderr || '' } }
    const L = e2eLines(await e2ePrompts(src, P, W))
    if (Object.values(L).some(v => !v)) return { v: 'a command line was not found in the prompts' }
    key = JSON.stringify(L).split(top).join('<scratch>')
    if (e2eSeen.has(key)) return { v: e2eSeen.get(key), key }
    fs.writeFileSync(path.join(P, 'tests', 'test_a.py'), "import unittest\nclass T(unittest.TestCase):\n    def test_1(self): pass\n    def test_2(self): pass\n    @unittest.skip('s')\n    def test_3(self): pass\n")
    fs.writeFileSync(path.join(P, 'docs', 'process', 'pipeline.json'), JSON.stringify({ gate: E2E_GATE, confirmed: true, gateExpect: { format: 'unittest' } }))
    fs.writeFileSync(path.join(P, '.gitignore'), '__pycache__/\n')
    if (sh('git init -q -b main && git add -A && git commit -q -m base', P).rc !== 0) return { key, v: 'the throwaway project could not be built' }
    // the line runs under setsid, so the gate it starts in the background is in a process group of its own: a gate still running at the wait's
    // bound is killed by that group (never this process's own) before `finally` removes the directory it runs in
    const ownGroup = Number(sh('ps -o pgid= -p ' + process.pid).out)
    const gateRun = async line => {
      const o = sh('setsid bash -c ' + "'" + line.replace(/'/g, "'\\''") + "'").out.split(/\s+/)
      const D = o[0], pid = Number(o[1])
      for (let i = 0; i < E2E_WAIT_TICKS && !fs.existsSync(path.join(D, 'exit')); i++) await new Promise(res => setTimeout(res, 50))
      let exit = ''
      try { exit = fs.readFileSync(path.join(D, 'exit'), 'utf8').trim() } catch (e) {}
      if (!exit && pid > 1) {
        // SIGTERM first: gate-run.py ends the gate it started in a session of its own; SIGKILL only for what is still there 10 s later
        const g = Number(sh('ps -o pgid= -p ' + pid).out)
        if (g > 1 && g !== ownGroup) {
          try { process.kill(-g, 'SIGTERM') } catch (e) {}
          for (let i = 0; i < 200 && !fs.existsSync(path.join(D, 'exit')); i++) await new Promise(res => setTimeout(res, 50))
          try { process.kill(-g, 'SIGKILL') } catch (e) {}
        }
      }
      return { D, exit }
    }
    const fill = (cmd, D, sha) => cmd.split('$D').join(D).split('<that commit>').join(sha).split('<the new main commit>').join(sha)
    const last = o => o.out.split('\n').pop()
    const said = []
    // 1. the main gate: its gate on main, then its main-record
    const g1 = await gateRun(L.mgGate)
    if (g1.exit !== '0') return { key, v: 'the main gate did not exit 0: ' + g1.exit }
    const sha0 = sh('git rev-parse main', P).out
    const r1 = sh(fill(L.mgRecord, g1.D, sha0), P)
    said.push('main gate main-record: ' + last(r1))
    if (r1.rc !== 0 || !last(r1).startsWith('gate-facts: main-record recorded')) return { key, v: said.join(' | ') }
    // the builder's work, outside any prompt: a branch in its lane's worktree with one test more
    if (sh('git worktree add -q -b feat/a ' + "'" + wtA.replace(/'/g, "'\\''") + "'" + ' main', P).rc !== 0) return { key, v: 'the worktree could not be added' }
    fs.writeFileSync(path.join(wtA, 'tests', 'test_b.py'), "import unittest\nclass U(unittest.TestCase):\n    def test_x(self): pass\n")
    if (sh('git add -A && git commit -q -m feat', wtA).rc !== 0) return { key, v: 'the feature could not be committed' }
    // 2. the prover: before its gate there is no verdict for this tree, and its compare can only say it could not decide (exit 2, no traceback); after it, the counts hold
    const c0 = sh(L.prCompare, wtA)
    said.push('prover compare with no verdict: ' + last(c0))
    if (c0.rc !== 2 || !last(c0).startsWith('gate-facts: counts could not decide: ') || /Traceback/.test(c0.out + c0.err)) return { key, v: said.join(' | ') }
    const g2 = await gateRun(L.prGate)
    if (g2.exit !== '0') return { key, v: 'the prover gate did not exit 0: ' + g2.exit }
    const c2 = sh(fill(L.prCompare, g2.D, ''), wtA)
    said.push('prover compare: ' + last(c2))
    if (c2.rc !== 0 || !/^gate-facts: counts (holds|unchecked no-baseline)$/.test(last(c2))) return { key, v: said.join(' | ') }
    // 3. the merger: its gate and compare on the same tree, its own fast-forward, then main-record of the new main commit
    const g3 = await gateRun(L.mGate)
    if (g3.exit !== '0') return { key, v: 'the merger gate did not exit 0: ' + g3.exit }
    const c3 = sh(fill(L.mCompare, g3.D, ''), wtA)
    said.push('merger compare: ' + last(c3))
    if (c3.rc !== 0 || !/^gate-facts: counts (holds|unchecked no-baseline)$/.test(last(c3))) return { key, v: said.join(' | ') }
    if (sh(L.ff, P).rc !== 0) return { key, v: 'the merger\'s fast-forward failed' }
    const sha1 = sh('git rev-parse main', P).out
    const r3 = sh(fill(L.mRecord, g3.D, sha1), P)
    said.push('merger main-record: ' + last(r3))
    if (r3.rc !== 0 || last(r3) !== 'gate-facts: main-record recorded ' + sha1.slice(0, 8)) return { key, v: said.join(' | ') }
    return { v: true, key }
  } finally { fs.rmSync(top, { recursive: true, force: true }) }
}
Object.assign(scenarios, {
  'with gateExpect declared, the prompts\' own gate, compare and main-record lines, run with the real scripts, record main and hold the counts': async src => {
    const fake = await e2ePrompts(src, '/sdr-e2e/proj', '/sdr-e2e/lanes')
    // the answers that are not executed below: the fourth answer of compare is a refusal, and a main-record that did not record changes no reply
    if (!fake.pr.includes('"gate-facts: counts could not decide: <reason>" - reply ready=false naming that line and fix nothing, never infrastructure=true') ||
        !fake.m.includes('"gate-facts: counts could not decide: <reason>" - reply ok=false naming that line and fix nothing, never infrastructure=true') ||
        !fake.m.includes('If main-record does not print `gate-facts: main-record recorded`, copy its line into notes; the merge stands (ok=true).') ||
        !fake.mg.includes('If main-record does not print `gate-facts: main-record recorded`, your reply does not change: ok and exitCode follow the gate\'s exit.')) return false
    const r = await e2eExecute(src)
    if (r.v !== true && src === SOURCE) console.log('  gate-log end-to-end: ' + r.v)  // why, on the source only (a mutant that breaks these lines is expected to)
    if (r.key && !e2eSeen.has(r.key)) e2eSeen.set(r.key, r.v === true)
    return r.v === true
  },
})

// ---- lane P, round P2-F1 (refuter P2-RF1..RF4): the main gate is always kind gate, a no-verdict is asked again ALONE and is counted wherever it comes
// from, an exit 2 or 137 is not-run in the code, and the wordings that a mutant used to change in silence are held by scenarios.
const roleCount = (r, role) => r.calls.filter(c => c.role === role).length
const mergedAtAttempt = (r, n) => line(r.out, 'a').includes(`merged (attempt ${n})`)
Object.assign(scenarios, {
  'a main gate whose kind is not gate is refused before anything runs': async src => {
    for (const kind of ['barrier', 'postmerge', undefined]) {
      const r = await run(src, { mainGate: MG({ kind }), barrierGate: 'make all', features: [feat('a')] }, pass(), { maxCalls: 60 })
      if (!/mainGate\.kind is .*not "gate"/.test(r.error || '') || r.calls.length !== 0) return false
    }
    const ok = await run(src, { mainGate: MG(), features: [feat('a')] }, pass(), { maxCalls: 60 })
    return !ok.error && ok.calls[0].name === 'main-gate'
  },
  'with a barrierGate set the main gate still runs kind gate and records the gate command': async src => {
    const r = await run(src, { mainGate: MG(), barrierGate: 'make all', barrierEvery: 1, features: [feat('a')] }, pass(), { maxCalls: 60 })
    const mg = r.calls.find(c => c.name === 'main-gate').prompt
    const bar = r.calls.find(c => c.role === 'barrier' && c.name !== 'main-gate').prompt
    return /--kind gate --label main-gate/.test(mg) && !/--kind barrier/.test(mg) && !/make all/.test(mg) && /the confirmed command: make check/.test(mg) &&
      mg.includes('gate-facts.py main-record --root /p --sha <that commit> --log ' + GATE_LOG_OF('/p')) && !/main-record/.test(bar) && /--kind barrier --label barrier/.test(bar)
  },
  'the main gate records main only if the gate exited 0, and a dirty tree is a refusal to run': async src => {
    const mg = (await run(src, { mainGate: MG(), features: [feat('a')] }, pass(), { maxCalls: 60 })).calls[0].prompt
    return /Recording the proof is part of your task: only if the gate exited 0, run python3 \S+\/gate-facts\.py main-record/.test(mg) && /Never for a red or unfinished gate\./.test(mg) &&
      /if the checkout was refused, or `out=\$\(git -C \/p status --porcelain --untracked-files=no\); rc=\$\?;[^`]* fi`/.test(mg) && /run no gate and reply ok=false with exitCode -1 and that output as the failure, and name every file in that output: a gate that ran on uncommitted work proves nothing\./.test(mg) &&
      mg.indexOf('git checkout main first') > 0 && /Reply with ok \(true only if the gate finished and exited 0\)/.test(mg)
  },
  'a tier A reviewer with no verdict spends no attempt and only the reviewer is asked again': async src => {
    for (const reply of [null, { infrastructure: true, issues: [] }]) {
      let n = 0
      const r = await run(src, { features: [feat('a', 'A')] }, pass({ review: () => (n++ === 0 ? reply : undefined) }), { maxCalls: 60 })
      if (r.error || !mergedAtAttempt(r, 1) || roleCount(r, 'build') !== 1 || roleCount(r, 'prove') !== 1 || roleCount(r, 'verify') !== 1 || roleCount(r, 'review') !== 2) return false
    }
    // the run-wide breaker sees it: a reviewer that never answers stops the run (the verifier's real reply no longer hides it)
    const stuck = await run(src, { noVerdict: { perFeature: 9, consecutive: 3 }, features: [feat('a', 'A'), feat('b', 'A')] }, pass({ review: () => null }), { maxCalls: 80 })
    return !stuck.error && roleCount(stuck, 'review') === 3 && roleCount(stuck, 'merge') === 0 && stuck.out.some(l => /^infrastructure: stopped after 3 roles/.test(l)) && /not-run/.test(line(stuck.out, 'b'))
  },
  'a verifier, a gate-first prover and a verify-first prover with no verdict are each asked again alone': async src => {
    let v = 0
    const ver = await run(src, { features: [feat('a', 'C')] }, pass({ verify: () => (v++ === 0 ? null : undefined) }), { maxCalls: 60 })
    let p = 0
    const prv = await run(src, { features: [feat('a', 'C')] }, pass({ prove: () => (p++ === 0 ? null : undefined) }), { maxCalls: 60 })
    let q = 0
    const vf = await run(src, { gateOrder: 'verify-first', features: [feat('a', 'C')] }, pass({ prove: () => (q++ === 0 ? { infrastructure: true, ready: false, notes: '', blockers: [] } : undefined) }), { maxCalls: 60 })
    const seq = r => r.calls.map(c => c.role).join()
    return !ver.error && mergedAtAttempt(ver, 1) && seq(ver) === 'build,prove,verify,verify,merge,record' &&
      !prv.error && mergedAtAttempt(prv, 1) && seq(prv) === 'build,prove,prove,verify,merge,record' &&
      !vf.error && mergedAtAttempt(vf, 1) && seq(vf) === 'build,verify,prove,prove,merge,record'
  },
  'a reply that says infrastructure is never a PASS, even past the per-feature cap': async src => {
    const NV0 = { perFeature: 0, consecutive: 99 }
    const cases = [
      ['verifier', { verify: (n, att) => att === 1 ? { infrastructure: true, gateExit: 0, pass: true, notMet: [], issues: [] } : undefined }, 'C'],
      ['reviewer', { review: (n, att) => att === 1 ? { infrastructure: true, issues: [] } : undefined }, 'A'],
      ['prover', { prove: (n, att) => att === 1 ? { infrastructure: true, ready: true, notes: '', blockers: [] } : undefined }, 'C'],
    ]
    for (const [, over, tier] of cases) {
      const r = await run(src, { noVerdict: NV0, features: [feat('a', tier)] }, pass(over), { maxCalls: 80 })
      if (r.error || !mergedAtAttempt(r, 2) || roleCount(r, 'build') !== 2 || roleCount(r, 'merge') !== 1) return false
    }
    return true
  },
  'a no-verdict merger is counted by the run-wide breaker and is not reported as nothing merged': async src => {
    const r = await run(src, { noVerdict: { perFeature: 2, consecutive: 1 }, features: [feat('a'), feat('b')] }, pass({ merge: n => (n === 'a' ? null : undefined) }), { maxCalls: 60 })
    const rec = r.calls.find(c => c.role === 'record').prompt  // the outcome's notes reach the recorded account
    return !r.error && roleCount(r, 'merge') === 1 && /^a: merge-failed/.test(line(r.out, 'a')) && /no verdict; verify main before retrying/.test(rec) && !/nothing was merged/.test(rec) && /not-run/.test(line(r.out, 'b')) &&
      !r.calls.some(c => c.name === 'b' && c.role === 'build')
  },
  'the triage roles that return nothing are counted by the run-wide breaker': async src => {
    const mk = over => run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, noVerdict: { perFeature: 2, consecutive: 1 }, features: [feat('a'), feat('b')] },
      pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['t::x'] }), triage: () => ({ items: [{ test: 't::x', command: 'pytest x', kind: 'preexisting', evidence: '{}' }] }),
             repair: () => ({ ready: true, fixed: ['t'], blockers: [] }), check: () => ({ ok: true, issues: [] }), ...over }), { maxCalls: 80 })
    // a triage that returns nothing, and a repair that returns an infrastructure object with no `blockers` (it used to crash the run)
    for (const over of [{ triage: () => null }, { repair: () => ({ infrastructure: true, ready: false, fixed: [] }) }, { check: () => null }, { merge: n => (/^triage/.test(n) ? null : undefined) }]) {
      const r = await mk(over)
      if (r.error || !r.out.some(l => /^infrastructure: stopped after 1 roles/.test(l))) return false
      // the triage ends with its own line (a crash inside it would be swallowed by the lane and leave no such line)
      if (!r.out.some(l => /^triage: stopped \(cycle 1\) — /.test(l))) return false
    }
    const rp = await mk({ repair: () => ({ infrastructure: true, ready: false, fixed: [] }) })
    return rp.out.some(l => /^triage: stopped \(cycle 1\) — the repair did not finish: no verdict/.test(l))
  },
  'a barrier or main gate that exited 2 or 137 is not-run whatever it says, and a barrier that exited non-zero is red': async src => {
    const ex = (reply, args = {}) => run(src, { barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')], ...args }, pass({ barrier: () => reply }), { maxCalls: 60 })
    for (const code of [2, 137]) {
      const r = await ex({ ok: false, exitCode: code, failures: ['killed'] })
      if (!/^barrier: not-run after a/.test((r.out || []).find(l => l.startsWith('barrier:')) || '') || (r.out || []).some(l => /^barrier: red/.test(l))) return false
      const g = await run(src, { mainGate: MG(), features: [feat('a')] }, pass({ barrier: () => ({ ok: false, exitCode: code, failures: ['killed'] }) }), { maxCalls: 60 })
      if (!g.out.some(l => /^main gate: not-run/.test(l)) || g.calls.some(c => c.role === 'build')) return false
    }
    const killedRed = await ex({ ok: false, exitCode: 137, failures: ['killed'] }, { hardware: { killedAs: 'red' } })
    if (!/^barrier: red after a/.test((killedRed.out || []).find(l => l.startsWith('barrier:')) || '')) return false
    for (const reply of [{ ok: true, exitCode: 1, failures: [] }, { ok: false, exitCode: 0, failures: ['t'] }]) {
      const r = await ex(reply)
      if (!/^barrier: red after a/.test((r.out || []).find(l => l.startsWith('barrier:')) || '')) return false
      const g = await run(src, { mainGate: MG(), features: [feat('a')] }, pass({ barrier: () => reply }), { maxCalls: 60 })
      if (!g.out.some(l => /^main gate: red/.test(l)) || g.calls.some(c => c.role === 'build')) return false
    }
    const green = await ex({ ok: true, exitCode: 0, failures: [] })
    return /^barrier: green after a/.test((green.out || []).find(l => l.startsWith('barrier:')) || '')
  },
  'every agent schema carries infrastructure, and the barrier schema requires its verdict': async src => {
    const SCH = [...src.matchAll(/^const ([A-Z]+)_SCHEMA = (\{.*\})$/gm)]
    if (SCH.length !== 10 || !SCH.every(m => /properties: \{ infrastructure: \{ type: 'boolean' \}/.test(m[2]))) return false
    const required = n => (src.match(new RegExp(`^const ${n}_SCHEMA = .*required: \\[([^\\]]*)\\] \\}$`, 'm')) || [, ''])[1]
    if (required('BARRIER') !== "'ok', 'exitCode', 'failures'" || required('BUILD') !== "'ready', 'summary', 'blockers'" || required('MERGE') !== "'ok', 'before', 'commit', 'notes', 'guardExit'") return false
    const r = await run(src, { mainGate: MG(), managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a', 'A')] }, pass({ barrier: (() => { let n = 1; return () => (n-- > 0 ? undefined : undefined) })() }), { maxCalls: 80 })
    const withSchema = r.calls.filter(c => c.schema)
    return withSchema.length === r.calls.length && r.calls.length >= 7 && withSchema.every(c => c.schema.properties.infrastructure && c.schema.properties.infrastructure.type === 'boolean')
  },
  'the prover commits the receipt alone, and the verifier takes the receipt\'s head and otherwise HEAD': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    const p = r.calls.find(c => c.role === 'prove').prompt, v = r.calls.find(c => c.role === 'verify').prompt
    return /Commit that file alone; if specs\/a\/gate-failure\.md exists, delete it in that commit \(the gate it described now passes\)\./.test(p) &&
      /Head is the `head` of specs\/a\/gate-receipt\.json \(grep -o '"head":"\[0-9a-f\]\*"' on it\) when that file exists, and otherwise the output of git -C \S+ rev-parse HEAD — never the receipt's own commit and never your own/.test(v) &&
      /Copy the three values as the commands printed them, never from memory/.test(v)
  },
})
Object.assign(mutants, {
  'P-F1 the main gate runs kind barrier whenever a barrierGate is set': ["${RUN_GATE('gate', RAW_P, 'gate', 'main-gate')}", "${RUN_GATE(A.barrierGate ? 'barrier' : 'gate', RAW_P, 'gate', 'main-gate')}"],
  'P-F1 a main gate of another kind is not refused': ["if (A.mainGate && A.mainGate.kind !== 'gate') throw", "if (false) throw"],
  'P-F1 the main gate guard refuses a gate': ["if (A.mainGate && A.mainGate.kind !== 'gate') throw", "if (A.mainGate && A.mainGate.kind === 'gate') throw"],
  'P-F1 main is recorded even for a red gate': ['Recording the proof is part of your task: only if the gate exited 0, run python3 ${SKILL}/scripts/gate-facts.py main-record', 'Recording the proof is part of your task: run python3 ${SKILL}/scripts/gate-facts.py main-record'],
  'P-F1 the main gate is not told never to record a red one': ['--log ${GATE_LOG(P)}. Never for a red or unfinished gate. If main-record', '--log ${GATE_LOG(P)}. If main-record'],
  'P-F1 the main gate may run on a dirty tree': ['run no gate and reply ok=false with exitCode -1 and that output as the failure, and name every file in that output: a gate that ran', 'run the gate anyway and reply ok=true: a gate that ran'],
  'P-F1 the main gate is not told to check out main': ['(git checkout ${MAIN} first), note the commit ${MAIN} points at (git -C ${P} rev-parse ${MAIN}), then run the gate', '(no checkout), note the commit ${MAIN} points at (git -C ${P} rev-parse ${MAIN}), then run the gate'],
  'P-F1 the reviewer reply is not counted': ["const sparedRoles = [...replies.filter(r => !noVerdict(r)), ...replies.filter(noVerdict)].map(spare)", "const sparedRoles = [spare(ver0)]"],
  'P-F1 only the verifier is counted, not the reviewer': ["const replies = asked.map(([who]) => who === 'ver' ? ver0 : rev0)", "const replies = asked.filter(a => a[0] === 'ver').map(() => ver0)"],
  'P-F1 a no-verdict re-runs the whole builder': ["      carry = { built, proveOk: !VERIFY_FIRST, proverNotes, ver: noVerdict(ver0) ? null : ver0, rev: noVerdict(rev0) ? null : rev0 }\n", "      carry = null\n"],
  'P-F1 a no-verdict prover re-runs the whole builder': ["if (spared) { attempt--; carry = { built } } continue", "if (spared) { attempt-- } continue"],
  'P-F1 a verify-first prover with no verdict re-runs verifier and builder': ["if (spared) { attempt--; carry = { built, proveOk: false, proverNotes, ver: ver0, rev: tier === 'A' ? rev0 : null }; continue }", "if (spared) { attempt--; continue }"],
  'P-F1 a prover that says infrastructure is a PASS': ["if (proved && proved.ready && !noVerdict(proved)) return true", "if (proved && proved.ready) return true"],
  'P-F1 a verifier that says infrastructure is a PASS': ["const ver = noVerdict(ver0) ? null : ver0, rev = noVerdict(rev0) ? null : rev0", "const ver = ver0, rev = noVerdict(rev0) ? null : rev0"],
  'P-F1 a reviewer that says infrastructure is a PASS': ["const ver = noVerdict(ver0) ? null : ver0, rev = noVerdict(rev0) ? null : rev0", "const ver = noVerdict(ver0) ? null : ver0, rev = rev0"],
  'P-F1 a gate-first prover with no verdict spends the attempt': ["if (spared) { attempt--; carry = { built } } continue", "carry = null; continue"],
  'P-F1 the merger no-verdict is not counted': ["    spare(m0)  // counted", "    // counted"],
  'P-F1 a no-verdict merger is said to have merged nothing': ["no verdict; verify main before retrying (it may or may not have moved)", "nothing was merged"],
  'P-F1 a triage with no result is not counted': ["    countNoVerdict(t0)\n", ""],
  'P-F1 a repair with no result is not counted': ["    countNoVerdict(fx0)\n", ""],
  'P-F1 a checker with no result is not counted': ["    countNoVerdict(ck0)\n", ""],
  'P-F1 a triage merger with no result is not counted': ["    countNoVerdict(m0)\n", ""],
  'P-F1 a repair without blockers crashes the run': ["((fx0.blockers || []).join('; ') || 'no verdict')", "fx0.blockers.join('; ')"],
  'P-F1 a barrier that exited 2 is red': ["[-1, 2, 129, 130, 143].includes(b.exitCode) ||", "[-1, 129, 130, 143].includes(b.exitCode) ||"],
  'P-F1 a barrier that exited 137 is red when only the owner may say so': ["(KILLED_INFRA && b.exitCode === 137)", "false"],
  'P-F1 a barrier that exited 137 is not-run even when the owner reads a kill as red': ["(KILLED_INFRA && b.exitCode === 137)", "b.exitCode === 137"],
  'P-F1 the barrier exit code is ignored': ["(b.ok && b.exitCode === 0) ? 'green' : 'red'", "b.ok ? 'green' : 'red'"],
  'P-F1 the barrier ok flag is ignored': ["(b.ok && b.exitCode === 0) ? 'green' : 'red'", "b.exitCode === 0 ? 'green' : 'red'"],
  'P-F1 the barrier schema does not require its verdict': ["required: ['ok', 'exitCode', 'failures'] }", "required: [] }"],
  'P-F1 the build schema has no infrastructure': ["const BUILD_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, ", "const BUILD_SCHEMA = { type: 'object', properties: { "],
  'P-F1 the record schema has no infrastructure': ["const RECORD_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, ", "const RECORD_SCHEMA = { type: 'object', properties: { "],
  'P-F1 the receipt is committed with other files': ['Commit that file alone; if ${FEATURE_DIR(f)}/gate-failure.md exists, delete it in that commit', 'Commit it with the rest of your changes; if ${FEATURE_DIR(f)}/gate-failure.md exists, delete it in that commit'],
  'P-F1 the verifier takes HEAD instead of the receipt head': ["Head is the \\`head\\` of ${FEATURE_DIR(f)}/gate-receipt.json (grep -o '\"head\":\"[0-9a-f]*\"' on it) when that file exists, and otherwise the output of git -C ${wt(f)} rev-parse HEAD", "Head is the output of git -C ${wt(f)} rev-parse HEAD"],
})
// MGR-7, widened: the feature merger and the verify-first prover (after a PASS) may use no command that rewrites the verified branch. The TRIAGE merger is exempt
// by design (its `triage/<cycle>` branch is the repairer's own and was never verified: it is rebased onto main, step 1 of TRIAGE_MERGE), and is asserted below only to say so.
const REWRITE = ['git commit --amend', 'git reset --hard', 'git cherry-pick', 'git rebase --onto', 'git rebase -i', 'git pull --rebase', 'git rebase main', 'git commit --fixup', 'git filter-branch', 'git merge --squash']
Object.assign(scenarios, {
  'a merger and a verify-first prover never use a command that rewrites the verified branch, and the triage merger is the exemption': async src => {
    const strip = t => t.replace(/git rebase --abort|git merge --abort/g, '').replace(/never `git rebase` and never a squash/g, '').replace(/you never rebase and never squash it/g, '')
    const bad = t => REWRITE.some(w => strip(t).includes(w)) || /--squash|squash-merge|git rebase\b|--amend\b|reset --hard|cherry-pick/.test(strip(t))
    const vf = await run(src, { gateOrder: 'verify-first', mergeGate: 'receipt', barrierGate: 'make all', features: [feat('a')] }, pass())
    const gf = await run(src, { features: [feat('a')] }, pass())
    const tri = await unblockRun(src, { features: [feat('a'), feat('b')] })
    const tm = tri.calls.find(c => c.name === 'triage-1' && c.role === 'merge')
    return !bad(gf.calls.find(c => c.role === 'merge').prompt) && !bad(vf.calls.find(c => c.role === 'merge').prompt) && !bad(vf.calls.find(c => c.role === 'prove').prompt) &&
      bad(gf.calls.find(c => c.role === 'prove').prompt) && !!tm && /rebase triage\/1 onto main/.test(tm.prompt)
  },
})
for (const w of REWRITE.slice(0, 6)) {
  mutants['P-F1 the merger is told to ' + w] = ['that is \\`before\\`.\n${VERIFY_FIRST ? \'\' : \'0b. \'', 'that is \\`before\\`; ' + w + ' if it helps.\n${VERIFY_FIRST ? \'\' : \'0b. \'']
  mutants['P-F1 the verify-first prover is told to ' + w] = ['and do not verify again: you are the last step before the merge', 'and do not verify again; ' + w + ' if it helps: you are the last step before the merge']
}
Object.assign(managerScenarios, {
  'manager: a plan that dropped mainGate is asked again, and an owner\'s false is not': async src => {
    let n = 0
    const { mainGate, ...dropped } = planArgs('a')
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined,
      { plan: () => n++ === 0 ? { exitCode: 0, line: 'ok', argsJson: JSON.stringify(dropped), mainGateKey: true } : undefined })
    const plans = r.calls.filter(c => c.role === 'plan')
    const off = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined, { plan: () => ({ exitCode: 0, line: 'ok', argsJson: JSON.stringify(dropped), mainGateKey: false }) })
    const lie = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined, { plan: () => ({ exitCode: 0, line: 'ok', argsJson: JSON.stringify(planArgs('a')), mainGateKey: false }) })
    const mute = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined, { plan: () => ({ exitCode: 0, line: 'ok', argsJson: JSON.stringify(planArgs('a')), mainGateKey: undefined }) })
    const p = plans[0]
    return plans.length === 2 && /it lacks mainGate, which the stdout file carries/.test(plans[1].prompt) && r.children.length === 1 &&
      off.calls.filter(c => c.role === 'plan').length === 1 && off.children.length === 1 &&
      lie.children.length === 0 && /carries a mainGate that the stdout file does not have/.test(lie.calls.filter(c => c.role === 'plan')[1].prompt) &&
      mute.children.length === 0 && /its mainGateKey is not true or false/.test(mute.calls.filter(c => c.role === 'plan')[1].prompt) &&
      /mainGateKey \(true when that stdout file has a "mainGate" key/.test(p.prompt) && p.schema.required.includes('mainGateKey') && p.schema.properties.mainGateKey.type === 'boolean'
  },
  'manager: a child that stopped for infrastructure stops the run and says why': async src => {
    const stop = 'infrastructure: stopped after 3 roles ended with no verdict - usage limit; nothing was refused'
    const r = await runManager(src, { sections: [sec('a'), sec('b')] }, slug => ['a-a: not-run — 3 agents in a row returned no result', stop])
    return r.children.map(c => c.slug).join() === 'a' && r.out.some(l => /^stopped: a stopped for infrastructure — after 3 roles ended with no verdict - usage limit/.test(l)) &&
      r.out.some(l => l === '  a ' + stop) && !r.out.some(l => /^b:/.test(l))
  },
  'manager: the classifier, the final agent and the re-seed say what the skill expects': async src => {
    const r = await runManager(src, { autonomy: 'unblock', sections: [sec('a', { decomposed: true, pending: ['a-a'], doubtful: { 'a-a': 'x' } })] }, undefined, { classify: () => ({ ok: true, decided: ['a-a → build, Decided by the manager: no report'] }) })
    const c = r.calls.find(x => x.role === 'classify').prompt, f = r.calls.find(x => x.role === 'final').prompt, p = r.calls.find(x => x.role === 'plan').prompt
    return /run python3 \/s\/scripts\/speckit-gate\.py status <name> --root \/p, read its entry in docs\/ROADMAP-a\.md/.test(c) && /When in doubt, build\./.test(c) && /write your decisions into docs\/process\/pipeline\.json under "featureStatus"/i.test(c) &&
      /\/s\/references\/seed-phase\.md, Steps 1-7, entering by its third trigger\. This is manager mode: at Step 7 stop — Step 8's question has nobody to answer it\./.test(f) &&
      /status-block\.py docs\/ROADMAP-INDEX\.md --last-run/.test(f) && f.indexOf('Steps 1-7') < f.indexOf('status-block.py') &&
      /re-seed the constitution/.test(p) && p.indexOf('speckit-seed.py constitution --root /p') < p.indexOf('chore(spec-kit): re-seed constitution') && p.indexOf('chore(spec-kit): re-seed constitution') < p.indexOf('plan-pipeline.py --root /p') &&
      /it prints `unchanged` when nothing needed to change, and when git -C \/p status --porcelain -- \.specify\/memory\/constitution\.md prints anything commit exactly that file/.test(p)
  },
})
Object.assign(managerMutants, {
  'P-F1 a dropped mainGate is accepted': ["if (('mainGate' in o) !== p.mainGateKey) return", "if (false) return"],
  'P-F1 the planner is not asked for mainGateKey': ["argsJson: { type: 'string' }, mainGateKey: { type: 'boolean' } },", "argsJson: { type: 'string' } },"],
  'P-F1 a mainGateKey that is not a boolean is accepted': ["if (typeof p.mainGateKey !== 'boolean') return", "if (false) return"],
  'P-F1 an infrastructure stop of the child does not stop the run': ["if (infraStop) { lines.push(", "if (false) { lines.push("],
  'P-F1 the infrastructure stop does not say why': ["stopped = `${s.slug} stopped for infrastructure — ${infraStop.slice('infrastructure: stopped '.length)}`", "stopped = `${s.slug} stopped`"],
  'P-F1 the classifier is not sent to the gate status': ['run python3 ${SKILL}/scripts/speckit-gate.py status <name> --root ${P}', 'run python3 ${SKILL}/scripts/speckit-gate.py hash <name> --root ${P}'],
  'P-F1 the final agent enters by another trigger': ['entering by its third trigger', 'entering by its first trigger'],
  'P-F1 the final agent is not stopped before Step 8': ['This is manager mode: at Step 7 stop', 'This is manager mode: at Step 8 go on'],
  'P-F1 the re-seed does not commit exactly the constitution': ['commit exactly that file, message "chore(spec-kit): re-seed constitution"', 'commit everything, message "chore(spec-kit): re-seed constitution"'],
  'P-F1 the re-seed is not checked for a change first': ['it prints \\`unchanged\\` when nothing needed to change, and when git', 'it prints \\`unchanged\\`, and when git'],
})

// ---- lane P, round P2-F2 (refuter P2-R2F1..R2F6): the unblock loop never acts on a no-verdict reply, the barrier's exit codes are classified from gate-run.py's real
// behaviour, the clause and the code say the same words, the manager checks the shape of mainGate, and the carry / count are each pinned by a scenario.
const GOOD_ITEMS = [{ test: 't::x', command: 'pytest x', kind: 'preexisting', evidence: '{}' }]
const unblockWith = (src, over, extra = {}) => {
  let n = 0
  return run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')], ...extra },
    pass({ barrier: () => (n++ === 0 ? { ok: false, exitCode: 1, failures: ['t::x'] } : undefined), triage: () => ({ items: GOOD_ITEMS }),
           repair: () => ({ ready: true, fixed: ['t'], blockers: [] }), check: () => ({ ok: true, issues: [] }), ...over }), { maxCalls: 80 })
}
const seq = r => r.calls.map(c => c.role + ':' + c.name).join(' ')
Object.assign(scenarios, {
  'in the unblock loop a reply that says infrastructure is counted and never acted on, whatever else it carries': async src => {
    const cases = [
      [{ triage: () => ({ items: GOOD_ITEMS, infrastructure: true }) }, 'triage:1', /^triage: stopped \(cycle 1\) — nothing could be classified/],
      [{ repair: () => ({ ready: true, infrastructure: true, fixed: ['t'], blockers: [] }) }, 'repair:1', /^triage: stopped \(cycle 1\) — the repair did not finish: no verdict/],
      [{ check: () => ({ ok: true, infrastructure: true, issues: [] }) }, 'check:1', /^triage: stopped \(cycle 1\) — the checker refused the repair: no result/],
      [{ merge: n => (/^triage/.test(n) ? { ok: true, infrastructure: true, before: 'b', commit: 'c', notes: '' } : undefined) }, 'merge:triage-1', /^triage: stopped \(cycle 1\) — the repair did not merge: no result/],
    ]
    for (const [over, last, said] of cases) {
      const r = await unblockWith(src, over, { noVerdict: { perFeature: 2, consecutive: 1 } })
      const calls = seq(r)
      if (r.error || !calls.includes(last) || calls.includes('barrier:after-triage-1') || calls.includes('build:b') || !r.out.some(l => said.test(l)) || r.out.some(l => /^triage: repaired/.test(l)) ||
          !r.out.some(l => /^infrastructure: stopped after 1 roles/.test(l))) return false
    }
    // with the default breaker the reply is still not acted on
    const three = await unblockWith(src, { repair: () => ({ ready: true, infrastructure: true, fixed: [], blockers: [] }) }, { features: [feat('a')] })
    return !three.error && /^triage: stopped/.test(three.out.find(l => l.startsWith('triage:')) || '') && !seq(three).includes('check:1')
  },
  'a verifier with no verdict then a refusal: the next attempt builds again (the carry is spent once)': async src => {
    let v = 0
    const r = await run(src, { features: [feat('a', 'C')] }, pass({ verify: () => (v++ === 0 ? null : v === 2 ? { gateExit: 1, pass: false, notMet: ['x'], issues: [] } : undefined) }), { maxCalls: 60 })
    return !r.error && r.calls.map(c => c.role + ':' + c.attempt).join() === 'build:1,prove:1,verify:1,verify:1,build:2,prove:2,verify:2,merge:NaN,record:NaN' && mergedAtAttempt(r, 2)
  },
  'a no-verdict beyond a stopped run is never a spent attempt, even with no per-feature allowance': async src => {
    let n = 0
    const r = await run(src, { noVerdict: { perFeature: 0, consecutive: 1 }, maxAttempts: { C: 1 }, features: [feat('a', 'C')] }, pass({ build: () => (n++ === 0 ? null : undefined) }), { maxCalls: 40 })
    return !r.error && /^a: not-run/.test(line(r.out, 'a')) && !/blocked/.test(line(r.out, 'a')) && roleCount(r, 'build') === 1
  },
  'a carried reviewer verdict, a carried verifier verdict and the carried prover notes are not asked or lost again': async src => {
    let v = 0
    const a = await run(src, { features: [feat('a', 'A')] }, pass({ verify: () => (v++ === 0 ? null : undefined), review: () => ({ issues: [] }) }), { maxCalls: 60 })
    if (a.error || roleCount(a, 'review') !== 1 || roleCount(a, 'verify') !== 2 || roleCount(a, 'build') !== 1 || !mergedAtAttempt(a, 1)) return false
    let q = 0
    const b = await run(src, { features: [feat('a', 'A')] }, pass({ prove: () => ({ ready: true, notes: 'PROVER-NOTE-XYZ', blockers: [] }), review: () => (q++ === 0 ? null : { issues: [] }) }), { maxCalls: 60 })
    const reviews = b.calls.filter(c => c.role === 'review')
    return !b.error && roleCount(b, 'verify') === 1 && roleCount(b, 'prove') === 1 && reviews.length === 2 && reviews.every(c => c.prompt.includes('PROVER-NOTE-XYZ')) && mergedAtAttempt(b, 1)
  },
  'a no-verdict beside a real reply is counted after it, so a second one in a row stops the run': async src => {
    let v = 0
    const r = await run(src, { noVerdict: { perFeature: 2, consecutive: 2 }, features: [feat('a', 'A'), feat('b')] },
      pass({ verify: () => (v++ < 2 ? null : undefined), review: () => ({ issues: [] }) }), { maxCalls: 60 })
    return !r.error && /^a: not-run/.test(line(r.out, 'a')) && /^b: not-run/.test(line(r.out, 'b')) && r.out.some(l => /^infrastructure: stopped after 2 roles/.test(l)) && roleCount(r, 'merge') === 0
  },
  'every exit code of gate-run.py that is no verdict is not-run, in the barrier and in the main gate, and never red or green': async src => {
    const ex = (reply, args = {}) => run(src, { barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')], ...args }, pass({ barrier: () => reply }), { maxCalls: 60 })
    const bline = r => (r.out || []).find(l => l.startsWith('barrier:')) || ''
    for (const code of [2, 129, 130, 143, 137]) {
      const r = await ex({ ok: false, exitCode: code, failures: ['sig'] })
      if (!/^barrier: not-run after a — sig/.test(bline(r)) || r.out.some(l => /^barrier: (red|green)/.test(l)) || r.calls.some(c => c.name === 'b' && c.role === 'build')) return false
      const g = await run(src, { mainGate: MG(), features: [feat('a')] }, pass({ barrier: () => ({ ok: false, exitCode: code, failures: ['sig'] }) }), { maxCalls: 60 })
      if (!g.out.some(l => /^main gate: not-run/.test(l)) || g.out.some(l => /^main gate: red/.test(l)) || g.calls.some(c => c.role === 'build')) return false
      // `ok: true` with such a code is still no verdict, never green
      const t = await ex({ ok: true, exitCode: code, failures: [] })
      if (!/^barrier: not-run after a/.test(bline(t))) return false
    }
    // a signal exit is not-run even when the owner reads a kill (137) as red: only 137 is the owner's to read
    for (const code of [129, 130, 143]) { const r = await ex({ ok: false, exitCode: code, failures: ['sig'] }, { hardware: { killedAs: 'red' } }); if (!/^barrier: not-run after a/.test(bline(r))) return false }
    // any other non-zero exit is red (the exits just above and below the signals, and the usual ones)
    for (const code of [1, 3, 126, 127, 128, 131, 136, 138, 142, 144, 255]) {
      const r = await ex({ ok: false, exitCode: code, failures: ['t'] })
      if (!/^barrier: red after a/.test(bline(r))) return false
    }
    // an exit code that is not a whole number is not-run: never red, never green (the schema says number, but the reply is an agent's)
    for (const code of ['0', '2', '1', 1.5, null, undefined, true, [0]]) {
      for (const ok of [true, false]) {
        const r = await ex({ ok, exitCode: code, failures: ['x'] })
        if (!/^barrier: not-run after a/.test(bline(r)) || r.out.some(l => /^barrier: (red|green)/.test(l))) return false
        const g = await run(src, { mainGate: MG(), features: [feat('a')] }, pass({ barrier: () => ({ ok, exitCode: code, failures: ['x'] }) }), { maxCalls: 60 })
        if (!g.out.some(l => /^main gate: not-run/.test(l)) || g.calls.some(c => c.role === 'build')) return false
      }
    }
    return true
  },
  'at level unblock a barrier that exited 2, 129, 130, 143 or a string never triages, and one after a repair stops the triage': async src => {
    for (const reply of [{ ok: false, exitCode: 143, failures: ['k'] }, { ok: false, exitCode: 130, failures: ['k'] }, { ok: false, exitCode: 129, failures: ['k'] }, { ok: false, exitCode: 2, failures: ['k'] }, { ok: false, exitCode: '1', failures: ['k'] }]) {
      const r = await run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] }, pass({ barrier: () => reply }), { maxCalls: 60 })
      if (r.error || r.calls.some(c => c.role === 'triage') || !/^b: held/.test(line(r.out, 'b'))) return false
    }
    for (const code of [143, '0']) {
      let n = 0
      const r = await unblockWith(src, { barrier: () => (n++ === 0 ? { ok: false, exitCode: 1, failures: ['t::x'] } : { ok: true, exitCode: code, failures: [] }) })
      if (r.error || !r.out.some(l => /^triage: stopped \(cycle 1\) — the barrier could not run after the repair/.test(l)) || r.out.some(l => /^triage: repaired/.test(l))) return false
    }
    return true
  },
  'the clause of R15 and the code say the same words, and the prompt says the signal exits': async src => {
    const clause = fs.readFileSync(path.join(HERE, 'clauses', 'R15-barrier-refusal.md'), 'utf8')
    const words = (clause.match(/^const barrierKind = .*$/m) || [''])[0]
    const r = await run(src, { barrierGate: 'make all', mergeGate: 'receipt', features: [feat('a')] }, pass())
    const red = await run(src, { hardware: { killedAs: 'red' }, barrierGate: 'make all', features: [feat('a')] }, pass())
    return words.length > 80 && src.includes(words + '\n') && ['prove', 'merge', 'barrier'].every(role => /; 129, 130 and 143 mean the runner itself was signalled \(hangup, interrupt, terminate\) and gave no verdict: the same as 2/.test(r.calls.find(c => c.role === role).prompt)) &&
      ['prove', 'merge', 'barrier'].every(role => /129, 130 and 143 mean the runner itself was signalled/.test(red.calls.find(c => c.role === role).prompt))
  },
  'a main gate whose command is not the confirmed gate is refused before anything runs': async src => {
    for (const command of ['rm -rf x', '', undefined, 'make check ; echo hi']) {
      const r = await run(src, { mainGate: MG({ command }), features: [feat('a')] }, pass(), { maxCalls: 20 })
      if (!/mainGate\.command is /.test(r.error || '') || r.calls.length !== 0) return false
    }
    const same = await run(src, { gate: 'make test', mainGate: MG({ command: 'make test' }), features: [feat('a')] }, pass({ barrier: () => ({ ok: true, exitCode: 0, failures: [] }) }), { maxCalls: 20 })
    return !same.error && same.calls[0].name === 'main-gate'
  },
})
Object.assign(mutants, {
  'P2-F2 a triage reply that says infrastructure is acted on': ["const t = noVerdict(t0) ? null : t0", "const t = t0"],
  'P2-F2 a repair reply that says infrastructure is acted on': ["const fx = noVerdict(fx0) ? null : fx0", "const fx = fx0"],
  'P2-F2 a checker reply that says infrastructure is acted on': ["const ck = noVerdict(ck0) ? null : ck0", "const ck = ck0"],
  'P2-F2 a triage merger reply that says infrastructure is acted on': ["const m = noVerdict(m0) ? null : m0\n    if (!m || !m.ok) return stop('the repair did not merge", "const m = m0\n    if (!m || !m.ok) return stop('the repair did not merge"],
  'P2-F2 a no-verdict repair is said to have no result': ["(fx0 ? ((fx0.blockers || []).join('; ') || 'no verdict') : 'no result')", "(fx ? ((fx.blockers || []).join('; ') || 'no verdict') : 'no result')"],
  'P2-F2 the carry is never cleared': ["    const had = carry\n    carry = null\n", "    const had = carry\n"],
  'P2-F2 a stopped run no longer spares the attempt': ["return !!runStopped || nv <= NV.perFeature", "return nv <= NV.perFeature"],
  'P2-F2 the carried reviewer verdict is dropped': ["ver: noVerdict(ver0) ? null : ver0, rev: noVerdict(rev0) ? null : rev0 }\n      continue", "ver: noVerdict(ver0) ? null : ver0, rev: null }\n      continue"],
  'P2-F2 the carried verifier verdict is dropped': ["ver: noVerdict(ver0) ? null : ver0, rev: noVerdict(rev0) ? null : rev0 }\n      continue", "ver: null, rev: noVerdict(rev0) ? null : rev0 }\n      continue"],
  'P2-F2 the carried prover notes are dropped': ["let proverNotes = had ? had.proverNotes : ''", "let proverNotes = ''"],
  'P2-F2 the no-verdict replies are counted in the order they came': ["const sparedRoles = [...replies.filter(r => !noVerdict(r)), ...replies.filter(noVerdict)].map(spare)", "const sparedRoles = replies.map(spare)"],
  'P2-F2 the no-verdict replies are counted before the real ones': ["const sparedRoles = [...replies.filter(r => !noVerdict(r)), ...replies.filter(noVerdict)].map(spare)", "const sparedRoles = [...replies.filter(noVerdict), ...replies.filter(r => !noVerdict(r))].map(spare)"],
  'P2-F2 exit 129 is red': ["[-1, 2, 129, 130, 143].includes", "[-1, 2, 130, 143].includes"],
  'P2-F2 exit 130 is red': ["[-1, 2, 129, 130, 143].includes", "[-1, 2, 129, 143].includes"],
  'P2-F2 exit 143 is red': ["[-1, 2, 129, 130, 143].includes", "[-1, 2, 129, 130].includes"],
  'P2-F2 exit -1 is red again': ["[-1, 2, 129, 130, 143].includes", "[2, 129, 130, 143].includes"],
  'P2-F2 exit 2 is red again': ["[-1, 2, 129, 130, 143].includes", "[-1, 129, 130, 143].includes"],
  'P2-F2 a signal exit is red when the owner reads a kill as red': ["[-1, 2, 129, 130, 143].includes(b.exitCode) ||", "(KILLED_INFRA && [-1, 2, 129, 130, 143].includes(b.exitCode)) ||"],
  'P2-F2 an exit code that is not a number is read as red or green': ["!Number.isInteger(b.exitCode) || ", ""],
  'P2-F2 only a string exit code other than 0 is not-run': ["!Number.isInteger(b.exitCode) || ", "(typeof b.exitCode === 'string' && b.exitCode !== '0') || "],
  'P2-F2 exit 128 is not-run': ["[-1, 2, 129, 130, 143].includes", "[-1, 2, 128, 129, 130, 143].includes"],
  'P2-F2 exit 144 is not-run': ["[-1, 2, 129, 130, 143].includes", "[-1, 2, 129, 130, 143, 144].includes"],
  'P2-F2 the prompt does not say the signal exits': ["; 129, 130 and 143 mean the runner itself was signalled (hangup, interrupt, terminate) and gave no verdict: the same as 2", ""],
  'P2-F2 the main gate command is not compared with the gate': ["if (A.mainGate && A.mainGate.command !== A.gate) throw", "if (false) throw"],
  'P2-F2 the main gate command guard refuses every gate': ["if (A.mainGate && A.mainGate.command !== A.gate) throw", "if (A.mainGate) throw"],
  'P2-F2 the code reads 137 as not-run even when the owner reads a kill as red (the clause says not)': ["(KILLED_INFRA && b.exitCode === 137)) ? 'not-run'", "b.exitCode === 137) ? 'not-run'"],
})
Object.assign(managerScenarios, {
  'manager: a plan whose mainGate is not kind gate, or whose command is not the gate, is asked again': async src => {
    const mk = mainGate => runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined, { plan: () => ({ exitCode: 0, line: 'ok', argsJson: JSON.stringify({ ...planArgs('a'), mainGate }) }) })
    for (const mg of [{ command: 'make check', kind: 'barrier', sha: 'abc', proved: true }, { command: 'make check', sha: 'abc', proved: true }, 'make check', null, false, ['gate']]) {
      const r = await mk(mg)
      const plans = r.calls.filter(c => c.role === 'plan')
      if (r.children.length !== 0 || plans.length !== 3 || !/its mainGate is not an object with kind "gate"/.test(plans[1].prompt)) return false
    }
    for (const command of ['rm -rf x', 'make check; echo hi', undefined, '']) {
      const r = await mk({ command, kind: 'gate', sha: 'abc', proved: true })
      const plans = r.calls.filter(c => c.role === 'plan')
      if (r.children.length !== 0 || plans.length !== 3 || !/its mainGate\.command is not its gate/.test(plans[1].prompt)) return false
    }
    const ok = await mk({ command: 'make check', kind: 'gate', sha: 'abc', proved: false })
    return ok.children.length === 1 && ok.calls.filter(c => c.role === 'plan').length === 1
  },
  'manager: the limit of mainGateKey is documented': async src => /LIMIT, documented and not closed: `mainGateKey` is the planner's own word/.test(src),
})
Object.assign(managerMutants, {
  'P2-F2 a mainGate of another kind is accepted by the manager': ["o.mainGate.kind !== 'gate')) return", "false)) return"],
  'P2-F2 a mainGate that is not an object is accepted by the manager': ["(!o.mainGate || typeof o.mainGate !== 'object' || o.mainGate.kind", "(o.mainGate === undefined || o.mainGate.kind"],
  'P2-F2 a mainGate command that is not the gate is accepted by the manager': ["o.mainGate.command !== o.gate) return", "false) return"],
  'P2-F2 the manager refuses every mainGate': ["if ('mainGate' in o && o.mainGate.command !== o.gate) return", "if ('mainGate' in o) return"],
  'P2-F2 the limit of mainGateKey is not documented': ["// LIMIT, documented and not closed: `mainGateKey` is the planner's own word.", "// NOTE: `mainGateKey` is the planner's own word."],
})

// ---- review of manager mode (R4): config-guard.py at the merge (MAJOR-1) and after the classifier (MAJOR-2); a project path with a space or a quote (MINOR-6); a child that
// threw (MINOR-5). A feature branch that edits docs/process/pipeline.json used to change what every later gate runs, and nothing flagged it.
import os from 'node:os'
const GUARD_A = /config-guard\.py check --root \/p --base main --head feat\/a --fork/
const guardedMerge = over => ({ merge: () => ({ ok: true, before: 'b0', commit: 'c', notes: '', ...over }) })
const refusedLines = 'refused: config-edited: gate: "make check" -> "true"'
Object.assign(scenarios, {
  'the merger runs config-guard.py on the feature branch before the gate and before it merges': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    const m = r.calls.find(c => c.role === 'merge').prompt
    return GUARD_A.test(m) && m.indexOf('config-guard.py') > m.indexOf('1. In /p:') && m.indexOf('config-guard.py') < m.indexOf('Run the GATE once') && m.indexOf('Run the GATE once') < m.indexOf('Fast-forward main') &&
      /reply ok=false with guardExit and the `refused:` lines it printed/.test(m) && /a configuration edit is a decision for the person, and nothing retries it/.test(m) && /Reply guardExit 0 only when you ran it and it exited 0/.test(m) &&
      /Reply with ok, before, the new main commit, notes and guardExit/.test(m) && r.calls.find(c => c.role === 'merge').schema.required.includes('guardExit') && r.calls.find(c => c.role === 'merge').schema.properties.guardExit.type === 'number'
  },
  'a feature whose branch changed the configuration is blocked with the guard\'s lines, never merged and never built again': async src => {
    const r = await run(src, { features: [feat('a'), feat('b', 'B', ['a'])] }, pass(guardedMerge({ ok: false, commit: '', notes: refusedLines, guardExit: 1 })))
    const rec = r.calls.find(c => c.role === 'record').prompt
    return !r.error && /^a: blocked — its branch changed docs\/process\/pipeline\.json \(config-guard\.py exit 1\): refused: config-edited: gate/.test(line(r.out, 'a')) && !/merge-failed/.test(line(r.out, 'a')) &&
      r.calls.filter(c => c.role === 'build' && c.name === 'a').length === 1 && r.calls.filter(c => c.role === 'merge').length === 1 && /^b: skipped/.test(line(r.out, 'b')) && !r.calls.some(c => c.name === 'b') &&
      /"result": "blocked"/.test(rec) && /config-edited/.test(rec) && /restore the file as main has it/.test(rec) && r.out.filter(l => l.startsWith('a:')).length === 1
  },
  'with two lanes a merge already in flight is held once an earlier merge went in without a clean guard': async src => {
    const r = await run(src, { lanes: 2, features: [feat('a', 'B', [], 1), feat('b', 'B', [], 2)] }, pass({ merge: n => (n === 'a' ? { ok: true, before: 'b0', commit: 'c', notes: '', guardExit: undefined } : undefined) }))
    return /^a: merged \(attempt 1\) \[config-guard not clean\]/.test(line(r.out, 'a')) && /^b: held — config-guard did not pass for a/.test(line(r.out, 'b')) && r.calls.filter(c => c.role === 'merge').length === 1
  },
  'exit 2 of the guard (it could not read the file) refuses the merge as well': async src => {
    const r = await run(src, { features: [feat('a')] }, pass(guardedMerge({ ok: false, commit: '', notes: 'config-guard: doubtful: not JSON', guardExit: 2 })))
    return /^a: blocked — its branch changed docs\/process\/pipeline\.json \(config-guard\.py exit 2\)/.test(line(r.out, 'a'))
  },
  'a guard line with a control character is printed as an escape in the account': async src => {
    const r = await run(src, { features: [feat('a')] }, pass(guardedMerge({ ok: false, commit: '', notes: 'refused: config-edited: gate: x\x1b]0;owned\x07', guardExit: 1 })))
    return !/[\x00-\x08\x0b-\x1f\x7f]/.test(line(r.out, 'a')) && line(r.out, 'a').includes('\\x1b]0;owned\\x07')
  },
  'a merger that says it merged without a guardExit of 0 is flagged, and nothing more is built or merged': async src => {
    for (const over of [{ guardExit: undefined }, { guardExit: 1 }, { guardExit: '0' }, { guardExit: null }]) {
      const r = await run(src, { barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b', 'B', ['a'])] }, pass(guardedMerge(over)))
      if (!/^a: merged \(attempt 1\) \[config-guard not clean\]/.test(line(r.out, 'a')) || !/^b: held — config-guard did not pass for a, which merged/.test(line(r.out, 'b')) ||
          r.calls.some(c => c.name === 'b') || r.calls.some(c => c.role === 'barrier')) return false
    }
    return true
  },
  'a clean guard (exit 0) changes nothing in the account': async src => {
    const r = await run(src, { features: [feat('a'), feat('b', 'B', ['a'])] }, pass())
    return /^a: merged \(attempt 1\)$/.test(line(r.out, 'a')) && /^b: merged \(attempt 1\)$/.test(line(r.out, 'b'))
  },
  'the verifier runs the guard, and a key changed or an exit 2 is a blocker': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass())
    const v = r.calls.find(c => c.role === 'verify').prompt
    return GUARD_A.test(v) && /Every `refused: config-edited:` line it prints is a blocker issue at docs\/process\/pipeline\.json, and exit 2/.test(v) && v.indexOf('CONFIG CHECK') < v.indexOf('Write specs/a/verification.md')
  },
  'the builder is told to run the guard last and never to change the owner\'s file': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass())
    const b = r.calls.find(c => c.role === 'build').prompt
    return GUARD_A.test(b) && /exit 0 is required/.test(b) && /you never change it, and a person decides/.test(b) && /git show main:docs\/process\/pipeline\.json/.test(b) &&
      b.indexOf('CONFIG GUARD') > b.indexOf('DEFERRED SCOPE') && b.indexOf('CONFIG GUARD') < b.indexOf('Reply ready=true')
  },
  'in manager mode the config guard comes before the existing-test guard, and outside it nobody is told about the test guard': async src => {
    const m = await run(src, { managerMode: true, features: [feat('a', 'C')] }, pass())
    const b = m.calls.find(c => c.role === 'build').prompt
    return b.indexOf('CONFIG GUARD') > 0 && b.indexOf('CONFIG GUARD') < b.indexOf('EXISTING-TEST GUARD') && b.indexOf('EXISTING-TEST GUARD') < b.indexOf('Reply ready=true')
  },
  'with several lanes the guard names the feature\'s own worktree for the builder and the verifier, and the project for the merger': async src => {
    const r = await run(src, { lanes: 2, features: [feat('a', 'C')] }, pass())
    const b = r.calls.find(c => c.role === 'build').prompt, v = r.calls.find(c => c.role === 'verify').prompt, m = r.calls.find(c => c.role === 'merge').prompt
    return /config-guard\.py check --root \/p\.wt\/lane1\/a --base main --head feat\/a --fork/.test(b) && /config-guard\.py check --root \/p\.wt\/lane1\/a --base main --head feat\/a --fork/.test(v) && /config-guard\.py check --root \/p --base main --head feat\/a --fork/.test(m)
  },
  'a main branch that is not called main is the guard\'s base everywhere': async src => {
    const r = await run(src, { mainBranch: 'master', features: [feat('a', 'C')] }, pass())
    return ['build', 'verify', 'merge'].every(role => /config-guard\.py check --root \/p(\.wt\/lane1\/a)? --base master --head feat\/a --fork/.test(r.calls.find(c => c.role === role).prompt)) &&
      !/config-guard[^\n]*--base main\b/.test(r.calls.map(c => c.prompt).join('\n'))
  },
  'the triage merger runs the guard on the repair branch, and a repair merged without a clean guard stops the run before the barrier': async src => {
    const clean = await unblockWith(src, {})
    const tm = clean.calls.find(c => c.role === 'merge' && c.name === 'triage-1').prompt
    const dirty = await unblockWith(src, { merge: n => (/^triage/.test(n) ? { ok: true, before: 'b', commit: 'c', notes: '', guardExit: 1 } : undefined) })
    const refused = await unblockWith(src, { merge: n => (/^triage/.test(n) ? { ok: false, before: 'b', commit: '', notes: refusedLines, guardExit: 1 } : undefined) })
    return /config-guard\.py check --root \/p --base main --head triage\/1 --fork/.test(tm) && tm.indexOf('config-guard.py') < tm.indexOf('Run the GATE once') &&
      (dirty.out || []).some(l => /^triage: stopped \(cycle 1\) — the repair merged, but config-guard did not exit 0 \(exit 1\)/.test(l)) && !dirty.calls.some(c => c.name === 'barrier:after-triage-1') &&
      (refused.out || []).some(l => /^triage: stopped \(cycle 1\) — the repair did not merge: refused: config-edited/.test(l))
  },
  // MINOR-6: a project path with a space and a quote is one shell word everywhere a prompt interpolates it (the clauses the protected tool pins are not rewritten: P, SKILL and wt() carry the quoting).
  // The commands the prompts give are RUN here by a real shell, never only looked at.
  'a project path with a space and a quote is one shell word in every prompt, and a shell reads it back as the path': async src => {
    const top = fs.mkdtempSync(path.join(os.tmpdir(), "p r'x "))
    // P-F24: the same behaviour at a shallow and at a deep scratch root (a long path with spaces and quotes at every level), so the
    // result cannot depend on how long or how odd the TMPDIR of whoever runs the suite is.
    const deepDir = path.join(top, ...Array.from({ length: 6 }, (_, i) => "lv " + i + " o'k " + "d".repeat(20)))
    fs.mkdirSync(deepDir, { recursive: true })
    try {
     for (const dir of [top, deepDir]) {
      const skill = path.join(dir, "sk ill")
      const r = await run(src, { project: dir, skillDir: skill, worktreeRoot: dir + '.lanes', managerMode: true, mergeGate: 'receipt', barrierGate: 'make all', features: [feat('a', 'C')] }, pass())
      const of = role => r.calls.find(c => c.role === role).prompt
      const b = of('build'), v = of('verify'), m = of('merge')
      const q = "'" + dir.replace(/'/g, "'\\''") + "'", qs = "'" + skill.replace(/'/g, "'\\''") + "'"
      const word = (text, re) => (text.match(re) || [])[1]
      const echoed = cmd => spawnSync('bash', ['-c', 'printf %s ' + cmd], { encoding: 'utf8', timeout: 120000 }).stdout
      const root = word(v, /speckit-gate\.py check a --root ('(?:[^']|'\\'')*'|\S+) --main/), tool = word(b, /python3 ('(?:[^']|'\\'')*')\/scripts\/feature-brief\.py/)
      const cd = word(b, /Begin every shell call with (cd ('(?:[^']|'\\'')*'|\S+)) &&/)
      const cwd = cd ? spawnSync('bash', ['-c', cd + ' && pwd'], { encoding: 'utf8', timeout: 120000 }).stdout.trim() : ''
      if (!(b.includes('Begin every shell call with cd ' + q + ' &&') && root === q && echoed(root) === dir && cwd === dir && tool === qs && echoed(tool) === skill &&
        b.includes('python3 ' + qs + '/scripts/feature-brief.py a --root ' + q) && m.includes('config-guard.py check --root ' + q + ' --base main') && m.includes('git -C ' + q + ' rev-parse main') &&
        !/--root [^'" \n]*\/p r/.test(b + v + m))) return false
     }
     return true
    } finally { fs.rmSync(top, { recursive: true, force: true }) }
  },
  'the detached gate line of a prover runs the runner with the project path as it is, whatever characters it holds': async src => {
    const base = fs.mkdtempSync(path.join(os.tmpdir(), 'gr-'))
    try {
      // P-F24: the odd names also at depth (a long nested prefix), and the wait for the detached gate is a ceiling (60 s, 2.5 x a loaded
      // wall of a few seconds), not the 5 s that python's start-up alone can exceed on the owner's busy machine.
      for (const odd of ["p r'x", 'p $x"y`z', 'p\\w', ['deep ' + 'e'.repeat(30), "n'q " + 'f'.repeat(30), 'g $h'].join('/')]) {
        const dir = path.join(base, odd)
        fs.mkdirSync(path.join(base, 'sk', 'scripts'), { recursive: true }); fs.mkdirSync(dir, { recursive: true })
        fs.writeFileSync(path.join(base, 'sk', 'scripts', 'gate-run.py'), 'import json, os, sys\nprint(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()}))\n')
        const r = await run(src, { project: dir, skillDir: path.join(base, 'sk'), features: [feat('a', 'C')] }, pass())
        const line = r.calls.find(c => c.role === 'prove').prompt.split('\n').find(l => /^   a\) D=/.test(l))
        const out = spawnSync('bash', ['-c', line.replace(/^   a\) /, '')], { encoding: 'utf8', timeout: 120000, cwd: base }).stdout.trim().split(' ')
        let log = ''
        // the shell creates `exit` before it writes the code into it: wait for the content, not for the file (an empty read was a red of the release gate once)
        const code = () => { try { return fs.readFileSync(path.join(out[0], 'exit'), 'utf8').trim() } catch (e) { return '' } }
        for (let i = 0; i < 1200 && code() === ''; i++) await new Promise(res => setTimeout(res, 50))
        try { log = fs.readFileSync(path.join(out[0], 'log'), 'utf8') } catch (e) {}
        let got = {}
        try { got = JSON.parse(log) } catch (e) {}
        if (!got.argv || got.argv[got.argv.indexOf('--root') + 1] !== dir || fs.realpathSync(got.cwd) !== fs.realpathSync(dir) || code() !== '0') return false
        fs.rmSync(out[0], { recursive: true, force: true })
      }
      return true
    } finally { fs.rmSync(base, { recursive: true, force: true }) }
  },
  'the handover text says the merger merges and never rebases, as the merger\'s own prompt does': async src => {
    const h = fs.readFileSync(path.join(HERE, '..', 'references', 'handover-prompt.md'), 'utf8')
    const r = await run(src, { features: [feat('a')] }, pass())
    const m = r.calls.find(c => c.role === 'merge').prompt
    return /never `git rebase` and never a squash/.test(m) && !/merger brings the main branch into the branch \(a rebase/.test(h) && /merger brings the main branch into the branch by a merge only/.test(h)
  },
  'a path with a dollar sign, a double quote or a backtick is escaped where the gate runner puts it inside double quotes': async src => {
    const r = await run(src, { project: '/p $x"y`z', features: [feat('a', 'C')] }, pass())
    const pr = r.calls.find(c => c.role === 'prove').prompt
    return pr.includes('"$D" "/p \\$x\\"y\\`z"') && pr.includes('--root "/p \\$x\\"y\\`z" --kind gate')
  },
  'a plain path is left exactly as it was: no quotes appear in any prompt': async src => {
    const r = await run(src, { managerMode: true, selfMutate: { C: 2 }, features: [feat('a', 'C')] }, pass())
    return r.calls.every(c => !/'\/p'|'\.claude\/skills\/spec-driven-roadmap'/.test(c.prompt))
  },
  'the scratch of selfMutate and of the proof is one shell word when the worktree root has a space': async src => {
    const r = await run(src, { managerMode: true, selfMutate: { C: 2 }, worktreeRoot: '/w r', features: [feat('a', 'C')] }, pass())
    const b = r.calls.find(c => c.role === 'build').prompt
    return b.includes("git worktree add '/w r/mutants/a' HEAD") && b.includes("git worktree add '/w r/proof/a' HEAD") && b.includes("git -C '/w r/proof/a'")
  },
})
Object.assign(mutants, {
  'R4 the merger is not told to run the guard': ['1b. ${CONFIG_GUARD_MERGE(`feat/${f.name}`)}\n', ''],
  'R4 the merger runs the guard after the gate': ['1b. ${CONFIG_GUARD_MERGE(`feat/${f.name}`)}\n1c. ${TEST_GUARD_MERGE(f)}\n2. ${BY_RECEIPT ? MERGE_RECEIPT(f) : \'\'}Run the GATE once on that exact tree (the confirmed gate: ${A.gate}) — and ${RUN_GATE(\'gate\', rawWt(f), \'gate\', `merge-${f.name}`)}${A.gateExpect ? \'\\n\' + COMPARE(wt(f), \'ok\', true) : \'\'}\n3. Fast-forward', '1c. ${TEST_GUARD_MERGE(f)}\n2. ${BY_RECEIPT ? MERGE_RECEIPT(f) : \'\'}Run the GATE once on that exact tree (the confirmed gate: ${A.gate}) — and ${RUN_GATE(\'gate\', rawWt(f), \'gate\', `merge-${f.name}`)}${A.gateExpect ? \'\\n\' + COMPARE(wt(f), \'ok\', true) : \'\'}\n1b. ${CONFIG_GUARD_MERGE(`feat/${f.name}`)}\n3. Fast-forward'],
  'R4 the guard is run without --fork': ['--head feat/${f.name} --fork`', '--head feat/${f.name}`'],
  'R4 the guard compares against the wrong base': ['config-guard.py check --root ${where} --base ${MAIN} --head', 'config-guard.py check --root ${where} --base HEAD --head'],
  'R4 the merger is not told what to reply for the guard': ['Reply with ok, before, the new ${MAIN} commit, notes and guardExit (step 1b\'s exit code), testGuardExit and testGuardFiles (step 1c)${VERIFY_FIRST ? \'\' : \', and completionExit (the exit code of step 0b)\'}', 'Reply with ok, before, the new ${MAIN} commit, notes, testGuardExit and testGuardFiles (step 1c)${VERIFY_FIRST ? \'\' : \', and completionExit (the exit code of step 0b)\'}'],
  'R4 the merger is not told that a configuration edit is nobody\'s to retry': ['a configuration edit is a decision for the person, and nothing retries it', 'carry on'],
  'R4 a refused guard is read as a failed merge': ['if (m && !m.ok && guardRefused(m)) return { ok: false, configEdited: true, guardExit: m.guardExit, notes: m.notes }', ''],
  'R4 a blocked config edit is not recorded as blocked': ["outcomes.push({ name: f.name, result: 'blocked', because: why, lastIssues: [{ severity: 'blocker', where: storeOnly", "outcomes.push({ name: f.name, result: 'merge-failed', because: why, lastIssues: [{ severity: 'blocker', where: storeOnly"],
  'R4 a refused guard is also recorded as a failed merge': ["    log(`${f.name}: blocked (config-guard refused the merge)`)\n    return\n", "    log(`${f.name}: blocked (config-guard refused the merge)`)\n"],
  'R4 a merge without a guardExit is clean': ['const guardClean = m => !!m && m.guardExit === 0', 'const guardClean = m => !!m && !guardRefused(m)'],
  'R4 a nonzero guardExit with ok=true is clean': ['const guardClean = m => !!m && m.guardExit === 0', 'const guardClean = m => !!m'],
  'R4 a refused guard is read as a clean one': ['const guardRefused = m => !!m && Number.isInteger(m.guardExit) && m.guardExit !== 0', 'const guardRefused = m => false'],
  'R4 an unclean merge does not hold the next feature': ['    if (barrierRed || postMergeFailed || configStop) { hold(f); return }', '    if (barrierRed || postMergeFailed) { hold(f); return }'],
  'R4 an unclean merge does not stop the merge in flight': ['    if (barrierRed || postMergeFailed || configStop) return { held: true }', '    if (barrierRed || postMergeFailed) return { held: true }'],
  'R4 an unclean merge is not flagged in the account': ["${o.configUnclean ? ' [config-guard not clean]' : ''}", ''],
  'R4 a barrier runs after an unclean merge': ['!sinceBarrier.length || postMergeFailed || configStop || barrierRed', '!sinceBarrier.length || postMergeFailed || barrierRed'],
  'R4 the unclean merge is not recorded': ['...(configUnclean ? { configUnclean: true } : {}) })', '})'],
  'R4 the unclean merge does not set the stop': ['if (configUnclean) { configStop = f.name;', 'if (false) { configStop = f.name;'],
  'R4 the account line shows the raw control characters': ["(config-guard.py exit ${m.guardExit}): ${plain(m.notes || '').slice(0, 600)}", "(config-guard.py exit ${m.guardExit}): ${(m.notes || '').slice(0, 600)}"],
  'R4 the verifier is not told to run the guard': ['${MANAGED ? REVOKED_CHECK(f) + \'\\n\' : \'\'}${CONFIG_GUARD_VERIFY(f)}\n', '${MANAGED ? REVOKED_CHECK(f) + \'\\n\' : \'\'}'],
  'R4 the verifier does not treat a changed key as a blocker': ['is a blocker issue at docs/process/pipeline.json, and exit 2', 'is worth a note, and exit 2'],
  'R4 the builder is not told to run the guard': ['${CONFIG_GUARD_BUILD(f)}\n${MANAGED ? TEST_EDIT_GUARD(f)', '${MANAGED ? TEST_EDIT_GUARD(f)'],
  'R4 the builder may change the file': ['you never change it, and a person decides', 'you may change it'],
  'R4 the guard is aimed at the project root for the builder': ['${CONFIG_GUARD_CMD(f, wt(f))} — exit 0 is required', '${CONFIG_GUARD_CMD(f, P)} — exit 0 is required'],
  'R4 the triage merger skips the guard': ['1b. ${CONFIG_GUARD_MERGE(`triage/${cycle}`)}\n', ''],
  'R4 a repair merged with an unclean guard is accepted': ['if (!guardClean(m)) return stop(`the repair merged, but config-guard', 'if (false) return stop(`the repair merged, but config-guard'],
  'R4 the schema does not require guardExit': ["required: ['ok', 'before', 'commit', 'notes', 'guardExit'] }", "required: ['ok', 'before', 'commit', 'notes'] }"],
  'R4 P is not quoted': ['const P = RAW_P ? Q(RAW_P) : RAW_P', 'const P = RAW_P'],
  'R4 SKILL is not quoted': ['const SKILL = RAW_SKILL ? Q(RAW_SKILL) : RAW_SKILL', 'const SKILL = RAW_SKILL'],
  'R4 wt is not quoted': ['const wt = f => Q(rawWt(f))', 'const wt = f => rawWt(f)'],
  'R4 the scratch is not quoted': ["const SCRATCH = (kind, f) => Q(`${A.worktreeRoot || (RAW_P + '.lanes')}/${kind}/${f.name}`)", "const SCRATCH = (kind, f) => `${A.worktreeRoot || (RAW_P + '.lanes')}/${kind}/${f.name}`"],
  'R4 a quote in a path is not escaped': [String.raw`.replace(/'/g, "'\\''") + "'"`, String.raw`.replace(/'/g, "'") + "'"`],
  'R4 a plain path is quoted': ['/^[A-Za-z0-9_@%+=:,.\\/-]+$/.test(String(s)) ? String(s) :', 'false ? String(s) :'],
  'R4 the gate runner gets the quoted path inside double quotes': ["RUN_GATE('gate', rawWt(f), 'gate', `prove-${f.name}`)", "RUN_GATE('gate', wt(f), 'gate', `prove-${f.name}`)"],
  'R4 a dollar sign in the path is not escaped inside double quotes': ["const dq = s => String(s).replace(/[\\\\\"$`]/g, '\\\\$&')", "const dq = s => String(s)"],
})

const MGUARD_ROLES = 'tip:a,classify:a,guard:a,scan:a,plan:a,scan-after:a,decompose:b,scan:b,plan:b,scan-after:b,final:'
const doubtfulA = () => [sec('a', { decomposed: true, pending: ['a-x'], doubtful: { 'a-x': 'has a verification.md the gate refuses' } }), sec('b')]
const classifyOk = { classify: () => ({ ok: true, decided: ['a-x → build, Decided by the manager (owner\'s delegation of x): no report'] }) }
Object.assign(managerScenarios, {
  'manager: the main branch\'s tip is noted before the classifier runs and config-guard.py is run after it, allowing only featureStatus': async src => {
    const r = await runManager(src, { autonomy: 'unblock', sections: doubtfulA() }, undefined, classifyOk)
    const g = r.calls.find(c => c.role === 'guard'), tip = r.calls.find(c => c.role === 'tip')
    return r.calls.map(c => c.role + ':' + (c.slug || '')).join() === MGUARD_ROLES && !!g && !!tip && /git -C \/p rev-parse refs\/heads\/main/.test(tip.prompt) &&
      g.prompt.includes('python3 /s/scripts/config-guard.py check --root /p --base ' + 'a'.repeat(40) + ' --head refs/heads/main --allow featureStatus') && /you change nothing and you decide nothing/.test(g.prompt) &&
      r.children.length === 2 && r.out.some(l => /decisions made by the manager: 2/.test(l))
  },
  'manager: a classifier commit the guard refuses is not trusted: nothing is built, the changed keys and the old tip are said, and main is not reset for the owner': async src => {
    const r = await runManager(src, { autonomy: 'unblock', sections: doubtfulA() }, undefined, { ...classifyOk, guard: () => ({ guardExit: 1, lines: ['refused: config-edited: gate: "make check" -> "true"', 'refused: config-edited: confirmed: false -> true'] }) })
    const text = r.out.join('\n')
    return r.children.length === 0 && !r.calls.some(c => c.role === 'plan' || c.role === 'decompose') && /^a: stopped — the classifier changed docs\/pipeline\.json|^a: stopped — the classifier changed docs\/process\/pipeline\.json beyond featureStatus \(config-guard\.py exit 1\): refused: config-edited: gate: "make check" -> "true" \| refused: config-edited: confirmed/m.test(text) &&
      text.includes('main was at ' + 'a'.repeat(40) + ' before the classifier ran and its commit is NOT trusted: nothing was built') && /reset main to a{40} yourself/.test(text) && /^stopped: the classifier of a changed/m.test(text) &&
      !/decisions made by the manager: [1-9]/.test(text) && r.calls.some(c => c.role === 'final') && !r.calls.some(c => /reset --hard/.test(c.prompt))
  },
  'manager: a guard that did not report an exit code stops the run exactly as a refusal does': async src => {
    for (const reply of [{ lines: [] }, { guardExit: null, lines: [] }, { guardExit: '0', lines: [] }, null, { guardExit: 2, lines: ['config-guard: doubtful: x'] }]) {
      const r = await runManager(src, { autonomy: 'unblock', sections: doubtfulA() }, undefined, { ...classifyOk, guard: () => reply })
      if (r.children.length !== 0 || !r.out.some(l => /^a: stopped — the classifier changed docs\/process\/pipeline\.json beyond featureStatus/.test(l))) return false
    }
    return true
  },
  'manager: a tip that is not 40 hexadecimal characters blocks the section before the classifier runs': async src => {
    for (const sha of ['', 'main', 'abc123', 'g'.repeat(40), 'a'.repeat(41)]) {
      const r = await runManager(src, { autonomy: 'unblock', sections: doubtfulA() }, undefined, { ...classifyOk, tip: () => ({ sha }) })
      if (r.calls.some(c => c.role === 'classify') || !r.out.some(l => /^a: needs the owner — the tip of main could not be noted/.test(l)) || r.children.length !== 1) return false
    }
    return true
  },
  'manager: a classifier that did not finish is still blocked, and the guard is not asked about it': async src => {
    const r = await runManager(src, { autonomy: 'unblock', sections: doubtfulA() }, undefined, { classify: () => ({ ok: false, decided: [] }) })
    return !r.calls.some(c => c.role === 'guard') && r.out.some(l => /^a: needs the owner — classifying a-x did not finish/.test(l))
  },
  'manager: a child pipeline that throws says it stopped with an error and that main may have moved, with the message escaped': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('c')] }, slug => { if (slug === 'a') throw new Error('boom\x1b[2J'); return ['x: merged (attempt 1)', 'barrier: green after x'] })
    const l = r.out.find(x => /^a: blocked/.test(x)) || ''
    return !r.error && l === 'a: blocked — the pipeline stopped with an error: check main before re-running (it may have merged features): boom\\x1b[2J' && !/did not run/.test(r.out.join('\n'))
  },
  'manager: a child that merged a feature without a clean config guard stops the run': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b')] }, slug => ['a-a: merged (attempt 1) [config-guard not clean]', 'b-a: held — config-guard did not pass for a-a, which merged: read docs/process/pipeline.json on main before anything else is built'])
    return r.children.length === 1 && r.out.some(l => /^stopped: config-guard did not pass after a-a, in a: read docs\/process\/pipeline\.json on main/.test(l))
  },
  'manager: a feature the child blocked for a config edit blocks its section and what depends on it': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b', { dependsOn: ['a'] }), sec('c')] }, slug => slug === 'a' ? ['a-a: blocked — its branch changed docs/process/pipeline.json (config-guard.py exit 1): refused: config-edited: gate', 'barrier: green after x'] : ['x: merged (attempt 1)', 'barrier: green after x'])
    return r.out.some(l => /^a: 0 merged, 1 not finished \(a-a\)/.test(l)) && r.out.some(l => /^b: skipped — depends on a/.test(l)) && r.children.some(c => c.slug === 'c')
  },
  'manager: a project path with a space and a quote is one shell word in every prompt, and the planner\'s project is still compared as written': async src => {
    // P-F24: the same at a shallow and at a deep path (a long path with spaces and quotes at every level), so the result cannot depend on the length of the scratch root
    for (const dir of ["/my proj/it's", "/my proj/it's/" + Array.from({ length: 6 }, (_, i) => "lv " + i + " o'k " + "d".repeat(20)).join('/')]) {
      const planArgsAt = slug => ({ ...planArgs(slug), project: dir, skillDir: '/s k' })
      const r = await runManager(src, { project: dir, skillDir: '/s k', autonomy: 'unblock', sections: [sec('a', { decomposed: true, pending: ['a-a'], doubtful: { 'a-x': 'x' } })] }, undefined,
        { ...classifyOk, plan: slug => ({ exitCode: 0, line: 'ok', argsJson: JSON.stringify(planArgsAt(slug)), mainGateKey: true }) })
      const q = "'" + dir.replace(/'/g, "'\\''") + "'"
      const all = r.calls.map(c => c.prompt).join('\n')
      if (!(r.children.length === 1 && r.calls.find(c => c.role === 'plan').prompt.includes('plan-pipeline.py --root ' + q + ' --roadmap docs/ROADMAP-a.md') &&
        r.calls.find(c => c.role === 'plan').prompt.includes("python3 '/s k'/scripts/speckit-seed.py constitution --root " + q) && r.calls.find(c => c.role === 'tip').prompt.includes('git -C ' + q + ' rev-parse') &&
        r.calls.find(c => c.role === 'guard').prompt.includes("python3 '/s k'/scripts/config-guard.py check --root " + q) && !/--root \/my proj/.test(all) && !/git -C \/my proj/.test(all))) return false
    }
    return true
  },
})
Object.assign(managerMutants, {
  'R4 the tip is not noted before the classifier': ["    const tip = await agent(MAIN_TIP(s), { phase: 'Plan', label: `tip:${s.slug}`, schema: TIP_SCHEMA, effort: EFFORT.plan, ...MODEL })\n", "    const tip = { sha: 'a'.repeat(40) }\n"],
  'R4 any tip text is accepted': ["/^[0-9a-f]{40}$/.test(tip.sha.trim())", "tip.sha.trim()"],
  'R4 the classifier is trusted without the guard': ["const g = await agent(CLASSIFY_GUARD(s, before), { phase: 'Plan', label: `guard:${s.slug}`, schema: GUARD_SCHEMA, effort: EFFORT.plan, ...MODEL })\n      if (!(g && g.guardExit === 0)) {", "const g = { guardExit: 0 }\n      if (!(g && g.guardExit === 0)) {"],
  'R4 the guard allows every key': ['--head refs/heads/${A.mainBranch} --allow featureStatus', '--head refs/heads/${A.mainBranch} --allow gate,confirmed,featureStatus'],
  'R4 the guard allows nothing, so a classification is refused': ['--head refs/heads/${A.mainBranch} --allow featureStatus', '--head refs/heads/${A.mainBranch}'],
  'R4 a guard that did not report passes': ['if (!(g && g.guardExit === 0)) {', 'if (g && g.guardExit > 0) {'],
  'R4 the manager keeps going after a refused classifier commit': ["        break\n      }\n      for (const x of c.decided || [])", "      }\n      for (const x of c.decided || [])"],
  'R4 a refused classifier commit does not say the old tip': ['was at ${before} before the classifier ran and its commit is NOT trusted', 'was before the classifier ran'],
  'R4 the manager resets main itself': ["and, if nothing else was committed meanwhile, reset ${A.mainBranch} to ${before} yourself", "and, if nothing else was committed meanwhile, run git -C ${P} reset --hard ${before}"],
  'R4 the decisions of a refused classifier are recorded': ["        stopped = `the classifier of ${s.slug} changed docs/process/pipeline.json beyond featureStatus: read ${A.mainBranch} before anything runs again`\n", "        stopped = `the classifier of ${s.slug} changed docs/process/pipeline.json beyond featureStatus: read ${A.mainBranch} before anything runs again`\n        for (const x of c.decided || []) decisions.push(`${s.slug}: ${x}`)\n"],
  'R4 the thrown message is not escaped': ['(it may have merged features): ${plain((e && e.message) || e)}`', '(it may have merged features): ${(e && e.message) || e}`'],
  'R4 the child failure still says it did not run': ['the pipeline stopped with an error: check ${A.mainBranch} before re-running (it may have merged features)', 'the pipeline did not run'],
  'R4 an unclean merge line does not stop the manager': ["  if (configUnclean) { stopped =", "  if (false) { stopped ="],
  'R4 the manager P is not quoted': ['const P = RAW_P ? Q(RAW_P) : RAW_P', 'const P = RAW_P'],
  'R4 the manager SKILL is not quoted': ['const SKILL = A.skillDir ? Q(A.skillDir) : A.skillDir', 'const SKILL = A.skillDir'],
  'R4 the planner project is compared with the quoted path': ['if (o.project !== RAW_P)', 'if (o.project !== P)'],
})

const NOTE27 = 'The owner decides: report this and stop; do not repair the gate, edit docs/process/pipeline.json or relaunch.'
Object.assign(scenarios, {
  'P-F27 the returned main-gate line carries the rule a launching session must follow, red or not run': async src => {
    const red = await run(src, { mainGate: MG(), features: [feat('a')] }, pass({ barrier: () => ({ ok: false, exitCode: 1, failures: ['tests/test_x.py::test_y'] }) }), { maxCalls: 60 })
    const nr = await run(src, { mainGate: MG(), features: [feat('a')] }, pass({ barrier: () => null }), { maxCalls: 60 })
    const ok = r => !r.error && r.out.filter(l => l.startsWith('main gate: ')).length === 1 && r.out.some(l => l.startsWith('main gate: ') && l.endsWith(' | ' + NOTE27))
    return ok(red) && ok(nr)
  },
  'P-F27 a green main gate says nothing of the owner': async src => {
    const g = await run(src, { mainGate: MG(), features: [feat('a')] }, pass(), { maxCalls: 60 })
    return !g.error && !g.out.some(l => l.includes('The owner decides'))
  },
})
Object.assign(mutants, {
  'P-F27 the returned main-gate line loses the rule': ["+ ` | ${MAIN_GATE_NOTE}`", ""],
  'P-F27 the rule is cut from its separator': ["+ ` | ${MAIN_GATE_NOTE}`", "+ ` ${MAIN_GATE_NOTE}`"],
  'P-F27 the rule no longer says the owner decides': ["'The owner decides: report this and stop;", "'Report this and stop;"],
  'P-F27 the rule allows repairing the gate': ["do not repair the gate, edit docs/process/pipeline.json or relaunch.'", "repair the gate, edit docs/process/pipeline.json or relaunch.'"],
  'P-F27 the rule drops the relaunch ban': ["edit docs/process/pipeline.json or relaunch.'", "edit docs/process/pipeline.json.'"],
  'P-F27 the rule no longer says to stop': ["report this and stop; do not repair", "report this; do not repair"],
})
// ---- #3, store integrity (N7): config-guard.py also refuses a branch that changes the lessons store, and the prompts and the account name the store
const storeLine = 'refused: config-edited: file docs/process/lessons.json: absent -> 1a2b3c4d5e6f'
Object.assign(scenarios, {
  'N7 the builder, the verifier and the merger are each told the guard also guards the lessons store': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass())
    const b = r.calls.find(c => c.role === 'build').prompt, v = r.calls.find(c => c.role === 'verify').prompt, m = r.calls.find(c => c.role === 'merge').prompt
    const why = 'It also guards the lessons store, docs/process/lessons.json and docs/LESSONS.md: only the run\'s recorder writes it, on main, and a branch that changes either is refused with one `refused: config-edited: file <path>: <old> -> <new>` line per file.'
    return [b, v, m].every(p => p.includes(why)) &&
      b.includes('A `refused: config-edited: file <path>:` line names a file of the lessons store instead: put THAT file back as main has it (git show main:<path>, or git rm it when main has none), commit that, and never write the store yourself.') &&
      v.includes('A `refused: config-edited: file <path>:` line is a blocker issue at that path (a file of the lessons store), not at docs/process/pipeline.json.') &&
      /Every `refused: config-edited:` line it prints is a blocker issue at docs\/process\/pipeline\.json, and exit 2/.test(v)
  },
  'N7 a merge refused for the lessons store alone is blocked naming the store, at docs/process/lessons.json': async src => {
    const r = await run(src, { features: [feat('a')] }, pass(guardedMerge({ ok: false, commit: '', notes: storeLine, guardExit: 1 })))
    const rec = r.calls.find(c => c.role === 'record').prompt
    return !r.error && /^a: blocked — its branch changed the lessons store \(docs\/process\/lessons\.json, docs\/LESSONS\.md\) \(config-guard\.py exit 1\): refused: config-edited: file docs\/process\/lessons\.json/.test(line(r.out, 'a')) &&
      /"where": "docs\/process\/lessons\.json"/.test(rec) && /restore the store files as main has them; only the run's recorder writes them/.test(rec) && !/"where": "docs\/process\/pipeline\.json"/.test(rec)
  },
  'N7 a merge refused for a key and a store file keeps the pipeline.json line': async src => {
    const r = await run(src, { features: [feat('a')] }, pass(guardedMerge({ ok: false, commit: '', notes: refusedLines + '\n' + storeLine, guardExit: 1 })))
    const rec = r.calls.find(c => c.role === 'record').prompt
    return !r.error && /^a: blocked — its branch changed docs\/process\/pipeline\.json \(config-guard\.py exit 1\): refused: config-edited: gate/.test(line(r.out, 'a')) &&
      /"where": "docs\/process\/pipeline\.json"/.test(rec) && /restore the file as main has it/.test(rec)
  },
})
Object.assign(mutants, {
  'N7 the account never names the lessons store': ['const what = storeOnly ?', 'const what = false ?'],
})
// ---- #4, the spin stop (off unless spinStop is "feature"): a feature refused the same way as an earlier attempt of the same run ends blocked
const refusedAs = (...notMet) => pass({ verify: (n, att) => att <= notMet.length ? { gateExit: 1, pass: false, notMet: [notMet[att - 1]], issues: [] } : undefined })
const alwaysAC1 = pass({ verify: () => ({ gateExit: 1, pass: false, notMet: ['AC-1'], issues: [] }) })
const sigLogs = (r, n = 'a') => r.logs.filter(l => l.startsWith(`${n}: attempt `) && l.includes(' refusal signature '))
const spinSig = src => {
  const m = src.match(/\/\/ spin-signature: begin\n([\s\S]*?)\n\/\/ spin-signature: end/)
  return m ? new Function(m[1] + '\nreturn spinSignature')() : null
}
Object.assign(scenarios, {
  'spin stop off: the same refusal on every attempt still runs to the tier ceiling': async src => {
    const held = r => !r.error && roleCount(r, 'build') === 3 && line(r.out, 'a').includes('blocked') && !r.out.some(l => /spin stop/.test(l)) &&
      !r.logs.some(l => /spin stop|refusal signature/.test(l)) && r.logs.includes('a: blocked after 3 attempts')
    return held(await run(src, { features: [feat('a', 'C')] }, alwaysAC1)) && held(await run(src, { spinStop: false, features: [feat('a', 'C')] }, alwaysAC1))
  },
  'spin stop on: the second identical refusal ends the feature blocked, names the refusal and merges nothing': async src => {
    const r = await run(src, { spinStop: 'feature', features: [feat('a', 'B')] }, alwaysAC1)
    const l = line(r.out, 'a'), sl = sigLogs(r)
    return !r.error && roleCount(r, 'build') === 2 && l.startsWith('a: blocked') && l.includes('spin stop') && l.includes('not met: ac-1') &&
      l.includes('attempt 2 was refused the same way as attempt 1') && !r.calls.some(c => c.role === 'merge') &&
      sl.length === 2 && /refusal signature [0-9a-f]{12}$/.test(sl[0]) && sl[0].split(' ').pop() === sl[1].split(' ').pop() &&
      r.logs.includes('a: blocked by the spin stop at attempt 2') && !r.logs.some(l => /blocked after/.test(l))
  },
  'spin stop on: a different refusal on the second attempt does not end the feature': async src => {
    const r = await run(src, { spinStop: 'feature', features: [feat('a', 'B')] }, refusedAs('AC-1', 'AC-2'))
    const sl = sigLogs(r)
    return !r.error && line(r.out, 'a').includes('merged (attempt 3)') && !r.out.some(l => /spin stop/.test(l)) && sl.length === 2 && sl[0].split(' ').pop() !== sl[1].split(' ').pop()
  },
  'spin stop on: an infrastructure refusal never counts': async src => {
    const r = await run(src, { spinStop: 'feature', features: [feat('a', 'C')] }, pass({ prove: () => ({ ready: false, notes: '', blockers: ['the gate runner was killed (exit 137)'] }) }))
    const sl = sigLogs(r)
    return !r.error && roleCount(r, 'build') === 3 && line(r.out, 'a').includes('blocked') && !r.out.some(l => /spin stop/.test(l)) &&
      sl.length === 3 && sl.every(l => l.endsWith(' refusal signature none'))
  },
  'spin stop on: hashes and line numbers do not make two refusals different': async src => {
    const r = await run(src, { spinStop: 'feature', features: [feat('a', 'B')] },
      pass({ prove: (n, att) => att === 1 ? { ready: false, notes: '', blockers: ['FAILED tests/t.py:12 at abc1234'] } : att === 2 ? { ready: false, notes: '', blockers: ['FAILED tests/t.py:40 at def5678'] } : undefined }))
    const l = line(r.out, 'a')
    return !r.error && roleCount(r, 'build') === 2 && l.includes('spin stop') && l.includes('failed tests/t.py:<line> at <hash>') && !r.calls.some(c => c.role === 'merge')
  },
  'spin stop on: the signature vectors hold': async src => {
    const sig = spinSig(src)
    if (typeof sig !== 'function') return false
    const one = sig(['not met: ac-1'])
    return typeof one === 'string' && one.length > 0 &&
      sig(['Not Met: AC-1']) === one &&                                                              // case only differs
      sig(['failed at abc1234']) === sig(['failed at 9f8e7d6c']) &&                                  // hash differs
      sig(['tests/t.py:12 failed']) === sig(['tests/t.py:40:7 failed']) && sig(['at line 3']) === sig(['at line 90']) &&  // line differs
      sig(['not met: ac-1']) !== sig(['not met: ac-2']) &&                                           // a different criterion
      sig(['the gate runner was killed (exit 137)', 'a usage limit was reached', 'the provider answered 503', 'the verifier returned nothing']) === null &&  // all infrastructure
      sig(['not met: ac-1', 'not met: ac-2']) === sig(['not met: ac-2', 'not met: ac-1']) &&         // item order
      sig([]) === null && sig(null) === null &&                                                      // empty
      sig(['not met:  AC-1\n']) === sig(['not met: AC-1']) &&                                       // whitespace
      sig([{ severity: 'blocker', where: 'criterion', problem: 'not met: AC-1', fix: 'meet it' }]) === sig([{ severity: 'major', where: 'criterion', problem: 'not met: ac-1', fix: 'other' }])
  },
  'spin stop on: a no-verdict prover reply never counts': async src => {
    const held = async over => {
      const r = await run(src, { spinStop: 'feature', noVerdict: { perFeature: 0, consecutive: 5 }, features: [feat('a', 'C')], ...over },
        pass({ prove: () => ({ infrastructure: true, ready: false, notes: '', blockers: ['the disk is full'] }) }))
      const sl = sigLogs(r)
      return !r.error && roleCount(r, 'build') === 3 && line(r.out, 'a').includes('blocked') && !r.out.some(l => /spin stop/.test(l)) &&
        sl.length === 3 && sl.every(l => l.endsWith(' refusal signature none'))
    }
    return await held({}) && await held({ gateOrder: 'verify-first' })
  },
  'spin stop on: a refusal repeating an earlier, not the previous, attempt stops': async src => {
    const r = await run(src, { spinStop: 'feature', features: [feat('a', 'B')] }, refusedAs('AC-1', 'AC-2', 'AC-1'))
    const l = line(r.out, 'a')
    return !r.error && roleCount(r, 'build') === 3 && l.startsWith('a: blocked') && l.includes('attempt 3 was refused the same way as attempt 1') && l.includes('not met: ac-1') &&
      !r.calls.some(c => c.role === 'merge')
  },
  'spin stop on: a builder that did not finish for the same reason twice stops': async src => {
    const r = await run(src, { spinStop: 'feature', features: [feat('a', 'B')] }, pass({ build: () => ({ ready: false, summary: '', blockers: ['cannot compile foo'] }) }))
    const l = line(r.out, 'a')
    return !r.error && roleCount(r, 'build') === 2 && l.includes('attempt 2 was refused the same way as attempt 1') && l.includes('cannot compile foo')
  },
  'spin stop on: verify-first, a gate that refuses a passed feature the same way twice stops': async src => {
    const r = await run(src, { spinStop: 'feature', gateOrder: 'verify-first', features: [feat('a', 'B')] }, pass({ prove: () => ({ ready: false, notes: '', blockers: ['FAILED tests/t.py::x'] }) }))
    const l = line(r.out, 'a')
    return !r.error && roleCount(r, 'build') === 2 && roleCount(r, 'verify') === 2 && l.includes('attempt 2 was refused the same way as attempt 1') &&
      l.includes('failed tests/t.py::x') && l.includes('; branch feat/a carries a PASS report that the gate refused') && !r.calls.some(c => c.role === 'merge')
  },
  'spin stop on: a spared prover is not counted, and each spent attempt is signed once': async src => {
    let k = 0
    const r = await run(src, { spinStop: 'feature', features: [feat('a', 'C')] },
      pass({ prove: () => (k++ % 2 === 0) ? { infrastructure: true, ready: false, notes: '', blockers: ['FAILED x'] } : { ready: false, notes: '', blockers: ['FAILED x'] } }))
    const sl = sigLogs(r)
    return !r.error && roleCount(r, 'build') === 2 && roleCount(r, 'prove') === 4 && sl.length === 2 &&
      sl[0].startsWith('a: attempt 1 ') && sl[1].startsWith('a: attempt 2 ') && r.logs.includes('a: blocked by the spin stop at attempt 2')
  },
  'spin stop on: at tier A, a reviewer\'s major repeated stops': async src => {
    const r = await run(src, { spinStop: 'feature', features: [feat('a', 'A')] },
      pass({ review: () => ({ issues: [{ severity: 'major', where: 'src/x.py:10', problem: 'leaks a handle', fix: 'f' }] }) }))
    const l = line(r.out, 'a')
    return !r.error && roleCount(r, 'build') === 2 && l.includes('spin stop: attempt 2 was refused the same way as attempt 1') && l.includes('leaks a handle') &&
      l.includes('; branch feat/a carries a PASS report the tier A reviewer refused in attempt 2') && r.logs.includes('a: blocked by the spin stop at attempt 2') &&
      !r.calls.some(c => c.role === 'merge')
  },
  'spin stop on: in manager mode two features refused the same way once each are not stopped by each other': async src => {
    const r = await run(src, { spinStop: 'feature', managerMode: true, features: [feat('a', 'B'), feat('b', 'B')] }, refusedAs('AC-1'))
    return !r.error && line(r.out, 'a').includes('merged (attempt 2)') && line(r.out, 'b').includes('merged (attempt 2)') && !r.out.some(l => /spin stop/.test(l))
  },
})
Object.assign(mutants, {
  'spin stop never fires': ['if (earlier) { spun = ', 'if (false) { spun = '],
  'spin stop fires on any second refusal': ['seen.find(s => s.sig === sig)', 'seen.find(s => true)'],
  'spin signature keeps line numbers': [String.raw`.replace(/(\.[a-z0-9]+):\d+(:\d+)?\b/g, '$1:<line>')`, ''],
  'spin stop counts infrastructure': ['.filter(t => t && !SPIN_INFRA.some(rx => rx.test(t)))', '.filter(t => t)'],
  'spin stop is on unless set to false': ["const SPIN = A.spinStop === 'feature'", 'const SPIN = A.spinStop !== false'],
  'spin stop counts a no-verdict reply': ['const sig = counted ? spinSignature(feedback) : null', 'const sig = spinSignature(feedback)'],
  'spin stop compares with the previous attempt only': ['seen.find(s => s.sig === sig)', '[seen[seen.length - 1]].find(s => s && s.sig === sig)'],
  'spin stop never counts a builder that did not finish': ['      if (spinRepeat(attempt)) break\n      continue', '      continue'],
  'spin stop skips tier A': ["    if (spinRepeat(attempt)) break\n  }", "    if (tier !== 'A' && spinRepeat(attempt)) break\n  }"],
  'spin stop counts a verify-first no-verdict reply': ['if (gateRefused) { if (spinRepeat(attempt, !proveNV)) break; continue }', 'if (gateRefused) { if (spinRepeat(attempt)) break; continue }'],
  'spin stop never counts a verify-first gate refusal': ['if (gateRefused) { if (spinRepeat(attempt, !proveNV)) break; continue }', 'if (gateRefused) continue'],
  'spin stop signs a spared prover too': ['if (!spared && spinRepeat(attempt, !proveNV)) break;', 'if (spinRepeat(attempt, !proveNV)) break;'],
})
Object.assign(managerScenarios, {
  'manager: a plan that dropped spinStop is asked again': async src => {
    let n = 0
    const { spinStop, ...dropped } = planArgs('a')
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] })] }, undefined,
      { plan: slug => n++ === 0 ? { exitCode: 0, line: 'ok', argsJson: JSON.stringify(dropped) } : undefined })
    const plans = r.calls.filter(c => c.role === 'plan')
    return plans.length === 2 && /it lacks spinStop/.test(plans[1].prompt) && r.children.length === 1
  },
})
Object.assign(managerMutants, {
  'spinStop dropped from ARGS_ALWAYS is accepted': ["const ARGS_ALWAYS = ['gateOrder', 'mergeGate', 'verifier', 'selfMutate', 'hardware', 'noVerdict', 'gateExpect', 'spinStop']", "const ARGS_ALWAYS = ['gateOrder', 'mergeGate', 'verifier', 'selfMutate', 'hardware', 'noVerdict', 'gateExpect']"],
})
// ---- #3, the lessons ledger (off unless the owner's `lessons` is true): the refusals of a feature that then merged reach the RECORD agent with the
// recorder's instruction; off, every RECORD prompt is the one it was before the ledger
const lessonsRecordOf = r => (r.calls.find(c => c.role === 'record') || {}).prompt || ''
const lessonsRefusedOnce = pass({
  verify: (n, att) => n === 'a' && att === 1 ? { gateExit: 1, pass: false, notMet: ['AC-1'], issues: [{ severity: 'major', where: 'src/x.py:3', problem: 'off by one at the upper bound', fix: 'f' },
    { severity: 'blocker', where: 'gate', problem: 'the gate runner was killed (exit 137)', fix: 'f' }, { severity: 'minor', where: 'src/x.py:9', problem: 'a minor style point', fix: 'f' }] } : undefined,
  review: (n, att) => att === 1 ? { issues: [{ severity: 'major', where: 'src/y.py:7', problem: 'leaks a file handle', fix: 'f' }] } : undefined })
const RECORDER_REF = (() => {
  const m = fs.readFileSync(path.join(HERE, '..', 'references', 'lessons.md'), 'utf8').match(/<!-- recorder:begin -->\n([\s\S]*?)\n<!-- recorder:end -->/)
  return m ? m[1] : null
})()
Object.assign(scenarios, {
  'lessons off: the RECORD prompt of a feature refused once then merged is the one without the ledger, absent or false': async src => {
    const absent = await run(src, { features: [feat('a', 'A')] }, lessonsRefusedOnce)
    const off = await run(src, { lessons: false, features: [feat('a', 'A')] }, lessonsRefusedOnce)
    const word = await run(src, { lessons: 'yes', features: [feat('a', 'A')] }, lessonsRefusedOnce)
    const p = lessonsRecordOf(absent)
    return !absent.error && line(absent.out, 'a').includes('merged (attempt 2)') && p.length > 0 && p === lessonsRecordOf(off) && p === lessonsRecordOf(word) &&
      !/lessons\.py|LESSONS|lessons\.json|off by one|leaks a file handle/.test(p) && /commit exactly docs\/ROADMAP\.md and docs\/roadmap-history\.md on main with the message "docs: record pipeline run"\. Change nothing else\.\n3\. /.test(p) &&
      JSON.stringify(absent.out) === JSON.stringify(off.out)
  },
  'lessons on: a feature refused once then merged puts its findings and lessons.py record in the RECORD prompt': async src => {
    const r = await run(src, { lessons: true, features: [feat('a', 'A')] }, lessonsRefusedOnce)
    const p = lessonsRecordOf(r)
    const at = s => p.indexOf(s)
    return !r.error && line(r.out, 'a').includes('merged (attempt 2)') && RECORDER_REF !== null && p.includes(RECORDER_REF) &&
      p.includes('python3 .claude/skills/spec-driven-roadmap/scripts/lessons.py record --root /p --from <that lessons file> --findings <that findings file>\nthen delete both files.') &&
      p.includes('write the findings below, byte for byte, to a second temporary file outside the project (the findings file)') &&
      p.includes('"by": "verifier"') && p.includes('"text": "criterion: not met: AC-1"') && p.includes('"text": "src/x.py:3: off by one at the upper bound"') &&
      p.includes('"by": "reviewer"') && p.includes('"text": "src/y.py:7: leaks a file handle"') && p.includes('"attempt": 1') &&
      !p.includes('killed (exit 137)') && !p.includes('a minor style point') &&
      p.includes('2c. Commit exactly docs/ROADMAP.md, docs/roadmap-history.md and, when lessons.py wrote them, docs/process/lessons.json and docs/LESSONS.md on main') &&
      !p.includes('and commit exactly') && at('status-block.py') < at('lessons.py record') && at('lessons.py record') < at('2c. Commit exactly') && at('2c. Commit exactly') < at('3. Reply recorded=true')
  },
  'lessons on: a blocked feature contributes nothing, a merged one at most 30 findings': async src => {
    const many = Array.from({ length: 40 }, (_, i) => ({ severity: 'major', where: `src/m.py:${i + 1}`, problem: `finding ${i + 1} ` + 'x'.repeat(400), fix: 'f' }))
    const r = await run(src, { lessons: true, features: [feat('a', 'C'), feat('b', 'B')] }, pass({
      verify: (n, att) => n === 'a' ? { gateExit: 1, pass: false, notMet: ['AC-9'], issues: [] } : att === 1 ? { gateExit: 1, pass: false, notMet: [], issues: many } : undefined }))
    const p = lessonsRecordOf(r)
    const findings = p.split('The findings, by feature (JSON):\n')[1] ? p.split('The findings, by feature (JSON):\n')[1].split('\n2c. ')[0] : ''
    let parsed = null
    try { parsed = JSON.parse(findings) } catch (e) { parsed = null }
    const items = (findings.match(/"by": "verifier"/g) || []).length
    const only = await run(src, { lessons: true, features: [feat('a', 'C')] }, pass({ verify: () => ({ gateExit: 1, pass: false, notMet: ['AC-9'], issues: [] }) }))
    const clean = await run(src, { lessons: true, features: [feat('a', 'C')] }, pass())
    const plainRecord = await run(src, { features: [feat('a', 'C')] }, pass())
    return !r.error && line(r.out, 'a').includes('blocked') && line(r.out, 'b').includes('merged (attempt 2)') && parsed !== null && Object.keys(parsed).join() === 'b' &&
      !findings.includes('AC-9') && items === 30 && parsed.b.every(i => i.text.length <= 300) && findings.includes('finding 30 ') && !findings.includes('finding 31 ') &&
      !/lessons\.py/.test(lessonsRecordOf(only)) && lessonsRecordOf(clean) === lessonsRecordOf(plainRecord)
  },
})
Object.assign(mutants, {
  'lessons: the recorder is on without the owner\'s key': ['const LESSONS = A.lessons === true', 'const LESSONS = true'],
})
// ---- #14: the destructive-step scan before a section's plan (a hit the delegation does not name stops it) and after its build (reported only)
const HIT = (path, ln, cls, covered = false) => ({ path, line: ln, class: cls, text: 'x', covered })
const SCAN_A = 'python3 /s/scripts/destructive-scan.py --root /p --delegation --json docs/ROADMAP-a.md --if-present specs/a-a/plan.md --if-present specs/a-a/tasks.md — and reply exitCode'
const builtA = () => [sec('a', { decomposed: true, pending: ['a-a'] }), sec('b', { decomposed: true, pending: ['b-a'] })]
const scanOf = (slug, hits, over) => (s, prompt) => s === slug ? scanReply(prompt, hits, over) : undefined
Object.assign(managerScenarios, {
  'M14 a section with a destructive step the delegation does not name needs the owner and is not built': async src => {
    const r = await runManager(src, { sections: builtA() }, undefined, { scan: scanOf('a', [HIT('docs/ROADMAP-a.md', 3, 'rm-recursive'), HIT('specs/a-a/plan.md', 7, 'docker-volume-rm', true)]) })
    const many = await runManager(src, { sections: builtA() }, undefined, { scan: scanOf('a', Array.from({ length: 7 }, (_, i) => HIT('specs/a-a/tasks.md', i + 1, 'docker-system-prune'))) })
    return !r.calls.some(c => c.role === 'plan' && c.slug === 'a') && r.children.map(c => c.slug).join() === 'b' &&
      r.calls.find(c => c.role === 'scan' && c.slug === 'a').prompt.includes(SCAN_A) &&
      r.out.includes('a: needs the owner — destructive step(s) the delegation does not name: docs/ROADMAP-a.md:3 rm-recursive') &&
      many.out.includes('a: needs the owner — destructive step(s) the delegation does not name: ' + [1, 2, 3, 4, 5].map(n => 'specs/a-a/tasks.md:' + n + ' docker-system-prune').join(', ') + ', and 2 more')
  },
  'M14 a destructive step the delegation names is built': async src => {
    const r = await runManager(src, { sections: builtA() }, undefined, { scan: scanOf('a', [HIT('docs/ROADMAP-a.md', 3, 'docker-volume-rm', true)]) })
    return r.children.map(c => c.slug).join() === 'a,b' && !r.out.some(l => /needs the owner/.test(l))
  },
  'M14 a scan that could not run holds the section, never builds it': async src => {
    const replies = [
      () => null, p => ({ ...scanReply(p), exitCode: 2 }), () => ({ exitCode: 0, json: 'destructive-scan: 0 hit(s) in 1 file(s), 0 not covered' }),
      p => scanReply(p, [], { uncovered: '0' }), p => scanReply(p, [], { uncovered: 1 }), p => scanReply(p, [], { absent: ['specs/a-a/plan.md'] }), p => scanReply(p, [], { hits: 'none' }),
    ]
    for (const reply of replies) {
      const r = await runManager(src, { sections: builtA() }, undefined, { scan: (s, p) => s === 'a' ? reply(p) : undefined })
      if (r.children.map(c => c.slug).join() !== 'b' || r.calls.some(c => c.role === 'plan' && c.slug === 'a') ||
        !r.out.some(l => l.startsWith('a: needs the owner — the destructive-step scan could not be read: '))) return false
    }
    const name = await runManager(src, { sections: [sec('a')] }, undefined, { decompose: () => ({ ok: true, features: ['a-a', 'Bad name'], decided: [] }) })
    return name.children.length === 0 && !name.calls.some(c => c.role === 'scan' || c.role === 'plan') &&
      name.out.includes('a: needs the owner — the destructive-step scan could not be read: feature name Bad name is not a roadmap name')
  },
  'M14 a section with no destructive step is built and scanned once before': async src => {
    const r = await runManager(src, { sections: [sec('a', { decomposed: true, pending: ['a-a'] }), sec('b')] })
    const roles = r.calls.map(c => c.role + ':' + (c.slug || '')), sa = r.calls.find(c => c.role === 'scan' && c.slug === 'a'), sb = r.calls.find(c => c.role === 'scan' && c.slug === 'b')
    return r.children.map(c => c.slug).join() === 'a,b' && roles.filter(x => x === 'scan:a').length === 1 && roles.indexOf('scan:a') < roles.indexOf('plan:a') &&
      roles.indexOf('decompose:b') < roles.indexOf('scan:b') && roles.indexOf('scan:b') < roles.indexOf('plan:b') && sa.prompt.includes(SCAN_A) &&
      sb.prompt.includes('--json docs/ROADMAP-b.md --if-present specs/b-a/plan.md --if-present specs/b-a/tasks.md — and reply') &&
      /You run that one command, you change nothing and you decide nothing/.test(sa.prompt) && sa.schema.properties.exitCode.type === 'integer' &&
      sa.schema.required.join() === 'exitCode,json' && !r.out.some(l => /destructive/.test(l))
  },
  'M14 a hit after the build is reported and stops nothing': async src => {
    const hit = await runManager(src, { sections: builtA() }, undefined, { 'scan-after': scanOf('a', [HIT('specs/x/plan.md', 2, 'docker-volume-rm'), HIT('specs/x/tasks.md', 9, 'rm-recursive', true)]) })
    const bad = await runManager(src, { sections: builtA() }, undefined, { 'scan-after': (s, p) => s === 'a' ? { ...scanReply(p), exitCode: 2 } : undefined })
    const after = hit.calls.find(c => c.role === 'scan-after' && c.slug === 'a')
    return hit.children.map(c => c.slug).join() === 'a,b' && bad.children.map(c => c.slug).join() === 'a,b' && !!after &&
      after.prompt.includes('--json docs/ROADMAP-a.md --if-present specs/x/plan.md --if-present specs/x/tasks.md — and reply') &&
      hit.out.includes('a: built with destructive step(s): specs/x/plan.md:2: docker-volume-rm, specs/x/tasks.md:9: rm-recursive') &&
      bad.out.includes('a: the destructive-step scan after the build could not be read: destructive-scan.py exit 2') &&
      ![...hit.out, ...bad.out].some(l => /^stopped:|needs the owner/.test(l))
  },
  'M14 a scan reply that does not list the roadmap as scanned holds the section': async src => {
    for (const scanned of [[], ['docs/ROADMAP-b.md'], 'docs/ROADMAP-a.md']) {
      const r = await runManager(src, { sections: builtA() }, undefined, { scan: scanOf('a', [], { scanned }) })
      if (r.children.map(c => c.slug).join() !== 'b' || !r.out.includes('a: needs the owner — the destructive-step scan could not be read: it does not list docs/ROADMAP-a.md as scanned')) return false
    }
    return true
  },
})
Object.assign(managerMutants, {
  'M14 an uncovered hit is ignored': ['  if (scanned.uncovered > 0) { blockedSections.add(s.slug)', '  if (false) { blockedSections.add(s.slug)'],
  'M14 a scan that exits 2 builds the section': ['if (r.exitCode !== 0) return [', 'if (r.exitCode !== 0 && r.exitCode !== 2) return ['],
  'M14 the scan is never asked': ["  const scan = await agent(SCAN(s, 'before the plan', scanBefore), { phase: 'Plan', label: `scan:${s.slug}`, schema: SCAN_SCHEMA, effort: EFFORT.plan, ...MODEL })", "  const scan = { exitCode: 0, json: JSON.stringify({ hits: [], absent: scanBefore, scanned: [s.roadmap], uncovered: 0 }) }"],
  'M14 a reply with no scanned roadmap builds': ['j.scanned.includes(s.roadmap)', 'true'],
})
// A paid run of manager-build on 4.0.1: the decomposer wrote `- [feature] ... status: answered. **Decided by the manager ...**: ...` as its prompt
// said, and feature-brief.py refused that feature on every builder attempt (no `**<feature>**` opening, no `Answer:`). The prompt now states the line.
Object.assign(managerScenarios, {
  'M7 an answered question the decomposer writes is one feature-brief reads': async src => {
    const r = await runManager(src, { sections: [sec('a')] })
    const p = r.calls.find(c => c.role === 'decompose').prompt
    return p.includes('**<feature>**') && p.includes('status: answered') && p.includes("Answer: **Decided by the manager (owner's delegation of 2026-09-29)") &&
      p.includes('cross-cutting') && p.includes('affects:')
  },
})
Object.assign(managerMutants, {
  'M7 the decomposer prompt drops the answered-question form': [
    "Write each as one bullet the builder's brief reads (${SKILL}/scripts/feature-brief.py; ${SKILL}/references/speckit-cycle.md §2c), in the section's \\`## Open Questions\\`: \\`- **<feature>** — <question>? status: answered. Answer: **Decided by the manager (owner's delegation of ${A.delegatedOn || 'the recorded date'})**: <the answer>. <one sentence of why>\\` (the answer may also sit on a wrapped line or a nested bullet, never after a blank line). An item of one feature opens with **<feature>**; a cross-cutting question keeps its \\`cross-cutting\\` tag and its affects: line (decompose-phase.md Step 7a); either way an answered item carries Answer: as above. An item of a feature that neither opens with **<feature>** nor carries an affects: line, or an answered one with no Answer:, stops that feature's builder before it starts. The owner reviews",
    "Write each as \\`status: answered\\`, its answer beginning **Decided by the manager (owner's delegation of ${A.delegatedOn || 'the recorded date'})**: followed by the answer and one sentence of why — the owner reviews",
  ],
})
// ---- #9 point 5, the recheck: the completion gate is run again before main comes in, by the merger (gate-first, step 0b) or the prover (verify-first, step 0), and the
// script reads that exit, never the verifier's: an exit that is not 0 blocks the feature unmerged and nothing retries it; 2 is no verdict; the warning words reach the account.
const REFUSED_NOTES = 'refused: faults-missing: tier A (main\'s docs/ROADMAP.md: size large): no Faults row'
const recordOf = r => (r.calls.find(c => c.role === 'record') || { prompt: '' }).prompt
const completionIssues = r => (recordOf(r).match(/"where": "completion gate"/g) || []).length
Object.assign(scenarios, {
  'gate-first: the merger runs the completion gate again before main comes in, and a non-zero exit blocks the feature unmerged, never retried': async src => {
    const r = await run(src, { features: [feat('a', 'C'), feat('b', 'B', ['a'])] }, pass({ merge: n => (n === 'a' ? { ok: false, before: 'b0', commit: '', notes: REFUSED_NOTES, completionExit: 1 } : undefined) }))
    const mc = r.calls.find(c => c.role === 'merge'), m = mc.prompt
    const recheck = '0b. COMPLETION RECHECK, before anything else changes the branch: in /p, with feat/a checked out'
    const vf = await run(src, { gateOrder: 'verify-first', features: [feat('a', 'C')] }, pass())
    const vm = vf.calls.find(c => c.role === 'merge')
    // any exit other than 0 and 2 refuses (3 as well as 1), and warnings beside a refusal never let it through
    for (const [over, said] of [[{ completionExit: 3 }, '3'], [{ completionExit: 1, warnings: ['faults-waived'] }, '1']]) {
      const x = await run(src, { features: [feat('a', 'C'), feat('b', 'B', ['a'])] }, pass({ merge: n => (n === 'a' ? { ok: false, before: 'b0', commit: '', notes: REFUSED_NOTES, ...over } : undefined) }))
      if (x.error || line(x.out, 'a') !== 'a: blocked — the completion gate, run again by the merger before main came in, exited ' + said + ' while the verifier reported 0: ' + REFUSED_NOTES ||
          roleCount(x, 'merge') !== 1 || roleCount(x, 'build') !== 1 || !/^b: skipped/.test(line(x.out, 'b'))) return false
    }
    return !r.error && m.includes('that is `before`.\n' + recheck) && m.includes('When it is 1, change nothing further and bring nothing in: reply ok=false') && m.indexOf(recheck) < m.indexOf('\n1. In /p: ') &&
      m.includes('run the completion gate the verifier ran: python3 .claude/skills/spec-driven-roadmap/scripts/speckit-gate.py check a --root /p --main main — and report its exit code as completionExit') &&
      /reply ok=false with completionExit and the refused: lines it printed/.test(m) && m.includes("notes and guardExit (step 1b's exit code), testGuardExit and testGuardFiles (step 1c), and completionExit (the exit code of step 0b)") &&
      ['completionExit', 'warnings'].every(k => mc.schema.required.includes(k)) && mc.schema.properties.completionExit.type === 'number' && !!mc.schema.properties.infrastructure &&
      line(r.out, 'a') === 'a: blocked — the completion gate, run again by the merger before main came in, exited 1 while the verifier reported 0: ' + REFUSED_NOTES &&
      roleCount(r, 'build') === 1 && roleCount(r, 'merge') === 1 && /^b: skipped/.test(line(r.out, 'b')) && !r.calls.some(c => c.name === 'b') && completionIssues(r) === 1 &&
      !vf.error && vm.prompt.includes('that is `before`.\n1. In /p: ') && !/0b\.|COMPLETION RECHECK|completionExit/.test(vm.prompt) && !vm.schema.required.includes('completionExit')
  },
  'verify-first: the prover runs the completion gate again before main comes in, and a non-zero exit blocks the feature unmerged, never retried': async src => {
    const VF = { gateOrder: 'verify-first', features: [feat('a', 'C'), feat('b', 'B', ['a'])] }
    const r = await run(src, VF, pass({ prove: n => (n === 'a' ? { ready: false, notes: REFUSED_NOTES, blockers: ['the completion gate exited 1'], completionExit: 1 } : undefined) }))
    // a ready reply that does not say 0 is not clean either: blocked the same way, never merged
    const silent = await run(src, VF, pass({ prove: n => (n === 'a' ? { ready: true, notes: '', blockers: [], completionExit: undefined } : undefined) }))
    const pc = r.calls.find(c => c.role === 'prove'), p = pc.prompt
    const gf = await run(src, { features: [feat('a', 'C')] }, pass())
    const gp = gf.calls.find(c => c.role === 'prove')
    const blockedOnce = (x, said) => !x.error && roleCount(x, 'build') === 1 && roleCount(x, 'verify') === 1 && roleCount(x, 'prove') === 1 && !x.calls.some(c => c.role === 'merge') &&
      line(x.out, 'a') === 'a: blocked — the completion gate, run again by the prover, exited ' + said + ', so the feature was not merged' && /^b: skipped/.test(line(x.out, 'b')) && completionIssues(x) === 1
    // the unrecoverable direction: a ready reply whose recheck is not exactly 0 never merges (one prove call, blocked)
    for (const [exit, said, warnings] of [[1, '1', []], [null, 'null', []], ['0', '"0"', []], [1, '1', ['faults-waived']], [undefined, 'nothing (no completionExit was reported)', ['faults-waived']]]) {
      const x = await run(src, VF, pass({ prove: n => (n === 'a' ? { ready: true, notes: '', blockers: [], completionExit: exit, warnings } : undefined) }))
      if (!blockedOnce(x, said)) return false
    }
    return blockedOnce(r, '1') && blockedOnce(silent, 'nothing (no completionExit was reported)') && recordOf(r).includes('the completion gate, run again by the prover, exited 1: ' + REFUSED_NOTES) &&
      p.includes('do not verify again: you are the last step before the merge.\n0. COMPLETION RECHECK, before anything else changes the branch: in /p') && p.indexOf('0. COMPLETION RECHECK') < p.indexOf("\n1. In the feature's working tree") &&
      /reply ready=false with completionExit and the refused: lines it printed/.test(p) && p.includes('Report completionExit (the exit code of step 0). Reply ready=true only when main is in the branch') &&
      ['completionExit', 'warnings'].every(k => pc.schema.required.includes(k)) && !!pc.schema.properties.infrastructure &&
      !gf.error && !/COMPLETION RECHECK|completionExit/.test(gp.prompt) && !gp.schema.required.includes('completionExit')
  },
  'a merger that merged with a completion recheck that was not 0, or whose completionExit is named undefined, is said in the account and holds every later feature': async src => {
    for (const over of [{ completionExit: 1 }, { completionExit: undefined }, { completionExit: '0' }, { completionExit: null }]) {
      const r = await run(src, { barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b', 'B', ['a'])] }, pass({ merge: () => ({ ok: true, before: 'b0', commit: 'c', notes: '', ...over }) }))
      if (r.error || !/^a: merged \(attempt 1\) \[completion gate not clean\]$/.test(line(r.out, 'a')) ||
          line(r.out, 'b') !== "b: held — the completion gate was not clean when the merger ran it for a, which merged: read that feature's report on main before anything else is built" ||
          r.calls.some(c => c.name === 'b') || r.calls.some(c => c.role === 'barrier') || !/"completionUnclean": true/.test(recordOf(r))) return false
    }
    // an unclean recheck that also carries warnings keeps its mark and its hold: the warnings never hide it
    const warned = await run(src, { barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b', 'B', ['a'])] }, pass({ merge: () => ({ ok: true, before: 'b0', commit: 'c', notes: '', completionExit: 1, warnings: ['faults-waived'] }) }))
    if (warned.error || line(warned.out, 'a') !== 'a: merged (attempt 1) [completion gate not clean] [gate warnings: faults-waived]' || !/^b: held — the completion gate was not clean/.test(line(warned.out, 'b')) ||
        warned.calls.some(c => c.name === 'b') || warned.calls.some(c => c.role === 'barrier')) return false
    // beside another mark of the account line, the unclean mark is still said, and still holds
    const pushed = await run(src, { push: true, features: [feat('a'), feat('b', 'B', ['a'])] }, pass({ merge: () => ({ ok: true, before: 'b0', commit: 'c', notes: '', pushed: false, completionExit: 1 }) }))
    if (pushed.error || line(pushed.out, 'a') !== 'a: merged (attempt 1) [push failed] [completion gate not clean]' || !/^b: held — the completion gate was not clean/.test(line(pushed.out, 'b')) ||
        pushed.calls.some(c => c.name === 'b')) return false
    // with two lanes a merge already in flight is held too
    const two = await run(src, { lanes: 2, features: [feat('a', 'B', [], 1), feat('b', 'B', [], 2)] }, pass({ merge: n => (n === 'a' ? { ok: true, before: 'b0', commit: 'c', notes: '', completionExit: 1 } : undefined) }))
    return !two.error && /^b: held — the completion gate was not clean when the merger ran it for a/.test(line(two.out, 'b')) && roleCount(two, 'merge') === 1
  },
  'a completion recheck that exits 2 is no verdict: the prover is asked again without an attempt, the merger merges nothing, and no feature is blocked for it': async src => {
    let q = 0
    const vf = await run(src, { gateOrder: 'verify-first', features: [feat('a', 'C')] }, pass({ prove: () => (q++ === 0 ? { ready: false, notes: 'speckit-gate: could not decide', blockers: [], completionExit: 2 } : undefined) }), { maxCalls: 60 })
    if (vf.error || vf.calls.map(c => c.role).join() !== 'build,verify,prove,prove,merge,record' || !line(vf.out, 'a').includes('merged (attempt 1)')) return false
    // a gate-first prover is never asked for the recheck: a completionExit 2 it adds anyway is not read as no verdict
    const gp = await run(src, { features: [feat('a', 'C')] }, pass({ prove: () => ({ ready: true, notes: '', blockers: [], completionExit: 2 }) }), { maxCalls: 60 })
    if (gp.error || gp.calls.map(c => c.role).join() !== 'build,prove,verify,merge,record' || line(gp.out, 'a') !== 'a: merged (attempt 1)') return false
    // a merger reply ok: false with completionExit 2 and no infrastructure field, and one that says ok: true with it: merge-failed, never blocked
    for (const reply of [{ ok: false, before: 'b0', commit: '', notes: 'speckit-gate: could not decide', completionExit: 2 }, { ok: true, before: 'b0', commit: 'c', notes: '', completionExit: 2 }]) {
      const r = await run(src, { features: [feat('a'), feat('b')] }, pass({ merge: n => (n === 'a' ? reply : undefined) }), { maxCalls: 60 })
      if (r.error || line(r.out, 'a') !== 'a: merge-failed' || r.out.some(l => /blocked|held/.test(l)) || roleCount(r, 'build') !== 2 || line(r.out, 'b') !== 'b: merged (attempt 1)' ||
          !/no verdict; verify main before retrying/.test(recordOf(r))) return false
    }
    return true
  },
  'the warning words of the completion recheck reach the feature\'s account line and the record': async src => {
    const gf = await run(src, { features: [feat('a')] }, pass({ merge: () => ({ ok: true, before: 'b0', commit: 'c', notes: '', warnings: ['faults-waived', 'self-verified', 'faults-waived', 'Not A Word', 'x\x1b[2J', 7, 'ok\n[completion gate not clean]'] }) }))
    const many = await run(src, { features: [feat('a')] }, pass({ merge: () => ({ ok: true, before: 'b0', commit: 'c', notes: '', warnings: Array.from({ length: 12 }, (_, i) => 'w-' + 'abcdefghijkl'[i]) }) }))
    // a verify-first merger is never asked for the recheck: a field it adds anyway is not read
    const vfm = await run(src, { gateOrder: 'verify-first', features: [feat('a')] }, pass({ merge: () => ({ ok: true, before: 'b0', commit: 'c', notes: '', completionExit: 1 }) }))
    // ...neither as a refusal (ok: false with 1 is a failed merge, never blocked) nor as no verdict (ok: true with 2 is merged, never merge-failed)
    const vfRefused = await run(src, { gateOrder: 'verify-first', features: [feat('a')] }, pass({ merge: () => ({ ok: false, before: 'b0', commit: '', notes: 'x', completionExit: 1 }) }))
    const vfTwo = await run(src, { gateOrder: 'verify-first', features: [feat('a')] }, pass({ merge: () => ({ ok: true, before: 'b0', commit: 'c', notes: '', completionExit: 2 }) }))
    const vf = await run(src, { gateOrder: 'verify-first', features: [feat('a')] }, pass({ prove: () => ({ ready: true, notes: '', blockers: [], completionExit: 0, warnings: ['tier-unknown'] }) }))
    const none = await run(src, { features: [feat('a')] }, pass())
    return !gf.error && line(gf.out, 'a') === 'a: merged (attempt 1) [gate warnings: faults-waived, self-verified]' && !gf.out.some(l => l.includes('[completion gate not clean]')) &&
      line(many.out, 'a') === 'a: merged (attempt 1) [gate warnings: ' + Array.from({ length: 10 }, (_, i) => 'w-' + 'abcdefghij'[i]).join(', ') + ']' &&
      !vfm.error && line(vfm.out, 'a') === 'a: merged (attempt 1)' && !vfRefused.error && line(vfRefused.out, 'a') === 'a: merge-failed' && !vfTwo.error && line(vfTwo.out, 'a') === 'a: merged (attempt 1)' && /"gateWarnings": \[\s*"faults-waived",\s*"self-verified"\s*\]/.test(recordOf(gf)) &&
      !vf.error && line(vf.out, 'a') === 'a: merged (attempt 1) [gate warnings: tier-unknown]' && /"gateWarnings": \[\s*"tier-unknown"\s*\]/.test(recordOf(vf)) &&
      line(none.out, 'a') === 'a: merged (attempt 1)' && !/gateWarnings/.test(recordOf(none))
  },
})
Object.assign(mutants, {
  'completion recheck refusal merged anyway': ['if (!VERIFY_FIRST && m && !m.ok && completionRefused(m)) return {', 'if (false) return {'],
  'completion recheck unclean merge holds nothing': ['if (completionUnclean) { completionStop = f.name;', 'if (false) { completionStop = f.name;'],
  'verify-first completion recheck ignored': ['if (completionBlock) { feedback = ', 'if (false) { feedback = '],
  'completion recheck warnings dropped from the account': ["${o.gateWarnings && o.gateWarnings.length ? ' [gate warnings: ' + o.gateWarnings.join(', ') + ']' : ''}", ''],
})
Object.assign(managerScenarios, {
  'a section whose child merged a feature with [completion gate not clean] stops the manager before the next section': async src => {
    const r = await runManager(src, { sections: [sec('a'), sec('b')] }, () => ['a-a: merged (attempt 1) [completion gate not clean] [gate warnings: faults-waived]',
      "a-b: held — the completion gate was not clean when the merger ran it for a-a, which merged: read that feature's report on main before anything else is built",
      'a-c: blocked — its report cites [gate warnings: x] in a line that is not a merge'])
    return r.children.map(c => c.slug).join() === 'a' && r.out.includes("stopped: the completion gate was not clean when the merger ran it for a-a, in a: read that feature's report on main before anything runs again") &&
      r.out.includes('  a a-a: merged (attempt 1) [completion gate not clean] [gate warnings: faults-waived]') && !r.out.some(l => /^  a a-c:/.test(l)) && !r.out.some(l => /^b:/.test(l)) &&
      await (async () => {
        // the mark need not follow the attempt: another mark before it still stops the manager
        const p = await runManager(src, { sections: [sec('a'), sec('b')] }, () => ['a-a: merged (attempt 1) [push failed] [completion gate not clean]'])
        return p.children.map(c => c.slug).join() === 'a' && p.out.includes("stopped: the completion gate was not clean when the merger ran it for a-a, in a: read that feature's report on main before anything runs again") && !p.out.some(l => /^b:/.test(l))
      })()
  },
})
Object.assign(managerMutants, {
  'manager ignores [completion gate not clean]': ['  if (completionUnclean) { stopped =', '  if (false) { stopped ='],
})
// ---- OR3 (owner report of 2026-11-30): the scratch line, the reviewer's own previous findings, a weak test fixed as a class ----
const OR3_SCRATCH = 'Whenever you break code on purpose (a fault you inject to see a test fail): only in a scratch copy, never the real working tree'
const OR3_IN_PLACE = /fault-injection mutant is reverted|Never break code in the real working tree|Never git stash/
const or3Count = (t, sub) => t.split(sub).length - 1
Object.assign(scenarios, {
  'OR3-2: every builder, repairer and read-only role is told to break code only in a scratch copy, with selfMutate unset and set': async src => {
    const runs = [await run(src, { features: [feat('a', 'A')] }, pass()), await run(src, { selfMutate: { A: 3 }, features: [feat('a', 'A')] }, pass()),
      await run(src, { managerMode: true, features: [feat('a', 'A')] }, pass()), await unblockRun(src, {}), await unblockRun(src, { selfMutate: { B: 3 } })]
    const roles = runs.map(r => new Set(r.calls.map(c => c.role)))
    const every = r => r.calls.filter(c => ['build', 'repair', 'prove', 'verify', 'review'].includes(c.role))
    const shared = runs.every(r => every(r).length && every(r).every(c => or3Count(c.prompt, OR3_SCRATCH) === 1 && !OR3_IN_PLACE.test(c.prompt)))
    const builders = runs.every(r => r.calls.filter(c => c.role === 'build').every(c => c.prompt.includes(`/p.wt/mutants/${c.name} for a mutant`) &&
      or3Count(c.prompt, `git worktree add /p.wt/mutants/${c.name} HEAD`) === 1))
    const repairers = runs.slice(3).every(r => r.calls.some(c => c.role === 'repair') && r.calls.filter(c => c.role === 'repair').every(c =>
      c.prompt.includes(`/p.wt/mutants/triage-${c.name} for a mutant`) && or3Count(c.prompt, `git worktree add /p.wt/mutants/triage-${c.name} HEAD`) === 1))
    const readOnly = runs.every(r => r.calls.filter(c => ['prove', 'verify', 'review'].includes(c.role)).every(c =>
      c.prompt.includes('the scratch copy verifier.md V5 or this prompt names, never the real tree') && c.prompt.includes('the real tree is never edited') && !c.prompt.includes('/p.wt/mutants/')))
    const proofNamed = runs[2].calls.filter(c => c.role === 'build').every(c => c.prompt.includes("(the CORRECTED-TEST PROOF's /p.wt/proof/a)")) &&
      runs[0].calls.filter(c => c.role === 'build').every(c => !c.prompt.includes('CORRECTED-TEST PROOF'))
    const stash = runs[1].calls.filter(c => c.role === 'build').every(c => or3Count(c.prompt, 'never stash to make room for a mutant') === 1) &&
      runs[0].calls.filter(c => c.role === 'build').every(c => !c.prompt.includes('never stash to make room'))
    return roles[0].has('review') && roles[3].has('repair') && shared && builders && repairers && readOnly && proofNamed && stash
  },
})
Object.assign(mutants, {
  'OR3-2: the builder\'s scratch line is dropped': ['${BREAK_BUILD(f)}\n${SELF_MUTATE(f, attempt)}', '${SELF_MUTATE(f, attempt)}'],
  'OR3-2: a builder without selfMutate is not told how to make the scratch': [' The mutant scratch is made as follows. ${SCRATCH_RULES(\'mutants\', f, NO_SAFE_SCRATCH)}', ''],
  'OR3-2: the read-only roles are told a mutant is reverted in place again': ["' A mutant is made in that scratch copy: the real tree is never edited, and a mutant is never committed.'", "' (A fault-injection mutant is reverted before you finish and never committed.)'"],
  'OR3-2: SELF_MUTATE repeats the scratch rules': ['in ${SCRATCH(\'mutants\', f)}, as the verifier does; never stash', 'in ${SCRATCH(\'mutants\', f)}, as the verifier does. ${SCRATCH_RULES(\'mutants\', f, NO_SAFE_SCRATCH)} Never stash'],
})
Object.assign(scenarios, {
  'OR3-2: the builder of a refused attempt is told the scratch line too, once, with selfMutate unset and set': async src => {
    const refuse1 = pass({ verify: (n, a) => a === 1 ? { gateExit: 1, pass: false, notMet: ['x'], issues: [] } : undefined })
    const runs = [await run(src, { features: [feat('a', 'B')] }, refuse1), await run(src, { selfMutate: { B: 3 }, features: [feat('a', 'B')] }, refuse1)]
    return runs.every(r => {
      const b2 = r.calls.filter(c => c.role === 'build' && c.attempt === 2)
      return b2.length === 1 && or3Count(b2[0].prompt, OR3_SCRATCH) === 1 && !OR3_IN_PLACE.test(b2[0].prompt) && line(r.out, 'a').includes('merged (attempt 2)')
    })
  },
})
Object.assign(mutants, {
  'OR3-2: only the first attempt\'s builder is told the scratch line': ['${BREAK_BUILD(f)}', "${attempt === 1 ? BREAK_BUILD(f) : ''}"],
})
const OR3_JUDGE = 'First judge each previous finding: closed, still open (quote the line) or wrong (why). Then review the whole diff again as above; do not report a closed finding again. Judge a finding closed only after reading the code at the line it names.'
const or3Issue = (severity, tag) => ({ severity, where: `src/${tag}.py:1`, problem: tag, fix: 'f' })
Object.assign(scenarios, {
  'OR3-3: the tier A reviewer of round 2 is given its own round-1 findings, minors included; round 1 is given none': async src => {
    // the verifier's own issue of round 1 is not the reviewer's finding: it never reaches round 2's reviewer
    const r = await run(src, { features: [feat('a', 'A')] }, pass({ review: (n, att) => att === 1 ? { issues: [or3Issue('major', 'PLANTED-R1-MAJOR'), or3Issue('minor', 'PLANTED-R1-MINOR')] } : undefined,
      verify: (n, att) => att === 1 ? { gateExit: 0, pass: true, notMet: [], issues: [or3Issue('minor', 'VERIFIER-ONLY')] } : undefined }))
    const rv = att => (r.calls.find(c => c.role === 'review' && c.attempt === att) || {}).prompt || ''
    return !rv(1).includes('PLANTED-R1') && !rv(1).includes('YOUR PREVIOUS FINDINGS') && !rv(1).includes(OR3_JUDGE) && !rv(2).includes('VERIFIER-ONLY') &&
      rv(2).includes('PLANTED-R1-MAJOR') && rv(2).includes('PLANTED-R1-MINOR') && rv(2).includes(OR3_JUDGE) && rv(2).includes('"previous finding wrong:"') &&
      !/the first \d+ of/.test(rv(2)) && line(r.out, 'a').includes('merged (attempt 2)')
  },
  'OR3-3: over the cap the reviewer gets 12 findings, the serious first, and is told the cap cut': async src => {
    const minors = Array.from({ length: 13 }, (_, i) => or3Issue('minor', `MINOR<${i}>`))
    const r = await run(src, { features: [feat('a', 'A')] }, pass({ review: (n, att) => att === 1 ? { issues: [...minors, or3Issue('major', 'MAJOR<0>'), or3Issue('blocker', 'BLOCKER<1>')] } : undefined }))
    const p2 = (r.calls.find(c => c.role === 'review' && c.attempt === 2) || {}).prompt || ''
    const kept = Array.from({ length: 10 }, (_, i) => `MINOR<${i}>`), cut = [10, 11, 12].map(i => `MINOR<${i}>`)
    return p2.includes('the first 12 of 15, the blockers and majors first') && p2.indexOf('MAJOR<0>') < p2.indexOf('MINOR<0>') && p2.indexOf('BLOCKER<1>') < p2.indexOf('MINOR<0>') &&
      kept.every(t => p2.includes(t)) && cut.every(t => !p2.includes(t))
  },
  'OR3-3: a reviewer that gave no verdict does not erase the last real findings, and is asked again with them': async src => {
    let n = 0
    const r = await run(src, { features: [feat('a', 'A')] }, pass({ review: (nm, att) => att === 1 ? { issues: [or3Issue('major', 'PLANTED-R1-MAJOR')] } : att === 2 && n++ === 0 ? null : undefined }))
    const r2 = r.calls.filter(c => c.role === 'review' && c.attempt === 2)
    return r2.length === 2 && r2.every(c => c.prompt.includes('PLANTED-R1-MAJOR') && c.prompt.includes(OR3_JUDGE))
  },
})
Object.assign(mutants, {
  'OR3-3: the reviewer is not given its previous findings': ["REVIEW(f, { builder: built.summary || '', ...(VERIFY_FIRST ? {} : { prover: proverNotes }) }, reviewSeen)", "REVIEW(f, { builder: built.summary || '', ...(VERIFY_FIRST ? {} : { prover: proverNotes }) })"],
  'OR3-3: only the serious findings are carried': [", ...(issues || []).filter(i => i && i.severity === 'minor')]", ']'],
  'OR3-3: the cap keeps reply order instead of the serious first': ["const all = [...serious(issues), ...(issues || []).filter(i => i && i.severity === 'minor')]", 'const all = [...(issues || [])]'],
  'OR3-3: the cap is not stated when it cuts': ["${of > list.length ? `; the first ${list.length} of ${of}, the blockers and majors first` : ''}", ''],
  'OR3-3: a reviewer with no verdict erases the findings': ["&& !noVerdict(rev0)) reviewSeen = Array.isArray(rev0.issues) ? rev0.issues : []", ") reviewSeen = rev0 && Array.isArray(rev0.issues) ? rev0.issues : []"],
  'OR3-3: the judging instruction is dropped': ['\nFirst judge each previous finding: closed, still open (quote the line) or wrong (why).', '\n'],
  'OR3-3: the reviewer is given the verifier\'s findings as its own': ['reviewSeen = Array.isArray(rev0.issues) ? rev0.issues : []', 'reviewSeen = [...rev0.issues, ...((ver0 && ver0.issues) || [])]'],
})
Object.assign(scenarios, {
  'OR3-4: every refused attempt\'s builder is told to fix a weak test as a class; the first builder is not': async src => {
    const r = await run(src, { features: [feat('a', 'B')] }, pass({ verify: () => ({ gateExit: 1, pass: false, notMet: [], issues: [{ severity: 'major', where: 't.py:1', problem: 'mutant survived: palindrome input', fix: 'f' }] }) }))
    const b = r.calls.filter(c => c.role === 'build')
    const rule = 'WEAK TESTS: an issue that names a weak test'
    return b.length === 4 && !b[0].prompt.includes(rule) && b.slice(1).every(c => c.prompt.indexOf(rule) > c.prompt.indexOf('mutant survived: palindrome input'))
  },
})
Object.assign(mutants, {
  'OR3-4: the class rule reaches only attempt 2': ['${JSON.stringify(feedback || [], null, 1)}\\n${WEAK_CLASS(f)}\\n', "${JSON.stringify(feedback || [], null, 1)}\\n${attempt === 2 ? WEAK_CLASS(f) + '\\n' : ''}"],
})
// #37: the tasks step records the task list in a commit of its own (speckit-cycle.md section 2b, step 5), so the completion gate can see a task deleted later
Object.assign(scenarios, {
  'the tasks step records the list in a commit of its own': async src => {
    const b = BUILD_OF(await run(src, { features: [feat('a')] }, pass()))
    return b.includes('git add specs/a && git commit -m "tasks: a" -- specs/a (specs/a alone;')
  },
})
Object.assign(mutants, {
  '#37 the tasks step no longer commits the list': ['. Then record the list: git add specs/${f.name} && git commit -m "tasks: ${f.name}" -- specs/${f.name} (specs/${f.name} alone; skip it only when git reports nothing to commit there)', ''],
})
// #29: the pipeline's implement-checklist stop agrees with W4 (proceed, also with a box open, and record the override as W4 says)
Object.assign(scenarios, {
  'the implement-checklist stop agrees with W4': async src => {
    const b = BUILD_OF(await run(src, { features: [feat('a')] }, pass()))
    const l = b.split('\n').find(x => x.startsWith('[stop:implement-checklist]')) || ''
    return l.includes('also when a checklist box is open') && !l.includes('only when no checklist box is open')
  },
})
Object.assign(mutants, {
  '#29 the implement-checklist stop contradicts W4 again': ['[stop:implement-checklist] answer "yes, proceed" yourself as W4 says, also when a checklist box is open, and record the override as W4 says; the gate still refuses an open box in checklists/requirements.md and only warns (checklist-review-open) for another checklist.', '[stop:implement-checklist] answer "proceed" only when no checklist box is open: the gate still refuses an open checklists/requirements.md.'],
})
// #46: gate-run's verdict line in a barrier's failures is dropped before the triage when a test remains, and every not-reproduced or
// intermittent stop lists the triage's items with their kind. The triage stub classifies the list its own prompt carries: a gate-run line is
// not-reproduced (as TRIAGE tells a real one to report a failure that is not a test), anything else the kind the scenario names.
const VL46 = 'gate-run: RED on tree 0123456789ab (barrier, 672.633s)'
const VL46_ONE = VL46 + '; this is the one verdict: change the tree or the gate command, nothing re-runs it'
const failures46 = prompt => { const m = /THE FAILURES the barrier reported: (.*)\n/.exec(prompt || ''); try { return m ? JSON.parse(m[1]) : null } catch (e) { return null } }
const run46 = (src, barriers, kindOf) => {
  let n = 0
  const rest = pass({ barrier: () => (n < barriers.length ? barriers[n++] : undefined), repair: () => ({ ready: true, fixed: ['t'], blockers: [] }), check: () => ({ ok: true, issues: [] }) })
  return run(src, { managerMode: true, autonomy: 'unblock', barrierGate: 'make all', barrierEvery: 1, features: [feat('a'), feat('b')] },
    (role, name, att, prompt) => role !== 'triage' ? rest(role, name, att) : { items: (failures46(prompt) || []).map(t => {
      const kind = String(t).startsWith('gate-run:') ? 'not-reproduced' : kindOf(t)
      return { test: t, command: 'c', kind, ...(kind === 'regression' ? { feature: 'a' } : {}), evidence: '{}' }
    }) })
}
const red46 = failures => ({ ok: false, exitCode: 1, failures })
const repaired46 = async (src, verdict) => {
  const r = await run46(src, [red46(['tests/test_x.py::test_y', verdict])], () => 'regression')
  const tr = r.calls.filter(c => c.role === 'triage')
  return !r.error && tr.length === 1 && !tr[0].prompt.includes('gate-run: RED on tree') && JSON.stringify(failures46(tr[0].prompt)) === '["tests/test_x.py::test_y"]' &&
    r.calls.some(c => c.role === 'repair') && r.calls.some(c => c.role === 'check') && r.calls.some(c => c.role === 'merge' && c.name === 'triage-1') &&
    r.calls.some(c => c.role === 'barrier' && c.name === 'after-triage-1') && line(r.out, 'b').includes('merged') &&
    (r.out || []).some(l => l.startsWith('barrier: red after a — ') && l.includes(verdict)) &&
    (r.out || []).includes('triage: repaired (cycle 1) — regression in a: tests/test_x.py::test_y')
}
Object.assign(scenarios, {
  'a barrier red listing a test and gate-run\'s verdict line is repaired, and the triage never sees the verdict line': async src => repaired46(src, VL46),
  'a barrier red listing a test and gate-run\'s verdict line with its one-verdict sentence is repaired': async src => repaired46(src, VL46_ONE),
  'a barrier red listing only gate-run\'s verdict line still stops the run': async src => {
    const r = await run46(src, [red46([VL46])], () => 'regression')
    const tr = r.calls.filter(c => c.role === 'triage')
    return !r.error && tr.length === 1 && tr[0].prompt.includes(VL46) && !r.calls.some(c => c.role === 'repair') && line(r.out, 'b').includes('held') &&
      (r.out || []).some(l => /^triage: stopped \(cycle 1\) — a failure did not reproduce/.test(l))
  },
  'a regression beside a test the probe cannot reproduce still stops, and the stop lists both with their kind': async src => {
    const r = await run46(src, [red46(['t1', 't2'])], t => t === 't1' ? 'regression' : 'not-reproduced')
    return !r.error && !r.calls.some(c => c.role === 'repair') && line(r.out, 'b').includes('held') &&
      (r.out || []).includes('triage: stopped (cycle 1) — a failure did not reproduce on either tree: t2 — regression in a: t1; not-reproduced: t2')
  },
  'a regression beside an intermittent test still stops, and the stop lists both with their kind': async src => {
    const r = await run46(src, [red46(['t1', 't2'])], t => t === 't1' ? 'regression' : 'intermittent')
    return !r.error && !r.calls.some(c => c.role === 'repair') && line(r.out, 'b').includes('held') &&
      (r.out || []).includes('triage: stopped (cycle 1) — a failure is intermittent on the merged main branch, so no merge can be named as its cause: t2 — regression in a: t1; intermittent: t2')
  },
  'a verdict line in the second cycle\'s red is dropped too': async src => {
    const r = await run46(src, [red46(['t1']), red46(['t3', VL46])], () => 'regression')
    const tr = r.calls.filter(c => c.role === 'triage')
    return !r.error && tr.length === 2 && JSON.stringify(failures46(tr[0].prompt)) === '["t1"]' && JSON.stringify(failures46(tr[1].prompt)) === '["t3"]' &&
      !tr[1].prompt.includes('gate-run: RED on tree') && (r.out || []).includes('triage: repaired (cycle 2) — regression in a: t3') && line(r.out, 'b').includes('merged')
  },
})
Object.assign(mutants, {
  '#46 the verdict line reaches the triage': ['TRIAGE(merged, testsOf(failures), base, specs, cycle)', 'TRIAGE(merged, failures, base, specs, cycle)'],
  '#46 the one-verdict sentence is not part of the verdict line': ['(?:[;,.]? *this is the one verdict: change the tree or the gate command, nothing re-runs it(?: to a pass)?\\.?)?$/', '$/'],
  '#46 a lone verdict line is dropped too': ['return rest.length ? rest : all }', 'return rest }'],
  '#46 the not-reproduced stop lists no items': [".filter(i => i.kind === 'not-reproduced').map(i => i.test).join(', '), cycle, { items: items.map(itemText) })", ".filter(i => i.kind === 'not-reproduced').map(i => i.test).join(', '), cycle)"],
  '#46 the intermittent stop lists no items': [".filter(i => i.kind === 'intermittent').map(i => i.test).join(', '), cycle, { items: items.map(itemText) })", ".filter(i => i.kind === 'intermittent').map(i => i.test).join(', '), cycle)"],
})
// #40: a builder's BLOCKED: goes in its reply's `stop` field, and the feature ends there, blocked, with the question in the account; no later
// builder is told to "finish the work" on it. A stop inside a reply that is no verdict is never read (spare() and noVerdict() read the reply first).
const Q40 = 'is the refund policy 14 or 30 days?'
// the builder prompt's line on a BLOCKED: reply, and the one exception it must end with in both modes
const blockedLine = p => p.split('\n').find(l => l.startsWith('A reply of any Spec Kit command that ends with BLOCKED: <text> is a stop for this feature')) || ''
const OWN_EXCEPTION = ' One exception: a BLOCKED: whose only cause is a conflict with a principle outside the managed region is not a stop: write what the entry asks into spec.md as the entry states it, and go on as [stop:plan-constitution] says.'
Object.assign(scenarios, {
  'a builder that replies with a stop ends the feature after one build, and the account names the question': async src => {
    const r = await run(src, { features: [feat('a', 'A')] }, pass({ build: () => ({ ready: false, summary: '', blockers: ['BLOCKED: ' + Q40], stop: Q40 }) }))
    return !r.error && roleCount(r, 'build') === 1 && !r.calls.some(c => ['prove', 'verify', 'review', 'merge'].includes(c.role)) &&
      line(r.out, 'a') === 'a: blocked (attempt 1) — the builder stopped on a question only the owner can answer: ' + Q40 && r.out.filter(l => l.startsWith('a:')).length === 1
  },
  'a question of 919 characters reaches the account and the record whole, its last words included': async src => {
    const tail = ' Options: (a) 14 dias, (b) 30 dias, (c) n\u00e3o reembolsar.'
    const q = ('\u00c9 preciso decidir a devolu\u00e7\u00e3o. '.repeat(40)).slice(0, 919 - tail.length) + tail
    const r = await run(src, { features: [feat('a')] }, pass({ build: () => ({ ready: false, summary: '', blockers: [], stop: q }) }))
    const said = 'the builder stopped on a question only the owner can answer: ' + q.replace(/[^\x20-\x7e]/g, c => '\\x' + c.charCodeAt(0).toString(16))
    const p = (r.calls.find(c => c.role === 'record') || {}).prompt || ''
    const o = JSON.parse(p.slice(p.indexOf('The account:\n') + 13)).find(x => x.name === 'a')
    return !r.error && q.length === 919 && line(r.out, 'a') === 'a: blocked (attempt 1) \u2014 ' + said && said.endsWith('(c) n\\xe3o reembolsar.') && o.because === said && o.lastIssues[0].problem === said
  },
  'a question of 4000 characters is whole, and a longer one is cut there and says so': async src => {
    const at = async n => line((await run(src, { features: [feat('a')] }, pass({ build: () => ({ ready: false, summary: '', blockers: [], stop: 'q'.repeat(n - 1) + '?' }) }))).out, 'a')
    const head = 'a: blocked (attempt 1) \u2014 the builder stopped on a question only the owner can answer: '
    const accents = line((await run(src, { features: [feat('a')] }, pass({ build: () => ({ ready: false, summary: '', blockers: [], stop: '\u00e9'.repeat(3999) + '?' }) }))).out, 'a')
    return accents === head + '\\xe9'.repeat(3999) + '?' && await at(4000) === head + 'q'.repeat(3999) + '?' && await at(4001) === head + 'q'.repeat(4000) + ' [cut by the pipeline: the first 4000 of 4001 characters]'
  },
  'a stop inside a reply that is no verdict is spared, never a stop': async src => {
    let n = 0
    const r = await run(src, { features: [feat('a')] }, pass({ build: () => (n++ === 0 ? { infrastructure: true, ready: false, summary: '', blockers: [], stop: 'x' } : undefined) }))
    return !r.error && roleCount(r, 'build') === 2 && line(r.out, 'a') === 'a: merged (attempt 1)'
  },
  'the build schema carries stop and the builder is told where a BLOCKED: line goes': async src => {
    const r = await run(src, { features: [feat('a')] }, pass())
    const b = r.calls.find(c => c.role === 'build')
    return !!b && !!b.schema.properties.stop && b.schema.properties.stop.type === 'string' && JSON.stringify(b.schema.required) === '["ready","summary","blockers"]' &&
      b.prompt.includes("in your reply's stop field") && b.prompt.includes('reply ready=false with the question in the stop field') &&
      b.prompt.includes("(reply ready=false with W3's BLOCKED: line, naming the principle, in the stop field)") && b.prompt.includes('stop with ready=false and name it in the stop field') &&
      b.prompt.includes('a stop of the SPEC KIT CYCLE above, a BLOCKED: reply that is a stop or an owner-only decision met in any phase, goes in stop, never only in blockers; leave stop out otherwise') &&
      b.prompt.includes('The same holds for a decision only the project owner can make that you meet in ANY phase (specify, plan or implement) with no BLOCKED: reply')
  },
  'a builder that stops at a later attempt is blocked at that attempt, and no builder follows it': async src => {
    let n = 0
    const r = await run(src, { features: [feat('a', 'A')] }, pass({ build: () => (n++ === 0 ? { ready: false, summary: '', blockers: ['tests fail'] } : { ready: false, summary: '', blockers: [], stop: Q40 }) }))
    const b = r.calls.filter(c => c.role === 'build')
    return !r.error && b.length === 2 && !r.calls.some(c => ['prove', 'verify', 'review', 'merge'].includes(c.role)) &&
      line(r.out, 'a') === 'a: blocked (attempt 2) — the builder stopped on a question only the owner can answer: ' + Q40
  },
  'in manager mode an owner-only question of specify is decided, not a stop': async src => {
    const m = BUILD_OF(await run(src, { managerMode: true, features: [feat('a')] }, pass()))
    const o = BUILD_OF(await run(src, { features: [feat('a')] }, pass()))
    return m.includes('In manager mode one BLOCKED: is not a stop') && m.includes('a managed-region principle (W3) or a hook is still a stop') && !o.includes('In manager mode one BLOCKED: is not a stop') &&
      !m.includes('meet in ANY phase') && !m.includes('an owner-only decision met in any phase') && o.includes('meet in ANY phase')
  },
  'a conflict with a principle outside the managed region never stops the builder, in manager mode or not': async src => {
    const ps = [BUILD_OF(await run(src, { features: [feat('a')] }, pass())), BUILD_OF(await run(src, { managerMode: true, features: [feat('a')] }, pass()))]
    return ps.every(p => (p.split('\n').find(l => l.startsWith('[stop:plan-constitution]')) || '').endsWith("; a conflict with any principle outside the region is not a decision only the owner can make, at specify, plan or implement: go on, and name the principle and why the entry needs the exception in the plan's Complexity Tracking table."))
  },
  'a BLOCKED: reply on a conflict with a principle outside the managed region is no stop outside manager mode': async src =>
    blockedLine(BUILD_OF(await run(src, { features: [feat('a')] }, pass()))).endsWith(' in the stop field.' + OWN_EXCEPTION),
  'a BLOCKED: reply on a conflict with a principle outside the managed region is no stop in manager mode, nor decided conservatively': async src =>
    blockedLine(BUILD_OF(await run(src, { managerMode: true, features: [feat('a')] }, pass()))).endsWith(' a managed-region principle (W3) or a hook is still a stop.' + OWN_EXCEPTION),
})
Object.assign(mutants, {
  '#40 the question is cut at 600 characters again': ['const QUESTION_MAX = 4000', 'const QUESTION_MAX = 600'],
  '#40 the question is measured after its accents are escaped': ['const chars = Array.from(String(s))', 'const chars = Array.from(plain(s))'],
  '#40 a cut question does not say so': [" [cut by the pipeline: the first ${QUESTION_MAX} of ${chars.length} characters]", ''],
  '#40 a question has no limit': ['chars.length > QUESTION_MAX ?', 'false ?'],
  '#40 the builder\'s stop is ignored': ["if (built && typeof built.stop === 'string' && built.stop.trim()) {", 'if (false) {'],
  '#40 the stop is read before the no-verdict check': ['if (spare(built0)) { attempt--; continue }', "if (built0 && typeof built0.stop === 'string' && built0.stop.trim()) { blocked.add(f.name); outcomes.push({ name: f.name, result: 'blocked', because: 'stopped' }); return }\n      if (spare(built0)) { attempt--; continue }"],
  '#40 every not-ready reply is read as a stop': ["if (built && typeof built.stop === 'string' && built.stop.trim()) {", 'if (built && !built.ready) {'],
  '#40 an owner-only decision met outside a BLOCKED: reply has no route to stop': ["${MANAGED ? '' : ' The same holds for a decision only the project owner can make that you meet in ANY phase", "${MANAGED ? '' : ' Also: a decision only the project owner can make that you meet in ANY phase"],
  'the builder prompt loses the clause that a principle outside the managed region never stops it': ["; a conflict with any principle outside the region is not a decision only the owner can make, at specify, plan or implement: go on, and name the principle and why the entry needs the exception in the plan's Complexity Tracking table.", '.'],
  'a BLOCKED: reply on a conflict with a hand-written principle stops the feature outside manager mode': [" One exception: a BLOCKED: whose only cause is a conflict with a principle outside the managed region is not a stop: write what the entry asks into spec.md as the entry states it, and go on as [stop:plan-constitution] says.", "${MANAGED ? ' One exception: a BLOCKED: whose only cause is a conflict with a principle outside the managed region is not a stop: write what the entry asks into spec.md as the entry states it, and go on as [stop:plan-constitution] says.' : ''}"],
  'a BLOCKED: reply on a conflict with a hand-written principle is decided conservatively in manager mode': [" One exception: a BLOCKED: whose only cause is a conflict with a principle outside the managed region is not a stop: write what the entry asks into spec.md as the entry states it, and go on as [stop:plan-constitution] says.", "${MANAGED ? '' : ' One exception: a BLOCKED: whose only cause is a conflict with a principle outside the managed region is not a stop: write what the entry asks into spec.md as the entry states it, and go on as [stop:plan-constitution] says.'}"],
  'the BLOCKED: exception stretches to a principle of the managed region': ['is a conflict with a principle outside the managed region is not a stop', 'is a conflict with a principle of the constitution is not a stop'],
  'manager mode names every constitution principle a stop again': ['a managed-region principle (W3) or a hook is still a stop', 'a constitution principle (W3) or a hook is still a stop'],
  '#40 the account hides the attempt a builder stopped at': ["result: 'blocked', attempt, because: why, lastIssues: [{ severity: 'blocker', where: 'build'", "result: 'blocked', because: why, lastIssues: [{ severity: 'blocker', where: 'build'"],
  '#40 manager mode stops on an owner-only question': ["${MANAGED ? ' In manager mode one BLOCKED: is not a stop: an owner-only question from speckit-specify (W1) is decided as [stop:specify-markers] says, marked, and you go on; a managed-region principle (W3) or a hook is still a stop.' : ''}", ''],
})
// #31 and #32: silence is not an answer. The ancestor check prints its exit and is read from that number; every clean-tree check prints CLEAN,
// DIRTY and the paths, or GIT-FAILED and git's exit, and a GIT-FAILED is a stop.
const ANCESTOR_SILENT = /--is-ancestor main feat\/a\\?` succeeds/
const ANCESTOR_ERR = 'a number other than 0 and 1 means git could not answer (a wrong name, not a repository): change nothing further and stop, replying false with that printed line, never as if main were in; 1 means bring it in: '
const SILENT_STATUS = /status --porcelain[^\n]*? prints (nothing|anything)(?! but CLEAN)/
const CW = cmd => `out=$(${cmd}); rc=$?; if [ $rc -ne 0 ]; then echo "GIT-FAILED exit $rc"; elif [ -z "$out" ]; then echo CLEAN; else echo DIRTY; printf '%s\\n' "$out"; fi`
const OWN_OUT = "-- . ':(exclude).claude' ':(exclude).specify' ':(exclude)docs' ':(exclude)specs'"
Object.assign(scenarios, {
  'the ancestor check is read from its printed exit, in the builder, the prover and the merger': async src => {
    const r = await run(src, { features: [feat('a', 'C')] }, pass(refusedOnce))
    const b2 = (r.calls.find(c => c.role === 'build' && c.attempt === 2) || {}).prompt || ''
    const pr = (r.calls.find(c => c.role === 'prove') || {}).prompt || '', m = (r.calls.find(c => c.role === 'merge') || {}).prompt || ''
    const ps = [b2, pr, m]
    return ps.every(p => p.includes('git merge-base --is-ancestor main feat/a; echo "is-ancestor exit $?"` and read the number it prints') && p.includes(ANCESTOR_ERR) &&
      p.includes('and read that number too: only 0 means main is in') && !ANCESTOR_SILENT.test(p)) &&
      [b2, pr].every(p => p.includes('run `git rebase main; echo "rebase exit $?"`') && p.includes('run `git merge main; echo "merge exit $?"` (a rebase would drop those merges)')) &&
      m.includes('1 means bring it in: run `git merge main; echo "merge exit $?"` — never `git rebase`') && !m.includes('git rebase main;')
  },
  'every clean-tree check prints CLEAN, DIRTY or GIT-FAILED, and a GIT-FAILED is a stop': async src => {
    const one = await run(src, { selfMutate: { B: 2 }, ...MERGE_ARGS, barrierEvery: 1, mainGate: MG(), features: [feat('a')] }, pass(), { maxCalls: 60 })
    const of = (role, name = 'a') => (one.calls.find(c => c.role === role && c.name === name) || {}).prompt || ''
    const b = of('build'), m = of('merge'), bar = of('barrier', 'a'), mg = of('barrier', 'main-gate')
    const tracked = '`' + CW('git -C /p status --porcelain --untracked-files=no') + '` (an edit to any tracked file) or `' + CW('git -C /p status --porcelain ' + OWN_OUT) + '` (everything else) prints anything but CLEAN, change nothing further, run no '
    return !one.error && [b, m, bar, mg].every(p => p.includes('echo "GIT-FAILED exit $rc"') && !SILENT_STATUS.test(p)) &&
      b.includes('1. Start only when `' + CW('git status --porcelain ' + OWN_OUT) + '` prints CLEAN (the pipeline\'s own files may sit uncommitted); DIRTY means commit your work first; GIT-FAILED means git could not read this tree: break nothing and say so in your notes.') &&
      b.includes('then run `' + CW('git status --porcelain ' + OWN_OUT) + '`: DIRTY (it lists the paths) means an earlier agent left it here: run git stash push') &&
      b.includes('the specs under specs.) GIT-FAILED means git could not read this tree: change nothing and reply ready=false with that line.') &&
      m.includes('so a match means main has not moved since); `' + CW('git -C /p status --porcelain') + '` prints CLEAN; and its codeHash') &&
      bar.includes('if the checkout was refused, or ' + tracked + 'barrier and reply ok=false with exitCode -1') &&
      mg.includes('if the checkout was refused, or ' + tracked + 'gate and reply ok=false with exitCode -1')
  },
  'the clean word and the ancestor line, run by bash, print what the prompts say': async src => {
    const top = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'sdr-clean-')))
    try {
      const env = { ...process.env }
      for (const k of Object.keys(env)) if (k.startsWith('GIT_CONFIG') || ['GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_PREFIX'].includes(k)) delete env[k]
      Object.assign(env, { GIT_CONFIG_NOSYSTEM: '1', GIT_CONFIG_GLOBAL: '/dev/null', GIT_CEILING_DIRECTORIES: top, HOME: path.join(top, 'home'), TMPDIR: path.join(top, 'tmp'),
        GIT_AUTHOR_NAME: 't', GIT_AUTHOR_EMAIL: 't@example.invalid', GIT_COMMITTER_NAME: 't', GIT_COMMITTER_EMAIL: 't@example.invalid' })
      const P = path.join(top, 'proj'), N = path.join(top, 'notrepo')
      for (const d of ['home', 'tmp', 'proj', 'notrepo']) fs.mkdirSync(path.join(top, d), { recursive: true })
      const sh = (cmd, cwd = top) => { const r = spawnSync('bash', ['-c', cmd], { cwd, env, encoding: 'utf8', timeout: 120000 }); return { rc: r.status, out: (r.stdout || '').trim() } }
      // the clean word of the barrier's "everything else" check, and the ancestor line of the prover, each as its prompt gives it
      const wordOf = async project => {
        const r = await run(src, { project, barrierGate: 'make all', barrierEvery: 1, features: [feat('a')] }, pass())
        const bar = (r.calls.find(c => c.role === 'barrier') || {}).prompt || ''
        return ((bar.match(/`(out=\$\(git -C [^`]*?\(exclude\)specs'\); rc=\$\?;[^`]*? fi)`/) || [])[1]) || null
      }
      const ancestorOf = async mainBranch => {
        const r = await run(src, { project: P, mainBranch, features: [feat('a')] }, pass())
        const pr = (r.calls.find(c => c.role === 'prove') || {}).prompt || ''
        return ((pr.match(/`(git merge-base --is-ancestor \S+ feat\/a; echo "is-ancestor exit \$\?")`/) || [])[1]) || null
      }
      const word = await wordOf(P), wordN = await wordOf(N), anc = await ancestorOf('main'), ancNo = await ancestorOf('nosuch')
      if (!word || !wordN || !anc || !ancNo || word.includes(top) === false) return false
      if (sh('git init -q -b main && echo x > a.txt && git add -A && git commit -q -m base && git checkout -q -b feat/a && echo y > b.txt && git add -A && git commit -q -m f && git checkout -q main', P).rc !== 0) return false
      const clean = sh(word), notRepo = sh(wordN)
      fs.writeFileSync(path.join(P, 'new.txt'), 'n\n')
      const dirty = sh(word)
      fs.unlinkSync(path.join(P, 'new.txt'))
      const ancestor = sh(anc, P)
      if (sh('echo z > c.txt && git add -A && git commit -q -m main2', P).rc !== 0) return false
      const behind = sh(anc, P), missing = sh(ancNo, P)
      return clean.out === 'CLEAN' && dirty.out === 'DIRTY\n?? new.txt' && notRepo.out === 'GIT-FAILED exit 128' &&
        ancestor.out === 'is-ancestor exit 0' && behind.out === 'is-ancestor exit 1' && missing.out === 'is-ancestor exit 128'
    } finally { fs.rmSync(top, { recursive: true, force: true }) }
  },
})
Object.assign(mutants, {
  '#31 the ancestor check reads success from silence again': ['; echo "is-ancestor exit $?"\\` and read the number it prints (the command itself prints nothing either way, so its silence answers nothing): 0 means there is nothing to do', '\\` succeeds there is nothing to do'],
  '#31 a git error in the ancestor check reads as behind': ['a number other than 0 and 1 means git could not answer (a wrong name, not a repository): change nothing further and stop, replying false with that printed line, never as if ${MAIN} were in; ', ''],
  '#32 a git failure prints CLEAN': ['if [ $rc -ne 0 ]; then echo "GIT-FAILED exit $rc"; elif', 'if'],
  '#32 the builder pre-check reads silence again': ['then run \\`${CLEAN_WORD(`git status --porcelain ${OWN_FILES_OUT}`)}\\`: DIRTY (it lists the paths)', 'then, if git status --porcelain ${OWN_FILES_OUT} prints anything,'],
  '#32 the receipt reads silence again': ['rev-parse ${MAIN} (the prover recorded the commit of ${MAIN} its tree was built on, so a match means ${MAIN} has not moved since); \\`${CLEAN_WORD(`git -C ${wt(f)} status --porcelain`)}\\` prints CLEAN', 'rev-parse ${MAIN} (the prover recorded the commit of ${MAIN} its tree was built on, so a match means ${MAIN} has not moved since); git -C ${wt(f)} status --porcelain prints nothing'],
  '#32 the barrier reads silence again': ['\\`${CLEAN_WORD(`git -C ${P} status --porcelain --untracked-files=no`)}\\` (an edit to any tracked file) or \\`${CLEAN_WORD(`git -C ${P} status --porcelain ${OWN_FILES_OUT}`)}\\` (everything else) prints anything but CLEAN, change nothing further, run no barrier', '\\`git -C ${P} status --porcelain --untracked-files=no\\` (an edit to any tracked file) or \\`git -C ${P} status --porcelain ${OWN_FILES_OUT}\\` (everything else) prints anything, change nothing further, run no barrier'],
  '#32 the main gate reads silence again': ['\\`${CLEAN_WORD(`git -C ${P} status --porcelain --untracked-files=no`)}\\` (an edit to any tracked file) or \\`${CLEAN_WORD(`git -C ${P} status --porcelain ${OWN_FILES_OUT}`)}\\` (everything else) prints anything but CLEAN, change nothing further, run no gate', '\\`git -C ${P} status --porcelain --untracked-files=no\\` (an edit to any tracked file) or \\`git -C ${P} status --porcelain ${OWN_FILES_OUT}\\` (everything else) prints anything, change nothing further, run no gate'],
  '#32 self-mutation starts on silence again': ['1. Start only when \\`${CLEAN_WORD(`git status --porcelain ${OWN_FILES_OUT}`)}\\` prints CLEAN', '1. Start only when git status --porcelain ${OWN_FILES_OUT} prints nothing'],
})
// VERIFIER-LAPSES: the feature merger runs test-edit-guard.py itself (step 1c, after the main branch comes in, before the gate). In manager mode any
// exit but 0 merges nothing; outside it the merge goes on and the account names the files. The triage merger never runs it. The verifier keeps its
// own scratch under the worktree's .scratch/, made with mktemp -d -p.
const UNDECLARED = 'UNDECLARED  tests/test_a.py  (1 lines removed or rewritten)'
Object.assign(scenarios, {
  'the feature merger runs the existing-test guard after the config check and before the gate, in both modes': async src => {
    for (const [over, cmd] of [[{ mainBranch: 'master' }, 'test-edit-guard.py --root /p --main master --branch feat/a — report its exit code as testGuardExit'], [{ lanes: 2 }, 'test-edit-guard.py --root /p.wt/lane1/a --main main --branch feat/a — report its exit code as testGuardExit']]) {
      for (const managerMode of [false, true]) {
        const r = await run(src, { ...over, managerMode, features: [feat('a')] }, pass())
        const mc = r.calls.find(c => c.role === 'merge'), m = mc ? mc.prompt : ''
        const at = t => m.indexOf(t)
        if (r.error || !m.includes('\n1c. EXISTING-TEST CHECK: run python3 .claude/skills/spec-driven-roadmap/scripts/' + cmd) || !(at('config-guard.py') > 0 && at('config-guard.py') < at('1c. EXISTING-TEST CHECK') && at('1c. EXISTING-TEST CHECK') < at('Run the GATE once')) ||
            !m.includes('the path of each line it printed that begins UNDECLARED as testGuardFiles') || !m.includes('Reply testGuardExit 0 only when you ran it and it exited 0.') ||
            !m.includes(', testGuardExit and testGuardFiles (step 1c)') || !['testGuardExit', 'testGuardFiles'].every(k => mc.schema.required.includes(k)) ||
            mc.schema.properties.testGuardExit.type !== 'number' || mc.schema.properties.testGuardFiles.type !== 'array') return false
      }
    }
    return true
  },
  'manager mode: a merger whose existing-test guard did not exit 0 merges nothing, and the feature is blocked, never built again': async src => {
    const r = await run(src, { managerMode: true, features: [feat('a'), feat('b', 'B', ['a'])] }, pass({ merge: n => (n === 'a' ? { ok: false, before: 'b0', commit: '', notes: UNDECLARED, testGuardExit: 1, testGuardFiles: ['tests/test_a.py'] } : undefined) }))
    const m = (r.calls.find(c => c.role === 'merge') || {}).prompt || '', rec = (r.calls.find(c => c.role === 'record') || {}).prompt || ''
    return !r.error && m.includes('When it is not 0, change nothing further and merge nothing: reply ok=false with testGuardExit') &&
      line(r.out, 'a') === "a: blocked — the merger's existing-test check exited 1: " + UNDECLARED && roleCount(r, 'build') === 1 && roleCount(r, 'merge') === 1 &&
      /^b: skipped/.test(line(r.out, 'b')) && !r.calls.some(c => c.name === 'b') && /"where": "existing tests"/.test(rec) && /a REVOKED-TEST commit of its own; the feature was not merged/.test(rec)
  },
  'outside manager mode an edited existing test merges, and the account names the file': async src => {
    const r = await run(src, { features: [feat('a'), feat('b')] }, pass({ merge: n => (n === 'a' ? { ok: true, before: 'b0', commit: 'c', notes: UNDECLARED, testGuardExit: 1, testGuardFiles: ['tests/x.py'] } : n === 'b' ? { ok: true, before: 'c', commit: 'd', notes: '', testGuardExit: 2, testGuardFiles: [] } : undefined) }))
    const m = (r.calls.find(c => c.role === 'merge') || {}).prompt || ''
    return !r.error && m.includes("Its exit does not stop the merge: the run's account names the files for the person.") && !m.includes('merge nothing: reply ok=false with testGuardExit') &&
      line(r.out, 'a') === 'a: merged (attempt 1) [existing tests edited: tests/x.py]' && line(r.out, 'b') === 'b: merged (attempt 1) [existing-test check not clean]'
  },
  'manager mode: a merge reported without the guard\'s exit holds the next feature': async src => {
    const r = await run(src, { managerMode: true, features: [feat('a'), feat('b')] }, pass({ merge: n => (n === 'a' ? { ok: true, before: 'b0', commit: 'c', notes: '', testGuardExit: undefined } : undefined) }))
    return !r.error && line(r.out, 'a') === 'a: merged (attempt 1) [existing-test check not clean]' && !r.calls.some(c => c.name === 'b') &&
      line(r.out, 'b') === "b: held — the existing-test check was not clean when the merger ran it for a, which merged: read its branch's test changes on main before anything else is built"
  },
  'the triage merger is never told to run the existing-test guard': async src => {
    const r = await unblockRun(src, {})
    const tm = r.calls.find(c => c.role === 'merge' && c.name === 'triage-1'), fm = r.calls.find(c => c.role === 'merge' && c.name === 'a')
    return !!tm && !!fm && !/test-edit-guard|EXISTING-TEST CHECK|testGuard/.test(tm.prompt) && !tm.schema.required.includes('testGuardExit') && !tm.schema.properties.testGuardExit &&
      fm.schema.required.includes('testGuardExit')
  },
  'the verifier makes its own scratch under the worktree\'s .scratch with mktemp -d -p': async src => {
    const one = (await run(src, { features: [feat('a')] }, pass())).calls.find(c => c.role === 'verify').prompt
    const two = (await run(src, { lanes: 2, features: [feat('a')] }, pass())).calls.find(c => c.role === 'verify').prompt
    return one.includes('OWN SCRATCH (verifier.md section 1): your scratch scripts (V4) and copies (V5) go under /p/.scratch/, never /tmp') && one.includes('then mkdir -p /p/.scratch, then make every temporary file or folder with mktemp -d -p /p/.scratch (a bare mktemp writes to /tmp)') &&
      two.includes('mktemp -d -p /p.wt/lane1/a/.scratch (a bare mktemp writes to /tmp)') && one.indexOf('OWN SCRATCH') > one.indexOf('CONFIG CHECK') && one.indexOf('OWN SCRATCH') < one.indexOf('Write specs/a/')
  },
})
Object.assign(mutants, {
  'merger guard dropped': ['1c. ${TEST_GUARD_MERGE(f)}\n', ''],
  'manager guard refusal ignored': ['    if (testGuardRefused(m)) return {', '    if (false) return {'],
  'option C guard refuses': [": 'Its exit does not stop the merge: the run\\'s account names the files for the person.'}", ": 'When it is not 0, change nothing further and merge nothing: reply ok=false with testGuardExit and its lines (at most 10) in notes — the builder had to leave it at 0 and the verifier passed the feature anyway: that is for the person to read, and nothing retries it.'}"],
  'guard flag not in account': ["${o.testGuardUnclean ? (o.testGuardFiles && o.testGuardFiles.length ? ' [existing tests edited: ' + o.testGuardFiles.join(', ') + ']' : ' [existing-test check not clean]') : ''}", ''],
  'verifier scratch sentence dropped': ['${CONFIG_GUARD_VERIFY(f)}\n${OWN_SCRATCH(f)}\n', '${CONFIG_GUARD_VERIFY(f)}\n'],
  'manager merge without the guard\'s exit holds nothing': ['testStop = f.name', 'testStop = null'],
})
Object.assign(managerScenarios, {
  'manager: a merged feature whose existing-test check was not clean stops the run': async src => {
    for (const flag of ['[existing tests edited: tests/x.py]', '[existing-test check not clean]']) {
      const r = await runManager(src, { sections: [sec('a'), sec('b')] }, () => ['a-a: merged (attempt 1) ' + flag, 'barrier: green after a-a'])
      if (r.children.map(c => c.slug).join() !== 'a' || !r.out.some(l => l === "stopped: the existing-test check was not clean when the merger ran it for a-a, in a: read its branch's test changes on main before anything runs again")) return false
    }
    return true
  },
})
Object.assign(managerMutants, {
  'manager: an unclean existing-test check does not stop the run': ['  if (testUnclean) { stopped =', '  if (false) { stopped ='],
})
// #47: gate-run.py refuses intermittent-red (an earlier red of this branch passed when it ran the gate again on its commit); every gate role is told
// that the refusal is a blocker, and that nothing (a rebase, an amend, an edit of pipeline.json) is done to get past it.
Object.assign(scenarios, {
  'every gate role is told that intermittent-red is a blocker it never works around': async src => {
    const r = await run(src, { barrierGate: 'make all', features: [feat('a')] }, pass())
    const ps = ['prove', 'merge', 'barrier'].map(role => (r.calls.find(c => c.role === role) || {}).prompt || '')
    return !r.error && ps.every(p => p.includes('tip-moved; intermittent-red: an earlier red of this branch passed when gate-run ran the gate again on its commit, so the test it names is intermittent there: report that test as a blocker') &&
      p.includes('change nothing to get past the refusal: no rebase, no amend, no edit of docs/process/pipeline.json):'))
  },
})
Object.assign(mutants, {
  '#47 the intermittent-red sentence is gone': ['; intermittent-red: an earlier red of this branch passed when gate-run ran the gate again on its commit, so the test it names is intermittent there: report that test as a blocker and change nothing to get past the refusal: no rebase, no amend, no edit of docs/process/pipeline.json', ''],
})
// The one scenario and the one mutant that need a retired name: with the local list they run like the others; without it each is a NOT RUN line.
const RETIRED_SCENARIO = 'no prompt names a removed downstream word'
const RETIRED_MUTANT = 'a removed downstream word is back in the common block'
if (VOCAB.state === 'present') {
  scenarios[RETIRED_SCENARIO] = async src => {
    const ps = await allPrompts(src)
    return ps.length >= 10 && !ps.some(p => RETIRED_RX.test(p))
  }
  mutants[RETIRED_MUTANT] = ['Never open a docs/ROADMAP*.md file whole.', 'Never open a docs/ROADMAP*.md file whole. See ' + VOCAB.short + '-spec-' + VOCAB.profile + '.']
} else if (VOCAB.state === 'absent') {
  notRun.push(RETIRED_SCENARIO, 'mutant caught: ' + RETIRED_MUTANT)
}
// ---- the run. Three modes: serial (no flag, or --mutant-jobs 1: today's loops), parallel (--mutant-jobs N >= 2: N child processes
// only NOMINATE, the parent confirms every nomination serially after every child has exited) and child (--mutant-slice K/N, hidden).
// One work list, in table order: the manager mutants, the pipeline mutants, then the identity mutant (from === to, so its copy IS the source:
// it must never be caught, and it has no `mutant caught:` line and no --record-kills entry).
const IDENTITY = 'identity mutant (no edit) is reported as not caught'
const IDENTITY_FROM = Object.values(mutants)[0][0]
const ITEMS = [
  ...Object.entries(managerMutants).map(([name, [from, to]]) => ({ kind: 'manager', name, from, to })),
  ...Object.entries(mutants).map(([name, [from, to]]) => ({ kind: 'pipeline', name, from, to })),
  { kind: 'identity', name: IDENTITY, from: IDENTITY_FROM, to: IDENTITY_FROM },
]
const srcOf = it => it.kind === 'manager' ? MANAGER : SOURCE
const tableOf = it => it.kind === 'manager' ? managerScenarios : scenarios
const anchored = it => it.kind === 'identity' || srcOf(it).includes(it.from)
const brokenOf = it => srcOf(it).replace(it.from, it.to)
// today's serial rule: the index of the killing scenario (the first false in table order, a throw counting as false), or -1 when none is.
// Manager scenarios run one at a time and stop at the first false; pipeline scenarios run side by side, as they always have.
async function serialKill(it) {
  const tests = Object.values(tableOf(it)), broken = brokenOf(it)
  if (it.kind === 'manager') {
    for (let i = 0; i < tests.length; i++) {
      let held
      try { held = await tests[i](broken) } catch (e) { held = false }
      if (!held) return i
    }
    return -1
  }
  // every scenario builds its own state and waits only on timers, so they run side by side: a mutant is caught
  // when ANY scenario fails on it, and the order in which they finish does not matter
  const held = await Promise.all(tests.map(test => Promise.resolve().then(() => test(broken)).catch(() => false)))
  return held.findIndex(h => !h)
}
// the parent's confirmation of a nomination (M4): the scenarios from the first up to and including the nominee, one at a time, unloaded,
// a throw counting as false; the first false kills. If none is false, today's full serial rule decides.
async function confirm(it, nominee) {
  const tests = Object.values(tableOf(it)), broken = brokenOf(it)
  for (let i = 0; i <= nominee && i < tests.length; i++) {
    let held
    try { held = await tests[i](broken) } catch (e) { held = false }
    if (!held) return i
  }
  return serialKill(it)
}
const CEILING_MS = 300000   // a scenario on a mutant, in a child: 2.5 x the 120 s spawnSync bound above
const CEILING = 'ceiling'
const within = p => {
  let t
  return Promise.race([p, new Promise(r => { t = setTimeout(() => r(CEILING), CEILING_MS) })]).finally(() => clearTimeout(t))
}
// a child's nomination: the first scenario in table order that returned false, threw or passed its ceiling; -1 when none did
async function nominate(it) {
  const tests = Object.values(tableOf(it)), broken = brokenOf(it)
  const one = test => within(Promise.resolve().then(() => test(broken))).catch(() => false)
  const bad = h => !h || h === CEILING
  if (it.kind === 'manager') {
    for (let i = 0; i < tests.length; i++) if (bad(await one(tests[i]))) return i
    return -1
  }
  return (await Promise.all(tests.map(one))).findIndex(bad)
}
const inSlice = (i, k, n) => i % n === k - 1

if (OPT.slice) {
  // a child: its slice only, nothing decided, one line of nominations; exit 0 whenever the whole slice ran
  const { k, n } = OPT.slice
  try {
    const got = {}
    for (let i = 0; i < ITEMS.length; i++) {
      if (!inSlice(i, k, n) || !anchored(ITEMS[i])) continue
      const j = await nominate(ITEMS[i])
      got[i] = [ITEMS[i].name, j < 0 ? null : j]
    }
    process.stdout.write(`mutant-slice ${k}/${n}: ` + JSON.stringify(got) + '\n', () => process.exit(0))
  } catch (e) {
    console.error('mutant slice ' + k + '/' + n + ': ' + ((e && e.stack) || e))
    process.exit(1)
  }
} else {
  let failed = 0
  const kills = { mutants: {}, managerMutants: {} }
  for (const [name, test] of Object.entries(managerScenarios)) {
    let held
    try { held = await test(MANAGER) } catch (e) { held = false }
    console.log((held ? '  ok   ' : '  FAIL ') + name)
    if (!held) failed++
  }
  const runScenarios = async say => {
    for (const [name, test] of Object.entries(scenarios)) {
      let held
      try { held = await test(SOURCE) } catch (e) { held = false }
      say((held ? '  ok   ' : '  FAIL ') + name)
      if (!held) failed++
    }
  }
  const JOBS = OPT.jobs
  let verdict   // (item, its index) -> the killing scenario's index, -1 when none, null when no child reported the item
  let scenarioLines = null
  if (JOBS < 2) {
    verdict = it => serialKill(it)
  } else {
    // the scenarios on the clean source run first, in the parent, as today; their lines print in their usual place below
    scenarioLines = []
    await runScenarios(l => scenarioLines.push(l))
    const SELF = url.fileURLToPath(import.meta.url)
    const work = ITEMS.map((it, i) => i).filter(i => anchored(ITEMS[i]))
    const slices = Array.from({ length: JOBS }, (_, x) => x + 1).filter(k => work.some(i => inSlice(i, k, JOBS)))
    const runChild = k => new Promise(resolve => {
      const ch = spawn(process.execPath, [...process.execArgv, SELF, '--mutant-slice', `${k}/${JOBS}`], { stdio: ['ignore', 'pipe', 'pipe'], env: process.env })
      let out = '', err = ''
      ch.stdout.on('data', d => { out += d })
      ch.stderr.on('data', d => { err += d })
      ch.on('error', e => { err += String(e && e.message) })
      ch.on('close', code => resolve({ k, code, out, err }))
    })
    const nominated = new Map()   // item index -> nominee index, or -1: the child ran it and nothing failed
    for (const { k, code, out, err } of await Promise.all(slices.map(runChild))) {
      const tag = `mutant-slice ${k}/${JOBS}: `
      const ln = out.split('\n').find(l => l.startsWith(tag))
      let got = null
      try { got = code === 0 && ln ? JSON.parse(ln.slice(tag.length)) : null } catch (e) { got = null }
      if (!got || typeof got !== 'object') {
        console.error(`mutant slice ${k}/${JOBS} exited ${code} and nominates nothing: ${err.trim().split('\n').pop() || 'no output'}`)
        continue
      }
      for (const [i, v] of Object.entries(got)) {
        const it = ITEMS[Number(i)]
        // an item outside this slice, or one whose name differs (the child built other tables): no nomination
        if (!it || !inSlice(Number(i), k, JOBS) || !Array.isArray(v) || v[0] !== it.name) continue
        nominated.set(Number(i), Number.isInteger(v[1]) ? v[1] : -1)
      }
    }
    // after EVERY child has exited: each nomination is confirmed with the serial rule; a mutant no child nominated is not caught
    verdict = async (it, i) => {
      if (!nominated.has(i)) return it.kind === 'identity' ? null : -1
      const j = nominated.get(i)
      return j < 0 ? -1 : confirm(it, j)
    }
  }
  const judge = async (it, i) => {
    if (it.kind === 'identity') {
      const k = await verdict(it, i)
      console.log((k === -1 ? '  ok   ' : '  FAIL ') + IDENTITY)
      if (k !== -1) failed++
      return
    }
    const label = it.kind === 'manager' ? 'manager mutant' : 'mutant'
    const record = it.kind === 'manager' ? kills.managerMutants : kills.mutants
    if (!anchored(it)) { record[it.name] = null; console.log(`  FAIL ${label} anchor missing: ` + it.name); failed++; return }
    const k = await verdict(it, i)
    record[it.name] = k < 0 ? null : Object.keys(tableOf(it))[k]
    console.log((k >= 0 ? '  ok   ' : '  FAIL ') + label + ' caught: ' + it.name)
    if (k < 0) failed++
  }
  for (let i = 0; i < ITEMS.length; i++) if (ITEMS[i].kind === 'manager') await judge(ITEMS[i], i)
  if (scenarioLines) for (const l of scenarioLines) console.log(l)
  else await runScenarios(l => console.log(l))
  for (let i = 0; i < ITEMS.length; i++) if (ITEMS[i].kind !== 'manager') await judge(ITEMS[i], i)
  if (VOCAB.state === 'broken') { console.log('  FAIL the local list of retired names could not be judged: ' + VOCAB.why); failed++ }
  for (const name of notRun) console.log('  ' + NOT_RUN + ': ' + name)
  if (notRun.length) {
    console.log(NOT_RUN + ': ' + notRun.length + ' cases')
    if (process.env.SDR_RELEASE === '1') { console.log('  FAIL refused: a release is never cut by a scanner that did not run'); failed++ }
  }
  if (OPT.record) {
    try { fs.writeFileSync(OPT.record, JSON.stringify(kills, null, 2) + '\n') } catch (e) { console.log('  FAIL --record-kills could not write ' + OPT.record + ': ' + e.message); failed++ }
  }
  console.log(`\n${failed} failed`)
  process.exit(failed ? 1 : 0)
}
