// Mirrors of the backend's Pydantic models (app/api.py, app/api_panel.py, app/report.py,
// app/scoring/grounding.py). Written by hand: keep them in step when the backend changes.

export type Role = 'backend' | 'data' | 'ml'
export type SessionStatus = 'active' | 'completed'

// ---- candidate portal (app/jobs.py, app/api_jobs.py) ------------------------------------------

export interface Job {
  req_id: string
  title: string
  role: Role
  experience: string
  location: string
  posted_at: string // ISO date, e.g. "2026-12-08"
  apply_before: string
  num_questions: number
  description: string[]
}

/** A topic to revise before the round, from the question bank (no AI). */
export interface PrepTopic {
  topic: string
  concepts: string[]
}

export interface JobDetailOut {
  job: Job
  prep_topics: PrepTopic[]
}

export const EXPERIENCE_OPTIONS = ['0-1 years', '1-3 years', '3-5 years', '5-8 years', '8+ years'] as const
export type Experience = (typeof EXPERIENCE_OPTIONS)[number]

/** The application form. Stored for the panel only; never shown back on candidate screens. */
export interface CandidateIn {
  first_name: string
  last_name: string
  email: string
  phone: string
  experience: Experience
  message: string
}

/** The uploaded CV, as the panel report describes it (the file itself is a separate download). */
export interface CvSummary {
  filename: string
  kind: 'pdf' | 'docx'
  size: number // bytes
}

/** The application form as the panel sees it in a report. */
export interface CandidateSummary extends CandidateIn {
  req_id: string
  job_title: string
  cv: CvSummary | null // null for sessions started before CV upload
}

export interface SessionOut {
  session_id: string
  role: Role
  num_questions: number
  status: SessionStatus
}

/** Returned once on applying. The token opens this interview; keep it in memory only. */
export interface StartOut extends SessionOut {
  candidate_token: string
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
  retry_version?: number | null
  position: number
  qid: string
  question: string
  topic: string
  difficulty: number
  answered: boolean
  scoring: boolean // answered; the AI is still scoring it (no AI scores yet)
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
  questions_scoring: number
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
  candidate: CandidateSummary | null // null for sessions started before the candidate portal
  summary: ReportSummary
  questions: QuestionReport[]
}

export interface SessionSummary {
  session_id: string
  candidate_name: string | null
  job_title: string | null
  role: Role
  status: SessionStatus
  created_at: string
  num_questions: number
  questions_answered: number
  questions_scoring: number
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

/** One answer found by the panel's answer search (ordered by relevance, never by AI score). */
/** GET /candidates: one position's candidates, sortable by performance on its job description. */
export type CandidateSort = 'jd_performance' | 'panel_score' | 'applied' | 'name' | 'needs_review'
export type SortDirection = 'asc' | 'desc'

export interface RequirementResult {
  requirement: string // one bullet of the job description
  state: 'scored' | 'pending' | 'flagged' | 'not_tested'
  question: string | null // the asked question used for this requirement
  score: number | null // its accepted AI question score, only when scored
}

export interface CandidateRow {
  session_id: string
  candidate_name: string
  experience: string
  status: SessionStatus
  created_at: string
  num_questions: number
  questions_answered: number
  questions_scoring: number
  questions_needing_review: number
  shortlisted: boolean // the signed-in panelist's own mark
  jd_score: number | null
  jd_scored: number
  jd_total: number
  jd_complete: boolean
  jd_note: string | null // why JD performance is incomplete
  requirements: RequirementResult[]
  panel_score: number | null // mean of every panelist's 0-5 scores
  panel_items: number
  panelists: number
  listed_after: boolean // outside the sorted group for the chosen sort
}

export interface CandidatePage {
  req_id: string
  job_title: string
  requirements: string[]
  sort: CandidateSort
  direction: SortDirection
  total: number
  page: number
  page_size: number
  sorted_count: number
  rows: CandidateRow[]
}

export interface ApplicationEvidence {
  session_id: string
  candidate_name: string
  experience: string
  shortlisted: boolean
  cv_status: 'ready' | 'unavailable' | 'unreadable' | 'disabled' | 'timeout'
  cv_limited?: boolean
  skills: string[]
  evidence: { source: string; quote: string; requirement: string }[]
}

export interface DiscoveryResults {
  total: number
  requirements: string[]
  results: ApplicationEvidence[]
}
