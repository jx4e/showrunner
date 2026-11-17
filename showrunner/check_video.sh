#!/usr/bin/env bash
# Verify a rendered video: duration, audio presence, narration gaps, and a
# contact sheet of frames to look at (3x3, or bigger for long videos).
#
#   showrunner check <video.mp4>
#
# Prints the contact sheet path; open it with the Read tool to inspect frames.
set -euo pipefail

video="$1"
out="${2:-${TMPDIR:-/tmp}/showrunner-check-$(basename "$video" .mp4)}"
mkdir -p "$out"

dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$video")
echo "duration: ${dur}s"
echo "size: $(python3 -c "import os,sys; print(f'{os.path.getsize(sys.argv[1])/1e6:.2f}')" "$video") MB"

if ffprobe -v error -select_streams a -show_entries stream=codec_type -of csv=p=0 "$video" | grep -q audio; then
  echo "audio: yes"
  gaps=$(ffmpeg -i "$video" -af silencedetect=n=-45dB:d=2.5 -vn -f null - 2>&1 \
         | grep -o "silence_end: [0-9.]* | silence_duration: [0-9.]*" || true)
  if [ -n "$gaps" ]; then
    echo "NARRATION GAPS >2.5s (end time | length) — a line may have been dropped:"
    echo "$gaps"
  else
    echo "narration gaps >2.5s: none"
  fi
else
  echo "audio: none (expected for --dry-run renders)"
fi

# Evenly spaced frames from 5% to 85%, plus the final frame (0.3 s from end).
# Longer videos get a bigger grid: 3x3 up to 2 min, 4x4 up to 5 min, else 5x5.
side=$(python3 -c "d=${dur}; print(3 if d <= 120 else 4 if d <= 300 else 5)")
n=$((side * side))
rm -f "$out"/f*.png
for i in $(seq 1 "$n"); do
  t=$(python3 -c "d=${dur}; i=${i}; n=${n}; print(d - 0.3 if i == n else d * (0.05 + 0.8 * (i - 1) / (n - 2)))")
  ffmpeg -v error -y -ss "$t" -i "$video" -frames:v 1 -vf scale=640:-2 "$out/f$i.png"
done
ffmpeg -v error -y -start_number 1 -i "$out/f%d.png" -vf tile=${side}x${side} -frames:v 1 "$out/contact.png"
echo "contact sheet (${side}x${side}, 5%..85%, last tile = final frame): $out/contact.png"
