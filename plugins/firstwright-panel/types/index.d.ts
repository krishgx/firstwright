// Replies of the core plugin's scripts (`--json`), as the pane reads them.

export type DoctorCheck = { id: string; status: 'ok' | 'warn' | 'info'; lines: string[] }
export type Doctor = { plugin_version: string; checks: DoctorCheck[] }

export type Scope = 'user' | 'project'
export type Files = { user: string; project: string }

/** A line of fleet.conf. */
export type FleetLine = { value: string; scope: Scope; line: number }
export type FleetHelper = { model: string; effort: string; in_preset: boolean }
/** A model of another tool (`fleet.py models`): Codex lists its efforts, Antigravity its full name. */
export type ModelOffer = { model: string; efforts?: string[]; name?: string }
export type Fleet = {
  ok: boolean
  preset: string | null
  use: FleetLine | null
  ask: boolean
  /** What each helper runs on in Claude; for a helper that is set to another tool this is the fallback. */
  helpers: Record<string, FleetHelper>
  /** Every preset, with the lines that it has. */
  presets: Record<string, Record<string, FleetLine>>
  problems: string[]
  files: Files
  /** After a save: the models that could not be checked. */
  unchecked?: string[]
}

export type Setting = {
  section: string
  key: string
  kind: 'switch' | 'choice' | 'text' | 'number' | 'count' | 'time' | 'skill'
  /** For a switch: its words for on and off. */
  choices: string[]
  note: string
  value: boolean | string | number | { skill: string; extras: string[] }
  source: string
  /** The line in a conf file, or null when the value comes from another place. */
  line: number | null
}
export type Settings = { ok: boolean; settings: Setting[]; problems: string[]; files: Files }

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
export type Slots = { ok: boolean; installed_source: string; files: Files; agents: SlotAgent[] }

export type Core = {
  /** The core plugin's folder, or null when it was not found. */
  root: string | null
  /** Why the core, the doctor or the slots could not be read ('' when all is well). */
  problem: string
  doctor: Doctor | null
  slots: Slots | null
  fleet: Fleet | null
  /** Why the fleet could not be read; the same for the settings. */
  fleetProblem: string
  settings: Settings | null
  settingsProblem: string
}

/** The one inline editor that is open. */
export type Editor =
  | { kind: 'slot'; role: string; slot: string; skill: string; scope: Scope }
  | { kind: 'preset' }
  | {
      kind: 'helper'; helper: string; tool: string; model: string; effort: string
      /** The models of another tool, or null while there is no list; `problem` says why there is none. */
      offered: ModelOffer[] | null
      problem: string
    }
  | { kind: 'setting'; name: string; value: string; scope: Scope }
  | null

/** How the last action went, and the row it is shown under. */
export type Said = { text: string; at: string }

declare module 'claude-code' {
  interface PluginState {
    'firstwright-panel': {
      core: Core
      said: Said
      busy: boolean
      editor: Editor
    }
  }
}
