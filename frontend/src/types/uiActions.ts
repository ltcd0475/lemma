import type { DisciplineCategory, ProjectSelectionMode } from "./futureStages.ts";
import type { OmniBoardTab } from "./telemetry.ts";

export const UI_AUTONOMY_TIERS = {
  AUTO_UNDO: "auto_undo",
  CONFIRM_REQUIRED: "confirm_required",
} as const;

export type UIAutonomyTier =
  (typeof UI_AUTONOMY_TIERS)[keyof typeof UI_AUTONOMY_TIERS];

export const UI_ACTION_TIER1_OPS = [
  "switch_omni_tab",
  "switch_quiz_submode",
  "set_depth_mode",
  "set_course_discipline",
  "set_course_project",
  "set_studio_theme",
  "set_language",
  "set_stage_lock",
  "toggle_tutor_panel",
  "toggle_tts",
  "toggle_ambient_copilot",
  "open_reader",
  "close_reader",
  "reader_navigate",
  "select_course",
  "select_document",
  "select_unified_syllabus",
  "select_section",
  "select_subsection",
  "switch_course_view",
  "toggle_course_outline",
  "filter_courses",
  "select_graph_node",
  "set_graph_scope",
  "mark_concepts_learned",
  "focus_board_item",
  "switch_board_sheet",
  "create_student_sheet",
  "add_student_scratch_item",
  "toggle_drawing_mode",
  "submit_board_blank",
  "start_lesson",
  "interrupt_lesson",
  "resume_lesson",
  "pop_stack_frame",
  "generate_quiz",
  "focus_quiz_question",
  "open_fsrs_review",
  "reveal_fsrs_card",
  "generate_simulation",
  "spawn_board_simulation",
  "set_simulation_params",
  "generate_briefing",
  "stepper_control",
  "open_llm_settings",
  "open_upload_modal",
  "switch_user_profile",
  "create_user_profile",
  "enter_time_travel",
  "exit_time_travel",
  "focus_project_milestone",
  "pin_project_building_block",
  "highlight_project_criterion",
  "switch_hub_view",
] as const;

export const UI_ACTION_TIER2_OPS = [
  "delete_course",
  "delete_document",
  "remove_course_doc",
  "clear_chat_history",
  "clear_active_session",
  "delete_user_profile",
  "reset_user_profile",
  "delete_student_sheet",
  "delete_student_scratch_item",
  "clear_board_ink",
  "overwrite_board_item",
  "restart_lesson",
  "delete_llm_key",
] as const;

export const UI_ACTION_DYNAMIC_OVERWRITE_OPS = [
  "start_lesson",
  "generate_quiz",
  "generate_simulation",
  "submit_board_blank",
] as const;

export type UIActionTier1Op = (typeof UI_ACTION_TIER1_OPS)[number];
export type UIActionTier2Op = (typeof UI_ACTION_TIER2_OPS)[number];
export type UIActionDynamicOverwriteOp =
  (typeof UI_ACTION_DYNAMIC_OVERWRITE_OPS)[number];
export type UIActionOp = UIActionTier1Op | UIActionTier2Op;

export interface UIActionPayload {
  action_id: string;
  op: UIActionOp;
  params: Record<string, unknown>;
  autonomy_tier: UIAutonomyTier;
  requires_confirmation: boolean;
  reversible: boolean;
  label: string;
  reason: string;
  confirmation_prompt?: string | null;
  target_summary?: string | null;
  continuation_turn_id?: string | null;
  hop_index?: number;
  max_hops?: number;
  await_continuation?: boolean;
}

export type UIAction = UIActionPayload;

export interface UIActionConfirmPayload {
  user_id: string;
  action_id: string;
  approved: boolean;
  session_id?: string;
}

export const UI_ACTION_STATUSES = {
  APPLIED: "applied",
  UNDONE: "undone",
  CONFIRMED: "confirmed",
  CANCELLED: "cancelled",
  FAILED: "failed",
} as const;

export type UIActionStatus =
  (typeof UI_ACTION_STATUSES)[keyof typeof UI_ACTION_STATUSES];

export interface UIActionResultPayload {
  user_id: string;
  action_id: string;
  op: UIActionOp;
  status: UIActionStatus;
  error?: string | null;
  workspace_telemetry?: Record<string, unknown> | null;
  continuation_turn_id?: string | null;
  hop_index?: number;
  barge_in?: boolean;
}

export interface UIUndoReaderSnapshot {
  is_open: boolean;
  mode: "pdf" | "markdown" | "figures";
  page_number: number;
  section: string;
  source_file: string;
  highlighted_text?: string;
  zoom_pct?: number;
}

export interface UIUndoSnapshot {
  snapshot_id: string;
  action_id: string;
  op: UIActionOp;
  label: string;
  captured_at_ms: number;
  studio_theme?: "swiss" | "sage" | "ivory" | "slate" | "dark";
  language?: "vi" | "en";
  depth_mode?: "deep" | "express";
  discipline_category?: DisciplineCategory | null;
  project_enabled?: boolean;
  project_frozen?: boolean;
  project_selection_mode?: ProjectSelectionMode;
  project_suggestion_id?: string;
  project_title?: string;
  stage_lock?: "auto" | "dialogue" | "split" | "board";
  active_omni_tab?: OmniBoardTab;
  quiz_sub_mode?: "quiz" | "fsrs";
  course_view_mode?: "section" | "course";
  course_id?: string;
  document_name?: string;
  section_name?: string;
  subsection_idx?: number;
  is_tutor_collapsed?: boolean;
  is_tts_enabled?: boolean;
  ambient_copilot_enabled?: boolean;
  is_course_outline_open?: boolean;
  active_sheet_id?: string;
  active_board_item_id?: string;
  selected_graph_node_id?: string;
  graph_scope?: "section" | "all";
  current_question_idx?: number;
  simulation_params?: Record<string, unknown>;
  user_id?: string;
  reader?: UIUndoReaderSnapshot;
  restore_patch?: Record<string, unknown>;
}

export type UIStateUndoSnapshot = UIUndoSnapshot;

export interface UIUndoEntry {
  action: UIActionPayload;
  snapshot: UIUndoSnapshot;
  expires_at_ms?: number;
}

export interface UIActionErrorPayload {
  action_id: string;
  op?: UIActionOp | string;
  error?: string;
  reason?: string;
}

export type UIActionWSEvent =
  | {
      type: "UI_ACTION" | "UI_ACTION_CONFIRMED" | "UI_ACTION_CANCELLED";
      session_id?: string;
      payload: UIActionPayload;
    }
  | {
      type: "UI_ACTION_ERROR" | "ERROR";
      session_id?: string;
      payload: UIActionErrorPayload;
    };
