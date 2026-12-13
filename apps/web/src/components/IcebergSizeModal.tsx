"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { fetchIcebergPhotos, uploadIcebergPhoto } from "@/lib/api";
import { dataStaleWarning, formatArea, formatDate, formatDateTime, formatFeed, formatLatLon } from "@/lib/format";
import { SHIP_LENGTH_M, bergSize, formatHeightRange, formatLength, pitchComparison } from "@/lib/iceberg-size";
import type { Iceberg, IcebergPhoto } from "@/lib/types";

const IcebergSizeCanvas = dynamic(
  () => import("@/components/IcebergSizeCanvas").then((m) => m.IcebergSizeCanvas),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-[min(340px,48vh)] w-full items-center justify-center rounded-lg bg-[#eef2f7] text-sm text-ink-light">
        Loading the 3D view
      </div>
    ),
  },
);

function BergPhotosSection({ icebergName }: { icebergName: string }) {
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
        if (!cancel) setLoadErr("Photos could not be loaded. Close this view and open it again to retry.");
      })
      .finally(() => {
        if (!cancel) setLoading(false);
      });

    return () => {
      cancel = true;
    };
  }, [icebergName]);

  async function onPickFile(input: HTMLInputElement) {
    const file = input.files?.[0];
    if (!file) return;
    setUploadErr(null);
    setUploadBusy(true);
    try {
      const created = await uploadIcebergPhoto(icebergName, file, { caption, nickname });
      setPhotos((prev) => [created, ...prev]);
      setCaption("");
      setNickname("");
    } catch (e) {
      setUploadErr(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setUploadBusy(false);
      // Let the same file be picked again after a failed upload.
      input.value = "";
    }
  }

  return (
    <section className="mt-6 border-t border-border pt-5" aria-labelledby="berg-photos-title">
      <h3 id="berg-photos-title" className="text-base font-semibold text-ink">
        Photos from visitors
      </h3>
      <p className="mt-1 text-sm text-ink-light">
        Seen this berg from a boat or the shore? Add a photo. Photos come from people, not the satellite.
      </p>

      {loading && <p className="mt-3 text-sm text-ink-light">Loading photos</p>}
      {loadErr && <p className="mt-3 text-sm text-amber-900">{loadErr}</p>}
      {!loading && !loadErr && photos.length === 0 && (
        <p className="mt-3 text-sm text-ink-light">No photos of this berg yet.</p>
      )}

      {photos.length > 0 && (
        <ul className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
          {photos.map((p) => (
            <li key={p.id} className="text-xs">
              <div className="overflow-hidden rounded-md border border-border bg-ocean-light">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={p.url}
                  alt={p.caption || "Visitor photo of this iceberg"}
                  loading="lazy"
                  className="aspect-[4/3] w-full object-cover"
                />
              </div>
              {p.caption && <p className="mt-1 text-ink">{p.caption}</p>}
              <p className="mt-0.5 text-ink-light">
                {p.nickname ? `${p.nickname}, ${formatDate(p.created_at)}` : formatDate(p.created_at)}
              </p>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-4 space-y-3 rounded-lg bg-paper p-3">
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="block text-xs font-medium text-ink-light">
            Caption (optional)
            <input
              className="mt-1 block min-h-10 w-full rounded-md border border-border bg-white px-2.5 text-sm text-ink"
              value={caption}
              maxLength={500}
              onChange={(e) => setCaption(e.target.value)}
            />
          </label>
          <label className="block text-xs font-medium text-ink-light">
            Your name (optional)
            <input
              className="mt-1 block min-h-10 w-full rounded-md border border-border bg-white px-2.5 text-sm text-ink"
              value={nickname}
              maxLength={80}
              onChange={(e) => setNickname(e.target.value)}
            />
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label
            className={`button-primary cursor-pointer focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-ocean ${
              uploadBusy ? "pointer-events-none opacity-60" : ""
            }`}
          >
            {uploadBusy ? "Uploading" : "Choose a photo"}
            <input
              accept="image/jpeg,image/png,image/webp"
              className="sr-only"
              disabled={uploadBusy}
              type="file"
              onChange={(e) => void onPickFile(e.currentTarget)}
            />
          </label>
          <span className="text-xs text-ink-light">JPEG, PNG or WebP</span>
        </div>
        {uploadErr && (
          <p role="alert" className="text-sm text-red-800">
            {uploadErr}
          </p>
        )}
      </div>
    </section>
  );
}

function Fact({ label, children, note }: { label: string; children: React.ReactNode; note?: string }) {
  return (
    <div>
      <dt className="text-xs text-ink-light">{label}</dt>
      <dd className="mt-0.5 font-medium tabular-nums text-ink">{children}</dd>
      {note && <dd className="mt-0.5 text-xs text-ink-light">{note}</dd>}
    </div>
  );
}

interface IcebergSizeModalProps {
  iceberg: Iceberg | null;
  onClose: () => void;
}

export default function IcebergSizeModal({ iceberg, onClose }: IcebergSizeModalProps) {
  const closeButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!iceberg) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", onKey);
    closeButton.current?.focus();
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      opener?.focus();
    };
  }, [iceberg, onClose]);

  if (!iceberg?.latest_observation) return null;

  const obs = iceberg.latest_observation;
  const size = bergSize(obs);
  const stale = dataStaleWarning(obs.observed_at);

  // A portal, so the map's stacking context cannot put the navbar above the dialog.
  return createPortal(
    <div
      className="fixed inset-0 z-[1000] flex items-end justify-center bg-ink/50 sm:items-center sm:p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="berg-title"
      onClick={onClose}
    >
      <div
        className="max-h-[92dvh] w-full max-w-xl overflow-y-auto rounded-t-2xl bg-white p-5 shadow-2xl sm:rounded-2xl sm:p-6"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <h2 id="berg-title" className="text-2xl font-semibold tracking-tight text-ink">
              {size.sizeClass?.name ?? "Iceberg"}
            </h2>
            <p className="mt-1 break-words font-mono text-xs text-ink-light">{iceberg.name}</p>
          </div>
          <button
            ref={closeButton}
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="-mr-2 -mt-1 flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-ink-light transition-colors hover:bg-paper hover:text-ink"
          >
            <svg viewBox="0 0 20 20" className="h-5 w-5" aria-hidden="true">
              <path d="M5 5l10 10M15 5L5 15" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
            </svg>
          </button>
        </div>

        {stale && (
          <p
            className={`mt-3 rounded-md px-3 py-2 text-sm ${
              stale.level === "danger" ? "bg-red-50 text-red-800" : "bg-amber-50 text-amber-900"
            }`}
          >
            {stale.text}
          </p>
        )}

        <div className="mt-4">
          {size.footprint && size.sizeClass ? (
            <>
              <IcebergSizeCanvas footprint={size.footprint} sizeClass={size.sizeClass} seedKey={iceberg.name} />
              <p className="mt-2 text-xs leading-relaxed text-ink-light">
                Drawn to scale beside a {SHIP_LENGTH_M} m container ship. The length and footprint area are the
                radar&rsquo;s; the outline is an ellipse that matches them, and the height is the middle of the
                size class. The real shape is unknown. Drag to turn it.
              </p>
            </>
          ) : (
            <p className="rounded-lg bg-paper p-4 text-sm text-ink-light">
              No 3D view: the radar did not report both a length and an area for this detection.
            </p>
          )}
        </div>

        <dl className="mt-5 grid grid-cols-2 gap-x-6 gap-y-4 border-t border-border pt-5">
          <Fact label="Length" note="Measured by radar">
            {size.lengthM != null ? formatLength(size.lengthM) : "Not measured"}
          </Fact>
          <Fact
            label="Footprint"
            note={size.areaM2 != null ? pitchComparison(size.areaM2) : undefined}
          >
            {formatArea(obs.area_sqnm)}
          </Fact>
          <div className="col-span-2">
            <Fact label="Height above water" note="Estimated from length, using International Ice Patrol size classes">
              {size.sizeClass ? formatHeightRange(size.sizeClass) : "Unknown without a length"}
            </Fact>
          </div>
          <div className="col-span-2 sm:col-span-1">
            <Fact label="Seen">{formatDateTime(obs.observed_at)}</Fact>
          </div>
          <div className="col-span-2 sm:col-span-1">
            <Fact label="Satellite">{formatFeed(obs.feed)}</Fact>
          </div>
          <div className="col-span-2">
            <Fact label="Position">{formatLatLon(obs.latitude, obs.longitude)}</Fact>
          </div>
        </dl>

        <p className="mt-5 rounded-lg bg-paper p-3 text-xs leading-relaxed text-ink-light">
          This is one detection, named from its date and position. The satellite cannot tell whether a berg seen
          next week is the same one, so each week&rsquo;s detections stand alone.
        </p>

        <BergPhotosSection icebergName={iceberg.name} />
      </div>
    </div>,
    document.body,
  );
}
