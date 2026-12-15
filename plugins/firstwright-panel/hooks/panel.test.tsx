import { expect, test } from 'claude-code/testing'

// The core's scripts are faked at `process.run`; each reply is the shape the real
// script prints with --json (see plugins/firstwright/scripts).

const CORE = '/core/firstwright'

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
    plugin_version: '0.4.0',
    checks: [
      check('claude_version', 'ok', ['Claude Code: 2.1.337, minimum 2.1.334: ok.']),
      check('python', 'ok', ['Python for hooks: `python3` (/Users/x/.local/share/pythons/cpython-3.12.6/bin/python3), Python 3.12.6: ok.']),
      check('hooks', 'ok', ['Hooks:', '  session_start (SessionStart): ok, fired this session']),
      warn
        ? check('policy', 'warn', ['Policy: 4,487 chars (budget 5,500, hook limit 9,500): ok.', '  warning: ui-designer slot design not installed'])
        : check('policy', 'ok', ['Policy: 4,487 chars (budget 5,500, hook limit 9,500): ok.', 'Skill slots: ok.']),
      check('options', 'ok', ['Options:', '  tracker: mintask', '  designer: true (default)']),
    ],
  }
}

function slotList(skill = 'impeccable:impeccable', source = 'default') {
  return {
    ok: true,
    installed_source: 'folders',
    files: { user: '/Users/x/.config/firstwright/skills.json', project: '/p/.firstwright/skills.json' },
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

function workflowConfig(worktrees: 'auto' | 'ask' = 'ask', keep_main_clean = false) {
  return {
    ok: true,
    worktrees,
    keep_main_clean,
    files: { user: '/Users/x/.config/firstwright/config.json', project: '/p/.firstwright/config.json' },
  }
}

type Opts = { env?: Record<string, string>; plugins?: unknown[]; warn?: boolean }

/** Fakes the engine and the core scripts; records each direct argv call. */
function engine(on: any, calls: string[][], o: Opts = {}) {
  let slots = slotList()
  let wf = workflowConfig()
  let warn = Boolean(o.warn)
  on('command.register', () => ({ value: { command: 'firstwright' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.focus', () => ({}))
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('env.get', (_: unknown, e: any) => ({ value: o.env?.[e.name] }))
  on('process.run', (_: unknown, e: any) => {
    const argv = e.argv as string[]
    const reply = (v: unknown, exitCode = 0) => ({ value: { exitCode, stdout: JSON.stringify(v), stderr: '' } })
    calls.push(argv)
    if (argv[0] === 'claude' && argv[1] === 'plugin' && argv[2] === 'list') {
      return reply(o.plugins ?? [{ id: 'firstwright@firstwright', enabled: true, installPath: CORE }])
    }
    if (argv[0] === 'python3') {
      const [path, ...args] = argv.slice(1)
      const name = String(path).split('/').pop() ?? ''
      if (name === 'doctor.py') return reply(doctor(warn))
      if (name === 'skills_cmd.py' && args[0] === 'list') return reply(slots)
      if (name === 'skills_cmd.py' && args[0] === 'set') {
        slots = slotList(args[3], args[5])
        warn = false
        return reply({ ok: true, action: 'set', changed: true, effective: { skill: args[3], describe: args[5] } })
      }
      if (name === 'config_cmd.py' && args[0] === 'get') return reply(wf)
      if (name === 'config_cmd.py' && args[0] === 'set') {
        if (args[1] === 'worktrees') wf = workflowConfig(args[2] === 'auto' ? 'auto' : 'ask', wf.keep_main_clean)
        if (args[1] === 'keep_main_clean') wf = workflowConfig(wf.worktrees, args[2] === 'true')
        return reply(wf)
      }
    }
    return { value: { exitCode: 2, stdout: '', stderr: 'unexpected call' } }
  })
}

async function open($: any, on: any, calls: string[][], o: Opts = {}, cols = 120) {
  engine(on, calls, o)
  await $.session.start({ cwd: '/p', surface: 'terminal', isInteractive: true })
  await $.command.run(RUN)
  return $.ui.mount({ ...PANE, props: { ...PANE.props, bodyColumns: cols } })
}

const has = async (ui: any, text: RegExp) => expect(await ui.find({ type: 'Text', text })).toBeDefined()

test('finds the core via direct claude/python3 calls and shows Options, Workflow, Slots, Doctor (no Eject)', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  expect(calls[0]).toEqual(['claude', 'plugin', 'list', '--json'])
  expect(calls).toContainEqual(expect.arrayContaining(['python3', `${CORE}/scripts/doctor.py`, '--json']))
  expect(calls).toContainEqual(expect.arrayContaining(['python3', `${CORE}/scripts/skills_cmd.py`, 'list', '--json']))
  expect(calls).toContainEqual(['python3', `${CORE}/scripts/config_cmd.py`, 'get', '--json'])
  // Never wraps commands in /bin/sh.
  expect(calls.some(c => c[0] === '/bin/sh')).toBe(false)

  await has(ui, /Options/)
  await has(ui, /tracker: mintask/)
  expect((await ui.find({ key: 'wf-worktrees' }))?.text).toMatch(/worktrees: ask/)
  expect((await ui.find({ key: 'wf-keep-main' }))?.text).toMatch(/keep_main_clean: false/)
  expect((await ui.find({ key: 'slot:ui-designer:design' }))?.text).toMatch(/design\s+impeccable:impeccable · default/)
  await has(ui, /No slots: surgeon-reviewer/)
  await has(ui, /doctor clear/)
  expect(await ui.find({ key: 'doctor' })).toBeDefined()
  // Eject form and cleanup toggles are gone.
  expect(await ui.find({ key: 'ej-agent' })).toBeUndefined()
  expect(await ui.find({ key: 'ej-run' })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /Eject an agent/ })).toBeUndefined()
  await ui.unmount()
})

test('toggling workflow defaults persists via config_cmd.py and updates the pane', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  await ui.press({ key: 'wf-worktrees' })
  expect(calls).toContainEqual(['python3', `${CORE}/scripts/config_cmd.py`, 'set', 'worktrees', 'auto', '--scope', 'project', '--json'])
  expect((await ui.find({ key: 'wf-worktrees' }))?.text).toMatch(/worktrees: auto/)
  await has(ui, /worktrees is now auto/)

  await ui.press({ key: 'wf-keep-main' })
  expect(calls).toContainEqual(['python3', `${CORE}/scripts/config_cmd.py`, 'set', 'keep_main_clean', 'true', '--scope', 'project', '--json'])
  expect((await ui.find({ key: 'wf-keep-main' }))?.text).toMatch(/keep_main_clean: true/)
  await ui.unmount()
})

test('changing a slot runs skills_cmd set and refreshes Doctor automatically', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { warn: true })
  await has(ui, /1 warning/)
  const doctorCountBefore = calls.filter(c => c[1]?.endsWith('/doctor.py')).length

  await ui.press({ key: 'slot:ui-designer:design' })
  await ui.select({ key: 'slot-skill', value: 'acme:design-kit' })
  await ui.select({ key: 'slot-scope', value: 'project' })
  await ui.press({ key: 'slot-save' })

  expect(calls).toContainEqual(expect.arrayContaining(['python3', `${CORE}/scripts/skills_cmd.py`, 'set', 'ui-designer', 'design', 'acme:design-kit', '--scope', 'project', '--json']))
  const doctorCountAfter = calls.filter(c => c[1]?.endsWith('/doctor.py')).length
  expect(doctorCountAfter).toBe(doctorCountBefore + 1)
  await has(ui, /doctor clear/)
  expect((await ui.find({ key: 'slot:ui-designer:design' }))?.text).toMatch(/acme:design-kit · project/)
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
    const texts = (await ui.findAll({ type: 'Text' })).map(t => t.text)
    const flat = texts.join('')
    expect(flat.includes('/Users/x')).toBe(false)
    expect(flat).toContain('~/.local/share/pythons/')
    expect(flat).toContain('python3')
    await ui.unmount()
  })
}

for (const cols of [120, 48]) {
  test(`slot rows fit in ${cols} columns`, async ($, on) => {
    const calls: string[][] = []
    const ui = await open($, on, calls, {}, cols)
    for (const k of ['slot:ui-designer:design', 'slot:fullstack-developer:test-first']) {
      const text = (await ui.find({ key: k }))?.text ?? ''
      expect(text.length).toBeLessThanOrEqual(cols - 4)
    }
    await ui.unmount()
  })
}
