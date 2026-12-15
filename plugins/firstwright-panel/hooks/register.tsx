import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Core, Doctor, DoctorCheck, Slots, SlotEdit, WorkflowConfig } from '../types'

// /firstwright: one pane over the firstwright core plugin's scripts.
// Every value shown and every action comes from a core script run directly via python3
// with --json (doctor.py, skills_cmd.py, config_cmd.py); this module only draws and forwards.

const PANE = 'firstwright'
/** Points the pane at a core plugin folder; skips `claude plugin list` (tests, --plugin-dir). */
const CORE_ENV = 'FIRSTWRIGHT_CORE_DIR'
const CORE_ID = 'firstwright@firstwright'

const NO_CORE: Core = { root: null, problem: '', doctor: null, slots: null, workflow: null }

const core = atom({ plugin: 'firstwright-panel', key: 'core' } as const, NO_CORE)
const msg = atom({ plugin: 'firstwright-panel', key: 'msg' } as const, '')
const busy = atom({ plugin: 'firstwright-panel', key: 'busy' } as const, false)
const edit = atom({ plugin: 'firstwright-panel', key: 'edit' } as const, null as SlotEdit)

// Form controls own their arrow keys; every other key is a row the arrows walk.
const FORM = new Set(['slot-skill', 'slot-scope'])
let order: string[] = []
let focused = ''
// The person's home folder, shown as `~`; read when the pane opens.
let home = ''

type $T = EngineInterface
type El = JSX.Element
type Run = { exitCode: number; stdout: string; stderr: string }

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

async function loadWorkflow($: $T, root: string) {
  const r = await script($, root, 'config_cmd.py', ['get', '--json'])
  const workflow = parse<WorkflowConfig>(r)
  return workflow?.ok ? { workflow, problem: '' } : { workflow: null, problem: '' }
}

async function refresh($: $T) {
  const found = await findCore($)
  if (!found.root) {
    await update($, core, () => ({ ...NO_CORE, problem: found.problem }))
    return
  }
  const [d, s, w] = await Promise.all([loadDoctor($, found.root), loadSlots($, found.root), loadWorkflow($, found.root)])
  await update($, core, () => ({
    root: found.root,
    problem: [d.problem, s.problem, w.problem].filter(Boolean).join(' '),
    doctor: d.doctor,
    slots: s.slots,
    workflow: w.workflow,
  }))
}

/** One action at a time; the message line reports how it went. */
async function act($: $T, run: () => Promise<string>) {
  if (await read($, busy)) return
  await update($, busy, () => true)
  await update($, msg, () => '')
  try {
    const said = await run()
    await update($, msg, () => said)
  } catch (err) {
    await update($, msg, () => `✖ ${String(err).slice(0, 160)}`)
  } finally {
    await update($, busy, () => false)
  }
}

async function toggleWorkflow($: $T, key: 'worktrees' | 'keep_main_clean') {
  const c = await read($, core)
  if (!c.root || !c.workflow) return
  const nextVal = key === 'worktrees' ? (c.workflow.worktrees === 'auto' ? 'ask' : 'auto') : String(!c.workflow.keep_main_clean)
  await act($, async () => {
    const r = await script($, c.root!, 'config_cmd.py', ['set', key, nextVal, '--scope', 'project', '--json'])
    const res = parse<WorkflowConfig & { errors?: string[] }>(r)
    if (!res?.ok) return `✖ ${res?.errors?.[0] ?? firstError(r)}`
    await update($, core, prev => ({ ...prev, workflow: res }))
    return `✔ ${key} is now ${nextVal} (saved to .firstwright/config.json)`
  })
}

async function changeSlot($: $T, how: 'set' | 'reset') {
  const e = await read($, edit)
  const root = (await read($, core)).root
  if (!e || !root) return
  await act($, async () => {
    const args = how === 'set' ? ['set', e.role, e.slot, e.skill] : ['reset', e.role, e.slot]
    const r = await script($, root, 'skills_cmd.py', [...args, '--scope', e.scope, '--json', ...(await sessionArgs($))])
    const res = parse<{ ok: boolean; errors?: string[]; changed?: boolean; effective?: { skill: string; describe: string } }>(r)
    if (!res?.ok) return `✖ ${res?.errors?.[0] ?? firstError(r)}`
    const [s, d] = await Promise.all([loadSlots($, root), loadDoctor($, root)])
    await update($, core, c => ({
      ...c,
      slots: s.slots ?? c.slots,
      doctor: d.doctor ?? c.doctor,
      problem: [d.problem, s.problem].filter(Boolean).join(' '),
    }))
    await update($, edit, () => null)
    await focus($, `slot:${e.role}:${e.slot}`)
    const now = res.effective ? `${e.role} ${e.slot} is now ${res.effective.skill} (${res.effective.describe})` : 'saved'
    if (how === 'reset' && !res.changed) return `✔ No ${e.scope} choice to reset; ${now}`
    return `✔ ${now}`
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
  await update($, msg, () => '')
  await update($, edit, () => null)
  await refresh($)
  const opened = await $.ui.open({ id: PANE, title: 'firstwright', focus: true, closeOnEscape: true, holdToasts: true, rows: 30 })
  if (opened.isPlaced && order[0]) await focus($, order[0])
  return opened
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

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'firstwright',
      description: 'firstwright panel: options, workflow defaults, skill slots, and doctor',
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
    const { Box, Text, Button, Select } = ui
    const [c, m, isBusy, ed] = await Promise.all([read($, core), read($, msg), read($, busy), read($, edit)])
    const cols = Math.max(40, ((e.props as { bodyColumns?: number }).bodyColumns ?? 100) - 1)
    const keys: string[] = []
    const guard = (run: () => unknown) => () =>
      void Promise.resolve(run()).catch(err => update($, msg, () => `✖ ${String(err).slice(0, 160)}`))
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
    const para = (key: string, text: string, width: number, o: { dim?: boolean; color?: 'success' | 'warning' | 'error' } = {}) =>
      wrapText(text, width).map((l, i) => (
        <Text key={`${key}:${i}`} dimColor={o.dim} color={o.color} wrap="truncate">{l}</Text>
      ))
    const field = (key: string, label: string, labelW: number, control: El) => (
      <Box key={`field:${key}`} flexDirection="row">
        <Text key={`label:${key}`}>{(label + ':').padEnd(labelW)}</Text>
        <Box flexGrow={1} flexShrink={1}>{control}</Box>
      </Box>
    )
    const status = m || (isBusy ? '… working' : '')
    const footer = (
      <Box flexDirection="column" marginTop={1}>
        {status ? para('status', status, cols, { color: status.startsWith('✔') ? 'success' : status.startsWith('✖') ? 'error' : undefined }) : null}
        <Text dimColor wrap="truncate">↑↓ move · ⏎ select · tab next field · esc close</Text>
      </Box>
    )

    if (!c.root) {
      const retry = button('retry', 'Look again', () => act($, async () => (await refresh($), '')))
      order = keys
      focusFirst($)
      return (
        <Box flexDirection="column" width={cols}>
          {heading('firstwright', 'core not found')}
          <Text color="warning" wrap="wrap">{c.problem || 'Looking for the firstwright core plugin…'}</Text>
          <Text dimColor wrap="wrap">{`Developing from a checkout? Set ${CORE_ENV} to the core plugin folder.`}</Text>
          <Box marginTop={1}>{retry}</Box>
          {footer}
        </Box>
      )
    }

    const checks = c.doctor?.checks ?? []
    const warns = checks.filter(k => k.status === 'warn').length

    // ---- options + editable workflow defaults
    const opts = checks.find(k => k.id === 'options')
    const wf = c.workflow
    const options = (
      <Box flexDirection="column">
        {heading('Options', 'plugin options in /config; press Enter to toggle workflow defaults')}
        {para('opt-cmd', '/plugin configure firstwright@firstwright', cols, { dim: true })}
        {opts
          ? opts.lines.slice(1).filter(l => !/\/plugin|\/config/.test(l)).map((l, i) => (
              <Text key={`opt${i}`} wrap="truncate" color={opts.status === 'warn' && /invalid/i.test(l) ? 'warning' : undefined}>
                {'  ' + l.trim()}
              </Text>
            ))
          : <Text dimColor>  Shown once the doctor has run.</Text>}
        {wf ? (
          <Box flexDirection="column" paddingLeft={2} marginTop={1}>
            {button('wf-worktrees', `worktrees: ${wf.worktrees}  (toggle auto / ask)`, () => toggleWorkflow($, 'worktrees'))}
            {button('wf-keep-main', `keep_main_clean: ${String(wf.keep_main_clean)}  (toggle true / false)`, () => toggleWorkflow($, 'keep_main_clean'))}
          </Box>
        ) : null}
      </Box>
    )

    // ---- skill slots (visual skill clipping from skills_cmd.py list --json)
    const wide = cols >= 90
    const slotW = 17
    const slotRows: El[] = []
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
        const label = full.length <= cols - 6 ? full : clip(base, cols - 6)
        keys.push(key)
        slotRows.push(
          <Button
            key={key}
            plain
            dimColor={!agent.enabled}
            onPress={guard(async () => {
              await update($, edit, () => ({ role: agent.role, slot: s.slot, skill: s.chosen, scope: 'user' }))
              await focus($, 'slot-skill')
            })}
          >
            {label}
          </Button>,
        )
        for (const w of s.warnings) slotRows.push(<Text key={`${key}:w:${w}`} color="warning" wrap="wrap">{'    ▲ ' + w}</Text>)
        if (ed && ed.role === agent.role && ed.slot === s.slot) {
          const choices = s.candidates.includes(ed.skill) ? s.candidates : [ed.skill, ...s.candidates]
          const set = (p: Partial<NonNullable<SlotEdit>>) => update($, edit, x => (x ? { ...x, ...p } : x))
          slotRows.push(
            <Box key={`${key}:edit`} flexDirection="column" paddingLeft={4} marginBottom={1}>
              <Box flexDirection={wide ? 'row' : 'column'} gap={wide ? 3 : 0}>
                {field('slot-skill', 'Skill', 7,
                  <Select key="slot-skill" value={ed.skill} options={choices.map(v => ({ value: v, label: v }))}
                    onSelect={v => void set({ skill: v }).then(() => focus($, 'slot-scope'))} />)}
                {field('slot-scope', 'Level', 7,
                  <Select key="slot-scope" value={ed.scope}
                    options={[{ value: 'user', label: 'user (all your projects)' }, { value: 'project', label: 'project (this one; wins)' }]}
                    onSelect={v => void set({ scope: v === 'project' ? 'project' : 'user' }).then(() => focus($, 'slot-save'))} />)}
              </Box>
              <Box flexDirection="row" gap={2}>
                {button('slot-save', 'Save', () => changeSlot($, 'set'), { primary: true })}
                {button('slot-reset', `Clear ${ed.scope} choice`, () => changeSlot($, 'reset'))}
                {button('slot-cancel', 'Cancel', async () => {
                  await update($, edit, () => null)
                  await focus($, key)
                })}
              </Box>
              {para(`${key}:file`, `Saved by skills_cmd.py to ${c.slots?.files[ed.scope] ?? ''}. Agents started after the change use it.`, cols - 6, { dim: true })}
            </Box>,
          )
        }
      }
    }
    const slots = (
      <Box flexDirection="column">
        {heading('Skill slots', 'Enter on a slot to clip any installed skill at user or project level')}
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
    const dw = cols - 4
    const doctor = (
      <Box flexDirection="column">
        {heading('Doctor', warns ? `${warns} warning${warns === 1 ? '' : 's'}` : 'all clear')}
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
          <Box marginTop={doctorList.length ? 1 : 0}>{button('doctor', 'Run doctor again', () => act($, async () => (await refresh($), '✔ Doctor ran again')))}</Box>
        </Box>
      </Box>
    )

    order = keys.filter(k => !FORM.has(k))
    focusFirst($)
    return (
      <Box flexDirection="column" width={cols}>
        <Text wrap="truncate">
          <Text bold>firstwright {c.doctor?.plugin_version ?? ''}</Text>
          {warns ? <Text color="warning">{`  ▲ ${warns} warning${warns === 1 ? '' : 's'}`}</Text> : <Text color="success">  ✔ doctor clear</Text>}
        </Text>
        {para('core', 'core ' + c.root, cols, { dim: true })}
        {c.problem ? <Text color="warning" wrap="wrap">{c.problem}</Text> : null}
        <Box flexDirection="column" marginTop={1} gap={1}>
          {options}
          {slots}
          {doctor}
        </Box>
        {footer}
      </Box>
    )
  })
}
