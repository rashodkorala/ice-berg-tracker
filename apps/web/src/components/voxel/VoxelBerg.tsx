"use client";

import { useLayoutEffect, useMemo, useRef } from "react";
import { Color, Matrix4, type InstancedMesh } from "three";

import type { VoxelBergModel } from "@/lib/voxel-berg";

// Ice at the waterline is bluer and darker than the wind-scoured top.
const WATERLINE_ICE = new Color("#9fbfd8");
const SUMMIT_ICE = new Color("#f8fbfd");

/** Draws a voxel berg centred on the origin, with the waterline at y = 0. */
export function VoxelBerg({
  model,
  position = [0, 0, 0],
}: {
  model: VoxelBergModel;
  position?: [number, number, number];
}) {
  const mesh = useRef<InstancedMesh>(null);
  const { blockM, sinkM, cellsX, cellsZ, voxels } = model;

  const colors = useMemo(
    () =>
      voxels.map((v, index) => {
        // A faint per-block jitter keeps large faces from reading as flat plastic.
        const jitter = (((index * 2654435761) >>> 0) % 1000) / 1000 - 0.5;
        const t = Math.min(1, Math.max(0, v.height * 0.85 + 0.15 + jitter * 0.08));
        return WATERLINE_ICE.clone().lerp(SUMMIT_ICE, t);
      }),
    [voxels],
  );

  useLayoutEffect(() => {
    const target = mesh.current;
    if (!target) return;
    const matrix = new Matrix4();
    voxels.forEach((v, index) => {
      matrix
        .makeScale(blockM, blockM, blockM)
        .setPosition(
          (v.x - cellsX / 2 + 0.5) * blockM,
          (v.y + 0.5) * blockM - sinkM,
          (v.z - cellsZ / 2 + 0.5) * blockM,
        );
      target.setMatrixAt(index, matrix);
      target.setColorAt(index, colors[index]);
    });
    target.instanceMatrix.needsUpdate = true;
    if (target.instanceColor) target.instanceColor.needsUpdate = true;
    target.computeBoundingSphere();
  }, [voxels, colors, blockM, sinkM, cellsX, cellsZ]);

  return (
    <instancedMesh
      key={voxels.length}
      ref={mesh}
      args={[undefined, undefined, voxels.length]}
      position={position}
      castShadow
      receiveShadow
    >
      <boxGeometry args={[1, 1, 1]} />
      <meshStandardMaterial roughness={0.55} metalness={0} flatShading />
    </instancedMesh>
  );
}
