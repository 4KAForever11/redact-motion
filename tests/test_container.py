import av
import pytest
import subprocess
import shutil
from redactor.core import track
from redactor.media import index, export
from test_media import sample


@pytest.mark.skipif(
    not shutil.which("ffmpeg"), reason="FFmpeg CLI needed to generate multi-stream fixture"
)
def test_extra_streams(tmp_path):
    base = sample(tmp_path / "base.mp4", count=60)
    cover = tmp_path / "art.jpg"
    subs = tmp_path / "caption.srt"
    meta = tmp_path / "chapters.ffmeta"
    subs.write_text("1\n00:00:00,050 --> 00:00:00,700\nprivate subtitle\n", encoding="utf-8")
    meta.write_text(
        ";FFMETADATA1\ntitle=private title\nlocation=+10.0+020.0/\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=800\ntitle=private chapter\n",
        encoding="utf-8",
    )

    def ffmpeg(*args):
        subprocess.run([shutil.which("ffmpeg"), "-nostdin", "-v", "error", *args], check=True)

    ffmpeg("-i", base, "-frames:v", "1", cover)
    src = tmp_path / "input.mp4"
    ffmpeg(
        "-i",
        base,
        "-i",
        cover,
        "-i",
        subs,
        "-i",
        meta,
        "-map",
        "0:v",
        "-map",
        "0:a",
        "-map",
        "1:v",
        "-map",
        "2:s",
        "-map_metadata",
        "3",
        "-map_chapters",
        "3",
        "-c",
        "copy",
        "-c:s",
        "mov_text",
        "-disposition:v:1",
        "attached_pic",
        src,
    )
    with av.open(str(src)) as c:
        assert len(c.streams.video) == 2 and c.streams.subtitles
        assert c.chapters() and c.metadata["title"] == "private title"
    dst = tmp_path / "clean.mp4"
    export(index(src), [track("face", "rect", [[5, 5], [65, 60]], 0, 60)], dst)
    with av.open(str(dst)) as c:
        assert len(c.streams) == 2 and len(c.streams.audio) == 1
        assert not c.chapters() and not c.streams.subtitles
        assert not any("location" in k or "title" in k for k in c.metadata)
