import { expect, test } from 'claude-code/testing'

// The core's scripts are faked at `process.run`; each reply is the shape the real
// script prints with --json (see plugins/firstwright/scripts).

const CORE = '/core/firstwright'
const USER = '/Users/x/.config/firstwright'
const PROJECT = '/p/.firstwright'

const PANE = {
  plugin: 'firstwright-panel',
  component: 'Pane',
  requestId: 'firstwright',
  surface: 'terminal',
  props: {
    title: 'firstwright',
    isFocused: true,
    bodyColumns: 120,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 30 },
    view: {},
  },
} as const

const RUN = {
  command: 'firstwright',
  args: '',
  origin: { kind: 'composer' },
  presentation: { isFullscreen: true, columns: 120 },
} as const

const check = (id: string, status: string, lines: string[]) => ({ id, status, lines })

function doctor(warn = false) {
  return {
    plugin_version: '0.8.0',
    checks: [
      check('claude_version', 'ok', ['Claude Code: 2.1.337, minimum 2.1.334: ok.']),
      check('python', 'ok', ['Python for hooks: `python3` (/Users/x/.local/share/pythons/cpython-3.12.6/bin/python3), Python 3.12.6: ok.']),
      check('hooks', 'ok', ['Hooks:', '  session_start (SessionStart): ok, fired this session']),
      warn
        ? check('policy', 'warn', ['Policy: 4,487 chars (budget 5,500, hook limit 9,500): ok.', '  warning: ui-designer slot design not installed'])
        : check('policy', 'ok', ['Policy: 4,487 chars (budget 5,500, hook limit 9,500): ok.', 'Skill slots: ok.']),
      check('options', 'ok', ['Settings:', '  tracker: from-the-doctor (default)']),
    ],
  }
}

function slotList(skill = 'impeccable:impeccable', source = 'default') {
  return {
    ok: true,
    installed_source: 'folders',
    files: { user: `${USER}/firstwright.conf`, project: `${PROJECT}/firstwright.conf` },
    agents: [
      { role: 'fullstack-developer', enabled: true, slots: [
        { slot: 'test-first', skill: 'firstwright:test-first', source: 'default', chosen: 'firstwright:test-first', chosen_source: 'default', describe: 'default', extras: [], candidates: ['firstwright:test-first', 'builtin'], warnings: [] },
      ] },
      { role: 'surgeon-reviewer', enabled: true, slots: [] },
      { role: 'ui-designer', enabled: true, slots: [
        { slot: 'design', skill, source, chosen: skill, chosen_source: source, describe: source, extras: [], candidates: ['acme:design-kit', 'impeccable:impeccable', 'builtin'], warnings: [] },
      ] },
    ],
  }
}

const BUILT_IN: Record<string, [string, string]> = {
  developer: ['opus', 'medium'],
  reviewer: ['opus', 'high'],
  tester: ['sonnet', 'medium'],
  designer: ['opus', 'high'],
  security: ['sonnet', 'high'],
}

/** `fleet.py models`; the last effort of gpt-6-sol is one that Claude does not have. */
const OFFERED: Record<string, unknown[]> = {
  codex: [
    { model: 'gpt-6-sol', efforts: ['low', 'medium', 'high', 'xhigh', 'ultra'] },
    { model: 'gpt-6-luna', efforts: ['low', 'high'] },
  ],
  antigravity: [
    { model: 'gemini-4-neon-low', name: 'Gemini 4 Neon (Low)' },
    { model: 'gemini-4-neon-high', name: 'Gemini 4 Neon (High)' },
  ],
}

type Presets = Record<string, Record<string, string>>
const PRESETS: Presets = {
  balanced: { developer: 'claude, opus, medium', reviewer: 'claude, opus', tester: 'claude, sonnet, medium', designer: 'claude, opus, high' },
  cheap: { developer: 'claude, haiku, low' },
}

function fleetShow(preset: string | null, presets: Presets, problems: string[]) {
  const helpers = Object.fromEntries(Object.entries(BUILT_IN).map(([name, [model, effort]]) => {
    const line = preset ? presets[preset]?.[name] : undefined
    // For a helper on another tool the script gives the Claude fallback here.
    const [, m, e] = (line?.startsWith('claude') ? line : '').split(',').map(part => part.trim())
    return [name, { model: m && m !== 'default' ? m : model, effort: e && e !== 'default' ? e : effort, in_preset: Boolean(line) }]
  }))
  const lines = Object.fromEntries(Object.entries(presets).map(([name, entries]) => [
    name, Object.fromEntries(Object.entries(entries).map(([helper, value], i) => [helper, { value, scope: 'user', line: 10 + i }])),
  ]))
  const use = preset ? { value: preset, scope: 'user', line: 6 } : null
  return { ok: true, preset, use, ask: false, helpers, presets: lines, problems, files: { user: `${USER}/fleet.conf`, project: `${PROJECT}/fleet.conf` } }
}

type Row = { section: string; key: string; kind: string; choices: string[]; note: string; value: unknown; source: string; line: number | null }
const CONF = '~/.config/firstwright/firstwright.conf'
const row = (section: string, key: string, kind: string, choices: string[], value: unknown, source = 'default', line: number | null = null): Row => ({
  section, key, kind, choices, note: `The note of ${key}.`, value, source, line,
})
const settingRows = (): Row[] => [
  row('team', 'designer', 'switch', ['on', 'off'], true, CONF, 7),
  row('team', 'security_reviewer', 'switch', ['on', 'off'], true),
  row('safety', 'guard', 'choice', ['enforce', 'warn'], 'enforce', 'plugin option'),
  row('tickets', 'tracker', 'choice', ['none', 'mintask', 'github'], 'mintask'),
  row('tickets', 'github_repo', 'text', [], 'a-long-owner-name/a-very-long-repository-name', '.firstwright/config.json'),
  row('worktrees', 'keep_main_clean', 'switch', ['yes', 'no'], false),
  row('worktrees', 'setup_command', 'text', [], ''),
  row('reminders', 'suggest_compact_at', 'number', [], 60, '.firstwright/firstwright.conf', 12),
  row('skills', 'design', 'skill', [], { skill: 'impeccable:impeccable', extras: [] }),
]

type Opts = {
  env?: Record<string, string>
  plugins?: unknown[]
  warn?: boolean
  preset?: string | null
  presets?: Presets
  fleetProblems?: string[]
  settings?: Row[]
  settingsProblems?: string[]
  /** Refuses every `use` and `set` with this sentence. */
  refuse?: string
  /** The user's own extra skills that a project choice leaves out. */
  leftOut?: string[]
  /** Why another tool gives no list of models. */
  noModels?: string
  /** Holds back the list of models until this is done. */
  wait?: Promise<void>
  /** What `set` says about models that it could not check. */
  unchecked?: string[]
  /** A core from before fleet.py and settings.py. */
  old?: boolean
}

/** Fakes the engine and the core scripts; records each direct argv call. */
function engine(on: any, calls: string[][], o: Opts = {}) {
  let slots = slotList()
  let warn = Boolean(o.warn)
  let preset = o.preset === undefined ? 'balanced' : o.preset
  let presets = structuredCopy(o.presets ?? PRESETS)
  let settings = o.settings ?? settingRows()
  const files = { user: `${USER}/firstwright.conf`, project: `${PROJECT}/firstwright.conf` }
  on('command.register', () => ({ value: { command: 'firstwright' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.focus', () => ({}))
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('env.get', (_: unknown, e: any) => ({ value: o.env?.[e.name] }))
  on('process.run', (_: unknown, e: any) => {
    const argv = e.argv as string[]
    const reply = (v: unknown, exitCode = 0) => ({ value: { exitCode, stdout: JSON.stringify(v), stderr: '' } })
    const text = (stdout: string) => ({ value: { exitCode: 0, stdout, stderr: '' } })
    calls.push(argv)
    if (argv[0] === 'claude' && argv[1] === 'plugin' && argv[2] === 'list') {
      return reply(o.plugins ?? [{ id: 'firstwright@firstwright', enabled: true, installPath: CORE }])
    }
    if (argv[0] !== 'python3') return { value: { exitCode: 2, stdout: '', stderr: 'unexpected call' } }
    const [path = '', ...args] = argv.slice(1)
    const name = path.split('/').pop() ?? ''
    if (name === 'doctor.py') return reply(doctor(warn))
    if (name === 'skills_cmd.py' && args[0] === 'list') return reply(slots)
    if (name === 'skills_cmd.py' && args[0] === 'set') {
      slots = slotList(args[3], args[5])
      warn = false
      return reply({ ok: true, action: 'set', changed: true, left_out: o.leftOut ?? [], effective: { skill: args[3], describe: args[5] } })
    }
    if (o.old) return { value: { exitCode: 2, stdout: '', stderr: `python3: can't open file '${path}': [Errno 2] No such file or directory` } }
    if (o.refuse && (args[0] === 'use' || args[0] === 'set')) return reply({ ok: false, errors: [o.refuse] }, 1)
    if (name === 'fleet.py') {
      if (args[0] === 'init') {
        preset = 'balanced'
        presets = structuredCopy(PRESETS)
        return text(`Wrote ${USER}/fleet.conf. Edit it at any time.\n`)
      }
      if (args[0] === 'models') {
        const answer = o.noModels ? reply({ ok: false, errors: [o.noModels] }, 1) : reply({ ok: true, models: OFFERED[args[1]!] })
        return o.wait ? o.wait.then(() => answer) : answer
      }
      if (args[0] === 'use') preset = args[1] === 'default' ? null : args[1]!
      if (args[0] === 'set') {
        presets[preset!]![args[1]!] = args[2]!
        if (o.unchecked) return reply({ ...fleetShow(preset, presets, []), unchecked: o.unchecked })
      }
      return reply(fleetShow(preset, presets, o.fleetProblems ?? []))
    }
    if (name === 'settings.py') {
      if (args[0] === 'init') {
        settings = settings.map(s => (s.source === 'default' ? { ...s, source: CONF, line: 9 } : s))
        return text(`Wrote ${USER}/firstwright.conf. Carried over: guard.\nTook what was moved out of ${USER}/config.json.\n`)
      }
      if (args[0] === 'set') {
        const [setting, value = ''] = args.slice(args.indexOf('--') + 1)
        const scope = args[args.indexOf('--scope') + 1]
        settings = settings.map(s => {
          if (`${s.section}.${s.key}` !== setting) return s
          const typed = s.kind === 'switch' ? value === s.choices[0] : s.kind === 'number' ? Number(value) : value
          return { ...s, value: typed, source: value ? (scope === 'project' ? '.firstwright/firstwright.conf' : CONF) : 'default', line: value ? 8 : null }
        })
      }
      return reply({ ok: true, settings, problems: o.settingsProblems ?? [], files })
    }
    return { value: { exitCode: 2, stdout: '', stderr: 'unexpected call' } }
  })
}

const structuredCopy = (p: Presets): Presets => JSON.parse(JSON.stringify(p))

async function open($: any, on: any, calls: string[][], o: Opts = {}, cols = 120) {
  engine(on, calls, o)
  await $.session.start({ cwd: '/p', surface: 'terminal', isInteractive: true })
  await $.command.run(RUN)
  return $.ui.mount({ ...PANE, props: { ...PANE.props, bodyColumns: cols } })
}

const has = async (ui: any, text: RegExp) => expect(await ui.find({ type: 'Text', text })).toBeDefined()
const textOf = async (ui: any, key: string): Promise<string> => (await ui.find({ key }))?.text ?? ''
const options = async (ui: any, key: string): Promise<string[]> => (await ui.find({ key })).props.options.map((o: { value: string }) => o.value)
const allText = async (ui: any): Promise<string> => (await ui.findAll({ type: 'Text' })).map((t: { text: string }) => t.text).join('\n')

test('runs the core scripts directly and shows Fleet, Settings, Skill slots and Doctor in that order', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  expect(calls[0]).toEqual(['claude', 'plugin', 'list', '--json'])
  expect(calls).toContainEqual(expect.arrayContaining(['python3', `${CORE}/scripts/doctor.py`, '--json']))
  expect(calls).toContainEqual(expect.arrayContaining(['python3', `${CORE}/scripts/skills_cmd.py`, 'list', '--json']))
  expect(calls).toContainEqual(['python3', `${CORE}/scripts/fleet.py`, 'show', '--json'])
  expect(calls).toContainEqual(['python3', `${CORE}/scripts/settings.py`, 'show', '--json'])
  // Never wraps commands in /bin/sh.
  expect(calls.some(c => c[0] === '/bin/sh')).toBe(false)

  const text = await allText(ui)
  const at = ['Fleet', 'Settings', 'Skill slots', 'Doctor'].map(title => text.split('\n').findIndex(l => l.startsWith(title)))
  expect(at.every(i => i >= 0)).toBe(true)
  expect([...at].sort((a, b) => a - b)).toEqual(at)
  expect(await textOf(ui, 'slot:ui-designer:design')).toMatch(/design\s+impeccable:impeccable · default/)
  await has(ui, /No slots: surgeon-reviewer/)
  await has(ui, /doctor clear/)
  // The settings part replaces the doctor's own list, and the Skill slots part the [skills] section.
  expect(text).not.toContain('from-the-doctor')
  expect(await ui.find({ key: 'set:skills.design' })).toBeUndefined()
  await has(ui, /by hand.*~\/\.config\/firstwright\/fleet\.conf.*~\/\.config\/firstwright\/firstwright\.conf/)
  await ui.unmount()
})

test('the fleet rows show each helper, and picking a preset switches it', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  expect(await textOf(ui, 'fleet:preset')).toMatch(/balanced/)
  expect(await textOf(ui, 'fleet:helper:developer')).toMatch(/developer\s+opus\s+medium\s*$/)
  expect(await textOf(ui, 'fleet:helper:security')).toMatch(/security\s+sonnet\s+high\s+not in the preset/)

  await ui.press({ key: 'fleet:preset' })
  expect(await options(ui, 'fleet-pick')).toEqual(['balanced', 'cheap', 'default'])
  await ui.select({ key: 'fleet-pick', value: 'cheap' })
  expect(calls).toContainEqual(['python3', `${CORE}/scripts/fleet.py`, 'use', 'cheap', '--json'])
  expect(await textOf(ui, 'fleet:preset')).toMatch(/cheap/)
  expect(await textOf(ui, 'fleet:helper:developer')).toMatch(/haiku\s+low/)
  expect(await ui.find({ key: 'fleet-pick' })).toBeUndefined()
  await has(ui, /✔ .*cheap.*~\/\.config\/firstwright\/fleet\.conf/)

  await ui.press({ key: 'fleet:preset' })
  await ui.select({ key: 'fleet-pick', value: 'default' })
  expect(await textOf(ui, 'fleet:preset')).toMatch(/none, built-in models/)
  // Without a preset the helpers cannot be changed.
  expect(await ui.find({ key: 'fleet:helper:developer' })).toBeUndefined()
  await has(ui, /developer\s+opus\s+medium/)
  await has(ui, /Choose a preset/)
  await ui.unmount()
})

test('a helper editor starts on its own line and saves model and effort', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  // The line is `claude, opus`: the effort shown in the row is the built-in one, the editor says default.
  await ui.press({ key: 'fleet:helper:reviewer' })
  expect((await ui.find({ key: 'fleet-model' })).props.value).toBe('opus')
  expect((await ui.find({ key: 'fleet-effort' })).props.value).toBe('default')
  expect(await options(ui, 'fleet-model')).toEqual(['opus', 'sonnet', 'haiku', 'fable', 'session', 'default'])
  expect(await options(ui, 'fleet-effort')).toEqual(['low', 'medium', 'high', 'xhigh', 'max', 'default'])
  await ui.select({ key: 'fleet-model', value: 'sonnet' })
  await ui.select({ key: 'fleet-effort', value: 'max' })
  await ui.press({ key: 'fleet-save' })
  expect(calls).toContainEqual(['python3', `${CORE}/scripts/fleet.py`, 'set', 'reviewer', 'claude, sonnet, max', '--json'])
  expect(await textOf(ui, 'fleet:helper:reviewer')).toMatch(/sonnet\s+max/)
  expect(await ui.find({ key: 'fleet-model' })).toBeUndefined()
  await has(ui, /✔ reviewer .*sonnet, max.*fleet\.conf/)

  await ui.press({ key: 'fleet:helper:security' })
  expect((await ui.find({ key: 'fleet-model' })).props.value).toBe('default')
  const before = calls.length
  await ui.press({ key: 'fleet-cancel' })
  expect(await ui.find({ key: 'fleet-model' })).toBeUndefined()
  expect(calls.length).toBe(before)
  await ui.unmount()
})

test('a line the panel cannot offer is shown before it is replaced', async ($, on) => {
  const ui = await open($, on, [], { presets: { balanced: { developer: 'gemini, gpt-5, high' } } })
  await ui.press({ key: 'fleet:helper:developer' })
  expect((await ui.find({ key: 'fleet-tool' })).props.value).toBe('claude')
  expect((await ui.find({ key: 'fleet-model' })).props.value).toBe('default')
  await has(ui, /gemini, gpt-5, high/)
  await ui.unmount()
})

const MIXED: Presets = { balanced: { developer: 'codex, gpt-6-luna, high', reviewer: 'claude, opus, high', security: 'antigravity, gemini-4-neon-high' } }
const fleetCall = (...args: string[]) => ['python3', `${CORE}/scripts/fleet.py`, ...args, '--json']

test('the rows show the tool that a helper is set to, and Claude rows stay as they are', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { presets: MIXED })
  expect(await textOf(ui, 'fleet:helper:developer')).toMatch(/^\s+developer\s+codex\s+gpt-6-luna\s+high\s*$/)
  expect(await textOf(ui, 'fleet:helper:security')).toMatch(/^\s+security\s+antigravity\s+gemini-4-neon-high\s*$/)
  expect(await textOf(ui, 'fleet:helper:reviewer')).toMatch(/^\s+reviewer\s+opus\s+high\s*$/)
  // Another tool is only asked for its models when its editor needs them.
  expect(calls.some(c => c.includes('models'))).toBe(false)
  await ui.unmount()
})

test('a helper moves to Codex with a model and effort from its list', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  await ui.press({ key: 'fleet:helper:developer' })
  expect(await options(ui, 'fleet-tool')).toEqual(['claude', 'codex', 'antigravity'])
  expect((await ui.find({ key: 'fleet-tool' })).props.value).toBe('claude')
  await ui.select({ key: 'fleet-tool', value: 'codex' })
  expect(calls).toContainEqual(fleetCall('models', 'codex'))
  expect(await options(ui, 'fleet-model')).toEqual(['gpt-6-sol', 'gpt-6-luna'])
  expect(await options(ui, 'fleet-effort')).toEqual(['low', 'medium', 'high', 'xhigh', 'ultra', 'default'])
  await ui.select({ key: 'fleet-effort', value: 'xhigh' })
  await ui.select({ key: 'fleet-model', value: 'gpt-6-luna' })
  // This model has no xhigh, so the effort does not stay on it.
  expect(await options(ui, 'fleet-effort')).toEqual(['low', 'high', 'default'])
  expect((await ui.find({ key: 'fleet-effort' })).props.value).toBe('default')
  await ui.select({ key: 'fleet-effort', value: 'high' })
  await ui.press({ key: 'fleet-save' })
  expect(calls).toContainEqual(fleetCall('set', 'developer', 'codex, gpt-6-luna, high'))
  expect(await textOf(ui, 'fleet:helper:developer')).toMatch(/codex\s+gpt-6-luna\s+high/)
  await has(ui, /✔ developer is now set to codex, gpt-6-luna, high.*fleet\.conf.*Start a new session/)
  await ui.unmount()
})

test('an effort that only the other tool has stays when the line is saved again', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { presets: { balanced: { developer: 'codex, gpt-6-sol, ultra' } } })
  await ui.press({ key: 'fleet:helper:developer' })
  expect((await ui.find({ key: 'fleet-effort' })).props.value).toBe('ultra')
  await ui.press({ key: 'fleet-save' })
  expect(calls).toContainEqual(fleetCall('set', 'developer', 'codex, gpt-6-sol, ultra'))
  await ui.unmount()
})

test('an Antigravity helper has no effort field and is saved without one', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  await ui.press({ key: 'fleet:helper:tester' })
  await ui.select({ key: 'fleet-tool', value: 'antigravity' })
  expect(calls).toContainEqual(fleetCall('models', 'antigravity'))
  expect(await ui.find({ key: 'fleet-effort' })).toBeUndefined()
  await has(ui, /effort is in the model name/)
  await ui.select({ key: 'fleet-model', value: 'gemini-4-neon-high' })
  await ui.press({ key: 'fleet-save' })
  expect(calls).toContainEqual(fleetCall('set', 'tester', 'antigravity, gemini-4-neon-high'))
  await ui.unmount()
})

test('a Codex line opens on its present values, keeps its tool, and can go back to Claude', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { presets: MIXED })
  await ui.press({ key: 'fleet:helper:developer' })
  const values = async () => Promise.all(['fleet-tool', 'fleet-model', 'fleet-effort'].map(async key => (await ui.find({ key })).props.value))
  expect(await values()).toEqual(['codex', 'gpt-6-luna', 'high'])
  await ui.select({ key: 'fleet-effort', value: 'low' })
  await ui.press({ key: 'fleet-save' })
  expect(calls).toContainEqual(fleetCall('set', 'developer', 'codex, gpt-6-luna, low'))

  await ui.press({ key: 'fleet:helper:developer' })
  await ui.select({ key: 'fleet-tool', value: 'claude' })
  expect(await values()).toEqual(['claude', 'default', 'default'])
  // Back on the tool of the line: its values are there again.
  await ui.select({ key: 'fleet-tool', value: 'codex' })
  expect(await values()).toEqual(['codex', 'gpt-6-luna', 'low'])
  await ui.select({ key: 'fleet-tool', value: 'claude' })
  await ui.select({ key: 'fleet-model', value: 'opus' })
  await ui.press({ key: 'fleet-save' })
  expect(calls).toContainEqual(fleetCall('set', 'developer', 'claude, opus, default'))
  expect(await textOf(ui, 'fleet:helper:developer')).toMatch(/developer\s+opus\s+medium\s*$/)
  await ui.unmount()
})

test('a line with a model that the tool no longer lists still shows it', async ($, on) => {
  const ui = await open($, on, [], { presets: { balanced: { developer: 'codex, gpt-5-old, max' } } })
  await ui.press({ key: 'fleet:helper:developer' })
  expect(await options(ui, 'fleet-model')).toEqual(['gpt-5-old', 'gpt-6-sol', 'gpt-6-luna'])
  expect((await ui.find({ key: 'fleet-model' })).props.value).toBe('gpt-5-old')
  expect((await ui.find({ key: 'fleet-effort' })).props.value).toBe('max')
  await ui.unmount()
})

test('without a model list the reason is shown, saving is not offered, and Cancel works', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { noModels: '`codex` was not found.' })
  await ui.press({ key: 'fleet:helper:developer' })
  await ui.select({ key: 'fleet-tool', value: 'codex' })
  await has(ui, /`codex` was not found\./)
  for (const key of ['fleet-model', 'fleet-effort', 'fleet-save']) expect(await ui.find({ key })).toBeUndefined()
  await ui.press({ key: 'fleet-cancel' })
  expect(await ui.find({ key: 'fleet-tool' })).toBeUndefined()
  expect(calls.some(c => c.includes('set'))).toBe(false)
  await ui.unmount()
})

test('while a model list loads the editor says so, and a late list changes nothing', async ($, on) => {
  let answer = () => {}
  const wait = new Promise<void>(done => { answer = done })
  const ui = await open($, on, [], { wait })
  await ui.press({ key: 'fleet:helper:developer' })
  await ui.select({ key: 'fleet-tool', value: 'codex' })
  await has(ui, /Asking codex for its models/)
  expect(await ui.find({ key: 'fleet-save' })).toBeUndefined()
  await ui.select({ key: 'fleet-tool', value: 'claude' })
  answer()
  await wait
  expect(await options(ui, 'fleet-model')).toEqual(['opus', 'sonnet', 'haiku', 'fable', 'session', 'default'])
  expect(await ui.find({ key: 'fleet-save' })).toBeDefined()
  await ui.unmount()
})

test('a model that could not be checked is saved with the notice of the script', async ($, on) => {
  const unchecked = ["the model 'gpt-6-luna' is unchecked: `codex debug models` took longer than 20 seconds."]
  const ui = await open($, on, [], { presets: MIXED, unchecked })
  await ui.press({ key: 'fleet:helper:developer' })
  await ui.press({ key: 'fleet-save' })
  const text = (await allText(ui)).replace(/\s+/g, ' ')
  expect(text).toContain('✔ developer is now set to codex, gpt-6-luna, high')
  expect(text).toContain(`▲ ${unchecked[0]}`)
  await ui.unmount()
})

test('without any preset a button creates fleet.conf', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { preset: null, presets: {} })
  expect(await ui.find({ key: 'fleet:preset' })).toBeUndefined()
  await ui.press({ key: 'fleet:init' })
  expect(calls).toContainEqual(['python3', `${CORE}/scripts/fleet.py`, 'init'])
  expect(await textOf(ui, 'fleet:preset')).toMatch(/balanced/)
  expect(await ui.find({ key: 'fleet:init' })).toBeUndefined()
  await has(ui, /✔ Wrote ~\/\.config\/firstwright\/fleet\.conf/)
  await ui.unmount()
})

test('a refusal is shown whole and keeps the editor open', async ($, on) => {
  const refuse = "'suggest_clear_at' must be above 'suggest_compact_at', so nothing was changed."
  const ui = await open($, on, [], { refuse })
  await ui.press({ key: 'set:reminders.suggest_compact_at' })
  await ui.input({ key: 'set-value', text: '90', kind: 'change' })
  await ui.press({ key: 'set-save' })
  await has(ui, new RegExp(`✖ ${refuse}`))
  expect(await ui.find({ key: 'set-value' })).toBeDefined()
  expect(await textOf(ui, 'set:reminders.suggest_compact_at')).toMatch(/60/)

  await ui.press({ key: 'fleet:helper:tester' })
  expect(await ui.find({ key: 'set-value' })).toBeUndefined()
  expect(await allText(ui)).not.toContain('✖')
  await ui.press({ key: 'fleet-save' })
  await has(ui, /✖/)
  await ui.unmount()
})

test('settings show their value and place, in the sections of the file', async ($, on) => {
  const ui = await open($, on, [])
  expect(await textOf(ui, 'set:team.designer')).toMatch(/designer\s+on\s+user, line 7/)
  expect(await textOf(ui, 'set:safety.guard')).toMatch(/guard\s+enforce\s+plugin option/)
  expect(await textOf(ui, 'set:worktrees.keep_main_clean')).toMatch(/no\s+default/)
  expect(await textOf(ui, 'set:worktrees.setup_command')).toMatch(/not set/)
  expect(await textOf(ui, 'set:tickets.github_repo')).toMatch(/project, config\.json/)
  for (const section of ['team', 'safety', 'tickets', 'worktrees', 'reminders']) await has(ui, new RegExp(`^${section}$`))
  await ui.unmount()
})

const set = (name: string, value: string, scope: string) => ['python3', `${CORE}/scripts/settings.py`, 'set', '--scope', scope, '--json', '--', name, value]

test('a switch and a choice are picked from the words of the script', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  await ui.press({ key: 'set:worktrees.keep_main_clean' })
  await has(ui, /The note of keep_main_clean/)
  expect(await options(ui, 'set-value')).toEqual(['yes', 'no'])
  expect((await ui.find({ key: 'set-value' })).props.value).toBe('no')
  expect((await ui.find({ key: 'set-scope' })).props.value).toBe('user')
  await ui.select({ key: 'set-value', value: 'yes' })
  await ui.select({ key: 'set-scope', value: 'project' })
  await ui.press({ key: 'set-save' })
  expect(calls).toContainEqual(set('worktrees.keep_main_clean', 'yes', 'project'))
  expect(await textOf(ui, 'set:worktrees.keep_main_clean')).toMatch(/yes\s+project, line 8/)
  await has(ui, /✔ keep_main_clean is now yes.*firstwright\.conf/)

  await ui.press({ key: 'set:tickets.tracker' })
  expect(await options(ui, 'set-value')).toEqual(['none', 'mintask', 'github'])
  await ui.select({ key: 'set-value', value: 'github' })
  await ui.press({ key: 'set-save' })
  expect(calls).toContainEqual(set('tickets.tracker', 'github', 'user'))
  await ui.unmount()
})

test('text and numbers are typed, start on the level that counts, and can be cleared', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  await ui.press({ key: 'set:worktrees.setup_command' })
  await ui.input({ key: 'set-value', text: 'npm ci' })
  await ui.press({ key: 'set-save' })
  expect(calls).toContainEqual(set('worktrees.setup_command', 'npm ci', 'user'))
  expect(await textOf(ui, 'set:worktrees.setup_command')).toMatch(/npm ci/)

  await ui.press({ key: 'set:reminders.suggest_compact_at' })
  expect((await ui.find({ key: 'set-value' })).props.value).toBe('60')
  expect((await ui.find({ key: 'set-scope' })).props.value).toBe('project')
  await ui.input({ key: 'set-value', text: '50', kind: 'change' })
  await ui.press({ key: 'set-save' })
  expect(calls).toContainEqual(set('reminders.suggest_compact_at', '50', 'project'))

  await ui.press({ key: 'set:reminders.suggest_compact_at' })
  await ui.press({ key: 'set-clear' })
  expect(calls).toContainEqual(set('reminders.suggest_compact_at', '', 'project'))
  await has(ui, /✔ Cleared suggest_compact_at/)
  await ui.unmount()
})

test('guard has no project level', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  await ui.press({ key: 'set:safety.guard' })
  expect(await ui.find({ key: 'set-scope' })).toBeUndefined()
  await has(ui, /user \(all your projects\)/)
  await ui.select({ key: 'set-value', value: 'warn' })
  await ui.press({ key: 'set-save' })
  expect(calls).toContainEqual(set('safety.guard', 'warn', 'user'))
  await ui.unmount()
})

test('without a user file a button moves the settings and shows what was done', async ($, on) => {
  const calls: string[][] = []
  const settings = settingRows().map(s => (s.source === CONF ? { ...s, source: 'default', line: null } : s))
  const ui = await open($, on, calls, { settings })
  await ui.press({ key: 'set:init' })
  expect(calls).toContainEqual(['python3', `${CORE}/scripts/settings.py`, 'init'])
  await has(ui, /✔ Wrote ~\/\.config\/firstwright\/firstwright\.conf\. Carried over: guard\./)
  await has(ui, /Took what was moved out of ~\/\.config\/firstwright\/config\.json\./)
  expect(await ui.find({ key: 'set:init' })).toBeUndefined()
  await ui.unmount()
})

test('a user file hides the move button', async ($, on) => {
  const ui = await open($, on, [])
  expect(await ui.find({ key: 'set:init' })).toBeUndefined()
  await ui.unmount()
})

test('an older core says to update, and the rest works', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { old: true })
  const text = await allText(ui)
  expect(text.split('Update the firstwright plugin to 0.8.0 or newer').length - 1).toBe(2)
  await ui.press({ key: 'slot:ui-designer:design' })
  await ui.select({ key: 'slot-skill', value: 'acme:design-kit' })
  await ui.press({ key: 'slot-save' })
  expect(await textOf(ui, 'slot:ui-designer:design')).toMatch(/acme:design-kit · user/)
  await ui.unmount()
})

test('changing a slot runs skills_cmd set and refreshes Doctor automatically', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { warn: true })
  await has(ui, /1 warning/)
  const doctorCountBefore = calls.filter(c => c[1]?.endsWith('/doctor.py')).length

  await ui.press({ key: 'slot:ui-designer:design' })
  await has(ui, /firstwright\.conf/)
  await ui.select({ key: 'slot-skill', value: 'acme:design-kit' })
  await ui.select({ key: 'slot-scope', value: 'project' })
  await ui.press({ key: 'slot-save' })

  expect(calls).toContainEqual(expect.arrayContaining(['python3', `${CORE}/scripts/skills_cmd.py`, 'set', 'ui-designer', 'design', 'acme:design-kit', '--scope', 'project', '--json']))
  const doctorCountAfter = calls.filter(c => c[1]?.endsWith('/doctor.py')).length
  expect(doctorCountAfter).toBe(doctorCountBefore + 1)
  await has(ui, /doctor clear/)
  expect(await textOf(ui, 'slot:ui-designer:design')).toMatch(/acme:design-kit · project/)
  await ui.unmount()
})

test('a project choice that leaves out your own extra skills says so', async ($, on) => {
  const ui = await open($, on, [], { leftOut: ['my-brand', 'my-voice'] })
  await ui.press({ key: 'slot:ui-designer:design' })
  await ui.select({ key: 'slot-skill', value: 'acme:design-kit' })
  await ui.select({ key: 'slot-scope', value: 'project' })
  await ui.press({ key: 'slot-save' })
  const text = (await allText(ui)).replace(/\s+/g, ' ')
  expect(text).toContain('ui-designer design is now acme:design-kit (project). Your own extra skills (my-brand, my-voice) do not count for it in this project')
  await ui.unmount()
})

test('the environment override skips plugin list', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { env: { FIRSTWRIGHT_CORE_DIR: '/dev/fw/' }, plugins: [] })
  expect(calls.some(c => c[0] === 'claude')).toBe(false)
  expect(calls).toContainEqual(expect.arrayContaining(['python3', '/dev/fw/scripts/doctor.py']))
  await ui.unmount()
})

test('a --plugin-dir core (firstwright@inline) is found too', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { plugins: [{ id: 'other@x', installPath: '/o' }, { id: 'firstwright@inline', enabled: true, installPath: '/wt/plugins/firstwright' }] })
  expect(calls).toContainEqual(expect.arrayContaining(['python3', '/wt/plugins/firstwright/scripts/doctor.py']))
  await ui.unmount()
})

test('core not found says how to install it and runs no script', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { plugins: [{ id: 'firstwright@firstwright', enabled: false, installPath: CORE }] })
  await has(ui, /not installed or is turned off/)
  await has(ui, /\/plugin install firstwright@firstwright/)
  expect(calls).toEqual([['claude', 'plugin', 'list', '--json']])
  expect(await ui.find({ key: 'retry' })).toBeDefined()
  await ui.unmount()
})

for (const home of ['/Users/x', '']) {
  test(`paths show home as ~ and wrap cleanly (HOME ${home || 'unset'})`, async ($, on) => {
    const calls: string[][] = []
    const ui = await open($, on, calls, { env: home ? { HOME: home } : {} }, 48)
    const texts = (await ui.findAll({ type: 'Text' })).map((t: { text: string }) => t.text)
    const flat = texts.join('')
    expect(flat.includes('/Users/x')).toBe(false)
    expect(flat).toContain('~/.local/share/pythons/')
    expect(flat).toContain('python3')
    await ui.unmount()
  })
}

const PROBLEM = 'firstwright: ~/.config/firstwright/fleet.conf, line 12: tester: unknown model \'gpt\' (use opus, sonnet, haiku, fable, session or default), so the built-in model is used.'
const WRONG = "firstwright: .firstwright/firstwright.conf, line 3: 'guard' counts only in your own ~/.config/firstwright/firstwright.conf, so this line is ignored."

for (const cols of [120, 80, 40]) {
  test(`everything fits in ${cols} columns, and mistakes show whole`, async ($, on) => {
    const ui = await open($, on, [], { fleetProblems: [PROBLEM], settingsProblems: [WRONG] }, cols)
    const fits = async () => {
      // Text that wraps by itself always fits; what is cut off or on one line must be short enough.
      const lines = [...(await ui.findAll({ type: 'Button' })), ...(await ui.findAll({ type: 'Text' })).filter((t: any) => t.props.wrap === 'truncate')]
      expect(lines.length).toBeGreaterThan(10)
      for (const line of lines) expect(line.text.length).toBeLessThanOrEqual(cols - 4 + (line.type === 'Text' ? 3 : 0))
    }
    await fits()
    for (const text of [PROBLEM, WRONG]) {
      const shown = (await ui.findAll({ type: 'Text' })).find((t: any) => t.text === text)
      expect(shown?.props.wrap).toBe('wrap')
    }
    expect(await textOf(ui, 'fleet:helper:developer')).toMatch(/developer\s+opus\s+medium/)
    await has(ui, /not in the preset/)
    for (const key of ['fleet:helper:security', 'set:tickets.github_repo', 'slot:ui-designer:design']) {
      await ui.press({ key })
      await fits()
    }
    await ui.unmount()
  })

  test(`helpers on other tools fit in ${cols} columns, with their whole model name`, async ($, on) => {
    const ui = await open($, on, [], { presets: MIXED }, cols)
    const fits = async () => {
      const lines = [...(await ui.findAll({ type: 'Button' })), ...(await ui.findAll({ type: 'Text' })).filter((t: any) => t.props.wrap === 'truncate')]
      for (const line of lines) expect(line.text.length).toBeLessThanOrEqual(cols - 4 + (line.type === 'Text' ? 3 : 0))
      const select = await ui.find({ key: 'fleet-model' })
      for (const o of select?.props.options ?? []) expect(o.label.length).toBeLessThanOrEqual(cols - 18)
    }
    await fits()
    const text = [...(await ui.findAll({ type: 'Button' })), ...(await ui.findAll({ type: 'Text' }))].map((t: any) => t.text).join('\n')
    expect(text).toContain('gemini-4-neon-high')
    for (const key of ['fleet:helper:developer', 'fleet:helper:security']) {
      await ui.press({ key })
      await fits()
    }
    await ui.unmount()
  })
}
