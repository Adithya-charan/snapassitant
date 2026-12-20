export interface Attempt { step_id: string; step_text: string; outcome: string; user_reported: boolean }
export interface Issue { id: string; category: string | null; title: string | null; status: string; frustration_level: number; attempts: Attempt[] }
export interface Source { chunk_id: string; title: string; section: string; category: string; sample: boolean }
export interface Message {
  id: string; role: "student" | "assistant" | "agent" | "system"; content: string; lang?: string; modality?: string;
  sources?: Source[] | null; created_at: string;
  meta?: { decision?: string; step?: { step_id: string; title: string; text: string } | null; escalation_reason?: string; escalation_id?: string; agent_name?: string; call_id?: string; call_event?: string; event?: string } | null;
}
export interface Escalation { id: string; status: string; reason: string; agents_available: boolean; call_id: string | null; call_status: string | null; ticket_id: string | null; expires_at: string | null; agent_name?: string | null; transport?: string }
export interface ConversationSummary { id: string; status: string; language: string; created_at: string; last_message_at: string | null; preview: string | null; issue: Issue | null; escalation: Escalation | null }
export interface ConversationDetail extends ConversationSummary { messages: Message[] }
export interface SendResult { messages: Message[]; decision: string; issue: Issue | null; escalation: Escalation | null }
export interface Ticket { id: string; title: string; category: string | null; priority: string; status: string; student_name: string | null; assigned_agent: string | null; resolution_notes: string | null; conversation_id: string | null; created_at: string; updated_at: string; sla_due_at: string | null }
export interface QueueCard {
  escalation_id: string; status: string; reason: string; student: { id: string; name: string; ref: string | null }; category: string | null;
  ticket_id: string | null; summary: string | null; tried_steps: { step: string; outcome: string; reported_by_student: boolean }[];
  requested_at: string; expires_at: string | null; video: boolean; conversation_id: string; call_id: string | null; call_status: string | null; accepted_by?: string | null;
}
export interface Queue { incoming: QueueCard[]; callbacks: QueueCard[]; active: QueueCard[] }
export interface Context extends QueueCard {
  student_online?: boolean; live_call_id?: string | null;
  messages: Message[]; issue: Issue | null; account_facts: { simulated: boolean; payment_status: string | null; amount_inr: number | null; course: string | null; access_status: string | null } | null;
  student_profile: { name: string; email: string; language: string; platform_record: string };
  incident?: { id: string; title: string; kind: string; status: string; confidence: string | null; scope: string | null; mode: string; simulated: boolean; page: string | null; occurrences: number; hypotheses: { id: string; label: string; status: string; because: string[] }[]; attempts: { label: string; verdict: string }[]; escalation_reason: string | null; has_screenshot: boolean } | null;
}
export const post = <T,>(body?: unknown): RequestInit => ({ method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
export const put = (body: unknown): RequestInit => ({ method: "PUT", body: JSON.stringify(body) });
export const patch = (body: unknown): RequestInit => ({ method: "PATCH", body: JSON.stringify(body) });

// ---- demo website (SIMULATED Techsnap-inspired platform)
export interface CourseCard { code: string; title: string; tagline: string; level: string; weeks: number; price_inr: number; rating: number; learners: number; tags: string[]; instructor: string; roadmap: string; lesson_count: number; demo: boolean }
export interface LessonRef { id: string; title: string; minutes: number; preview: boolean }
export interface ModuleRef { title: string; lessons: LessonRef[] }
export interface CourseDetail extends CourseCard { modules: ModuleRef[]; enrolled: boolean; access: { allowed: boolean; code: string }; lessons_done: string[] }
export interface Roadmap { slug: string; title: string; blurb: string; months: number; step_count: number; courses: string[] }
export interface RoadmapDetail extends Omit<Roadmap, "step_count"> { steps: string[]; course_cards: CourseCard[] }
export interface EventItem { id: string; type: string; title: string; date: string; mode: string; prize?: string; blurb: string }
export interface JobItem { id: string; title: string; company: string; type: string; location: string; stipend: string; skills: string[]; posted: string }
export interface TestCard { code: string; title: string; minutes: number; level: string; questions: number }
export interface Attempt2 { id: string; code: string; title: string; minutes: number; status: "in_progress" | "submitting" | "submitted" | "failed"; answers: Record<string, number>; score: number | null; total: number | null; started_at: string; submit_requested_at: string | null; submitted_at: string | null; questions: { q: string; options: string[] }[]; review?: { correct: number; yours?: number }[] }
export interface Post { id: string; title: string; body: string; tag: string; likes: number; author: string; created_at: string; liked: boolean; replies: number; parent_id: string | null }
export interface PostDetail extends Post { replies_list: Post[] }
export interface Dashboard {
  profile: { name: string; email: string; language: string; record: string };
  enrolments: { course: CourseCard; done: number; total: number }[];
  tests: { id: string; code: string; title: string; status: string; score: number | null; total: number | null; at: string }[];
  resumes: { id: string; status: string; at: string }[]; counts: Record<string, number>; simulated: boolean;
}
export interface ModelInfo { provider: string; model: string; latency_ms?: number; fallback_from?: string | null }

// ---- ResolveIQ: providers + incidents
export interface Provider { id: string; label: string; local: boolean; model: string | null; configured: boolean; status: "available" | "unavailable" | "model_missing" | "not_configured"; detail?: string | null; latency_ms?: number | null; vision?: boolean; group?: string; stats?: { calls: number; ok_rate: number | null; p50_ms: number | null } }
export interface IncidentStep { label: string; done: boolean; current: boolean }
export interface Incident {
  id: string; kind: string; title: string; status: string; message: string; confidence: string | null; scope: string | null; root_cause: string | null; occurrences: number; page: string | null;
  steps: IncidentStep[]; proposed_action: { id: string; label: string; reason: string; requires_approval: boolean } | null; citations: { title: string; section?: string; sample?: boolean }[];
  student_response: string; ticket_id: string | null; mode: string; simulated: boolean; updated_at: string;
}

// ---- staff incident views
export interface Hyp { id: string; label: string; status: "confirmed" | "probable" | "unverified" | "rejected"; source: "rules" | "llm"; because: string[] }
export interface EvidenceItem { type?: string; kind?: string; at?: string; summary?: string; name?: string; status?: string; facts?: Record<string, unknown>; phase?: string; simulated?: boolean; available?: boolean; video?: Record<string, unknown> | null; failed_requests?: { url: string; status: number }[]; console_errors?: string[]; screenshot_id?: string | null; actions?: string[]; trace_id?: string | null }
export interface IncidentRow extends Incident { student_name?: string | null; severity?: string; scenario?: string | null }
export interface IncidentFull extends IncidentRow {
  student: { id: string; name: string; ref: string | null } | null; fingerprint: string; activity: string | null; first_seen: string; last_seen: string;
  hypotheses: Hyp[]; evidence: EvidenceItem[]; actions: { id: string; tool: string; label: string; status: string; verdict?: string; reason: string }[]; attempts: { tool: string; label: string; verdict: string; reasons: string[]; at: string }[];
  resolution: { root_cause?: string; verdict?: string; verification_reasons?: string[]; escalation_reason?: string; handover?: { summary?: string; findings?: { label: string; text: string }[] } } | null; trace_ids: string[]; scenario: string | null;
  agent_trace: { run: string; phase: string; status: string; started_at: string; messages: { seq: number; from: string; to: string; type: string; payload: Record<string, unknown> }[] }[];
  tool_audit: { tool: string; permission: string; status: string; actor: string; ms: number; output: unknown; at: string }[]; has_screenshot: boolean;
}
export interface ScenarioInfo { id: string; title: string; description: string; negative_control: boolean; expect: { kind: string | null; root_cause: string | null; outcome: string | null }; notes: string }
export interface ScenarioReport { scenario: string; title: string; passed: boolean; checks?: Record<string, boolean>; root_cause?: string; confidence?: string; final_status?: string; stages_ms?: Record<string, number>; error?: string; ground_truth_ok?: boolean; incident_id?: string; detected_kinds?: string[] }
export interface EvalResult { label: string; reports: ScenarioReport[]; metrics: { scenarios: number; passed: number; detection_recall: number | null; false_alerts_on_normal_activity: number; diagnosis_accuracy: number | null; outcome_accuracy: number | null; escalation_accuracy: number | null; false_recovery_rate: number | null; avg_ms: Record<string, number | null> } }
