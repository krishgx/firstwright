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

const check = (id: string, status: string, lines: string[], extra: object = {}) => ({ id, status, lines, ...extra })

function doctor(warn = false) {
  return {
    plugin_version: '0.2.0',
    checks: [
      check('claude_version', 'ok', ['Claude Code: 2.1.337, minimum 2.1.334: ok.']),
      check('options', 'ok', ['Options (showing defaults):', '  tracker: mintask (user)', '  designer: true (default)']),
      check('slots', 'ok', ['Skill slots:', '  ui-designer design: impeccable:impeccable (default)']),
      warn
        ? check('old_setup', 'warn', ['Hand-installed setup: WARNING: 2 pieces found.', '  agent ~/.claude/agents/fullstack-developer.md', '  hook guard.py in settings.json'])
        : check('old_setup', 'ok', ['Hand-installed setup: none found.']),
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

test('doctor warn state shows the warning and the hand-installed pieces', async ($, on) => {
  const calls: string[][] = []
  const ui = await open($, on, calls, { warn: true })
  await has(ui, /1 warning/)
  await has(ui, /Hand-installed setup: WARNING: 2 pieces found/)
  await has(ui, /hook guard\.py in settings\.json/)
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
