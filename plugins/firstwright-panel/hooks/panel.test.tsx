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

const piece = (id: string, label: string, path: string) => ({ id, label, path, removal: 'deletes it' })
const PIECES = [
  piece('agent:fullstack-developer', 'old `fullstack-developer` agent', '/Users/x/.claude/agents/fullstack-developer.md'),
  piece('agent:ui-designer', 'old `ui-designer` agent', '/Users/x/.claude/agents/ui-designer.md'),
  piece('skill:founder-research', 'personal copy of the `founder-research` skill', '/Users/x/.claude/skills/founder-research'),
  piece('cleanup-log', 'old cleanup log', '/Users/x/.claude/agentfw-cleanup.log'),
]

const check = (id: string, status: string, lines: string[], extra: object = {}) => ({ id, status, lines, ...extra })

function doctor(warn = false) {
  return {
    plugin_version: '0.2.0',
    checks: [
      check('claude_version', 'ok', ['Claude Code: 2.1.337, minimum 2.1.334: ok.']),
      check('python', 'ok', ['Python for hooks: `python3` is 3.13.14 at /Users/x/.local/share/pythons/cpython-3.13.14-macos-aarch64-none/bin/python3: ok.']),
      check('options', 'ok', ['Options (showing defaults):', '  tracker: mintask (user)', '  designer: true (default)']),
      check('slots', 'ok', ['Skill slots:', '  ui-designer design: impeccable:impeccable (default)']),
      warn
        ? check('old_setup', 'warn', ['Hand-installed setup: 4 pieces of the old setup found.', '  - old `fullstack-developer` agent: /Users/x/.claude/agents/fullstack-developer.md (migrate deletes the agent file)'], { pieces: PIECES })
        : check('old_setup', 'ok', ['Hand-installed setup: none found.'], { pieces: [] }),
      check('cleanup', 'info', ['Cleanup: off.']),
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

const EJECT_OK = {
  ok: true, dry_run: false, agent: 'fullstack-developer', new_name: 'my-dev', role: 'fullstack-developer', scope: 'project',
  writes: [{ path: '/p/.claude/agents/my-dev.md', action: 'create' }, { path: '/p/.firstwright/roles.json', action: 'create' }], errors: [],
}
const EJECT_REFUSED = {
  ok: false, dry_run: false, agent: 'fullstack-developer', new_name: 'my-dev', role: 'fullstack-developer', scope: 'project',
  writes: [], errors: ['/p/.claude/agents/my-dev.md already exists; choose another name'],
}

type Opts = { env?: Record<string, string>; plugins?: unknown[]; warn?: boolean; eject?: object }

/** Fakes the engine and the core scripts; records each script call as [script, ...args]. */
function engine(on: any, calls: string[][], o: Opts = {}) {
  let slots = slotList()
  on('command.register', () => ({ value: { command: 'firstwright' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.focus', () => ({}))
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('env.get', (_: unknown, e: any) => ({ value: o.env?.[e.name] }))
  on('process.run', (_: unknown, e: any) => {
    const argv = e.argv as string[]
    const reply = (v: unknown, exitCode = 0) => ({ value: { exitCode, stdout: JSON.stringify(v), stderr: '' } })
    if (argv[2]?.includes('plugin list')) {
      calls.push(['plugin-list'])
      return reply(o.plugins ?? [{ id: 'firstwright@firstwright', enabled: true, installPath: CORE }])
    }
    const [path, ...args] = argv.slice(4)
    const name = String(path).split('/').pop() ?? ''
    calls.push([path ?? '', ...args])
    if (name === 'doctor.py') return reply(doctor(o.warn))
    if (name === 'skills_cmd.py' && args[0] === 'list') return reply(slots)
    if (name === 'skills_cmd.py' && args[0] === 'set') {
      slots = slotList(args[3], args[5])
      return reply({ ok: true, action: 'set', changed: true, effective: { skill: args[3], describe: args[5] } })
    }
    if (name === 'eject.py') {
      const res = o.eject ?? EJECT_OK
      return reply({ ...res, dry_run: args.includes('--dry-run') }, (res as { ok: boolean }).ok ? 0 : 1)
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

test('finds the core through claude plugin list and shows every section', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  expect(calls[0]).toEqual(['plugin-list'])
  expect(calls).toContainEqual(expect.arrayContaining([`${CORE}/scripts/doctor.py`, '--json']))
  expect(calls).toContainEqual(expect.arrayContaining([`${CORE}/scripts/skills_cmd.py`, 'list', '--json']))

  await has(ui, /Options/)
  await has(ui, /\/config/)
  await has(ui, /tracker: mintask \(user\)/)
  expect((await ui.find({ key: 'slot:ui-designer:design' }))?.text).toMatch(/design\s+impeccable:impeccable · default/)
  await has(ui, /^ui-designer$/)
  expect(await ui.find({ key: 'slot:fullstack-developer:test-first' })).toBeDefined()
  await has(ui, /No slots: surgeon-reviewer/)
  await has(ui, /Hand-installed setup: none found/)
  await has(ui, /doctor clear/)
  for (const k of ['ej-agent', 'ej-scope', 'ej-name', 'ej-preview', 'ej-run', 'doctor']) expect(await ui.find({ key: k })).toBeDefined()
  await ui.unmount()
})

test('the environment override skips plugin list', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { env: { FIRSTWRIGHT_CORE_DIR: '/dev/fw/' }, plugins: [] })
  expect(calls.some(c => c[0] === 'plugin-list')).toBe(false)
  expect(calls).toContainEqual(expect.arrayContaining(['/dev/fw/scripts/doctor.py']))
  await ui.unmount()
})

test('a --plugin-dir core (firstwright@inline) is found too', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { plugins: [{ id: 'other@x', installPath: '/o' }, { id: 'firstwright@inline', enabled: true, installPath: '/wt/plugins/firstwright' }] })
  expect(calls).toContainEqual(expect.arrayContaining(['/wt/plugins/firstwright/scripts/doctor.py']))
  await ui.unmount()
})

test('core not found says how to install it and runs no script', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { plugins: [{ id: 'firstwright@firstwright', enabled: false, installPath: CORE }] })
  await has(ui, /not installed or is turned off/)
  await has(ui, /\/plugin install firstwright@firstwright/)
  expect(calls).toEqual([['plugin-list']])
  expect(await ui.find({ key: 'retry' })).toBeDefined()
  await ui.unmount()
})

test('doctor warn state summarises the hand-installed pieces by kind, with a toggle for the list', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { warn: true })
  await has(ui, /1 warning/)
  await has(ui, /Hand-installed setup: 4 pieces/)
  await has(ui, /^2 old agents, 1 skill copy, 1 cleanup piece\.$/)
  // Collapsed: neither doctor's long per-piece lines nor the piece rows show.
  expect(await ui.find({ type: 'Text', text: /migrate deletes/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /^- old `ui-designer` agent/ })).toBeUndefined()
  expect((await ui.find({ key: 'old-pieces' }))?.text).toMatch(/Show all 4/)

  await ui.press({ key: 'old-pieces' })
  // Wide enough for every path: paths whole, in one column after the labels.
  const rows = (await ui.findAll({ type: 'Text', text: /^- / })).map(r => r.text)
  const w = '- personal copy of the `founder-research` skill'.length
  expect(rows).toContain('- old `ui-designer` agent'.padEnd(w) + '  ~/.claude/agents/ui-designer.md')
  expect(rows).toContain('- old cleanup log'.padEnd(w) + '  ~/.claude/agentfw-cleanup.log')
  expect(new Set(rows.map(r => r.indexOf('~/'))).size).toBe(1)
  expect((await ui.find({ key: 'old-pieces' }))?.text).toMatch(/Hide/)

  await ui.press({ key: 'old-pieces' })
  expect(await ui.find({ type: 'Text', text: /^- old `ui-designer` agent/ })).toBeUndefined()
  await ui.unmount()
})

test('piece rows fit a 48-column dock and long labels wrap, never cut', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { warn: true }, 48)
  await ui.press({ key: 'old-pieces' })
  const rows = await ui.findAll({ type: 'Text', text: /^- / })
  expect(rows).toHaveLength(4)
  for (const r of rows) expect(r.text.length).toBeLessThanOrEqual(48 - 5)
  // The long skill label wraps onto an indented line instead of being cut.
  expect(rows.some(r => r.text.includes('…'))).toBe(false)
  const label = rows.find(r => r.text.includes('founder-research'))
  expect(label?.text).toMatch(/^- personal copy of the `founder-research`$/)
  expect(await ui.find({ type: 'Text', text: /^  skill$/ })).toBeDefined()
  // Too narrow for every path whole: labels alone, never a cut path.
  expect(rows.some(r => r.text.includes('~/'))).toBe(false)
  await ui.unmount()
})

for (const home of ['/Users/x', '']) {
  test(`paths show home as ~ and wrap at a slash, never mid-word (HOME ${home || 'unset'})`, async ($, on) => {
    const calls: string[][] = []
    const ui = await open($, on, calls, { env: home ? { HOME: home } : {} }, 48)
    const texts = (await ui.findAll({ type: 'Text' })).map(t => t.text)
    expect(texts.some(t => t.includes('/Users/x'))).toBe(false)
    // The Python path is split after a slash, each piece whole.
    const python = texts.findIndex(t => t.startsWith('Python for hooks'))
    const pyLines = texts.slice(python, python + 4).join('\n')
    expect(pyLines).toContain('~/.local/share/pythons/')
    expect(pyLines).toMatch(/cpython-3\.13\.14-macos-aarch64-none\/\n?bin\/\n?python3: ok\./)
    for (const t of texts.slice(python, python + 4)) expect(t.length).toBeLessThanOrEqual(48 - 5)
    await ui.unmount()
  })
}

test('a path segment wider than the pane is cut in the middle', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { eject: { ...EJECT_OK, writes: [{ path: `/p/.claude/agents/${'a'.repeat(80)}.md`, action: 'create' }] } }, 48)
  await ui.input({ key: 'ej-name', text: 'my-dev' })
  await ui.press({ key: 'ej-run' })
  const cut = await ui.find({ type: 'Text', text: /^a+…a+\.md$/ })
  expect(cut).toBeDefined()
  expect(cut!.text.length).toBeLessThanOrEqual(48 - 5)
  await ui.unmount()
})

test('eject form labels line up in one column with no space before the colon', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  const labels = await ui.findAll({ type: 'Text', text: /^(Agent|Into|New name):/ })
  expect(labels.map(l => l.text)).toEqual(['Agent:    ', 'Into:     ', 'New name: '])
  for (const k of ['ej-agent', 'ej-scope', 'ej-name']) expect((await ui.find({ key: k }))?.props.label).toBeUndefined()
  await ui.unmount()
})

test('changing a slot runs skills_cmd set at the chosen level and redraws it', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  await ui.press({ key: 'slot:ui-designer:design' })
  await ui.select({ key: 'slot-skill', value: 'acme:design-kit' })
  await ui.select({ key: 'slot-scope', value: 'project' })
  await ui.press({ key: 'slot-save' })
  expect(calls).toContainEqual(expect.arrayContaining([`${CORE}/scripts/skills_cmd.py`, 'set', 'ui-designer', 'design', 'acme:design-kit', '--scope', 'project', '--json']))
  await has(ui, /ui-designer design is now acme:design-kit \(project\)/)
  expect((await ui.find({ key: 'slot:ui-designer:design' }))?.text).toMatch(/acme:design-kit · project/)
  expect(await ui.find({ key: 'slot-save' })).toBeUndefined()
  await ui.unmount()
})

test('eject runs eject.py with the form values and lists the writes', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls)
  await ui.input({ key: 'ej-name', text: 'my-dev' })
  await ui.press({ key: 'ej-preview' })
  expect(calls).toContainEqual([`${CORE}/scripts/eject.py`, 'fullstack-developer', 'my-dev', '--json', '--dry-run'])
  await has(ui, /would create ~\/?.*my-dev\.md|would create \/p\/\.claude\/agents\/my-dev\.md/)
  await ui.press({ key: 'ej-run' })
  expect(calls).toContainEqual([`${CORE}/scripts/eject.py`, 'fullstack-developer', 'my-dev', '--json'])
  await has(ui, /Ejected fullstack-developer as my-dev \(project\)/)
  await ui.unmount()
})

test('eject refusal shows the reason', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { eject: EJECT_REFUSED })
  await ui.input({ key: 'ej-name', text: 'my-dev' })
  await ui.press({ key: 'ej-run' })
  await has(ui, /Eject refused: .*already exists/)
  await has(ui, /✖ \/p\/\.claude\/agents\/my-dev\.md already exists/)
  await ui.unmount()
})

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
