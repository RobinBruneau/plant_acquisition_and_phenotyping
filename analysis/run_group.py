"""Run the analysis pipeline on every acquisition of a group (study) folder.

Usage (any Python 3, no dependency; each step runs in the conda env --env):
    python run_group.py GROUP_DIR [--metashape [METASHAPE_SH] | --realityscan] [--reference ACQ_DIR] [--dry-run]

GROUP_DIR holds one folder per acquisition (any subfolder with an image/ folder). With --metashape (path of
metashape.sh of Metashape Professional, default: $METASHAPE) or --realityscan, the whole chain runs in
GROUP_DIR/results_metashape/ or GROUP_DIR/results_realityscan/: one folder per acquisition (a link to its image/,
then every output below) and the group results (leaf_traits.csv, ...) at its root. The acquisitions are left
untouched, so both software can be run on the same group and compared. The reconstruction is reconstruct.py
(Metashape) or reconstruct_rs.py (RealityScan command line, cameras in cameras_rs/). Without either flag, the chain
runs in the acquisition folders, where mesh.obj (or mesh.ply) and cameras.xml must have been exported from Metashape
by hand, and the group results go to GROUP_DIR/results/. Acquisitions without a reconstruction are listed and
skipped. A step is skipped for an acquisition whose output already exists, so the command can be re-run after adding
acquisitions; delete an output to redo it.
Steps:
    reconstruct           mesh.ply, cameras.xml   (Metashape Pro, long)  or  mesh.ply, cameras_rs/ (RealityScan)
    filter_green          mesh -> mesh_green.ply
    crop_images           image_crop/
    segment_leaves        image_crop_seg/         (Grounded-SAM-2, GPU)
    clean_segmentation    image_crop_seg_clean/
    segment_leaves_3d     mesh_green_leaves.*
    leaf_axes             leaf_axes.*
    leaf_traits           leaf_traits.csv, plant_traits.csv and figures of the group (always re-run)
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# (script, output marking the step done in ACQ_DIR)
# shortcut: a step interrupted mid-way leaves its output folder, which then counts as done; delete it to redo
STEPS = [
    ("crop_images.py", "image_crop/crops.json"),
    ("segment_leaves.py", "image_crop_seg"),
    ("clean_segmentation.py", "image_crop_seg_clean"),
    ("segment_leaves_3d.py", "mesh_green_leaves.json"),
    ("leaf_axes.py", "leaf_axes.json"),
]


def find_mesh(acq_dir):
    return next((acq_dir / n for n in ("mesh.ply", "mesh.obj") if (acq_dir / n).is_file()), None)


def find_cameras(acq_dir):
    """Same as reproject_check.find_cameras, kept here so this script needs no dependency."""
    return next((p for p in (acq_dir / "cameras.xml", acq_dir / "cameras_rs") if p.exists()), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("group_dir", type=Path)
    parser.add_argument("--env", default="phenotyping", help="conda env of the steps (default: phenotyping)")
    parser.add_argument("--metashape", nargs="?", const="",
                        help="reconstruct with Metashape Pro, results in results_metashape/ (path of metashape.sh, "
                             "default: $METASHAPE)")
    parser.add_argument("--realityscan", action="store_true",
                        help="reconstruct the acquisitions without cameras with RealityScan ($REALITYSCAN, see reconstruct_rs.py)")
    parser.add_argument("--rs-quality", default="3", help="RealityScan depth-map quality, numeric (default: 3, assumed Ultra)")
    parser.add_argument("--align-downscale", type=int, default=0, help="reconstruction: 0 Highest, 1 High, 2 Medium (default: 0)")
    parser.add_argument("--depth-downscale", type=int, default=1, help="reconstruction: 1 Ultra, 2 High, 4 Medium (default: 1)")
    parser.add_argument("--out-dir", type=Path,
                        help="group results folder (default: GROUP_DIR/results_<software>, or GROUP_DIR/results)")
    parser.add_argument("--reference", type=Path,
                        help="acquisition whose camera rig sets the units; use the same one for all compared groups "
                             "(default: the first acquisition of the group). With --metashape/--realityscan, an "
                             "acquisition of GROUP_DIR means its reconstruction by the same software; give "
                             "GROUP_DIR/results_<software>/ACQ to use another software's reconstruction")
    parser.add_argument("--dry-run", action="store_true", help="print the commands without running them")
    args = parser.parse_args()

    group = args.group_dir.resolve()
    acqs = sorted(d for d in group.iterdir() if (d / "image").is_dir())
    if not acqs:
        parser.error(f"no acquisition (subfolder with image/) in {group}")
    if args.metashape is not None and args.realityscan:
        parser.error("--metashape and --realityscan are exclusive")
    metashape = args.metashape or os.environ.get("METASHAPE")
    if args.metashape is not None and not metashape:
        parser.error("--metashape needs the path of metashape.sh (or $METASHAPE)")
    software = "metashape" if args.metashape is not None else "realityscan" if args.realityscan else None
    root = group / f"results_{software}" if software else group
    if software:
        # each software works in its own copy of the acquisition folders, holding only a link to the images
        work = []
        for d in acqs:
            w = root / d.name
            w.mkdir(parents=True, exist_ok=True)
            if not (w / "image").exists():
                (w / "image").symlink_to(os.path.relpath(d / "image", w))
            work.append(w)
        acqs = work
    to_reconstruct = [d for d in acqs if find_cameras(d) is None]
    if args.realityscan and to_reconstruct:
        cmd = [sys.executable, str(HERE / "reconstruct_rs.py"), *map(str, to_reconstruct), "--quality", args.rs_quality]
        print("$ " + " ".join(cmd), flush=True)
        if not args.dry_run:
            subprocess.run(cmd)  # failed acquisitions have no cameras_rs/ and are listed below; the others go on
    if software == "metashape" and to_reconstruct:
        cmd = [metashape, "-platform", "offscreen", "-r", str(HERE / "reconstruct.py"), *map(str, to_reconstruct),
               "--align-downscale", str(args.align_downscale), "--depth-downscale", str(args.depth_downscale)]
        print("$ " + " ".join(cmd), flush=True)
        if not args.dry_run:
            subprocess.run(cmd)  # failed acquisitions have no cameras.xml and are listed below; the others go on
    ready = [d for d in acqs if find_mesh(d) and find_cameras(d)]
    for d in acqs:
        if d not in ready:
            print(f"WAIT  {d.name}: no mesh.obj/mesh.ply + cameras.xml/cameras_rs (reconstruction missing or failed)")
    if not ready:
        return 1
    out_dir = (args.out_dir or (root if software else group / "results")).resolve()

    def run(script, extra):
        cmd = ["conda", "run", "--no-capture-output", "-n", args.env,
               "python", str(HERE / script), *map(str, extra)]
        print("$ " + " ".join(cmd), flush=True)
        if not args.dry_run and subprocess.run(cmd).returncode:
            sys.exit(f"step {script} failed, stopping")

    for d in ready:
        if not (d / "mesh_green.ply").exists():
            run("filter_green.py", [find_mesh(d), d / "mesh_green.ply"])
    for script, output in STEPS:
        todo = [d for d in ready if not (d / output).exists()]
        if script == "leaf_axes.py" and todo:
            todo = ready  # its side-ratio figure pools all acquisitions
            run(script, [*todo, "--out-dir", out_dir])
        elif todo:
            run(script, todo)
    # an acquisition of GROUP_DIR stands for its reconstruction by the same software; a results_<software>/ACQ is
    # taken as is, e.g. the other software's, to put both runs in the same units (rig_scale is frame-independent)
    reference = []
    if args.reference:
        ref = args.reference.resolve()
        reference = ["--reference", root / ref.name if software and not ref.parent.name.startswith("results_") else ref]
    run("leaf_traits.py", [*ready, "--out-dir", out_dir, *reference])
    print(f"done: {len(ready)}/{len(acqs)} acquisitions -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
