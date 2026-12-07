// Replies of the core plugin's scripts (`--json`), as the pane reads them.

/** One piece of the hand-installed setup (doctor's `old_setup` check, `pieces`). */
export type OldPiece = { id: string; label: string; path: string; removal?: string }
export type DoctorCheck = { id: string; status: 'ok' | 'warn' | 'info'; lines: string[]; pieces?: OldPiece[] }
export type Doctor = { plugin_version: string; checks: DoctorCheck[] }

export type Slot = {
  slot: string
  skill: string
  source: string
  chosen: string
  chosen_source: string
  describe: string
  extras: string[]
  candidates: string[]
  warnings: string[]
}
export type SlotAgent = { role: string; enabled: boolean; slots: Slot[] }
export type Slots = { ok: boolean; installed_source: string; files: { user: string; project: string }; agents: SlotAgent[] }

export type EjectWrite = { path: string; action: string }
export type EjectResult = {
  ok: boolean
  dry_run: boolean
  agent: string | null
  new_name: string
  scope: string
  writes: EjectWrite[]
  errors: string[]
}

export type Core = {
  /** The core plugin's folder, or null when it was not found. */
  root: string | null
  /** Why the core or a script reply could not be read ('' when all is well). */
  problem: string
  doctor: Doctor | null
  slots: Slots | null
}

export type SlotEdit = { role: string; slot: string; skill: string; scope: 'user' | 'project' } | null
export type EjectForm = { agent: string; name: string; scope: 'project' | 'user'; result: EjectResult | null }

declare module 'claude-code' {
  interface PluginState {
    'firstwright-panel': {
      core: Core
      msg: string
      busy: boolean
      edit: SlotEdit
      eject: EjectForm
      /** Whether the doctor section lists every hand-installed piece. */
      pieces: boolean
    }
  }
}
