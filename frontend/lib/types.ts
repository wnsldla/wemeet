export type Campaign = {
  id: number;
  name: string;
  brand_name: string;
  product_name: string;
  creator_native_language: string;
  official_event_name: string;
  created_at: string;
};

export type CampaignGuideline = {
  campaign_id: number;
  raw_guideline_text: string;
  updated_at: string | null;
};

export type DocumentNormalization = {
  filename: string;
  document_type: "pdf" | "docx";
  item_count: number;
  warning: string | null;
  items: GuidelineItem[];
};

export type GuidelineItem = {
  id: number;
  campaign_id: number;
  item_id: string;
  alternative_group_id: string;
  source_page: string;
  guideline_type: "do" | "dont" | "extra";
  group: string;
  original_clause: string;
  applicable_product: string;
  requirement_text: string;
  detection_method:
    | "rule_based"
    | "ocr"
    | "asr"
    | "vision_ai"
    | "multimodal_ai"
    | "human_review";
  critical_flag: boolean;
  score_weight: number;
  need_human_check: boolean;
  pass_condition: string;
  fail_condition: string;
};

export type Video = {
  id: number;
  campaign_id: number;
  filename: string;
  file_path: string;
  duration_seconds: number | null;
  caption_text: string;
  transcript_text: string;
  ocr_text: string;
  detected_objects_text: string;
  created_at: string;
};

export type CampaignVideoHistory = {
  id: number;
  campaign_id: number;
  filename: string;
  duration_seconds: number | null;
  created_at: string;
  analyzed: boolean;
  score: number | null;
  final_verdict: "pass" | "revision_request" | "fail" | "human_review" | null;
  summary_text: string | null;
};

export type ItemResult = {
  id: number;
  item_id: string;
  requirement_text: string;
  guideline_type: string;
  group: string;
  status: "PASS" | "FAIL" | "HUMAN_REVIEW";
  is_approved: boolean;
  score_awarded: number;
  evidence_text: string;
  rejection_reason_code: string | null;
  needs_human_review: boolean;
  confidence: number;
};

export type FullResult = {
  video_result: {
    video_id: number;
    score: number;
    required_max: number;
    required_completion_rate: number;
    final_verdict: "pass" | "revision_request" | "fail" | "human_review";
    main_rejection_reason_codes: string[];
    summary_text: string;
    evaluation_status: "success" | "failed";
    evaluation_error: string | null;
  };
  item_results: ItemResult[];
};
