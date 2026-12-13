import type {
  Iceberg,
  IcebergListResponse,
  IcebergPhoto,
  ModelCard,
  Observation,
  PhotosListResponse,
} from "./types";

/**
 * Base origin for backend calls. On the server we talk to the API directly; in
 * the browser we go through Next's rewrite proxy at `/api/*` so we never have
 * to worry about CORS.
 */
const SERVER_API_ORIGIN =
  process.env.API_ORIGIN || process.env.NEXT_PUBLIC_API_ORIGIN || "http://127.0.0.1:8000";

function apiUrl(path: string): string {
  if (typeof window === "undefined") {
    return `${SERVER_API_ORIGIN}${path}`;
  }
  return path;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(apiUrl(path), {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(`API ${path} failed: ${response.status} ${response.statusText}`);
  }
  return (await response.json()) as T;
}

export async function fetchIcebergs(): Promise<IcebergListResponse> {
  return request<IcebergListResponse>("/api/icebergs");
}

export type IcebergsResult =
  | { status: "ok"; data: IcebergListResponse }
  | { status: "error"; message: string };

/** The latest scan, or why it could not be loaded, for pages that show either. */
export async function loadIcebergs(): Promise<IcebergsResult> {
  try {
    return { status: "ok", data: await fetchIcebergs() };
  } catch (err) {
    return { status: "error", message: err instanceof Error ? err.message : String(err) };
  }
}

export async function fetchIceberg(name: string): Promise<Iceberg> {
  return request<Iceberg>(`/api/icebergs/${encodeURIComponent(name)}`);
}

export async function fetchObservations(name: string): Promise<Observation[]> {
  return request<Observation[]>(`/api/icebergs/${encodeURIComponent(name)}/observations`);
}

export async function fetchIcebergPhotos(
  name: string,
  options?: { limit?: number },
): Promise<PhotosListResponse> {
  const q =
    options?.limit !== undefined ? `?limit=${Math.min(100, Math.max(1, options.limit))}` : "";
  return request<PhotosListResponse>(
    `/api/icebergs/${encodeURIComponent(name)}/photos${q}`,
  );
}

export async function fetchModelCard(): Promise<ModelCard> {
  return request<ModelCard>("/api/classify/model");
}

async function apiErrorDetail(response: Response): Promise<string> {
  try {
    const raw = await response.json();
    if (raw && typeof raw === "object" && "detail" in raw) {
      const d = (raw as { detail: unknown }).detail;
      if (typeof d === "string") return d;
      if (Array.isArray(d)) return JSON.stringify(d);
    }
  } catch {
    /* ignore */
  }
  return response.statusText || "Request failed";
}

export async function uploadIcebergPhoto(
  name: string,
  file: File,
  meta?: { caption?: string; nickname?: string },
): Promise<IcebergPhoto> {
  const formData = new FormData();
  formData.append("file", file);
  if (meta?.caption?.trim()) formData.append("caption", meta.caption.trim());
  if (meta?.nickname?.trim()) formData.append("nickname", meta.nickname.trim());

  const response = await fetch(
    apiUrl(`/api/icebergs/${encodeURIComponent(name)}/photos`),
    {
      method: "POST",
      body: formData,
      cache: "no-store",
    },
  );

  if (!response.ok) {
    const detail = await apiErrorDetail(response);
    throw new Error(detail || `Upload failed (${response.status})`);
  }

  return (await response.json()) as IcebergPhoto;
}
