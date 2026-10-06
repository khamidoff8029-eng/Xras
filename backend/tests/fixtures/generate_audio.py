"""Regenerate owned silence fixtures with imageio-ffmpeg (development tool only)."""
from pathlib import Path
import subprocess


if __name__ == "__main__":
    import imageio_ffmpeg
    for extension, codec in (("mp3", "libmp3lame"), ("wav", "pcm_s16le"),
                             ("m4a", "aac"), ("aac", "aac"), ("ogg", "libvorbis")):
        subprocess.run([
            imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.2",
            "-c:a", codec, str(Path(__file__).parent / ("silence." + extension)),
        ], check=True)
