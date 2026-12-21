export interface Media {
  id: number;
  path: string;
  filename: string;
  size: number;
  duration?: number;
  width?: number;
  height?: number;
  views: number;
  inserted_at: string;
  tags: Tag[];
  faces: Face[];
  thumbnail_path?: string;
  extracted_scenes: boolean;
  is_favorite: boolean;
  missing_since?: string | null;
  edit_design_state?: Record<string, unknown> | null;
  cache_version?: number;
  rating?: number | null;
  label?: string | null;
  title?: string | null;
  description?: string | null;
  derived_from_id?: number | null;
}

export interface MediaFolderPreview {
  id: number;
  path: string;
  filename: string;
  thumbnail_path?: string | null;
}

export interface MediaFolderEntry {
  path: string;
  name: string;
  parent_path?: string | null;
  depth: number;
  media_count: number;
  subfolder_count: number;
  previews: MediaFolderPreview[];
}

export interface MediaFolderBreadcrumb {
  name: string;
  path?: string | null;
}

export interface MediaFolderListing {
  current_path?: string | null;
  parent_path?: string | null;
  depth: number;
  direct_media_count: number;
  folders: MediaFolderEntry[];
  breadcrumbs: MediaFolderBreadcrumb[];
}

export interface ProfileFace extends FaceGalleryGeometry {
  timestamp?: number | null;
  id: number;
  assigned_at?: string | null;
  assignment_source?: FaceAssignmentSource | null;
  thumbnail_path?: string;
  media_id?: number;
}

export type RepairProfile =
  | "omoide-remove-text-v1"
  | "omoide-upscale-v1"
  | "omoide-remove-people-v1"
  | "omoide-background-swap-v1";

export type ImageRepairStatus =
  | "created"
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled"
  | "interrupted";

export interface ImageRepairJob {
  id: string;
  media_id: number;
  profile: RepairProfile;
  params: Record<string, unknown>;
  status: ImageRepairStatus;
  external_prompt_id?: string | null;
  result_media_id?: number | null;
  mask_path?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  retryable: boolean;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
}

export type SocialPlatform =
  | "instagram"
  | "tiktok"
  | "x"
  | "youtube"
  | "onlyfans"
  | "threads"
  | "facebook"
  | "snapchat"
  | "bluesky"
  | "mastodon"
  | "reddit"
  | "twitch"
  | "patreon"
  | "fansly"
  | "linkedin"
  | "pinterest"
  | "other";

export interface SocialBrand {
  domain: string;
  display_name: string;
  simple_icons_slug?: string | null;
  colour?: string | null;
  icon_path?: string | null;
  source?: string | null;
  fetched_at?: string | null;
  status: "ready" | "pending" | "needs_icon" | "error";
  error?: string | null;
}

export interface SocialLinkPreview {
  platform: SocialPlatform;
  handle: string;
  url: string;
  normalized_url: string;
  brand_domain: string;
  brand?: SocialBrand | null;
}

export interface SocialLink {
  id: number;
  platform: SocialPlatform;
  handle: string;
  url: string;
  created_at: string;
  normalized_url?: string;
  brand_domain?: string;
  label?: string | null;
  sort_order?: number;
  brand?: SocialBrand | null;
}

export interface SocialLinkSuggestion {
  platform: SocialPlatform | null;
  handle: string;
  source_folder: string;
  media_count: number;
}

export interface PersonReadSimple {
  id: number;
  name?: string;
  profile_face: ProfileFace;
  appearance_count?: number;
  hidden_at?: string | null;
  gender?: "female" | "male" | null;
  gender_confidence?: number | null;
  gender_manual: boolean;
  age?: number | null;

is_favorite?: boolean;
}

export interface CombinedMediaSearchResult {
  persons: PersonReadSimple[];
  media: MediaPreview[];
  next_cursor: string | null;
}

export interface Tag {
  id: number;
  name: string;
  media: Media[];
  persons: Person[];
}

export interface Person {
  id: number;
  name?: string;
  tags: Tag[];
  appearance_count: number;
  profile_face_id?: number;
  profile_face?: Face;
  hidden_at?: string | null;
  gender?: "female" | "male" | null;
  gender_confidence?: number | null;
  gender_manual: boolean;
  age?: number | null;
  social_links: SocialLink[];

is_favorite?: boolean;
}

export interface MergeCandidatePerson {
  id: number;
  name: string | null;
  profile_face: ProfileFace | null;
  appearance_count: number | null;
}

export interface MergeCandidate {
  person_a: MergeCandidatePerson;
  person_b: MergeCandidatePerson;
  /** Cosine similarity percentage, matching getSimilarPersons. */
  similarity: number;
  shared_media: number;
}

export interface MergeCandidatesPage {
  items: MergeCandidate[];
}

export interface PersonPairDecisionCreate {
  person_a_id: number;
  person_b_id: number;
  decision: "not_same";
}

export interface PersonPairDecision extends PersonPairDecisionCreate {
  id: number;
  created_at: string;
}

export interface PersonIndex {
  id: number;
  name?: string;
}
export type FaceAssignmentSource =
  | "manual"
  | "suggestion"
  | "undo"
  | "auto_match"
  | "cluster"
  | "merge"
  | "detach"
  | "reset";

export type FaceAssignSource = Extract<FaceAssignmentSource, "manual" | "suggestion" | "undo">;

export interface FaceAssign {
  face_ids: number[];
  person_id: number;
  source?: FaceAssignSource;
}

export interface FaceGalleryGeometry {
  /** xywh in the upright detector image, whose long side is at most 1280px. */
  bbox?: number[] | null;
  media_width?: number | null;
  media_height?: number | null;
  media_thumbnail_path?: string | null;
  media_duration?: number | null;
}
export interface Face extends FaceGalleryGeometry {
  id: number;
  assigned_at?: string | null;
  assignment_source?: FaceAssignmentSource | null;
  media_id: number;
  person_id?: number;
  thumbnail_path: string;
  similarity?: number;
  person?: Person;
  timestamp?: number | null;
  sex?: "F" | "M" | null;
  sex_score?: number | null;
  age?: number | null;
}
export interface PersonRelationshipNode {
  id: number;
  name?: string | null;
  profile_thumbnail?: string | null;
  depth: number;
}

export interface PersonRelationshipEdge {
  source: number;
  target: number;
  weight: number;
}

export interface PersonRelationshipGraph {
  nodes: PersonRelationshipNode[];
  edges: PersonRelationshipEdge[];
  root_id: number;
  max_depth: number;
}
export interface FaceRead extends FaceGalleryGeometry {
  timestamp?: number | null;
  id: number;
  assigned_at?: string | null;
  assignment_source?: FaceAssignmentSource | null;
  media_id: number;
  thumbnail_path: string;
  similarity?: number;
}

export interface OrphanFaceSuggestion {
  face: FaceRead;
  person_id: number;
  person_name: string;
  score: number;
  pose_bin: "frontal" | "quarter" | "profile" | "unknown";
}

export interface SuggestedFaceAssignment {
  face_id: number;
  person_id: number;
}

export interface AssignSuggestedFacesResult {
  assigned: number;
  skipped: {
    face_id: number;
    reason: "unknown_face" | "face_already_assigned" | "unknown_person";
  }[];
}

export interface SceneSearchResult {
  scene_id: number;
  media_id: number;
  media_filename: string;
  media_thumbnail_path?: string | null;
  scene_thumbnail_path?: string | null;
  start_time: number;
  end_time?: number | null;
  distance: number;
}

export interface MediaDetail {
  media: Media;
  persons: Person[];
  orphans: Face[];

  /** A browser-playable copy exists at /api/media/{id}/converted. */
  converted_available?: boolean;
  tinge_available?: boolean;
}

export type AnnotationKind = "caption" | "tags";
export type AnnotationAttemptStatus =
  | "created"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled"
  | "interrupted"
  | "lost"
  | "unknown";
export type AnnotationReviewStatus =
  | "candidate"
  | "approved"
  | "superseded";

export interface AnnotationTagScore {
  name: string;
  score: number;
}

export interface AnnotationAttempt {
  id: string;
  media_id: number;
  kind: AnnotationKind;
  profile_id: string;
  backend: "comfy";
  status: AnnotationAttemptStatus;
  external_prompt_id: string;
  predecessor_attempt_id?: string | null;
  input_sha256?: string | null;
  workflow_sha256?: string | null;
  raw_result?: Record<string, unknown> | null;
  normalized_result?: Record<string, unknown> | null;
  provenance?: Record<string, unknown> | null;
  error_code?: string | null;
  error_message?: string | null;
  retryable: boolean;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface MediaAnnotation {
  id: string;
  media_id: number;
  attempt_id?: string | null;
  parent_id?: string | null;
  revision: number;
  kind: AnnotationKind;
  author: "machine" | "human";
  review_status: AnnotationReviewStatus;
  schema_version: string;
  content: Record<string, unknown>;
  provenance?: Record<string, unknown> | null;
  created_at: string;
  approved_at?: string | null;
}

export interface MediaAnnotationState {
  media_id: number;
  attempts: AnnotationAttempt[];
  annotations: MediaAnnotation[];
}

export interface AnnotationHealth {
  enabled: boolean;
  ready: boolean;
  profiles: string[];
  configured_profiles: string[];
  unavailable_profiles: Record<string, string>;
  active_attempt_id?: string | null;
  backend: "comfy";
  detail?: string | null;
}

export type TaskType =
  | "process_media"
  | "clean_missing_files"
  | "cluster_persons"
  | "scan"
  | "find_duplicates"
  | "generate_hashes"
  | "compute_blur_scores"
  | "detect_watermarks"
  | "run_processor"
  | "run_processor_for_media"
  | "auto_tag_custom"
  | "backfill_face_timestamps"
  | "backfill_face_quality"
  | "backfill_demographics"
  | "pose_backfill"
  | "build_events"
  | "geocode_places"
  | "export_dataset"
  | "batch_edit_media"
  | "dataset_frame_mining"
  | "dataset_caption_generation" | "export_person_media" | "convert_media" | "convert_videos";
export type TaskStatus =
  | "pending"
  | "running"
  | "completed"
  | "cancelled"
  | "interrupted"
  | "failed";

export interface MemoryGroup {
  year: number;
  items: Media[];
}

export interface HighlightYear {
  year: number;
  count: number;
}

export interface CameraCount {
  make?: string | null;
  model?: string | null;
  count: number;
}

export interface LibraryStats {
  totals: {
    media: number;
    images: number;
    videos: number;
    favorites: number;
    size_bytes: number;
    video_seconds: number;
    with_gps: number;
    persons: number;
    faces: number;
    tags: number;
    albums: number;
    events: number;
  };
  per_year: { year: number; images: number; videos: number }[];
  per_month: { month: string; count: number }[];
  cameras: CameraCount[];
  top_tags: { id: number; name: string; count: number }[];
  top_people: { id: number; name?: string | null; count: number }[];
}

export interface Album {
  id: number;
  name: string;
  description?: string | null;
  created_at: string;
  media_count: number;
  cover_thumbnail?: string | null;
}

export interface EventItem {
  id: number;
  title?: string | null;
  start_at: string;
  end_at: string;
  media_count: number;
  cover_thumbnail?: string | null;
}

export interface EventPage {
  items: EventItem[];
  next_cursor: string | null;
}

export interface PlaceCity {
  city: string;
  count: number;
  cover_thumbnail?: string | null;
}

export interface PlaceCountry {
  country: string;
  count: number;
  cities: PlaceCity[];
}

export interface Task {
  id: string;
  task_type: TaskType;
  status: TaskStatus;
  total: number;
  processed: number;
  current_item?: string;
  current_step?: string;
  failure_count?: number;
  merge_total?: number;
  merge_processed?: number;
  merge_pending?: number;
  result?: Record<string, unknown> | null;
  resumable?: boolean;
  resumed_by?: string | null;
  params?: Record<string, unknown> | null;
  summary?: string | null;
  duration_seconds?: number | null;
  started_at?: string | null;
  finished_at?: string | null;
  created_at?: string;
}

export type CropFraming = "closeup" | "portrait" | "half_body" | "full_body";
export type CropAspect = "1:1" | "2:3" | "3:4" | "4:5" | "9:16" | "free";

export interface FaceCropSuggestion {
  face_id: number;
  person_id?: number | null;
  face_bbox: [number, number, number, number];
  crop_op: { op: "crop"; x: number; y: number; width: number; height: number };
  output: { width: number; height: number };
}

export interface DatasetBatchCropResult {
  updated_ids: number[];
  skipped: Array<{ item_id: number; reason: string }>;
}

export interface TaskFailure {
  path: string;
  reason: string;
}

export interface SimilarPersonWithDetails {
  id: number;
  name?: string;
  similarity: number;
  thumbnail?: string;
  profile_face?: FaceRead | null;
}

export interface SimilarPerson {
  id: number;
  name?: string;
  similarity: number;
  thumbnail?: string;
  profile_face?: FaceRead | null;
}

export interface MediaPreview {
  id: number;
  filename: string;
  path: string;
  size: number;
  thumbnail_path?: string;
  duration?: number;
  width?: number;
  height?: number;
  views: number;
  inserted_at: string;
  is_favorite: boolean;
  cache_version?: number;
}

export type DatasetKind = "subject" | "regularization";
export type DatasetCaptionSource = "annotation" | "template" | "none";
export type DatasetExportLayout = "kohya" | "ai_toolkit" | "onetrainer";
export type DatasetExportStatus = "pending" | "running" | "completed" | "failed" | "cancelled";

export interface DatasetExport {
  id: number;
  dataset_id: number;
  layout: DatasetExportLayout;
  status: DatasetExportStatus;
  task_id?: string | null;
  output_dir: string;
  host_output_dir?: string | null;
  item_count: number;
  manifest?: Record<string, unknown> | null;
  error?: string | null;
  created_at: string;
  finished_at?: string | null;
  launch_command?: string | null;
}

export type TrainingRunStatus = "requested" | "running" | "completed" | "failed" | "cancelled";

export interface TrainingRun {
  id: number;
  dataset_id: number;
  export_id: number;
  backend: string;
  base_model: string;
  status: TrainingRunStatus;
  run_dir: string;
  steps: number;
  current_step: number;
  total_steps: number;
  last_loss?: number | null;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  status_updated_at?: string | null;
  last_sample_step: number;
  likeness_best_step?: number | null;
  likeness_best?: number | null;
  error?: string | null;
  lr?: number | null;
  rank?: number | null;
  checkpoints: string[];
  sample_prompts: string[];
}

export interface TrainingSample {
  id: number;
  run_id: number;
  step: number;
  likeness?: number | null;
  face_count?: number | null;
  created_at: string;
}

export interface LikenessStep {
  step: number;
  mean: number;
  max: number;
  n: number;
}

export interface RunLikeness {
  run_id: number;
  steps: LikenessStep[];
  best_step?: number | null;
  best?: number | null;
  scored: number;
  pending: number;
}

export interface TrainingRunInput {
  export_id?: number;
  base_model?: string;
  steps: number;
  lr: number;
  rank: number;
  sample_prompts?: string[];
}

export interface TrainingHealth {
  launcher_seen_at?: string | null;
  launcher_ok: boolean;
  hf_token_configured?: boolean | null;
  stale_after_seconds: number;
}

export interface TrainingPreset {
  id: string;
  label: string;
  description: string;
  requires_hf_token: boolean;
  is_default: boolean;
  available: boolean;
}

export type EvalBatchStatus = "pending" | "running" | "completed" | "failed" | "cancelled";

export interface EvalSample {
  id: number;
  batch_id: number;
  prompt_index: number;
  seed: number;
  path: string;
  attempt_id: string;
  likeness?: number | null;
  face_count?: number | null;
  scored_at?: string | null;
  error?: string | null;
}

export interface EvalBatch {
  id: number;
  run_id: number;
  checkpoint_path: string;
  lora_path: string;
  prompts: string[];
  seeds: number[];
  lora_strength: number;
  status: EvalBatchStatus;
  created_at: string;
  finished_at?: string | null;
  error?: string | null;
  mean_likeness?: number | null;
  samples: EvalSample[];
}

export interface EvalBatchInput {
  checkpoint?: string;
  prompts?: string[];
  seeds?: number[];
  lora_strength: number;
}

export interface TrainingDataset {
  id: number;
  name: string;
  slug: string;
  description?: string | null;
  kind: DatasetKind;
  person_id?: number | null;
  trigger_word: string;
  class_token: string;
  caption_source: DatasetCaptionSource;
  caption_template: string;
  target_resolution: number;
  buckets: number[];
  repeats: number;
  export_layout: DatasetExportLayout;
  cover_media_id?: number | null;
  regularization_dataset_id?: number | null;
  composition_targets?: Record<string, Record<string, number>> | null;
  created_at: string;
  updated_at: string;
  item_count: number;
  included_count: number;
  cover?: MediaPreview | null;
  last_export?: DatasetExport | null;
}

export interface DatasetFaceSummary {
  det_score?: number | null;
  frontality?: number | null;
  face_count: number;
}

export interface DatasetItem {
  id: number;
  dataset_id: number;
  media_id: number;
  position: number;
  edit_ops?: import("./utils/editorOps").EditOp[] | null;
  edit_design_state?: Record<string, unknown> | null;
  caption_override?: string | null;
  weight: number;
  excluded: boolean;
  excluded_reason?: "duplicate" | "burst" | "manual" | "quality" | null;
  origin: "media" | "frame" | "crop";
  created_at: string;
  media: MediaPreview;
  effective_caption?: string | null;
  has_ops: boolean;
  face_summary: DatasetFaceSummary;
  metrics?: DatasetItemMetrics | null;
  caption_reviewed_at?: string | null;
  reviewed_at?: string | null;
}

export interface DatasetItemMetrics {
  item_id: number;
  media_id: number;
  face_ratio?: number | null;
  framing: "closeup" | "portrait" | "half_body" | "full_body" | "none";
  other_people: number;
  frontality?: number | null;
  yaw?: number | null;
  pitch?: number | null;
  det_score?: number | null;
  sharpness?: number | null;
  brightness_mean?: number | null;
  contrast_std?: number | null;
  aspect: "portrait" | "square" | "landscape";
  identity_distance?: number | null;
  duplicate_group?: number | null;
  resolution_bucket: string;
}

export interface CompositionGap {
  dimension: string;
  band: string;
  have: number;
  want: number;
  deficit: number;
  candidates?: number[];
}

export interface CompositionCluster {
  count: number;
  representative_media_ids: number[];
  top_tags: string[];
}

export interface DatasetAnalysis {
  items: DatasetItemMetrics[];
  summary: Record<string, Record<string, number>>;
  outliers: number[];
  duplicates: Array<{ item_ids: number[]; best_item_id: number }>;
  groups: DatasetDedupeGroup[];
  composition: Record<string, Record<string, number>>;
  clusters: CompositionCluster[];
  gaps: CompositionGap[];
}

export interface DatasetDedupeGroup {
  kind: "burst" | "near";
  keep: number[];
  drop: number[];
}

export interface DatasetDedupeInput {
  mode: "burst" | "near" | "both";
  keep: "sharpest" | "largest_face";
  pose_aware: boolean;
  dry_run: boolean;
}

export interface DatasetDedupeResult {
  groups: DatasetDedupeGroup[];
  excluded: number;
}

export interface AutoSelectInput {
  target_count: number;
  min_frontality?: number;
  min_sharpness?: number;
  max_other_people?: number;
  drop_duplicates: boolean;
  dry_run: boolean;
}

export interface AutoSelectResult {
  selected_item_ids: number[];
  excluded_item_ids: number[];
}

export interface DatasetItemPage {
  items: DatasetItem[];
  next_cursor?: string | null;
}

export type DatasetTriageFilter = "all" | "findings" | "excluded";

export interface DatasetTriageEntry {
  item: {
    id: number;
    position: number;
    excluded: boolean;
    excluded_reason?: "duplicate" | "burst" | "manual" | "quality" | null;
    weight: number;
    reviewed_at?: string | null;
    caption_override?: string | null;
  };
  media: {
    id: number;
    filename: string;
    path: string;
    width?: number | null;
    height?: number | null;
    thumbnail_path?: string | null;
    thumbnail_url?: string | null;
    original_url: string;
  };
  face_bbox?: [number, number, number, number] | null;
  metrics: {
    sharpness?: number | null;
    frontality?: number | null;
    face_ratio?: number | null;
    framing: "closeup" | "portrait" | "half_body" | "full_body" | "none";
    identity_distance?: number | null;
    brightness?: number | null;
  };
  caption: string;
  effective_caption?: string | null;
  caption_source: "override" | "approved" | "candidate" | "template" | "none";
  findings: CaptionLintFinding[];
  face_crop_suggestion?: {
    crop_op: Extract<import("./utils/editorOps").EditOp, { op: "crop" }>;
    output: { width: number; height: number };
  } | null;
}

export interface DatasetTriagePage {
  items: DatasetTriageEntry[];
  next_cursor?: string | null;
  reviewed_count: number;
  total_count: number;
}

export interface FrameMiningVideo {
  media_id: number;
  filename: string;
  duration?: number | null;
  thumbnail_path?: string | null;
  detected_face_count: number;
  already_mined_count: number;
}

export interface FrameCandidate {
  timestamp: number;
  timestamp_ms: number;
  likeness: number;
  bbox: number[];
  yaw?: number | null;
  pitch?: number | null;
  sharpness: number;
  face_size: number;
  phash: string;
  novelty: number;
  score: number;
  preview_data_url?: string | null;
}

export interface FrameMiningCandidates {
  videos: FrameMiningVideo[];
  video_media_id?: number | null;
  candidates: FrameCandidate[];
}

export type DatasetCaptionFilter =
  | "all"
  | "findings"
  | "candidate"
  | "approved"
  | "missing";

export interface CaptionLintFinding {
  code: string;
  severity: "info" | "warn" | "error";
  message: string;
  start: number;
  end: number;
}

export interface DatasetCaption {
  item_id: number;
  media_id: number;
  position: number;
  excluded: boolean;
  media: MediaPreview;
  caption: string;
  effective_caption?: string | null;
  source: "override" | "approved" | "candidate" | "template" | "none";
  annotation_id?: string | null;
  review_status?: AnnotationReviewStatus | null;
  caption_reviewed_at?: string | null;
  findings: CaptionLintFinding[];
}

export interface DatasetCaptionPage {
  items: DatasetCaption[];
  next_cursor?: string | null;
}

export interface MediaDuplicate extends MediaPreview {
  size: number;
  path: string;
  best: boolean;
}

export interface MediaResolveResult {
  removed: number;
  processed_ids: number[];
}

export interface DuplicateGroup {
  id: number;
  items: MediaDuplicate[];
  group_id: number;
}

export interface DuplicateTypeSummary {
  type: "image" | "video";
  items: number;
  groups: number;
  size_bytes: number;
}

export interface DuplicateFolderStat {
  folder: string;
  items: number;
  groups: number;
  size_bytes: number;
}

export interface DuplicateStats {
  total_groups: number;
  total_items: number;
  total_size_bytes: number;
  total_reclaimable_bytes: number;
  type_breakdown: DuplicateTypeSummary[];
  top_folders: DuplicateFolderStat[];
}

export interface PersonInScene {
  id: number;
  name: string | null;
  profile_face_id: number | null;
  profile_thumbnail: string | null;
}

export interface SceneRead {
  id: number;
  start_time: number;
  end_time: number;
  thumbnail_path: string | null;
  description: string | null;
  persons: PersonInScene[];
}

export interface MediaLocation {
  id: number;
  latitude: number;
  longitude: number;
  thumbnail: string;
}

export interface SearchResult {
  media: Media[];
  persons: Person[];
  tags: Tag[];
}

export interface MediaIndex {
  id: number;
  path: string;
  filename: string;
  size: number;
  duration?: number;
  width?: number;
  height?: number;
  views: number;
  inserted_at: string; // ISO date
}

export interface CursorPage<T> {
  items: T[];
  next_cursor: string | null;
}

export interface MissingMediaItem {
  id: number;
  path: string;
  filename: string;
  size: number;
  missing_since: string | null;
  missing_confirmed: boolean;
  parent_directory: string;
  thumbnail_path?: string | null;
}

export interface MissingSummaryEntry {
  folder: string;
  count: number;
}

export interface MissingMediaPage extends CursorPage<MissingMediaItem> {
  total: number;
  summary: MissingSummaryEntry[];
}

export interface MissingBulkActionPayload {
  media_ids?: number[];
  select_all?: boolean;
  exclude_ids?: number[];
  path_prefix?: string | null;
  include_confirmed?: boolean;
}

export interface MissingConfirmResponse {
  deleted: number;
}

export interface MissingResetResponse {
  cleared: number;
}

export interface BrokenMediaItem {
  id: number;
  path: string;
  filename: string;
  size: number;
  processing_error: string;
  parent_directory: string;
  thumbnail_path?: string | null;
  inserted_at: string;
}

export interface BrokenMediaPage extends CursorPage<BrokenMediaItem> {
  total: number;
}

export interface BrokenResolvePayload {
  media_ids?: number[];
  select_all?: boolean;
  action: "DELETE_FILES" | "DELETE_RECORDS" | "BLACKLIST_RECORDS";
}

export interface DuplicatePage {
  items: DuplicateGroup[];
  next_cursor: string | null;
}

export interface BlurMediaItem {
  id: number;
  filename: string;
  path: string;
  size: number;
  thumbnail_path: string | null;
  laplacian_score: number;
  width: number | null;
  height: number | null;
  duration: number | null;
  inserted_at: string;
}

export interface BlurPage {
  items: BlurMediaItem[];
  next_cursor: string | null;
  total: number;
}

export interface NoPersonsMediaItem {
  person_score?: number | null;
  person_siglip_margin?: number | null;
  persons_detected?: boolean;
  has_persons?: boolean | null;
  id: number;
  filename: string;
  path: string;
  size: number;
  thumbnail_path: string | null;
  width: number | null;
  height: number | null;
  duration: number | null;
  inserted_at: string;
  faces_extracted: boolean;
}

export interface NoPersonsPage {
  items: NoPersonsMediaItem[];
  next_cursor: string | null;
  total: number;
}

export interface UntaggedMediaItem {
  id: number;
  filename: string;
  path: string;
  size: number;
  thumbnail_path: string | null;
  width: number | null;
  height: number | null;
  duration: number | null;
  inserted_at: string;
}

export interface UntaggedPage {
  items: UntaggedMediaItem[];
  next_cursor: string | null;
  total: number;
}

export interface ShortVideoItem {
  id: number;
  filename: string;
  path: string;
  size: number;
  thumbnail_path: string | null;
  width: number | null;
  height: number | null;
  duration: number;
  inserted_at: string;
}

export interface ShortVideoPage {
  items: ShortVideoItem[];
  next_cursor: string | null;
  total: number;
}

export interface LowResMediaItem {
  id: number;
  filename: string;
  path: string;
  size: number;
  thumbnail_path: string | null;
  width: number;
  height: number;
  pixel_count: number;
  duration: number | null;
  inserted_at: string;
}

export interface LowResPage {
  items: LowResMediaItem[];
  next_cursor: string | null;
  total: number;
}

export interface NoExifDateItem {
  id: number;
  filename: string;
  path: string;
  size: number;
  thumbnail_path: string | null;
  width: number | null;
  height: number | null;
  duration: number | null;
  inserted_at: string;
}

export interface NoExifDatePage {
  items: NoExifDateItem[];
  next_cursor: string | null;
  total: number;
}

// Timeline
export interface TimelineEvent {
  id: number;
  title: string;
  description?: string;
  event_date: Date; // ISO date string e.g., "2025-06-30"
  recurrence?: "yearly";
  person_id: number;
}

export type TimelineEventCreate = Omit<TimelineEvent, "id" | "person_id">;
export type TimelineEventUpdate = Partial<TimelineEventCreate>;
export interface TimelineMediaItem {
  type: "media";
  date: string;
  items: MediaPreview;
}

export interface TimelineEventItem {
  type: "event";
  date: string;
  items: TimelineEvent;
}
export interface MediaItemGroup {
  type: "media_group";
  date: string;
  items: MediaPreview[];
}

// This represents an event, which is displayed individually
export interface EventDisplayItem {
  type: "event";
  date: string;
  event: TimelineEvent;
}

export type TimelineItem = TimelineMediaItem | TimelineEventItem;
export type TimelineDisplayItem = MediaItemGroup | EventDisplayItem;

export interface VersionUpdateInfo {
  update_check_enabled: boolean;
  current_version: string;
  latest_version?: string | null;
  latest_tag?: string | null;
  update_available?: boolean;
  release_url?: string | null;
  published_at?: string | null;
  checked_at?: string | null;
  repo?: string | null;
  error?: string | null;
}

export interface MediaDirectory {
  path: string;
  read_only?: boolean;
}

export interface AppConfig {
  general: {
    port: number;
    presentation_mode: boolean;
    enable_people: boolean;
    meme_mode: boolean;
    write_location_to_files: boolean;
    write_xmp_sidecars: boolean;
    tinge_executable: string;
    is_docker: boolean;
    is_binary: boolean;
    domain: string;
    person_relationship_max_nodes: number;
    thumb_dir_folder_size: number;
    data_dir: string;
    database_dir: string;
    omoide_dir: string;
    thumb_dir: string;
    media_dirs: MediaDirectory[];
    static_dir: string;
    models_dir: string;
    database_url: string;
    update_check_repo: string | null;
    update_check_cache_minutes: number;
    update_check_timeout_seconds: number;
    home_widgets: { id: string; enabled: boolean }[];
  };
  scan: {
    auto_scan: boolean;
    scan_interval_minutes: number;
    auto_clean_on_scan: boolean;
    auto_cleanup_without_review: boolean;
    auto_cleanup_grace_hours: number;
    auto_cluster_on_scan: boolean;
    auto_rotate: boolean;
    skip_thumbnails_on_scan: boolean;
    include_folders: string[];
    exclude_folders: string[];
    exclude_folder_patterns: string[];
    VIDEO_SUFFIXES: string[];
    IMAGE_SUFFIXES: string[];
  };
  ai: {
    clip_model_enum: (string | number)[];
    clip_model: string;
    clip_model_embedding_size: number;
    clip_model_pretrained: string;
    min_search_dist: number;
    min_similarity_dist: number;
  };
  tagging: {
    auto_tagging: boolean;
    use_default_tags: boolean;
    custom_tags: string[];
    backend: "clip" | "hybrid";
    photo_views: "center" | "full" | "multi";
    similarity_threshold: number;
    target_precision: number;
    learn_from_feedback: boolean;
    tag_descriptions: Record<string, string[]>;
    calibrated_thresholds: Record<string, Record<string, number>>;
    ram_model_path: string | null;
  };
  annotations: {
    enabled: boolean;
    inference_socket_path: string;
    inference_timeout_seconds: number;
    caption_profile_id: string;
    tags_profile_id: string;
  };
  repairs: {
    enabled: boolean;
    inference_socket_path: string;
    timeout_seconds: number;
    remove_text_profile_id: string;
    upscale_profile_id: string;
    remove_people_profile_id: string;
  };
  face_recognition: {
    face_detection_model: "buffalo_l" | "buffalo_s";
    preset: "strict" | "normal" | "loose" | "custom";
    face_recognition_min_confidence: number;
    existing_person_cosine_threshold: number;
    existing_person_min_cosine_margin: number;
    rerun_face_iou_dedupe_threshold: number;
    face_recognition_min_face_pixels: number;
    face_sharpness_filter_enabled: boolean;
    face_sharpness_min_variance: number;
    person_min_face_count: number;
    person_min_media_count: number;
    person_merge_search_k: number;
    person_cluster_max_l2_radius: number;
    person_merge_percent_similarity: number;
    cluster_batch_size: number;
    cluster_seed_min_det_score: number;
    cluster_seed_min_frontality: number;
    person_matching_max_prototypes: number;
    hdbscan_min_cluster_size: number;
    hdbscan_min_samples: number;
    hdbscan_cluster_selection_method: string;
    hdbscan_cluster_selection_epsilon: number;
    hdbscan_min_membership_probability: number;
    cw_threshold: number;
    cw_k_neighbors: number;
    cw_iterations: number;
    cw_min_member_similarity: number;
  };
  duplicates: {
    duplicate_auto_handling: string;
    duplicate_auto_keep_rule: string;
  };
  events: {
    events_enabled: boolean;
    event_gap_hours: number;
    event_min_media: number;
    preserve_renamed_on_rebuild: boolean;
  };
  video: {
    auto_convert: VideoConversionMode;
    convert_on_the_fly: boolean;
    auto_scene_detection: boolean;
    max_frames_per_video: number;
  };
  processors: {
    exif_processor_active: boolean;
    face_processor_active: boolean;
    image_embedding_processor_active: boolean;
    blur_processor_active: boolean;
    media_batch_size: number;
  };
}

// Profiles
export interface ProfileEntry {
  name: string;
  path: string;
}

export interface ProfileListResponse {
  active_path: string;
  profiles: ProfileEntry[];
}

export interface ProfileHealth {
  active_path: string;
  active_exists: boolean;
  has_db: boolean;
  has_thumbs: boolean;
}

export type VideoConversionMode = "off" | "keep_original" | "replace_original";

export type FacesSortBy = "id_desc" | "date_desc" | "date_asc";

export interface MissingGeoMedia extends MediaPreview {
  /** Why a location cannot be written into the file; null when it can. */
  write_block_reason: string | null;
}

export type MissingGeoSort = "latest" | "newest" | "oldest" | "path";

export type FolderWriteStatus = "writable" | "blocked" | "mixed";

export interface MissingGeoFolder {
  /** Forward-slash path, passed back as the `folder` filter. */
  path: string;
  name: string;
  /** 0 for a configured media directory. */
  depth: number;
  /** Un-located media in this folder and its subfolders. */
  media_count: number;
  /** null when locations are only stored in the database. */
  write_status: FolderWriteStatus | null;
  write_block_reason: string | null;
}

export interface MissingGeoFolders {
  folders: MissingGeoFolder[];
  write_to_files: boolean;
}

export interface ReviewMediaItem {
  id: number;
  filename: string;
  path: string;
  size: number;
  thumbnail_path: string | null;
  width: number | null;
  height: number | null;
  duration: number | null;
  inserted_at: string;
}

export type TimelineEntry = TimelineMediaItem | EventDisplayItem;

export interface ExifData {
  id?: number;
  media_id?: number;
  make?: string | null;
  model?: string | null;
  timestamp?: string | null;
  aperture?: string | null;
  exposure_time?: string | null;
  iso?: number | null;
  focal_length?: number | null;
  lat?: number | null;
  lon?: number | null;
  city?: string | null;
  country?: string | null;
}
