# The new Studio's system layer, exposed as the papershop flake's `visually-explain` shell. Python packages
# are pinned by each uv.lock under visually-explain/. tesseract and espeak-ng are used only by the
# verifier (reading text off frames, and speaking its fixture films). film-raster is built here from
# film/pictures/raster.c, so it is on PATH like ffmpeg.
{ pkgs }:
pkgs.mkShell {
  packages = with pkgs; [ python312 uv ffmpeg tesseract espeak-ng (callPackage ./film/pictures/raster.nix { }) ];
}
