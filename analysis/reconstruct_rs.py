"""3D reconstruction of acquisitions with RealityScan on the command line (alternative to reconstruct.py / Metashape).

Usage (any Python 3, no dependency):
    python reconstruct_rs.py ACQ_DIR [ACQ_DIR ...] [--quality 3]

RealityScan runs headless, by default the Linux (CrossOver/wine) package of /opt/realityscan; set $REALITYSCAN to
another command line (e.g. the path of RealityScan.exe on Windows). For each ACQ_DIR, the views of image/ are aligned
(one calibration group per view prefix, e.g. side_ / top_, as the rig has one physical camera each), the largest
component is meshed in High detail with the depth-map quality --quality (3, assumed "Ultra"), colored per vertex, and exported next to image/:
    mesh.ply        binary PLY with per-vertex colors (input of filter_green.py)
    cameras_rs/     one RealityScan XMP per view (<label>.xmp), read by reproject_check.load_cameras
    realityscan/    the RealityScan project (project.rsproj) and the image links it was built from
An acquisition that already has cameras (cameras.xml or cameras_rs/) is skipped: an existing export is never overwritten.
"""
import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

RS_DEFAULT = ("/opt/realityscan/bin/wine --bottle realityscan --wait-children "
              "'C:/Program Files/Epic Games/RealityScan/RealityScan.exe'")
# shortcut: only the calibration groups are given as priors; RealityScan reads <image>.xmp next to each image
PRIOR_XMP = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description xmlns:xcr="http://www.capturingreality.com/ns/xcr/1.1#" xcr:Version="3" xcr:PosePrior="unknown"
 xcr:CalibrationPrior="unknown" xcr:CalibrationGroup="{group}" xcr:DistortionGroup="{group}" xcr:InMeshing="1"
 xcr:InTexturing="1"/></rdf:RDF></x:xmpmeta>
"""
# model export: binary PLY with vertex colors, in the frame of the exported XMP poses (exportCoordinateSystemType 3,
# "Same as XMP"; 0, "Grid plane", is shifted from the XMP frame by ~0.2 unit, i.e. ~9 px in the images).
# The .rsInfo RealityScan writes next to an export, as is (a hand-written subset is rejected: err 5637).
# exportVertexColors must stay "0": "1" writes the plain meshColor (white) instead of the computed vertex colors
EXPORT_PARAMS = """<Model globalCoordinateSystem="+proj=geocent +ellps=WGS84 +no_defs" globalCoordinateSystemWkt=""
   globalCoordinateSystemName="local:1 - Euclidean" exportCoordinateSystemType="3"
   transformToModel="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1">
  <Header magic="5786959" version="1"/>
</Model>
<ModelExport exportBinary="1" exportInfoFile="0" exportVertices="1" exportVertexColors="0"
   exportVertexNormals="0" exportTriangles="1" exportTriangleStrips="0"
   meshColor="1 1 1" tileType="0" exportTextureAlpha="0" exportToOneTexture="0"
   embedTextures="0" shrinkTextures="0" oneTextureMaxSide="8192" oneTextureUsePow2TexSide="1"
   exportCoordinateSystemType="3" settingsAnchor="0 0 0" settingsRotation="0 0 0"
   settingsScale="1 1 1" normalSpace="2" normalRange="0" normalFlip="0 0 0"
   formatAndVersionUID="ply 000 " exportModelByParts="0" exportRandomPartColor="0"
   exportCameras="0" exportCamerasAsModelPart="0" exportMaterials="0"
   numberAsciiFormatting="5" authorComment="" exportedLayerCount="0"
   classificationLayer="-1">
  <Header magic="5786949" version="6"/>
</ModelExport>
<CalibrationExportSettings undistortImagesWicFormat="{1B7CFAF4-713F-473C-BBCD-6137425FAEAF}"
   undistortImagesWicPixlFormat="{6FDDC324-4E03-4BFE-B185-3D77768DC90F}"
   undistortDownscaleFactor="0" undistortNamingConvention="0" undistFitMode="0"
   undistResMode="0" undistPrincipalMode="0" undistCutOut="0" undistMaxPixels="0"
   undistBackColor="0" undistortCustomWidth="0" undistortCustomHeight="0"
   undistortCalibration="0" undistortImagesExtension="png" undistortImageNameSuffix=""
   undistortImageLayerType="0" exportUndistorted="0" exportImages="0"
   exportDisabled="0"/>
"""


def win_path(path):
    """Path as RealityScan sees it: unchanged on Windows, on the Z: drive (Linux root) under wine."""
    return str(path) if os.name == "nt" else "Z:" + str(path).replace("/", "\\")


def calibration_groups(xmp_dir):
    """{view prefix: set of FocalLength35mm} of the aligned views of xmp_dir (one focal per prefix = one group)."""
    focals = {}
    for xmp in xmp_dir.glob("*.xmp"):
        text = xmp.read_text()
        f35 = re.search(r'FocalLength35mm="([^"]+)"', text)
        if f35 and "xcr:Rotation" in text:
            focals.setdefault(xmp.stem.rsplit("_", 1)[0], set()).add(f35.group(1))
    return focals


def reconstruct(acq_dir, rs_cmd, quality, align_only=False):
    """Reconstruct one acquisition; return the labels of the views that did not align."""
    photos = sorted((acq_dir / "image").glob("*.png"))
    if not photos:
        raise RuntimeError(f"no PNG in {acq_dir / 'image'}")
    work = acq_dir / "realityscan"
    shutil.rmtree(work, ignore_errors=True)  # leftover of an unfinished run (no cameras_rs/): never reuse its XMPs
    images = work / "images"
    images.mkdir(parents=True)
    groups = {}
    for photo in photos:
        # image/ stays read-only: RealityScan reads and writes the XMPs next to these links
        (images / photo.name).symlink_to(os.path.relpath(photo, images))
        group = groups.setdefault(photo.stem.rsplit("_", 1)[0], len(groups))
        (images / (photo.stem + ".xmp")).write_text(PRIOR_XMP.format(group=group))
    (work / "export.xml").write_text(EXPORT_PARAMS)
    mesh = acq_dir / "mesh.ply"

    project = win_path(work / "project.rsproj")

    def run(step, *commands):
        cmd = [*rs_cmd, "-headless", "-stdConsole", *commands, "-quit"]
        print("$ " + shlex.join(cmd), flush=True)
        with open(work / f"realityscan_{step}.log", "w") as log:
            subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=work)

    # 1. alignment alone, so that the calibration groups are checked before the long meshing
    run("align", "-newScene", "-addFolder", win_path(images),
        "-set", "sfmMaxFeaturesPerImage=80000", "-set", "sfmPreselectorFeatures=40000",
        "-align", "-selectMaximalComponent", "-exportXMP", "-save", project)
    focals = calibration_groups(images)
    print("      calibration groups: " + ", ".join(f"{k}: {len(v)} focal(s)" for k, v in sorted(focals.items())),
          flush=True)
    if not focals or any(len(v) != 1 for v in focals.values()):
        raise RuntimeError(f"alignment failed or calibration groups not applied (one focal per prefix expected), "
                           f"see {work / 'realityscan_align.log'}")
    if align_only:
        return []
    # 2. meshing of the saved, aligned project
    run("mesh", "-load", project, "-setReconstructionRegionAuto",
        "-set", f"MvsDepthMapQualityHigh={quality}", "-calculateHighModel", "-calculateVertexColors",
        "-save", project,  # saved before the exports: a failed export does not lose the long meshing
        "-exportSelectedModel", win_path(mesh), win_path(work / "export.xml"), "-exportXMP")
    if not mesh.is_file():
        raise RuntimeError(f"RealityScan exported no mesh, see {work / 'realityscan_mesh.log'}")
    # cameras_rs/ is written last: it marks a finished reconstruction (run_group.py)
    tmp = work / "cameras_rs"
    tmp.mkdir()
    for xmp in images.glob("*.xmp"):
        xmp.rename(tmp / xmp.name)
    tmp.rename(acq_dir / "cameras_rs")
    return sorted(p.stem for p in (acq_dir / "cameras_rs").glob("*.xmp") if "xcr:Rotation" not in p.read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("acq_dirs", type=Path, nargs="+")
    # shortcut: 3 assumed to be "Ultra" (text values are silently ignored by -set; 0 = default, 1..4 all change the
    # mesh); confirm by saving a project with Ultra chosen in the GUI and reading its appConfig0.dat
    parser.add_argument("--quality", type=int, default=3,
                        help="MvsDepthMapQualityHigh of the High detail model, numeric (default: 3, assumed Ultra)")
    parser.add_argument("--align-only", action="store_true",
                        help="stop after the alignment and its calibration-group check (realityscan/ is kept)")
    args = parser.parse_args()
    rs_cmd = shlex.split(os.environ.get("REALITYSCAN", RS_DEFAULT))

    failed = []
    for acq_dir in [d.resolve() for d in args.acq_dirs]:
        if (acq_dir / "cameras.xml").exists() or (acq_dir / "cameras_rs").exists():
            print(f"SKIP  {acq_dir.name}: cameras already exist", flush=True)
            continue
        print(f"== {acq_dir.name}", flush=True)
        # one failed acquisition must not abort a whole group; failures are listed at the end
        try:
            unaligned = reconstruct(acq_dir, rs_cmd, args.quality, args.align_only)
            if args.align_only:
                print(f"OK    {acq_dir.name}: aligned, project in {acq_dir / 'realityscan'}", flush=True)
                continue
            print(f"OK    {acq_dir.name}: {len(unaligned)} cameras not aligned {unaligned}", flush=True)
        except Exception as exc:
            failed.append(acq_dir.name)
            print(f"FAIL  {acq_dir.name}: {exc}", flush=True)
    if failed:
        print(f"FAILED: {failed}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
