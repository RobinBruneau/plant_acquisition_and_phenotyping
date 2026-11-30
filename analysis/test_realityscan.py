"""End-to-end check of the RealityScan path (for us, not part of pytest: needs RealityScan and real images).

Usage:
    python test_realityscan.py ACQ_DIR WORK_DIR [--quality Ultra]

ACQ_DIR is an acquisition (only its image/ is read). WORK_DIR/<acq name>/ gets links to its images and is reconstructed
with reconstruct_rs.py (skipped if already done there), then the RealityScan mesh is projected with the RealityScan
cameras (reproject_check.load_cameras on cameras_rs/) into every aligned view:
  - overlays (red = projected vertices) in WORK_DIR/<acq name>/reprojection_check/
  - per view, the shift (search +-40 px) that best puts green mesh vertices on green image pixels.
PASS when every view prefix has one focal length (one calibration group) and the median best shift is within
--tolerance pixels (a convention error gives a large or systematic shift).
"""
import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from filter_green import green_vertex_mask
from mesh_io import load_mesh
from reconstruct_rs import calibration_groups
from reproject_check import _find_image, load_cameras, project

HERE = Path(__file__).resolve().parent


def best_shift(uv, green_image, radius=40, step=2):
    """2D shift (pixels) maximizing the share of projected points that land on green pixels."""
    h, w = green_image.shape

    def hits(d):
        q = np.round(uv + d).astype(int)
        return green_image[np.clip(q[:, 1], 0, h - 1), np.clip(q[:, 0], 0, w - 1)].mean()

    shifts = [(dx, dy) for dx in range(-radius, radius + 1, step) for dy in range(-radius, radius + 1, step)]
    return np.array(max(shifts, key=hits)), hits((0, 0))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("acq_dir", type=Path)
    parser.add_argument("work_dir", type=Path)
    parser.add_argument("--quality", default="3")
    parser.add_argument("--tolerance", type=float, default=3.0, help="max median shift in pixels (default: 3)")
    args = parser.parse_args()

    acq = (args.work_dir / args.acq_dir.name).resolve()
    (acq / "image").mkdir(parents=True, exist_ok=True)
    for photo in sorted((args.acq_dir / "image").glob("*.png")):
        if not (acq / "image" / photo.name).exists():
            (acq / "image" / photo.name).symlink_to(photo.resolve())
    if not (acq / "cameras_rs").exists():
        subprocess.run([sys.executable, str(HERE / "reconstruct_rs.py"), str(acq), "--quality", args.quality], check=True)
    subprocess.run([sys.executable, str(HERE / "reproject_check.py"), str(acq / "mesh.ply"), str(acq / "cameras_rs"),
                    str(acq / "image"), str(acq / "reprojection_check")], check=True, stdout=subprocess.DEVNULL)

    vertices, colors, _ = load_mesh(acq / "mesh.ply")
    points = vertices[green_vertex_mask(colors)]
    points = points[np.random.default_rng(0).choice(len(points), min(20000, len(points)), replace=False)]
    cameras, unaligned = load_cameras(acq / "cameras_rs")
    shifts = []
    for cam in cameras:
        image = np.asarray(Image.open(_find_image(acq / "image", cam["label"])).convert("RGB")) / 255.0
        green = green_vertex_mask(image.reshape(-1, 3)).reshape(image.shape[:2])
        uv, _ = project(points, cam["world_to_cam"], cam["calib"])
        shift, hit = best_shift(uv, green)
        shifts.append(shift)
        print(f"{cam['label']}: green hit {hit:.2f}, best shift {shift.tolist()}")
    # one calibration group per view prefix (side_, top_): every view of a prefix must share the same focal length
    focals = calibration_groups(acq / "cameras_rs")
    groups_ok = all(len(v) == 1 for v in focals.values())
    print("calibration groups: " + ", ".join(f"{k}: {len(v)} focal(s)" for k, v in sorted(focals.items())))
    norms = np.linalg.norm(shifts, axis=1)
    print(f"\n{len(cameras)} aligned, {len(unaligned)} not aligned {unaligned}")
    print(f"best shift: median {np.median(norms):.1f} px, max {norms.max():.1f} px, mean vector {np.mean(shifts, 0).round(1).tolist()}")
    print(f"overlays: {acq / 'reprojection_check'}")
    ok = np.median(norms) <= args.tolerance and groups_ok
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
