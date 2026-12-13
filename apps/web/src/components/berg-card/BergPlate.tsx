"use client";

import { useEffect, useRef, useState } from "react";
import * as THREE from "three";

import { buildPlate, seedFromString, type PlateMark } from "@/lib/berg-plate";
import { SHIP_LENGTH_M, formatLength, type Footprint, type SizeClass } from "@/lib/iceberg-size";

import styles from "./berg-card.module.css";

// The camera's starting view, from the approved mockup: a quarter turn off the berg's long side,
// looking down at about 29 degrees.
const YAW = -0.42;
const PITCH = 0.5;
const ZOOM = 1.45;
const FOV_DEG = 22;
const DRAG_RADIANS_PER_PX = 0.01;

/**
 * The berg card's 3D plate. It renders only when something changes (a drag or a resize), so it
 * costs nothing while it sits still on a phone.
 */
export function BergPlate({ footprint, sizeClass, seedKey }: {
  footprint: Footprint;
  sizeClass: SizeClass;
  seedKey: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const labels = useRef<Record<PlateMark["key"], HTMLDivElement | null>>({ length: null, ship: null });
  const [failed, setFailed] = useState(false);
  const { lengthM, widthM } = footprint;
  const heightM = sizeClass.modelHeightM;

  useEffect(() => {
    const el = host.current;
    if (!el) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      setFailed(true);
      return;
    }
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    renderer.domElement.className = styles.plateCanvas;
    el.prepend(renderer.domElement);

    const plate = buildPlate({ lengthM, widthM, heightM, seed: seedFromString(seedKey) });
    const scene = new THREE.Scene();
    scene.add(...plate.lights, plate.world);
    plate.world.rotation.y = YAW;
    plate.world.updateMatrixWorld();

    // Frame the whole plate, grid included, from the starting yaw.
    const box = new THREE.Box3().setFromObject(plate.world);
    const centre = box.getCenter(new THREE.Vector3());
    const distance = box.getBoundingSphere(new THREE.Sphere()).radius * ZOOM;
    const camera = new THREE.PerspectiveCamera(FOV_DEG, 1, distance / 50, distance * 10);
    camera.position.set(
      centre.x + Math.cos(PITCH) * distance * 0.72,
      Math.sin(PITCH) * distance,
      centre.z + Math.cos(PITCH) * distance * 0.72,
    );
    camera.lookAt(centre.x, 0, centre.z);

    const projected = new THREE.Vector3();
    const draw = () => {
      renderer.render(scene, camera);
      const w = el.clientWidth;
      const h = el.clientHeight;
      for (const mark of plate.marks) {
        const label = labels.current[mark.key];
        if (!label) continue;
        projected.copy(mark.at).applyMatrix4(plate.world.matrixWorld).project(camera);
        label.style.left = `${((projected.x + 1) / 2) * w}px`;
        label.style.top = `${((1 - projected.y) / 2) * h}px`;
      }
    };

    let frame = 0;
    const requestDraw = () => {
      if (!frame) frame = requestAnimationFrame(() => {
        frame = 0;
        draw();
      });
    };

    const fit = () => {
      const w = el.clientWidth;
      const h = el.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      draw();
    };
    const resize = new ResizeObserver(fit);
    resize.observe(el);
    fit();

    // Drag sideways to turn the plate. Vertical drags stay with the page (touch-action: pan-y).
    let dragX: number | null = null;
    const onDown = (e: PointerEvent) => {
      dragX = e.clientX;
      el.setPointerCapture(e.pointerId);
    };
    const onMove = (e: PointerEvent) => {
      if (dragX === null) return;
      plate.world.rotation.y += (e.clientX - dragX) * DRAG_RADIANS_PER_PX;
      dragX = e.clientX;
      plate.world.updateMatrixWorld();
      requestDraw();
    };
    const onUp = () => {
      dragX = null;
    };
    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointermove", onMove);
    el.addEventListener("pointerup", onUp);
    el.addEventListener("pointercancel", onUp);

    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointermove", onMove);
      el.removeEventListener("pointerup", onUp);
      el.removeEventListener("pointercancel", onUp);
      plate.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [lengthM, widthM, heightM, seedKey]);

  if (failed) {
    return (
      <div className={styles.plateFallback}>
        The 3D view needs WebGL, which this browser has turned off.
      </div>
    );
  }

  return (
    <div
      ref={host}
      className={styles.plate}
      role="img"
      aria-label={`Illustrative 3D model of a ${sizeClass.name.toLowerCase()} beside a ${SHIP_LENGTH_M} m container ship. Drag sideways to turn it.`}
    >
      <div ref={(d) => { labels.current.length = d; }} className={styles.dim} aria-hidden="true">
        {formatLength(lengthM)}
      </div>
      <div ref={(d) => { labels.current.ship = d; }} className={styles.dim} aria-hidden="true">
        Ship · {SHIP_LENGTH_M} m
      </div>
    </div>
  );
}
