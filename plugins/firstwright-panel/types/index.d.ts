// Replies of the core plugin's scripts (`--json`), as the pane reads them.

export type DoctorCheck = { id: string; status: 'ok' | 'warn' | 'info'; lines: string[] }
export type Doctor = { plugin_version: string; checks: DoctorCheck[] }

export type WorkflowConfig = {
  ok: boolean
  worktrees: 'auto' | 'ask'
  keep_main_clean: boolean
  files: { user: string; project: string }
}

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

export type Core = {
  /** The core plugin's folder, or null when it was not found. */
  root: string | null
  /** Why the core or a script reply could not be read ('' when all is well). */
  problem: string
  doctor: Doctor | null
  slots: Slots | null
  workflow: WorkflowConfig | null
}

export type SlotEdit = { role: string; slot: string; skill: string; scope: 'user' | 'project' } | null

declare module 'claude-code' {
  interface PluginState {
    'firstwright-panel': {
      core: Core
      msg: string
      busy: boolean
      edit: SlotEdit
    }
  }
}
