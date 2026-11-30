# Plant acquisition and phenotyping

Multi-view acquisition and 3D phenotyping of Arabidopsis rosettes: a GUI drives the acquisition,
Metashape or RealityScan reconstructs each plant, and the analysis turns every reconstruction into leaf and plant
traits, then compares groups of plants.

```
acquisition/   acquisition GUI (acquisition_manager.py) and its web page / test bridge server
analysis/      analysis pipeline (one script per step) and group comparison
envs/          install script of the conda env
third_party/   Grounded-SAM-2 (git submodule, pinned)
```

## Install

```bash
git clone --recursive https://github.com/RobinBruneau/plant_acquisition_and_phenotyping.git
cd plant_acquisition_and_phenotyping
bash envs/install.sh        # conda env `phenotyping` + Grounded-SAM-2 weights (~3.2 GB, every model size)
```

Needs conda, an NVIDIA GPU and a CUDA 12.8 toolkit (`nvcc`, `CUDA_HOME`). Set
`TORCH_CUDA_ARCH_LIST` for a GPU other than an RTX 40xx (default `8.9`).

### Reconstruction software

The 3D reconstruction needs at least one of these two programs, installed separately (they are not part of the
conda env). The pipeline finds them through an environment variable; put the `export` line in `~/.bashrc` so that
every shell has it.

**Metashape Professional** (2.x, the Standard edition has no Python scripting), for `run_group.py --metashape`:

1. Download the Linux archive from agisoft.com and unpack it anywhere, e.g. `~/metashape-pro/`.
2. Launch `metashape.sh` once with a display and activate the Professional edition in the activation dialog:
   a purchased license key, or the free 30-day trial (no key needed). The headless runs of the pipeline then use
   it. When the license or the trial has expired, the reconstruction stops with
   `no valid Metashape Professional license`.
3. Point the pipeline to its launcher:
   ```bash
   export METASHAPE=~/metashape-pro/metashape.sh
   ```
   or give the path on each run: `run_group.py GROUP_DIR --metashape ~/metashape-pro/metashape.sh`.

**RealityScan** (2.x, Epic Games, free), for `run_group.py --realityscan`. It is a Windows program:

- On **Linux**, install the CrossOver-packaged RealityScan (`realityscan` package, in `/opt/realityscan`), which
  holds RealityScan in the wine bottle `realityscan`. The pipeline calls it by default as
  `/opt/realityscan/bin/wine --bottle realityscan --wait-children 'C:/Program Files/Epic Games/RealityScan/RealityScan.exe'`,
  so nothing has to be set. Do not use the `realityscan-cli` wrapper of the package: it runs the bottle `default`,
  which does not work here.
- With **another install** (another bottle or wine prefix, or Windows), set the full command line that starts
  RealityScan, quoted as in a shell, with `/` in Windows paths:
  ```bash
  export REALITYSCAN="/opt/realityscan/bin/wine --bottle MY_BOTTLE --wait-children 'C:/Program Files/Epic Games/RealityScan/RealityScan.exe'"
  # Windows: set REALITYSCAN='C:/Program Files/Epic Games/RealityScan/RealityScan.exe'
  ```

Check the install on one acquisition before a whole group:

```bash
python analysis/test_realityscan.py GROUP_DIR/acq_000 /some/work_dir      # RealityScan: reconstruct + reproject
$METASHAPE -platform offscreen -r analysis/reconstruct.py /some/work_dir/acq_000   # Metashape (needs image/ inside)
```

## Data layout

All acquisitions of one group (study condition, e.g. healthy plants) sit in one folder:

```
GROUP_DIR/
  acq_000/
    image/side_NNN.png, top_NNN.png   input views, NNN = angle / 10 (read-only)
    mesh.ply (or mesh.obj)            Metashape or RealityScan mesh with vertex colors (not a texture)
    cameras.xml                       Metashape "Export Cameras" (Agisoft XML), or
    cameras_rs/<view>.xmp             RealityScan "Export XMP", one per view (RealityScan convention)
  acq_001/ ...
```

## 3D reconstruction

With Metashape **Professional** (Python scripting is not available in the Standard edition),
`analysis/reconstruct.py` reconstructs every acquisition that has no `cameras.xml` yet: one camera
sensor per view prefix (`side_`, `top_`), alignment "Highest", depth maps "Ultra", mild filtering,
mesh with vertex colors, export of `mesh.ply`, `cameras.xml` and the project `metashape/project.psx`.
It runs inside `run_group.py` with `--metashape`:

```bash
python analysis/run_group.py GROUP_DIR --metashape     # metashape.sh from $METASHAPE (see Install), or --metashape PATH
```

With **RealityScan** (command line, headless; see Install for `$REALITYSCAN`), `analysis/reconstruct_rs.py` does the same with one calibration group per
view prefix, a High detail model with depth-map quality 3 (`--quality`, assumed to be "Ultra"), vertex colors, and exports `mesh.ply`,
`cameras_rs/` (XMP) and the project `realityscan/project.rsproj`. The mesh is exported in the frame of the XMP cameras
(export coordinate system "Same as XMP"): the default "Grid plane" is shifted from it by a constant translation, about
9 px in the images. Its PLY colors are linear RGB; `mesh_io.load_mesh` converts them to sRGB.

```bash
python analysis/run_group.py GROUP_DIR --realityscan
python analysis/test_realityscan.py GROUP_DIR/acq_000 /tmp/rs_test   # end-to-end check: reconstruct + reproject
```

Every step reads either camera format (`reproject_check.load_cameras`).

Keep the default quality: the 3D leaf segmentation is tuned on such fine meshes. Without Metashape Pro,
reconstruct in the GUI and export `mesh.obj` (vertex colors) and `cameras.xml` into each acquisition folder.

## Analyse a group

```bash
python analysis/run_group.py GROUP_DIR --metashape      # everything in GROUP_DIR/results_metashape/
python analysis/run_group.py GROUP_DIR --realityscan    # everything in GROUP_DIR/results_realityscan/
python analysis/run_group.py GROUP_DIR                  # hand-made Metashape exports, in acq_*/ and GROUP_DIR/results/
```

With `--metashape` or `--realityscan`, the acquisitions are left untouched: `results_<software>/` gets one folder
per acquisition (a link to its `image/`, then every output of the table below) and the group results at its root,
so the same group can be run with both software and the results compared.

Each step runs in the `phenotyping` env (`--env` to use another one), only on the acquisitions that
have a reconstruction and lack that step's output, so the command can be re-run as acquisitions are added.

| Step | Writes in `results_<software>/acq_*/` (or `acq_*/`) |
|---|---|
| `reconstruct.py` Metashape Pro, if `--metashape`/`$METASHAPE` | `mesh.ply`, `cameras.xml`, `metashape/` |
| or `reconstruct_rs.py` RealityScan, if `--realityscan` | `mesh.ply`, `cameras_rs/`, `realityscan/` |
| `filter_green.py` keeps the green part of the mesh | `mesh_green.ply` |
| `crop_images.py` crops the views around the plant | `image_crop/` |
| `segment_leaves.py` 2D leaf masks, Grounded-SAM-2 (GPU) | `image_crop_seg/` |
| `clean_segmentation.py` drops whole-plant detections | `image_crop_seg_clean/` |
| `segment_leaves_3d.py` lifts the masks to 3D leaves | `mesh_green_leaves.ply/json` |
| `leaf_axes.py` leaf axes and cross-sections | `leaf_axes.ply/json` |
| `leaf_traits.py` traits of the group | `results_<software>/` (or `GROUP_DIR/results/`) |

The group results folder holds `leaf_traits.csv` (one row per leaf), `plant_traits.csv` (one row per
plant) and summary figures. Every script also runs alone, see its `--help`.

**Units.** Each reconstruction has an arbitrary scale. All acquisitions are rescaled to the camera rig
of one reference acquisition (`--reference`, default: the first of the group), so sizes compare
between plants but are uncalibrated mesh units, not millimetres. **Groups that will be compared must
use the same `--reference`.**

## Compare groups

```bash
python analysis/compare_groups.py GROUP_A GROUP_B [GROUP_C ...] --out-dir comparison/
```

The statistical unit is the plant (leaf traits are first reduced to their median per plant).
Each trait is tested with Mann-Whitney U (2 groups) or Kruskal-Wallis (more), and p-values are adjusted
over all traits with Benjamini-Hochberg (q). Writes `plant_table.csv`, `group_comparison.csv` (sorted
by p) and `group_comparison.png`. A warning is raised if the groups use different rig references.

To compare the two software on one group: `compare_groups.py GROUP_DIR/results_metashape GROUP_DIR/results_realityscan
--out-dir comparison/` (groups named `<group>_metashape` and `<group>_realityscan`). Each software has its own frame and
rig reference, so lengths are compared in units that differ by the ratio of the two reconstructions' scales.

## Tests

```bash
conda activate phenotyping && cd analysis && pytest test_tools.py
```
