"use client";

import { useEffect, useState } from "react";

import {
  IcebergSizeCanvas,
  formatDimensionSummary,
} from "@/components/IcebergSizeCanvas";
import {
  fetchIcebergPhotos,
  uploadIcebergPhoto,
} from "@/lib/api";
import { dataStaleWarning, formatArea, formatDate, formatLatLon, formatSource } from "@/lib/format";
import { icebergSizeModel } from "@/lib/iceberg-3d";
import type { Iceberg, IcebergPhoto } from "@/lib/types";

interface BergPhotosSectionProps {
  icebergName: string;
}

function BergPhotosSection({ icebergName }: BergPhotosSectionProps) {
  const [photos, setPhotos] = useState<IcebergPhoto[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadErr, setLoadErr] = useState<string | null>(null);

  const [caption, setCaption] = useState("");
  const [nickname, setNickname] = useState("");
  const [uploadBusy, setUploadBusy] = useState(false);
  const [uploadErr, setUploadErr] = useState<string | null>(null);

  useEffect(() => {
    let cancel = false;
    setLoading(true);
    setLoadErr(null);

    fetchIcebergPhotos(icebergName, { limit: 24 })
      .then((r) => {
        if (!cancel) setPhotos(r.photos);
      })
      .catch(() => {
        if (!cancel) setLoadErr("Could not load community photos.");
      })
      .finally(() => {
        if (!cancel) setLoading(false);
      });

    return () => {
      cancel = true;
    };
  }, [icebergName]);

  async function onPickFile(files: FileList | null) {
    const file = files?.[0];
    if (!file) return;
    setUploadErr(null);
    setUploadBusy(true);
    try {
      const created = await uploadIcebergPhoto(icebergName, file, {
        caption,
        nickname,
      });
      setPhotos((prev) => [created, ...prev]);
      setCaption("");
      setNickname("");
    } catch (e) {
      setUploadErr(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setUploadBusy(false);
    }
  }

  return (
    <div className="mt-6 border-t border-border pt-4">
      <div className="eyebrow">Community photos</div>
      <p className="mt-2 text-xs leading-relaxed text-ink-light">
        User-contributed sightings (JPEG, PNG, or WebP). These are not satellite SAR products; uploads
        are checked for size and basic image validity only on this MVP.
      </p>

      {loading && <p className="mt-3 text-xs text-ink-light">Loading photos…</p>}
      {loadErr && <p className="mt-3 text-xs text-amber-800">{loadErr}</p>}

      {photos.length > 0 ? (
        <ul className="mt-4 flex flex-wrap gap-3">
          {photos.map((p) => (
            <li key={p.id} className="max-w-[12rem] text-xs">
              <div className="overflow-hidden rounded border border-border shadow-sm">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={p.url}
                  alt={p.caption || "Iceberg sighting"}
                  loading="lazy"
                  className="mx-auto block max-h-32 w-auto bg-ocean-light/30 object-contain"
                />
              </div>
              <p className="mt-1 text-ink-light">
                {p.nickname ? (
                  <>
                    <span className="font-medium text-ink">{p.nickname}</span>
                    <span>{` · ${formatDate(p.created_at)}`}</span>
                  </>
                ) : (
                  formatDate(p.created_at)
                )}
              </p>
              {p.caption && <p className="mt-0.5 text-ink">{p.caption}</p>}
            </li>
          ))}
        </ul>
      ) : (
        !loading &&
        !loadErr && (
          <p className="mt-3 text-xs text-ink-light">No community photos yet for this iceberg.</p>
        )
      )}

      <div className="mt-4 space-y-2 rounded border border-dashed border-border bg-ocean-light/20 p-3">
        <span className="block text-xs font-medium text-ink">Add your photo</span>
        <div className="flex flex-wrap gap-2">
          <input
            aria-label="Optional caption"
            className="min-w-[8rem] flex-1 rounded border border-border bg-white px-2 py-1 text-xs text-ink"
            placeholder="Caption (optional)"
            value={caption}
            maxLength={500}
            onChange={(e) => setCaption(e.target.value)}
          />
          <input
            aria-label="Optional nickname"
            className="min-w-[6rem] flex-1 rounded border border-border bg-white px-2 py-1 text-xs text-ink"
            placeholder="Nickname (optional)"
            value={nickname}
            maxLength={80}
            onChange={(e) => setNickname(e.target.value)}
          />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="cursor-pointer rounded border border-ocean-dark bg-ocean-dark px-3 py-1.5 text-xs text-white hover:opacity-90">
            Choose image
            <input
              accept="image/jpeg,image/png,image/webp"
              className="sr-only"
              disabled={uploadBusy}
              type="file"
              onChange={(e) => void onPickFile(e.target.files)}
            />
          </label>
          {uploadBusy ? <span className="text-xs text-ink-light">Uploading…</span> : null}
        </div>
        {uploadErr && <p className="text-xs text-red-700">{uploadErr}</p>}
      </div>
    </div>
  );
}

interface IcebergSizeModalProps {
  iceberg: Iceberg | null;
  onClose: () => void;
}

export default function IcebergSizeModal({ iceberg, onClose }: IcebergSizeModalProps) {
  useEffect(() => {
    if (!iceberg) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [iceberg, onClose]);

  if (!iceberg?.latest_observation) return null;

  const obs = iceberg.latest_observation;
  const { dimensions, scales } = icebergSizeModel(
    obs.area_sqnm,
    obs.length_nm ?? null,
    obs.width_nm ?? null,
  );
  const stale = dataStaleWarning(obs.observed_at);
  const isMetno = obs.source === "metno" || /^NA-\d{8}-/.test(iceberg.name);

  return (
    <div
      className="fixed inset-0 z-[1000] flex items-center justify-center bg-ink/40 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="berg-size-title"
      onClick={onClose}
    >
      <div
        className="card max-h-[90vh] w-full max-w-lg overflow-y-auto p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <div className="eyebrow">Relative scale</div>
            <h2 id="berg-size-title" className="mt-1 font-serif text-2xl text-ink">
              {iceberg.name}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-border px-3 py-1 text-sm text-ink-light hover:bg-ocean/light"
          >
            Close
          </button>
        </div>

        <p className="mt-3 text-sm text-ink-light">
          The block grows to match inferred dimensions from satellite footprint and length.
          Drag to orbit — scale is comparative, not a nautical chart.
        </p>

        {stale && (
          <div
            className={`mt-3 rounded px-3 py-2 text-xs ${
              stale.level === "danger"
                ? "bg-red-50 text-red-700"
                : "bg-amber-50 text-amber-700"
            }`}
          >
            ⚠ {stale.text}
          </div>
        )}

        <div className="mt-4">
          <IcebergSizeCanvas scales={scales} icebergKey={iceberg.name} />
        </div>

        <p className="mt-3 text-xs leading-relaxed text-ink-light">{formatDimensionSummary(dimensions)}</p>

        <dl className="mt-4 space-y-2 border-t border-border pt-4 text-sm">
          <div className="flex justify-between gap-4">
            <dt className="text-ink-light">Area</dt>
            <dd className="text-ink">{formatArea(obs.area_sqnm)}</dd>
          </div>
          <div className="flex justify-between gap-4">
            <dt className="text-ink-light">Position</dt>
            <dd className="text-ink">{formatLatLon(obs.latitude, obs.longitude)}</dd>
          </div>
          <div className="flex justify-between gap-4">
            <dt className="text-ink-light">Observed</dt>
            <dd className="text-ink">{formatDate(obs.observed_at)}</dd>
          </div>
          <div className="flex justify-between gap-4">
            <dt className="text-ink-light">Source</dt>
            <dd className="text-ink">{formatSource(obs.source)}</dd>
          </div>
        </dl>

        {(isMetno || obs.data_note) && (
          <div className="mt-4 space-y-2 rounded border border-border bg-ocean-light/40 p-3 text-xs text-ink-light">
            <p className="font-medium text-ink">Data quality notes</p>
            {isMetno && (
              <p>
                <span className="font-medium">Synthetic ID:</span> This berg&apos;s name is derived
                from its first-detected position and date — met.no SAR data carries no persistent
                iceberg identifier. The same physical berg may appear under a different name if
                re-detected after drifting.
              </p>
            )}
            {obs.data_note && (
              <p>
                <span className="font-medium">Linked track:</span> {obs.data_note}. Consecutive
                weekly positions were matched by proximity (≤ 55 nm), not a continuous satellite
                fix. Drift path is an estimate.
              </p>
            )}
          </div>
        )}

        <BergPhotosSection icebergName={iceberg.name} />
      </div>
    </div>
  );
}
