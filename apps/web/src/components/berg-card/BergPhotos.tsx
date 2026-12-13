"use client";

import { useEffect, useState } from "react";

import { fetchIcebergPhotos, uploadIcebergPhoto } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { IcebergPhoto } from "@/lib/types";

const FIELD =
  "mt-1 block min-h-11 w-full rounded-[4px] border border-rule bg-paper px-2.5 font-sans text-sm normal-case tracking-normal text-char";

/** Visitors' photos of one berg, and the form to add one. */
export function BergPhotos({ icebergName }: { icebergName: string }) {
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
        if (!cancel) setLoadErr("Photos could not be loaded. Close this card and open it again to retry.");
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
    <section className="mt-6 border-t-[1.5px] border-char pt-4" aria-labelledby="berg-photos-title">
      <h3 id="berg-photos-title" className="mono-label text-char">
        Photos from visitors
      </h3>
      <p className="mt-2 max-w-xl text-[15px] leading-relaxed text-char">
        Seen this berg from a boat or the shore? Add a photo. Photos come from people, not the satellite.
      </p>

      {loading && (
        <p role="status" className="mt-3 text-sm text-muted">
          Loading photos
        </p>
      )}
      {loadErr && (
        <p role="alert" className="mt-3 text-sm text-char">
          {loadErr}
        </p>
      )}
      {!loading && !loadErr && photos.length === 0 && <p className="mt-3 text-sm text-muted">No photos of this berg yet.</p>}

      {photos.length > 0 && (
        <ul className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          {photos.map((p) => (
            <li key={p.id} className="text-xs">
              <div className="overflow-hidden border-[1.5px] border-char bg-paper-2 p-1">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={p.url}
                  alt={p.caption || "Visitor photo of this iceberg"}
                  loading="lazy"
                  className="aspect-[4/3] w-full object-cover"
                />
              </div>
              {p.caption && <p className="mt-1.5 text-sm text-char">{p.caption}</p>}
              <p className="mono-label mt-1 text-[10px] text-muted">
                {p.nickname ? `${p.nickname} · ${formatDate(p.created_at)}` : formatDate(p.created_at)}
              </p>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-4 space-y-3 border-t border-rule pt-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="mono-label block text-[10px] text-muted">
            Caption (optional)
            <input className={FIELD} value={caption} maxLength={500} onChange={(e) => setCaption(e.target.value)} />
          </label>
          <label className="mono-label block text-[10px] text-muted">
            Your name (optional)
            <input className={FIELD} value={nickname} maxLength={80} onChange={(e) => setNickname(e.target.value)} />
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label
            className={`pill-dark cursor-pointer focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-ink ${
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
          <span className="mono-label text-[10px] text-muted">JPEG, PNG or WebP</span>
        </div>
        {uploadErr && (
          <p role="alert" className="text-sm text-char">
            {uploadErr}
          </p>
        )}
      </div>
    </section>
  );
}
