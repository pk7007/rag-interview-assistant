// Mirrors of the backend's Pydantic models (app/api.py, app/api_panel.py, app/report.py,
// app/scoring/grounding.py). Written by hand: keep them in step when the backend changes.

export type Role = 'backend' | 'data' | 'ml'
export type SessionStatus = 'active' | 'completed'

export interface SessionOut {
  session_id: string
  role: Role
  num_questions: number
  status: SessionStatus
}

export interface QuestionOut {
  position: number
  total: number
  qid: string
  question: string
  topic: string
  difficulty: number
}

export interface NextQuestionOut {
  done: boolean
  question: QuestionOut | null
}

/** Candidate-facing: deliberately carries no score. */
export interface AnswerOut {
  received: true
  position: number
  session_complete: boolean
}

export type GroundingStatus =
  | 'accepted'
  | 'unknown_rubric_id'
  | 'quote_not_found'
  | 'no_evidence'
  | 'duplicate'
  | 'missing'

export interface GroundedItem {
  rubric_id: string
  criterion: string | null
  score: number | null
  evidence_quotes: string[]
  rationale: string
  status: GroundingStatus
  accepted: boolean
}

/** One panelist's own score for one rubric item. `mine` marks the signed-in panelist's. */
export interface PanelScore {
  rubric_id: string
  panelist: string
  score: number
  mine: boolean
}

export interface QuestionReport {
  position: number
  qid: string
  question: string
  topic: string
  difficulty: number
  answered: boolean
  masked_answer: string | null
  items: GroundedItem[]
  accepted_items: number
  flagged_items: number
  question_score: number | null
  needs_human_review: boolean
  review_reason: string | null
  human_scores: PanelScore[]
}

export interface ReportSummary {
  questions_planned: number
  questions_answered: number
  accepted_items: number
  flagged_items: number
  questions_needing_review: number
  mean_question_score: number | null
  human_scored_items: number
}

export interface SessionReport {
  session_id: string
  role: Role
  status: SessionStatus
  created_at: string
  notice: string
  summary: ReportSummary
  questions: QuestionReport[]
}

export interface SessionSummary {
  session_id: string
  role: Role
  status: SessionStatus
  created_at: string
  num_questions: number
  questions_answered: number
  questions_needing_review: number
}

/** The caller's own scores only, keyed by rubric id. */
export interface HumanScoresOut {
  human_scores: Record<string, number>
}

export interface PanelistOut {
  username: string
  display_name: string
}

export interface LoginOut {
  token: string
  expires_at: string
  panelist: PanelistOut
}
