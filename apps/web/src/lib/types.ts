export type IcebergStatus = "tracked" | "grounded" | "disintegrated";

/** The Copernicus detection feed that saw a berg: Sentinel-1 IW or EW, or RADARSAT (rcm). */
export type Feed = "iw" | "ew" | "rcm";

export interface LatestObservation {
  latitude: number;
  longitude: number;
  observed_at: string;
  area_sqnm: number | null;
  length_nm?: number | null;
  width_nm?: number | null;
  source?: string | null;
  feed: Feed;
}

export interface Iceberg {
  name: string;
  status: IcebergStatus;
  source_glacier: string | null;
  original_calving_date: string | null;
  latest_observation: LatestObservation | null;
  created_at: string | null;
  updated_at: string | null;
}

/** A scan: everything one feed published with a window ending on one UTC date. */
export interface ScanKey {
  feed: Feed;
  /** Midnight UTC of the date the scan's window ended. */
  scan_date: string;
}

export interface IcebergListResponse {
  count: number;
  icebergs: Iceberg[];
  /** The scan the list is drawn from: null while none is registered, absent from an API older than daily scans. */
  scan?: ScanKey | null;
}

export interface GeoPoint {
  type: "Point";
  coordinates: [number, number];
}

export interface Observation {
  iceberg_name: string;
  observed_at: string;
  location: GeoPoint;
  length_nm: number | null;
  width_nm: number | null;
  area_sqnm: number | null;
  source: string;
  feed: Feed;
}

export interface IcebergPhoto {
  id: string;
  iceberg_name: string;
  url: string;
  content_type: string;
  byte_size: number;
  caption: string | null;
  nickname: string | null;
  created_at: string;
}

export interface PhotosListResponse {
  photos: IcebergPhoto[];
}

/** Cross-validation log loss and accuracy: mean and standard deviation across folds. */
export interface CvScore {
  log_loss_mean: number;
  log_loss_std: number;
  accuracy_mean: number;
  accuracy_std: number;
}

export interface FoldScore {
  log_loss: number;
  accuracy: number;
}

/** Out-of-fold predictions at a 0.5 threshold, summed over the folds. */
export interface Confusion {
  ship_as_ship: number;
  ship_as_iceberg: number;
  iceberg_as_ship: number;
  iceberg_as_iceberg: number;
}

export interface VariantResult extends CvScore {
  name: string;
  label: string;
  blocks: number;
  dropout: number;
  augment: boolean;
  diff_channel: boolean;
  tta: boolean;
  best_epochs: number[];
  seconds: number;
  confusion: Confusion;
}

/** Per-epoch loss for one fold: training chips, and the slice held back for early stopping. */
export interface LearningCurve {
  train_loss: number[];
  stop_loss: number[];
}

/** What the served classifier is and how well it did (GET /api/classify/model). */
export interface ModelCard {
  model_version: string;
  trained_at: string;
  onnx_sha256: string;
  onnx_bytes: number;
  input: string;
  output: string;
  final_training: { chips: number; epochs: number; parity_max_abs_diff: number };
  synthetic_check_probability: number;
  chosen_variant: string;
  n_chips: number;
  n_icebergs: number;
  n_folds: number;
  baselines: { prior: CvScore; logistic: CvScore };
  variants: VariantResult[];
  chosen_folds: FoldScore[];
  confusion: Confusion;
  learning_curves: LearningCurve[];
}
