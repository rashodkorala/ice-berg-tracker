export type IcebergStatus = "tracked" | "grounded" | "disintegrated";

export interface LatestObservation {
  latitude: number;
  longitude: number;
  observed_at: string;
  area_sqnm: number | null;
  length_nm?: number | null;
  width_nm?: number | null;
  source?: string | null;
  data_note?: string | null;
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

export interface IcebergListResponse {
  count: number;
  icebergs: Iceberg[];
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
  raw_data?: Record<string, unknown> | null;
}

/** Vertex along an iceberg track (ordered oldest → newest on the wire). */
export interface TrackPoint {
  latitude: number;
  longitude: number;
  observed_at: string;
}

export interface IcebergTrack {
  iceberg_name: string;
  points: TrackPoint[];
}

export interface TracksResponse {
  tracks: IcebergTrack[];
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
