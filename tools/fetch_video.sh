#!/usr/bin/env bash
# Download a YouTube video (<=480p picture, lowest-quality audio) for local timing analysis.
# The file stays in .work/ (git-ignored) and is never published.
#
#   tools/fetch_video.sh <slug> <videoId>
#
# The whole video is fetched (480p is small: ~15 MB for 30 min); pick the range
# to analyse with page_turns.py --from/--to. (yt-dlp --download-sections streams
# through ffmpeg and YouTube often answers 403.)
#
# Writes .work/<slug>/video.mkv. Needs ffmpeg; uses yt-dlp, or runs it through uvx.
set -euo pipefail

slug=${1:?usage: tools/fetch_video.sh <slug> <videoId>}
id=${2:?usage: tools/fetch_video.sh <slug> <videoId>}

root=$(cd "$(dirname "$0")/.." && pwd)
out="$root/.work/$slug"
mkdir -p "$out"

if command -v yt-dlp >/dev/null 2>&1; then ytdlp=(yt-dlp)
elif command -v uvx >/dev/null 2>&1; then ytdlp=(uvx yt-dlp@latest)
else echo "need yt-dlp (brew install yt-dlp) or uv" >&2; exit 1
fi

args=(-f 'bv*[height<=480]+wa/b[height<=480]' --merge-output-format mkv -o "$out/video.%(ext)s" --force-overwrites)

"${ytdlp[@]}" "${args[@]}" "https://www.youtube.com/watch?v=$id"
echo "$out/video.mkv"
