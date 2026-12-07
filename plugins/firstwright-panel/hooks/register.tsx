import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Core, Doctor, DoctorCheck, EjectForm, EjectResult, OldPiece, Slots, SlotEdit } from '../types'

// /firstwright: one pane over the firstwright core plugin's scripts.
// Every value shown and every action comes from a core script run with --json
// (doctor.py, skills_cmd.py, eject.py); this module only draws and forwards.

const PANE = 'firstwright'
/** Points the pane at a core plugin folder; skips `claude plugin list` (tests, --plugin-dir). */
const CORE_ENV = 'FIRSTWRIGHT_CORE_DIR'
const CORE_ID = 'firstwright@firstwright'

const NO_CORE: Core = { root: null, problem: '', doctor: null, slots: null }
const NEW_EJECT: EjectForm = { agent: '', name: '', scope: 'project', result: null }

const core = atom({ plugin: 'firstwright-panel', key: 'core' } as const, NO_CORE)
const msg = atom({ plugin: 'firstwright-panel', key: 'msg' } as const, '')
const busy = atom({ plugin: 'firstwright-panel', key: 'busy' } as const, false)
const edit = atom({ plugin: 'firstwright-panel', key: 'edit' } as const, null as SlotEdit)
const eject = atom({ plugin: 'firstwright-panel', key: 'eject' } as const, NEW_EJECT)
const showPieces = atom({ plugin: 'firstwright-panel', key: 'pieces' } as const, false)

// Form controls own their arrow keys; every other key is a row the arrows walk.
const FORM = new Set(['slot-skill', 'slot-scope', 'ej-agent', 'ej-name', 'ej-scope'])
// Text typed into the eject name field, kept without a redraw per keystroke.
let typedName: string | undefined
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
  const r = await sh($, ['/bin/sh', '-c', 'exec claude plugin list --json'], 60_000)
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

/** Runs one core script with python3; user text travels as argv, never as shell. */
function script($: $T, root: string, name: string, args: string[]) {
  return sh($, ['/bin/sh', '-c', 'exec python3 "$@"', 'firstwright', `${root}/scripts/${name}`, ...args])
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

async function refresh($: $T) {
  const found = await findCore($)
  if (!found.root) {
    await update($, core, () => ({ ...NO_CORE, problem: found.problem }))
    return
  }
  const [d, s] = await Promise.all([loadDoctor($, found.root), loadSlots($, found.root)])
  await update($, core, () => ({
    root: found.root,
    problem: [d.problem, s.problem].filter(Boolean).join(' '),
    doctor: d.doctor,
    slots: s.slots,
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

async function changeSlot($: $T, how: 'set' | 'reset') {
  const e = await read($, edit)
  const root = (await read($, core)).root
  if (!e || !root) return
  await act($, async () => {
    const args = how === 'set' ? ['set', e.role, e.slot, e.skill] : ['reset', e.role, e.slot]
    const r = await script($, root, 'skills_cmd.py', [...args, '--scope', e.scope, '--json', ...(await sessionArgs($))])
    const res = parse<{ ok: boolean; errors?: string[]; changed?: boolean; effective?: { skill: string; describe: string } }>(r)
    if (!res?.ok) return `✖ ${res?.errors?.[0] ?? firstError(r)}`
    const s = await loadSlots($, root)
    await update($, core, c => ({ ...c, slots: s.slots ?? c.slots, problem: s.problem }))
    await update($, edit, () => null)
    await focus($, `slot:${e.role}:${e.slot}`)
    const now = res.effective ? `${e.role} ${e.slot} is now ${res.effective.skill} (${res.effective.describe})` : 'saved'
    if (how === 'reset' && !res.changed) return `✔ No ${e.scope} choice to reset; ${now}`
    return `✔ ${now}`
  })
}

async function runEject($: $T, dryRun: boolean) {
  const { root, slots } = await read($, core)
  if (!root) return
  const f = await read($, eject)
  const agent = f.agent || slots?.agents[0]?.role || ''
  const name = (typedName ?? f.name).trim()
  await act($, async () => {
    const args = [agent, name, '--json', ...(f.scope === 'user' ? ['--user'] : []), ...(dryRun ? ['--dry-run'] : [])]
    const r = await script($, root, 'eject.py', args)
    const res = parse<EjectResult>(r)
    const result: EjectResult = res ?? { ok: false, dry_run: dryRun, agent, new_name: name, scope: f.scope, writes: [], errors: [firstError(r)] }
    await update($, eject, x => ({ ...x, agent, name, result }))
    if (!result.ok) return `✖ Eject refused: ${result.errors[0] ?? 'unknown reason'}`
    if (dryRun) return `✔ Preview only: nothing written`
    const d = await loadDoctor($, root)
    await update($, core, c => ({ ...c, doctor: d.doctor ?? c.doctor }))
    return `✔ Ejected ${result.agent} as ${result.new_name} (${result.scope}); start a new session to use it`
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
  typedName = undefined
  focused = ''
  home = ((await $.env.get('HOME').catch(() => undefined)) ?? '').trim().replace(/\/+$/, '')
  await update($, msg, () => '')
  await update($, edit, () => null)
  await update($, eject, () => NEW_EJECT)
  await update($, showPieces, () => false)
  await refresh($)
  const opened = await $.ui.open({ id: PANE, title: 'firstwright', focus: true, closeOnEscape: true, holdToasts: true, rows: 30 })
  if (opened.isPlaced && order[0]) await focus($, order[0])
  return opened
}

// ------------------------------------------------------------------ drawing helpers

const clip = (s: string, n: number) => (n <= 1 ? '' : s.length > n ? s.slice(0, n - 1) + '…' : s)
// A home folder ends where a path goes on, or at a space, the end, or punctuation.
const HOME_END = '(?=/|$|[\\s):,;`\'"])'
const reEscape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
/** Every home-folder path in `s`, shown from `~`. */
const tilde = (s: string) =>
  s.replace(new RegExp(home && home !== '/' ? reEscape(home) + HOME_END : '/(?:Users|home)/[^/\\s]+' + HOME_END, 'g'), '~')

/** Cuts `s` to `n` characters in the middle, so both ends stay readable. */
function midClip(s: string, n: number): string {
  if (s.length <= n) return s
  if (n <= 1) return n === 1 ? '…' : ''
  const head = Math.ceil((n - 1) / 2)
  return s.slice(0, head) + '…' + s.slice(s.length - (n - 1 - head))
}

/**
 * Wraps text to `width` columns at spaces, never mid-word. A word longer than a line
 * (a path) breaks after a `/`; a piece that still does not fit is cut in the middle.
 */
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

// Kinds of hand-installed pieces, by piece id, for the doctor's short summary.
const KINDS: [RegExp, string, string][] = [
  [/^agent:/, 'old agent', 'old agents'],
  [/^skill:/, 'skill copy', 'skill copies'],
  [/^skill-link:/, 'skill link', 'skill links'],
  [/^agents-/, 'agent folder', 'agent folders'],
  [/policy/, 'policy piece', 'policy pieces'],
  [/hook/, 'hook folder', 'hook folders'],
  [/^(cleanup|launchd)/, 'cleanup piece', 'cleanup pieces'],
  [/^agentfw/, 'agentfw CLI piece', 'agentfw CLI pieces'],
  [/^panel-/, 'old panel piece', 'old panel pieces'],
]

/** "5 old agents, 9 skill copies, ...", kinds in the order doctor lists them. */
function pieceSummary(pieces: OldPiece[]): string {
  const counts = new Map<number, number>()
  for (const p of pieces) {
    const i = KINDS.findIndex(([re]) => re.test(p.id))
    counts.set(i, (counts.get(i) ?? 0) + 1)
  }
  return [...counts]
    .map(([i, n]) => {
      const [, one, many] = KINDS[i] ?? [null, 'other piece', 'other pieces']
      return `${n} ${n === 1 ? one : many}`
    })
    .join(', ')
}

/**
 * One line per piece. When every path fits whole, paths follow the labels in one
 * column; otherwise (a narrow dock) each line is the label alone, so no path is cut.
 */
function pieceLines(pieces: OldPiece[], width: number): string[] {
  const headW = Math.max(...pieces.map(p => p.label.length)) + 2
  const withPaths = pieces.every(p => headW + 2 + tilde(p.path).length <= width)
  if (withPaths) return pieces.map(p => `${('- ' + p.label).padEnd(headW)}  ${tilde(p.path)}`)
  // Labels are words, so a long one wraps under its own text instead of being cut.
  return pieces.flatMap(p => wrapText(p.label, width - 2).map((line, i) => (i ? '  ' : '- ') + line))
}

const GLYPH: Record<DoctorCheck['status'], string> = { ok: '✔', warn: '▲', info: '·' }
const TONE: Record<DoctorCheck['status'], 'success' | 'warning' | undefined> = { ok: 'success', warn: 'warning', info: undefined }
// Shown in their own sections, so the doctor list leaves them out.
const OWN_SECTION = new Set(['options', 'slots'])

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'firstwright',
      description: 'firstwright panel: options, agent skill slots, doctor and eject',
      immediate: true,
    })
    return next(e)
  })

  on('command.run', { command: 'firstwright' }, async $ => {
    const opened = await openPane($)
    return opened.isPlaced ? {} : { text: `The firstwright pane is waiting: ${opened.reason ?? 'not placed yet'}` }
  })

  on('ui.close', { id: PANE }, async ($, e, next) => {
    typedName = undefined
    return next(e)
  })

  // An inline pane scrolls on one-row arrow presses; turn those into "next/previous
  // row" outside form fields. Wheel, PgUp/PgDn and Home/End still scroll.
  on('ui.scroll', { requestId: PANE }, async ($, e, next) => {
    if (e.origin.kind !== 'person' || e.pointer || Math.abs(e.by) !== 1 || order.length === 0) return next(e)
    if (FORM.has(focused)) return next(e)
    const cur = order.indexOf(focused)
    const to = order[cur < 0 ? 0 : (cur + (e.by > 0 ? 1 : order.length - 1)) % order.length]
    if (!to) return next(e)
    await focus($, to)
    void $.ui.scroll({ to: { key: to }, in: PANE, block: 'nearest' }).catch(() => undefined)
    return {}
  })

  on('ui.focus', { requestId: PANE }, async ($, e, next) => {
    const moved = await next(e)
    if (e.element) focused = e.element
    return moved
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const ui = $.ui.resolve(e)
    if (!('Input' in ui && 'Select' in ui)) {
      const { Text: T } = ui
      return <T>/firstwright needs the terminal. Elsewhere, run /firstwright:doctor and /firstwright:skills.</T>
    }
    const { Box, Text, Button, Input, Select } = ui
    const [c, m, isBusy, ed, ej, allPieces] = await Promise.all([
      read($, core), read($, msg), read($, busy), read($, edit), read($, eject), read($, showPieces),
    ])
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
    // Text that may hold paths: wrapped here, one Text per line, so a path never breaks mid-word.
    const para = (key: string, text: string, width: number, o: { dim?: boolean; color?: 'success' | 'warning' | 'error' } = {}) =>
      wrapText(text, width).map((l, i) => (
        <Text key={`${key}:${i}`} dimColor={o.dim} color={o.color} wrap="truncate">{l}</Text>
      ))
    // A form control after its label, labels padded to one column: "Agent:    ", "New name: ".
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

    // ---- options (from the doctor's options check)
    const opts = checks.find(k => k.id === 'options')
    const options = (
      <Box flexDirection="column">
        {heading('Options', 'also in /config; change them with')}
        {para('opt-how', '/plugin › Installed › firstwright › Configure', cols, { dim: true })}
        {para('opt-cmd', 'or /plugin configure firstwright@firstwright', cols, { dim: true })}
        {opts
          ? // Doctor's own "change them with ..." wording is replaced by the note above.
            opts.lines.slice(1).filter(l => !/\/plugin|\/config/.test(l)).map((l, i) => <Text key={`opt${i}`} wrap="truncate" color={opts.status === 'warn' && /invalid/i.test(l) ? 'warning' : undefined}>{'  ' + l.trim()}</Text>)
          : <Text dimColor>  Shown once the doctor has run.</Text>}
      </Box>
    )

    // ---- skill slots (from skills_cmd.py list --json)
    // One heading line per agent, then one row per slot: "slot  skill · where from",
    // clipped to the pane so a narrow dock never wraps a row.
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
        // Where the choice comes from is dropped before the skill name is ever clipped.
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
        {heading('Skill slots', 'Enter on a slot to change it at user or project level')}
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

    // ---- doctor
    const doctorList = checks.filter(k => !OWN_SECTION.has(k.id))
    // Doctor text sits after a 2-column margin and a 2-column glyph.
    const dw = cols - 4
    // Hand-installed setup: a summary by kind, and every piece behind a toggle.
    const oldPieces = (pieces: OldPiece[]) => (
      <Box key="dr:old_setup:pieces" flexDirection="column" paddingLeft={2}>
        {para('old:sum', pieceSummary(pieces) + '.', dw, { dim: true })}
        <Box>
          {button('old-pieces', allPieces ? 'Hide the list' : `Show all ${pieces.length}`, () => update($, showPieces, v => !v))}
        </Box>
        {allPieces
          ? pieceLines(pieces, dw).map((l, i) => <Text key={`old:${i}`} dimColor wrap="truncate">{l}</Text>)
          : null}
      </Box>
    )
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
              {k.id === 'old_setup' && k.pieces?.length
                ? oldPieces(k.pieces)
                : k.lines.slice(1).map((l, i) => {
                    // A wrapped line keeps its own indent instead of falling back to the margin.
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

    // ---- eject form
    const agents = (c.slots?.agents ?? []).map(a => a.role)
    const agent = ej.agent || agents[0] || ''
    const setEj = (p: Partial<EjectForm>) => update($, eject, x => ({ ...x, ...p, result: null }))
    const res = ej.result
    const ejectForm = (
      <Box flexDirection="column">
        {heading('Eject an agent', 'copy a firstwright agent under a new name, to edit it as your own')}
        <Box flexDirection="column" paddingLeft={2}>
          {field('ej-agent', 'Agent', 10,
            <Select key="ej-agent" value={agent} options={agents.map(v => ({ value: v, label: v }))}
              onSelect={v => void setEj({ agent: v }).then(() => focus($, 'ej-name'))} />)}
          {field('ej-scope', 'Into', 10,
            <Select key="ej-scope" value={ej.scope}
              options={[{ value: 'project', label: 'this project' }, { value: 'user', label: 'all my projects' }]}
              onSelect={v => void setEj({ scope: v === 'user' ? 'user' : 'project' }).then(() => focus($, 'ej-name'))} />)}
          <Box width={Math.min(60, cols - 2)}>
            {field('ej-name', 'New name', 10,
              <Input key="ej-name" placeholder="my-developer" value={ej.name} submitLabel="next"
                onInput={v => { typedName = v }}
                onSubmit={v => { typedName = v; void setEj({ name: v }).then(() => focus($, 'ej-preview')) }} />)}
          </Box>
          <Box flexDirection="row" gap={2}>
            {button('ej-preview', 'Preview', () => runEject($, true))}
            {button('ej-run', 'Eject', () => runEject($, false), { primary: true })}
          </Box>
          {res ? (
            <Box flexDirection="column" paddingLeft={2}>
              {res.ok
                ? res.writes.flatMap((w, i) => para(`ej:w:${i}`, `${res.dry_run ? 'would ' : ''}${w.action} ${w.path}`, cols - 4, { dim: res.dry_run }))
                : res.errors.flatMap((er, i) => para(`ej:e:${i}`, '✖ ' + er, cols - 4, { color: 'error' }))}
            </Box>
          ) : null}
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
          {ejectForm}
        </Box>
        {footer}
      </Box>
    )
  })
}
