/**
 * The path a case takes depends on what it turned out to be. The rail shows that path,
 * where the case is on it, and whether it is waiting on a human.
 */
export interface RailStep {
  key: string
  label: string
  /** Backend stages that count as being on this step. */
  stages: string[]
}

const UNDERSTAND: RailStep = { key: 'understand', label: 'Understand', stages: ['intake', 'classifying'] }
const INVESTIGATE: RailStep = { key: 'investigate', label: 'Investigate', stages: ['investigating'] }
const FIX: RailStep = { key: 'fix', label: 'Fix & test', stages: ['fixing'] }
const PRD: RailStep = { key: 'prd', label: 'Shape PRD', stages: ['product'] }
const APPROVE: RailStep = { key: 'approve', label: 'Sign-off', stages: [] }
const DELIVER: RailStep = { key: 'deliver', label: 'Deliver', stages: ['tracking'] }
const VALIDATE: RailStep = { key: 'validate', label: 'Confirm', stages: ['validating'] }
const DONE: RailStep = { key: 'done', label: 'Resolved', stages: ['resolved', 'closed'] }

export const PATHS: Record<string, RailStep[]> = {
  bug: [UNDERSTAND, INVESTIGATE, FIX, DELIVER, VALIDATE, DONE],
  config: [UNDERSTAND, INVESTIGATE, VALIDATE, DONE],
  feature: [UNDERSTAND, PRD, APPROVE, DELIVER, VALIDATE, DONE],
  enhancement: [UNDERSTAND, PRD, APPROVE, DELIVER, VALIDATE, DONE],
  duplicate: [UNDERSTAND, DONE],
  unknown: [UNDERSTAND, { key: 'work', label: 'Work it', stages: ['investigating', 'fixing', 'product'] }, DELIVER, VALIDATE, DONE],
}

export interface RailState {
  steps: RailStep[]
  /** Index of the current step; -1 if it cannot be placed (escalated with no history). */
  current: number
  waiting: 'approval' | 'human' | null
  done: boolean
}

/**
 * Place a case on its path. ``awaiting_approval`` and ``escalated`` are pauses, not steps:
 * they keep the case on the step it was on (``stageBefore``), shown as waiting.
 */
export function railState(type: string, stage: string, stageBefore?: string | null): RailState {
  const steps = PATHS[type] ?? PATHS.unknown!
  const done = stage === 'resolved' || stage === 'closed'
  let waiting: RailState['waiting'] = null
  let effective = stage
  if (stage === 'awaiting_approval') {
    waiting = 'approval'
    effective = stageBefore ?? 'product'
  } else if (stage === 'escalated') {
    waiting = 'human'
    effective = stageBefore ?? 'intake'
  }
  let current = steps.findIndex((s) => s.stages.includes(effective))
  // Product cases waiting for sign-off sit on the sign-off step.
  if (waiting === 'approval') {
    const signoff = steps.findIndex((s) => s.key === 'approve')
    if (signoff >= 0 && (effective === 'product' || current < 0)) current = signoff
  }
  if (current < 0) current = done ? steps.length - 1 : 0
  return { steps, current, waiting, done }
}
