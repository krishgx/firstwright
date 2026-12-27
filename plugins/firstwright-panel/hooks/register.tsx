import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Core, Doctor, DoctorCheck, Editor, Fleet, FleetLine, ModelOffer, Said, Scope, Setting, Settings, Slots } from '../types'

// /firstwright: one pane over the firstwright core plugin's scripts.
// Every value shown and every action comes from a core script run directly via python3
// (fleet.py, settings.py, skills_cmd.py, doctor.py); this module only draws and forwards.

const PANE = 'firstwright'
/** Points the pane at a core plugin folder; skips `claude plugin list` (tests, --plugin-dir). */
const CORE_ENV = 'FIRSTWRIGHT_CORE_DIR'
const CORE_ID = 'firstwright@firstwright'
const TOO_OLD = 'Update the firstwright plugin to 0.8.0 or newer.'

// What a line of fleet.conf can say (fleet.py checks it again and refuses anything else).
const TOOLS = ['claude', 'codex', 'antigravity']
const MODELS = ['opus', 'sonnet', 'haiku', 'fable', 'session', 'default']
const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max', 'default']
/** Settings that count only in the user's own file; settings.py refuses them in a project. */
const USER_ONLY = new Set(['safety.guard'])

const NO_CORE: Core = {
  root: null, problem: '', doctor: null, slots: null, fleet: null, fleetProblem: '', settings: null, settingsProblem: '',
}

const core = atom({ plugin: 'firstwright-panel', key: 'core' } as const, NO_CORE)
const said = atom({ plugin: 'firstwright-panel', key: 'said' } as const, { text: '', at: '' } as Said)
const busy = atom({ plugin: 'firstwright-panel', key: 'busy' } as const, false)
const editor = atom({ plugin: 'firstwright-panel', key: 'editor' } as const, null as Editor)

// Form controls own their arrow keys; every other key is a row the arrows walk.
const FORM = new Set(['slot-skill', 'slot-scope', 'fleet-pick', 'fleet-tool', 'fleet-model', 'fleet-effort', 'set-value', 'set-scope'])
let order: string[] = []
let focused = ''
// The person's home folder, shown as `~`; read when the pane opens.
let home = ''
// What is typed in the open text field. Not in the editor's state: a redraw per key could overtake the typing.
let typed = ''
// Counts reloads, so that a slow one never puts older values back.
let reloads = 0

type $T = EngineInterface
type El = JSX.Element
type Drawn = El | null | Drawn[]
type Run = { exitCode: number; stdout: string; stderr: string }
type Tone = 'success' | 'warning' | 'error'

// ------------------------------------------------------------------ core bridge

async function sh($: $T, argv: string[], timeoutMs = 120_000): Promise<Run> {
  try {
    return await $.process.run(argv, { timeoutMs })
  } catch (err) {
    return { exitCode: -1, stdout: '', stderr: String(err) }
  }
}

function parse<T>(r: Run): T | null {
  try {
    const v = JSON.parse(r.stdout) as T
    return v && typeof v === 'object' ? v : null
  } catch {
    return null
  }
}

async function findCore($: $T): Promise<{ root: string | null; problem: string }> {
  const override = (await $.env.get('FIRSTWRIGHT_CORE_DIR').catch(() => undefined))?.trim()
  if (override) return { root: override.replace(/\/+$/, ''), problem: '' }
  const r = await sh($, ['claude', 'plugin', 'list', '--json'], 60_000)
  const list = parse<unknown[]>(r)
  const usable = (p: any) => p && typeof p.installPath === 'string' && p.enabled !== false
  const plugins = Array.isArray(list) ? (list as any[]) : []
  const hit =
    plugins.find(p => p?.id === CORE_ID && usable(p)) ??
    plugins.find(p => typeof p?.id === 'string' && p.id.startsWith('firstwright@') && usable(p))
  if (hit) return { root: hit.installPath as string, problem: '' }
  return {
    root: null,
    problem: Array.isArray(list)
      ? `The firstwright core plugin is not installed or is turned off. Install it with /plugin install ${CORE_ID}, then reopen /firstwright.`
      : `Could not list plugins (${(r.stderr || r.stdout).trim().slice(0, 120) || `exit ${r.exitCode}`}).`,
  }
}

async function sessionArgs($: $T): Promise<string[]> {
  try {
    const id = await $.session.id()
    return typeof id === 'string' && /^[A-Za-z0-9_-]+$/.test(id) ? ['--session', id] : []
  } catch {
    return []
  }
}

/** Runs one core script directly with python3; user text travels as argv, never as shell. */
function script($: $T, root: string, name: string, args: string[]) {
  return sh($, ['python3', `${root}/scripts/${name}`, ...args])
}

const firstError = (r: Run) =>
  (r.stderr || r.stdout).trim().split('\n').filter(Boolean).pop()?.slice(0, 160) ?? `exit ${r.exitCode}`

async function loadSlots($: $T, root: string) {
  const r = await script($, root, 'skills_cmd.py', ['list', '--json', ...(await sessionArgs($))])
  const slots = parse<Slots>(r)
  return slots?.ok ? { slots, problem: '' } : { slots: null, problem: `Skill slots: ${firstError(r)}` }
}

async function loadDoctor($: $T, root: string) {
  const r = await script($, root, 'doctor.py', ['--json', ...(await sessionArgs($))])
  const doctor = parse<Doctor>(r)
  return doctor && Array.isArray(doctor.checks) ? { doctor, problem: '' } : { doctor: null, problem: `Doctor: ${firstError(r)}` }
}

/** What fleet.py or settings.py shows. A core from before 0.8.0 does not have them. */
async function loadConf<T extends { ok: boolean }>($: $T, root: string, name: string) {
  const r = await script($, root, name, ['show', '--json'])
  const data = parse<T>(r)
  if (data?.ok) return { data, problem: '' }
  return { data: null, problem: /can't open file|No such file/.test(r.stderr) ? TOO_OLD : firstError(r) }
}

async function refresh($: $T) {
  const found = await findCore($)
  const root = found.root
  if (!root) {
    await update($, core, () => ({ ...NO_CORE, problem: found.problem }))
    return
  }
  const turn = ++reloads
  const [d, s, f, c] = await Promise.all([
    loadDoctor($, root), loadSlots($, root), loadConf<Fleet>($, root, 'fleet.py'), loadConf<Settings>($, root, 'settings.py'),
  ])
  if (turn !== reloads) return
  await update($, core, () => ({
    root,
    problem: [d.problem, s.problem].filter(Boolean).join(' '),
    doctor: d.doctor,
    slots: s.slots,
    fleet: f.data,
    fleetProblem: f.problem,
    settings: c.data,
    settingsProblem: c.problem,
  }))
}

/** After a save: the slots, the doctor and the settings can all depend on what was saved. */
async function reload($: $T, root: string) {
  const turn = ++reloads
  const [d, s, c] = await Promise.all([loadDoctor($, root), loadSlots($, root), loadConf<Settings>($, root, 'settings.py')])
  if (turn !== reloads) return
  await update($, core, prev => ({
    ...prev,
    slots: s.slots ?? prev.slots,
    doctor: d.doctor ?? prev.doctor,
    settings: c.data ?? prev.settings,
    problem: [d.problem, s.problem].filter(Boolean).join(' '),
  }))
}

/** One action at a time; the message under the row `at` (or the one that `run` names) reports how it went. */
async function act($: $T, at: string, run: () => Promise<string | Said>) {
  if (await read($, busy)) return
  await update($, busy, () => true)
  await update($, said, () => ({ text: '', at }))
  try {
    const out = await run()
    await update($, said, () => (typeof out === 'string' ? { text: out, at } : out))
  } catch (err) {
    await update($, said, () => ({ text: `✖ ${String(err).slice(0, 160)}`, at }))
  } finally {
    await update($, busy, () => false)
  }
}

async function openEditor($: $T, open: Editor, key: string) {
  await update($, said, () => ({ text: '', at: '' }))
  await update($, editor, () => open)
  await focus($, key)
}

async function closeEditor($: $T, key: string) {
  await update($, editor, () => null)
  await focus($, key)
}

/** Saves through fleet.py or settings.py, whose reply holds everything as it is now. Gives the refusal, if any. */
async function save($: $T, root: string, name: 'fleet.py' | 'settings.py', args: string[]) {
  const r = await script($, root, name, args)
  const res = parse<{ ok: boolean; errors?: string[] }>(r)
  if (!res?.ok) return { reply: null, refusal: `✖ ${res?.errors?.join(' ') || firstError(r)}` }
  reloads++ // a reload that is still running may hold the values from before
  await update($, core, c => (name === 'fleet.py' ? { ...c, fleet: res as unknown as Fleet } : { ...c, settings: res as unknown as Settings }))
  return { reply: res as unknown, refusal: '' }
}

async function usePreset($: $T, preset: string) {
  const root = (await read($, core)).root
  if (!root) return
  await act($, 'fleet:preset', async () => {
    const { reply, refusal } = await save($, root, 'fleet.py', ['use', preset, '--json'])
    if (!reply) return refusal
    const now = reply as Fleet
    await closeEditor($, 'fleet:preset')
    void reload($, root)
    const where = now.use ? `, saved in ${now.files[now.use.scope]}` : ''
    return now.preset ? `✔ The preset is now ${now.preset}${where}` : `✔ No preset is in use now${where}`
  })
}

/** Opens the editor of a helper on `tool`, or moves the open one to it; another tool is then asked for its models. */
async function editHelper($: $T, helper: string, line: FleetLine | undefined, tool: string, moved = false) {
  const set = lineParts(line)
  const own = set.tool === tool ? set : { model: '', effort: '' }
  const known = (value: string, all: string[]) => (all.includes(value) ? value : 'default')
  // Another tool needs a model name; without one the first of its list is taken.
  const named = own.model.toLowerCase() === 'default' ? '' : own.model
  const open: Editor = {
    kind: 'helper', helper, tool, offered: null, problem: '',
    model: tool === 'claude' ? known(own.model.toLowerCase(), MODELS) : named, effort: tool === 'claude' ? known(own.effort, EFFORTS) : own.effort || 'default',
  }
  if (!moved) await openEditor($, open, 'fleet-tool')
  else {
    await update($, editor, () => open)
    if (tool === 'claude') await focus($, 'fleet-model')
  }
  const root = (await read($, core)).root
  if (tool === 'claude' || !root) return
  const r = await script($, root, 'fleet.py', ['models', tool, '--json'])
  const res = parse<{ ok: boolean; models?: ModelOffer[]; errors?: string[] }>(r)
  const offered = res?.ok && res.models?.length ? res.models : null
  const old = /invalid choice: '?models/.test(r.stderr)
  const problem = offered ? '' : old ? 'Update the firstwright plugin to use this tool.' : res?.errors?.join(' ') || firstError(r)
  let mine = false // the person may have moved on while the tool was asked
  await update($, editor, x => {
    mine = x?.kind === 'helper' && x.helper === helper && x.tool === tool && !x.offered
    return mine && x?.kind === 'helper' ? { ...x, offered, problem, model: x.model || offered?.[0]?.model || '' } : x
  })
  if (mine && moved && offered && focused === 'fleet-tool') await focus($, 'fleet-model')
}

async function saveHelper($: $T) {
  const [c, e] = await Promise.all([read($, core), read($, editor)])
  const root = c.root
  if (!root || e?.kind !== 'helper') return
  const at = `fleet:helper:${e.helper}`
  const value = [e.tool, e.model, ...(e.tool === 'antigravity' ? [] : [e.effort])].join(', ')
  await act($, at, async () => {
    const { reply, refusal } = await save($, root, 'fleet.py', ['set', e.helper, value, '--json'])
    if (!reply) return refusal
    const now = reply as Fleet
    await closeEditor($, at)
    void reload($, root)
    const helper = now.helpers[e.helper]
    const line = now.presets[now.preset ?? '']?.[e.helper]
    const runs = e.tool === 'claude' ? `now runs on ${helper?.model}, ${helper?.effort}` : `is now set to ${value}`
    const next = e.tool === 'claude' ? '' : '. Start a new session, so that the main session knows how to reach it'
    const notes = (now.unchecked ?? []).map(note => `\n▲ ${note}`).join('')
    return `✔ ${e.helper} ${runs}${line ? `, saved in ${now.files[line.scope]}` : ''}${next}${notes}`
  })
}

/** Saves the open setting; an empty value takes it out of the file of that level. */
async function saveSetting($: $T, value: string) {
  const [c, e] = await Promise.all([read($, core), read($, editor)])
  const root = c.root
  if (!root || e?.kind !== 'setting') return
  const at = `set:${e.name}`
  await act($, at, async () => {
    // `--` lets a value start with a dash.
    const { reply, refusal } = await save($, root, 'settings.py', ['set', '--scope', e.scope, '--json', '--', e.name, value])
    if (!reply) return refusal
    const now = reply as Settings
    await closeEditor($, at)
    void reload($, root)
    const row = now.settings.find(s => nameOf(s) === e.name)
    const file = now.files[e.scope]
    if (!row) return `✔ Saved in ${file}`
    if (!value) return `✔ Cleared ${row.key} in ${file}; it is now ${shown(row)} (${placeOf(row)})`
    if (row.line && levelOf(row) === e.scope) return `✔ ${row.key} is now ${shown(row)}, saved in ${file}`
    return `✔ Saved ${row.key} in ${file}, but ${placeOf(row)} still counts: ${shown(row)}`
  })
}

/** Runs `init` of fleet.py or settings.py and shows what it printed. */
async function writeFile($: $T, at: string, name: 'fleet.py' | 'settings.py', next: string) {
  const root = (await read($, core)).root
  if (!root) return
  await act($, at, async () => {
    const r = await script($, root, name, ['init'])
    const text = (r.stdout + r.stderr).trim()
    if (r.exitCode !== 0) return `✖ ${text || `exit ${r.exitCode}`}`
    await refresh($)
    await focus($, next)
    return { text: `✔ ${text}`, at: next } // the button may be gone, so the message goes where the focus is
  })
}

async function changeSlot($: $T, how: 'set' | 'reset') {
  const e = await read($, editor)
  const root = (await read($, core)).root
  if (e?.kind !== 'slot' || !root) return
  const at = `slot:${e.role}:${e.slot}`
  await act($, at, async () => {
    const args = how === 'set' ? ['set', e.role, e.slot, e.skill] : ['reset', e.role, e.slot]
    const r = await script($, root, 'skills_cmd.py', [...args, '--scope', e.scope, '--json', ...(await sessionArgs($))])
    const res = parse<{ ok: boolean; errors?: string[]; changed?: boolean; left_out?: string[]; effective?: { skill: string; describe: string } }>(r)
    if (!res?.ok) return `✖ ${res?.errors?.[0] ?? firstError(r)}`
    await reload($, root)
    await closeEditor($, at)
    const now = res.effective ? `${e.role} ${e.slot} is now ${res.effective.skill} (${res.effective.describe})` : 'saved'
    if (how === 'reset' && !res.changed) return `✔ No ${e.scope} choice to reset; ${now}`
    const left = res.left_out?.length ? `. Your own extra skills (${res.left_out.join(', ')}) do not count for it in this project` : ''
    return `✔ ${now}${left}`
  })
}

async function focus($: $T, key: string) {
  focused = key
  await $.ui.focus({ requestId: PANE, key }).catch(() => undefined)
}

/** The rows exist only once drawn, so the first draw after opening gives the first row focus. */
function focusFirst($: $T) {
  if (focused || !order[0]) return
  const first = order[0]
  focused = first
  setTimeout(() => void focus($, first), 0)
}

async function openPane($: $T) {
  focused = ''
  home = ((await $.env.get('HOME').catch(() => undefined)) ?? '').trim().replace(/\/+$/, '')
  await update($, said, () => ({ text: '', at: '' }))
  await update($, editor, () => null)
  await refresh($)
  const opened = await $.ui.open({ id: PANE, title: 'firstwright', focus: true, closeOnEscape: true, holdToasts: true, rows: 30 })
  if (opened.isPlaced && order[0]) await focus($, order[0])
  return opened
}

// ------------------------------------------------------------------ the scripts' values as text

/** A line of fleet.conf in its parts; the tool is '' when the line names one that is not offered. */
function lineParts(line?: FleetLine) {
  const [tool = '', model = '', effort = ''] = (line?.value ?? 'claude').split(',').map(part => part.trim())
  return { tool: TOOLS.find(t => t === tool.toLowerCase()) ?? '', model, effort: effort.toLowerCase() }
}

/** What a helper on another tool is set to; null for Claude, also when the line names no model. */
function elsewhere(line?: FleetLine): { tool: string; rest: string } | null {
  const { tool, model, effort } = lineParts(line)
  if (!tool || tool === 'claude' || !model || model.toLowerCase() === 'default') return null
  return { tool, rest: tool === 'codex' && effort && effort !== 'default' ? `${model}  ${effort}` : model }
}

const nameOf = (s: Setting) => `${s.section}.${s.key}`

/** A setting's value in the words of its file ('' when it is not set). */
function written(s: Setting): string {
  if (typeof s.value === 'boolean') return s.choices[s.value ? 0 : 1] ?? String(s.value)
  return typeof s.value === 'object' ? s.value.skill : String(s.value)
}
const shown = (s: Setting) => written(s) || 'not set'

const levelOf = (s: Setting): Scope => (s.source.startsWith('.firstwright/') ? 'project' : 'user')

/** Where a value comes from, in full. */
const placeOf = (s: Setting) => s.source + (s.line ? `, line ${s.line}` : '')

/** The same, short enough for a row. */
function placeInRow(s: Setting): string {
  if (!written(s)) return ''
  if (s.line) return `${levelOf(s)}, line ${s.line}`
  return s.source.includes('/') ? `${levelOf(s)}, ${s.source.split('/').pop()}` : s.source
}

// ------------------------------------------------------------------ drawing helpers

const clip = (s: string, n: number) => (n <= 1 ? '' : s.length > n ? s.slice(0, n - 1) + '…' : s)
const HOME_END = '(?=/|$|[\\s):,;`\'"])'
const reEscape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
/** Every home-folder path in `s`, shown from `~`. */
const tilde = (s: string) =>
  s.replace(new RegExp(home && home !== '/' ? reEscape(home) + HOME_END : '/(?:Users|home)/[^/\\s]+' + HOME_END, 'g'), '~')

function midClip(s: string, n: number): string {
  if (s.length <= n) return s
  if (n <= 1) return n === 1 ? '…' : ''
  const head = Math.ceil((n - 1) / 2)
  return s.slice(0, head) + '…' + s.slice(s.length - (n - 1 - head))
}

function wrapText(text: string, width: number): string[] {
  const w = Math.max(8, width)
  const out: string[] = []
  let line = ''
  const put = (piece: string, sep: string) => {
    if (line && line.length + sep.length + piece.length <= w) line += sep + piece
    else {
      if (line) out.push(line)
      line = midClip(piece, w)
    }
  }
  for (const word of tilde(text).split(' ')) {
    if (!word) continue
    if (word.length <= w) put(word, ' ')
    else (word.match(/[^/]*\/|[^/]+$/g) ?? [word]).forEach((seg, i) => put(seg, i ? '' : ' '))
  }
  if (line) out.push(line)
  return out.length ? out : ['']
}

const GLYPH: Record<DoctorCheck['status'], string> = { ok: '✔', warn: '▲', info: '·' }
const TONE: Record<DoctorCheck['status'], 'success' | 'warning' | undefined> = { ok: 'success', warn: 'warning', info: undefined }
const OWN_SECTION = new Set(['options'])
const plural = (n: number) => `${n} warning${n === 1 ? '' : 's'}`

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'firstwright',
      description: 'firstwright panel: fleet presets, settings, skill slots, and doctor',
      immediate: true,
    })
    return next(e)
  })

  on('command.run', { command: 'firstwright' }, async $ => {
    const opened = await openPane($)
    return opened.isPlaced ? {} : { text: `The firstwright pane is waiting: ${opened.reason ?? 'not placed yet'}` }
  })

  // Turn single-row arrow presses into next/previous row outside form fields.
  on('ui.scroll', { requestId: PANE }, async ($, e, next) => {
    if (e.origin.kind !== 'person' || e.pointer || Math.abs(e.by) !== 1 || order.length === 0) return next(e)
    if (FORM.has(focused)) return next(e)
    const cur = order.indexOf(focused)
    const to = order[cur < 0 ? 0 : (cur + (e.by > 0 ? 1 : order.length - 1)) % order.length]
    if (!to) return next(e)
    await focus($, to)
    void $.ui.scroll({ to: { key: to }, in: PANE, block: 'nearest' }).catch(() => undefined)
    return {}
  }).catch((_, e, next) => next(e))

  on('ui.focus', { requestId: PANE }, async ($, e, next) => {
    const moved = await next(e)
    if (e.element) focused = e.element
    return moved
  }).catch((_, e, next) => next(e))

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const ui = $.ui.resolve(e)
    if (!('Select' in ui)) {
      const { Text: T } = ui
      return <T>/firstwright needs the terminal. Elsewhere, run /firstwright:doctor and /firstwright:skills.</T>
    }
    const { Box, Text, Button, Select, Input } = ui
    const [c, m, isBusy, ed] = await Promise.all([read($, core), read($, said), read($, busy), read($, editor)])
    const cols = Math.max(30, ((e.props as { bodyColumns?: number }).bodyColumns ?? 100) - 1)
    const wide = cols >= 90
    const narrow = cols < 60
    const rowW = cols - 6
    const keys: string[] = []
    const guard = (run: () => unknown) => () =>
      void Promise.resolve(run()).catch(err => update($, said, () => ({ text: `✖ ${String(err).slice(0, 160)}`, at: '' })))
    const heading = (title: string, note?: string) => (
      <Text wrap="wrap">
        <Text bold>{title}</Text>
        {note ? <Text dimColor>{'  ' + note}</Text> : ''}
      </Text>
    )
    const button = (key: string, label: string, run: () => unknown, opts: { primary?: boolean } = {}) => {
      keys.push(key)
      return <Button key={key} label={label} variant={opts.primary ? 'primary' : undefined} onPress={guard(run)} />
    }
    const para = (key: string, text: string, width: number, o: { dim?: boolean; color?: Tone } = {}) =>
      wrapText(text, width).map((l, i) => (
        <Text key={`${key}:${i}`} dimColor={o.dim} color={o.color} wrap="truncate">{l}</Text>
      ))
    const field = (key: string, label: string, control: El) => (
      <Box key={`field:${key}`} flexDirection="row">
        <Text key={`label:${key}`}>{(label + ':').padEnd(8)}</Text>
        <Box flexGrow={1} flexShrink={1}>{control}</Box>
      </Box>
    )
    /** The scripts' own sentences about mistakes: whole, each with its file and line. */
    const problems = (key: string, texts: string[]) =>
      texts.map((text, i) => (
        <Box key={`${key}:problem:${i}`} flexDirection="row" paddingLeft={2}>
          <Text color="warning">{'▲ '}</Text>
          <Box flexShrink={1}><Text color="warning" wrap="wrap">{tilde(text)}</Text></Box>
        </Box>
      ))
    /** A row that opens its editor on Enter; `note` is its dimmed end, on a line below when it does not fit. */
    const row = (key: string, text: string, note: string, open: () => unknown, dim = false) => {
      keys.push(key)
      const fits = !note || text.length + 2 + note.length <= rowW
      return [
        <Button key={key} plain dimColor={dim} onPress={guard(open)}>
          {clip(text, rowW)}
          {note && fits ? <Text dimColor>{'  ' + note}</Text> : ''}
        </Button>,
        fits ? null : <Text key={`${key}:note`} dimColor wrap="truncate">{'    ' + clip(note, rowW - 4)}</Text>,
      ]
    }
    const editorBox = (key: string, fields: (El | null)[], buttons: El[], notes: string[]) => (
      <Box key={`${key}:edit`} flexDirection="column" paddingLeft={4} marginBottom={1}>
        <Box flexDirection={wide ? 'row' : 'column'} gap={wide ? 3 : 0}>{fields}</Box>
        <Box flexDirection={narrow ? 'column' : 'row'} gap={narrow ? 0 : 2}>{buttons}</Box>
        {notes.map((note, i) => para(`${key}:about:${i}`, note, cols - 6, { dim: true }))}
      </Box>
    )
    const levels = [
      { value: 'user', label: narrow ? 'user (all projects)' : 'user (all your projects)' },
      { value: 'project', label: narrow ? 'project (wins)' : 'project (this one; wins)' },
    ]

    // The message stands under the row that it is about, so it is in view; without such a row it ends the pane.
    let placed = false
    const message = (width: number) =>
      m.text.split('\n').flatMap((line, i) =>
        para(`status:${i}`, line, width, { color: line.startsWith('▲') ? 'warning' : m.text.startsWith('✔') ? 'success' : m.text.startsWith('✖') ? 'error' : undefined }))
    const outcome = (key: string) => {
      if (!m.text || m.at !== key) return null
      placed = true
      return <Box key="outcome" flexDirection="column" paddingLeft={2}>{message(cols - 4)}</Box>
    }
    const footer = () => (
      <Box flexDirection="column" marginTop={1}>
        {m.text && !placed ? message(cols) : isBusy ? <Text>… working</Text> : null}
        <Text dimColor wrap="truncate">{clip('↑↓ move · ⏎ select · tab next field · esc close', cols)}</Text>
      </Box>
    )

    if (!c.root) {
      const retry = button('retry', 'Look again', () => act($, 'retry', async () => (await refresh($), '')))
      order = keys
      focusFirst($)
      return (
        <Box flexDirection="column" width={cols}>
          {heading('firstwright', 'core not found')}
          <Text color="warning" wrap="wrap">{c.problem || 'Looking for the firstwright core plugin…'}</Text>
          <Text dimColor wrap="wrap">{`Developing from a checkout? Set ${CORE_ENV} to the core plugin folder.`}</Text>
          <Box marginTop={1}>{retry}</Box>
          {footer()}
        </Box>
      )
    }

    const checks = c.doctor?.checks ?? []
    const warns = checks.filter(k => k.status === 'warn').length

    // ---- fleet: the active preset and what each helper runs on (fleet.py)
    const fleetRows: Drawn[] = []
    const f = c.fleet
    if (f) {
      const presets = Object.keys(f.presets)
      const active = f.preset
      const presetText = `  ${'preset'.padEnd(11)}${active ?? 'none, built-in models'}`
      if (presets.length) {
        fleetRows.push(row('fleet:preset', presetText, '', () => openEditor($, { kind: 'preset' }, 'fleet-pick')))
        if (ed?.kind === 'preset') {
          fleetRows.push(editorBox('fleet:preset',
            [field('fleet-pick', 'Preset',
              <Select key="fleet-pick" value={active ?? 'default'}
                options={[...presets, 'default'].map(v => ({ value: v, label: v === 'default' ? 'none, built-in models' : clip(v, cols - 20) }))}
                onSelect={v => guard(() => usePreset($, v))()} />)],
            [button('fleet-cancel', 'Cancel', () => closeEditor($, 'fleet:preset'))], []))
        }
      } else {
        fleetRows.push(<Text key="fleet:none" wrap="truncate">{presetText}</Text>)
      }
      fleetRows.push(outcome('fleet:preset'))
      for (const [helper, runs] of Object.entries(f.helpers)) {
        const key = `fleet:helper:${helper}`
        const text = `  ${helper.padEnd(11)}${runs.model.padEnd(9)}${runs.effort.padEnd(6)}`
        if (!active) {
          fleetRows.push(<Text key={key} wrap="truncate">{clip(text, rowW)}</Text>)
          continue
        }
        const line = f.presets[active]?.[helper]
        const there = elsewhere(line)
        const whole = there ? `  ${helper.padEnd(11)}${there.tool}  ${there.rest}` : text
        const edit = () => editHelper($, helper, line, lineParts(line).tool || 'claude')
        // Where it does not fit, the model goes on a line below, because its end can hold the effort.
        fleetRows.push(there && whole.length > rowW
          ? row(key, `  ${helper.padEnd(11)}${there.tool}`, there.rest, edit)
          : row(key, whole, runs.in_preset ? '' : 'not in the preset', edit))
        if (ed?.kind === 'helper' && ed.helper === helper) {
          const put = (p: { model?: string; effort?: string }) => update($, editor, x => (x?.kind === 'helper' ? { ...x, ...p } : x))
          const claude = ed.tool === 'claude'
          const effortsOf = (model: string) => {
            const listed = ed.offered?.find(o => o.model === model)?.efforts
            return claude || !listed ? EFFORTS : [...listed.filter(v => v !== 'default'), 'default']
          }
          // The value of the line stays in the list, also when the tool does not offer it any more.
          const choices = (all: string[], now: string) =>
            (all.includes(now) ? all : [now, ...all]).map(v => ({ value: v, label: midClip(v, wide ? 40 : cols - 20) }))
          const models = claude ? MODELS : ed.offered?.map(o => o.model)
          const takeModel = (v: string) => {
            const effort = effortsOf(v).includes(ed.effort) ? ed.effort : 'default'
            void put({ model: v, effort }).then(() => focus($, ed.tool === 'antigravity' ? 'fleet-save' : 'fleet-effort'))
          }
          fleetRows.push(editorBox(key,
            [
              field('fleet-tool', 'Tool',
                <Select key="fleet-tool" value={ed.tool} options={TOOLS.map(v => ({ value: v, label: v }))}
                  onSelect={v => guard(() => editHelper($, helper, line, v, true))()} />),
              field('fleet-model', 'Model', models
                ? <Select key="fleet-model" value={ed.model} options={choices(models, ed.model)} onSelect={takeModel} />
                : ed.problem
                  ? <Text color="warning" wrap="wrap">{tilde(ed.problem)}</Text>
                  : <Text dimColor wrap="wrap">{`Asking ${ed.tool} for its models…`}</Text>),
              models && ed.tool !== 'antigravity'
                ? field('fleet-effort', 'Effort',
                    <Select key="fleet-effort" value={ed.effort} options={choices(effortsOf(ed.model), ed.effort)}
                      onSelect={v => void put({ effort: v }).then(() => focus($, 'fleet-save'))} />)
                : null,
            ],
            [
              ...(models ? [button('fleet-save', 'Save', () => saveHelper($), { primary: true })] : []),
              button('fleet-cancel', 'Cancel', () => closeEditor($, key)),
            ],
            [
              line ? `Now: ${line.value} (${f.files[line.scope]}, line ${line.line}).` : `Not in the preset ${active} yet; Save adds it.`,
              claude ? 'session is the model of the main session, default is the built-in one.'
                : ed.tool === 'codex' ? "default is the model's own effort." : 'The effort is in the model name.',
            ]))
        }
        fleetRows.push(outcome(key))
      }
      if (!presets.length) {
        fleetRows.push(<Box key="fleet:start" marginTop={1}>
          {button('fleet:init', 'Create fleet.conf', () => writeFile($, 'fleet:preset', 'fleet.py', 'fleet:preset'))}
        </Box>)
      } else if (!active) {
        fleetRows.push(<Text key="fleet:hint" dimColor wrap="wrap">  Choose a preset to change these.</Text>)
      }
    }
    const fleet = (
      <Box flexDirection="column">
        {heading('Fleet', 'tool, model and effort of each helper; a change counts from the next helper')}
        {problems('fleet', f ? f.problems : c.fleetProblem ? [c.fleetProblem] : [])}
        {f ? <Box flexDirection="column" paddingLeft={2}>{fleetRows}</Box> : c.fleetProblem ? null : <Text dimColor>  Not available.</Text>}
      </Box>
    )

    // ---- settings: every line of firstwright.conf but [skills], which the slots below cover (settings.py)
    const settingRows: Drawn[] = []
    const conf = c.settings
    if (conf) {
      const list = conf.settings.filter(s => s.section !== 'skills')
      const longest = (texts: string[]) => Math.max(0, ...texts.map(t => t.length))
      const keyW = longest(list.map(s => s.key)) + 2
      const room = rowW - 2 - keyW
      const beside = room - longest(list.map(placeInRow)) - 2
      const valueW = Math.min(longest(list.map(shown)), beside >= 10 ? Math.min(beside, 32) : room)
      let section = ''
      for (const s of list) {
        if (s.section !== section) {
          section = s.section
          settingRows.push(<Text key={`section:${section}`} wrap="truncate">{section}</Text>)
        }
        const name = nameOf(s)
        const key = `set:${name}`
        settingRows.push(row(key, `  ${s.key.padEnd(keyW)}${clip(shown(s), valueW).padEnd(valueW)}`, placeInRow(s), () => {
          typed = written(s)
          return openEditor($, { kind: 'setting', name, value: typed, scope: USER_ONLY.has(name) ? 'user' : levelOf(s) }, 'set-value')
        }))
        if (ed?.kind === 'setting' && ed.name === name) {
          const put = (p: { value?: string; scope?: Scope }) => update($, editor, x => (x?.kind === 'setting' ? { ...x, ...p } : x))
          const after = USER_ONLY.has(name) ? 'set-save' : 'set-scope'
          const take = (v: string) => {
            typed = v
            void put({ value: v }).then(() => focus($, after))
          }
          settingRows.push(editorBox(key,
            [
              field('set-value', 'Value', s.choices.length
                ? <Select key="set-value" value={ed.value} options={s.choices.map(v => ({ value: v, label: v }))} onSelect={take} />
                : <Input key="set-value" value={ed.value} placeholder="not set" submitLabel="next" onInput={v => { typed = v }} onSubmit={take} />),
              field('set-scope', 'Level', USER_ONLY.has(name)
                ? <Text>{levels[0]!.label}</Text>
                : <Select key="set-scope" value={ed.scope} options={levels}
                    onSelect={v => void put({ scope: v === 'project' ? 'project' : 'user' }).then(() => focus($, 'set-save'))} />),
            ],
            [
              button('set-save', 'Save', () => saveSetting($, typed.trim()), { primary: true }),
              button('set-clear', `Clear ${ed.scope} choice`, () => saveSetting($, '')),
              button('set-cancel', 'Cancel', () => closeEditor($, key)),
            ],
            [s.note, `Now: ${shown(s)} (${placeOf(s)}). Save writes to ${conf.files[ed.scope]}.`]))
        }
        settingRows.push(outcome(key))
      }
      // settings.py names the file of each value and each mistake, so a file that it never names holds nothing yet.
      const mine = tilde(conf.files.user)
      if (!conf.settings.some(s => s.line && tilde(s.source) === mine) && !conf.problems.some(p => tilde(p).startsWith(`firstwright: ${mine}`))) {
        settingRows.push(<Box key="set:start" marginTop={1}>
          {button('set:init', narrow ? 'Move into firstwright.conf' : 'Move my settings into firstwright.conf',
            () => writeFile($, 'set:init', 'settings.py', list[0] ? `set:${nameOf(list[0])}` : 'doctor'))}
        </Box>)
      }
      settingRows.push(outcome('set:init'))
    }
    const settings = (
      <Box flexDirection="column">
        {heading('Settings', 'Enter on a setting to change it; a change counts from the next session')}
        {problems('settings', conf ? conf.problems : c.settingsProblem ? [c.settingsProblem] : [])}
        {conf ? <Box flexDirection="column" paddingLeft={2}>{settingRows}</Box> : c.settingsProblem ? null : <Text dimColor>  Not available.</Text>}
      </Box>
    )

    // ---- skill slots (visual skill clipping from skills_cmd.py list --json)
    const slotW = 17
    const slotRows: Drawn[] = []
    const noSlots: string[] = []
    for (const agent of c.slots?.agents ?? []) {
      if (agent.slots.length === 0) {
        noSlots.push(agent.role)
        continue
      }
      slotRows.push(<Text key={`role:${agent.role}`} dimColor={!agent.enabled} wrap="truncate">{agent.role + (agent.enabled ? '' : ' (turned off)')}</Text>)
      for (const s of agent.slots) {
        const key = `slot:${agent.role}:${s.slot}`
        const base = `  ${clip(s.slot, slotW - 1).padEnd(slotW)}${s.skill}`
        const full = `${base} · ${s.describe}`
        slotRows.push(row(key, full.length <= rowW ? full : base, '', () =>
          openEditor($, { kind: 'slot', role: agent.role, slot: s.slot, skill: s.chosen, scope: 'user' }, 'slot-skill'), !agent.enabled))
        for (const w of s.warnings) slotRows.push(<Text key={`${key}:w:${w}`} color="warning" wrap="wrap">{'    ▲ ' + w}</Text>)
        if (ed?.kind === 'slot' && ed.role === agent.role && ed.slot === s.slot) {
          const choices = s.candidates.includes(ed.skill) ? s.candidates : [ed.skill, ...s.candidates]
          const put = (p: { skill?: string; scope?: Scope }) => update($, editor, x => (x?.kind === 'slot' ? { ...x, ...p } : x))
          slotRows.push(editorBox(key,
            [
              field('slot-skill', 'Skill',
                <Select key="slot-skill" value={ed.skill} options={choices.map(v => ({ value: v, label: v }))}
                  onSelect={v => void put({ skill: v }).then(() => focus($, 'slot-scope'))} />),
              field('slot-scope', 'Level',
                <Select key="slot-scope" value={ed.scope} options={levels}
                  onSelect={v => void put({ scope: v === 'project' ? 'project' : 'user' }).then(() => focus($, 'slot-save'))} />),
            ],
            [
              button('slot-save', 'Save', () => changeSlot($, 'set'), { primary: true }),
              button('slot-reset', `Clear ${ed.scope} choice`, () => changeSlot($, 'reset')),
              button('slot-cancel', 'Cancel', () => closeEditor($, key)),
            ],
            [`Saved by skills_cmd.py to ${c.slots?.files[ed.scope] ?? ''}. Agents started after the change use it.`]))
        }
        slotRows.push(outcome(key))
      }
    }
    const slots = (
      <Box flexDirection="column">
        {heading('Skill slots', `Enter on a slot to clip any installed skill${conf ? '; saved in firstwright.conf' : ' at user or project level'}`)}
        {c.slots ? (
          <Box flexDirection="column" paddingLeft={2}>
            {slotRows}
            {noSlots.length ? <Text dimColor wrap="wrap">{`No slots: ${noSlots.join(', ')}`}</Text> : null}
          </Box>
        ) : (
          <Text dimColor>  Not available.</Text>
        )}
      </Box>
    )

    // ---- doctor (slim 5 checks)
    const doctorList = checks.filter(k => !OWN_SECTION.has(k.id))
    const doctorWarns = doctorList.filter(k => k.status === 'warn').length
    const dw = cols - 4
    const doctor = (
      <Box flexDirection="column">
        {heading('Doctor', doctorWarns ? plural(doctorWarns) : 'all clear')}
        <Box flexDirection="column" paddingLeft={2}>
          {doctorList.map(k => (
            <Box key={`dr:${k.id}`} flexDirection="column">
              <Box flexDirection="row">
                <Text color={TONE[k.status]}>{GLYPH[k.status] + ' '}</Text>
                <Box flexDirection="column" flexShrink={1}>
                  {para(`dr:${k.id}`, k.lines[0] ?? k.id, dw, { color: k.status === 'warn' ? 'warning' : undefined })}
                </Box>
              </Box>
              {k.lines.slice(1).map((l, i) => {
                const indent = l.length - l.trimStart().length
                return (
                  <Box key={`dr:${k.id}:${i}`} flexDirection="column" paddingLeft={2 + indent}>
                    {para(`dr:${k.id}:${i}`, l.trim(), dw - indent, { dim: true })}
                  </Box>
                )
              })}
            </Box>
          ))}
          <Box marginTop={doctorList.length ? 1 : 0}>{button('doctor', 'Run doctor again', () => act($, 'doctor', async () => (await refresh($), '✔ Doctor ran again')))}</Box>
          {outcome('doctor')}
        </Box>
      </Box>
    )

    const byHand = [f?.files.user, conf?.files.user].filter(Boolean).join(', ')
    order = keys.filter(k => !FORM.has(k))
    focusFirst($)
    return (
      <Box flexDirection="column" width={cols}>
        <Text wrap="truncate">
          <Text bold>firstwright {c.doctor?.plugin_version ?? ''}</Text>
          {warns ? <Text color="warning">{`  ▲ ${plural(warns)}`}</Text> : <Text color="success">  ✔ doctor clear</Text>}
        </Text>
        {para('core', 'core ' + c.root, cols, { dim: true })}
        {byHand ? para('by-hand', `Or edit by hand: ${byHand}`, cols, { dim: true }) : null}
        {c.problem ? <Text color="warning" wrap="wrap">{c.problem}</Text> : null}
        <Box flexDirection="column" marginTop={1} gap={1}>
          {fleet}
          {settings}
          {slots}
          {doctor}
        </Box>
        {footer()}
      </Box>
    )
  })
}
