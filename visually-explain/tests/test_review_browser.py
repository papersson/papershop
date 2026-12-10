"""Run the browser contract on a portable synthetic bundle, without a personal film."""
import subprocess

from film import review
from review_browser import check


def test_review_browser(tmp_path, chromium):
    review.write_page(tmp_path)
    review.write_json(tmp_path / 'glossary.json', review.glossary())
    review.write_json(tmp_path / 'timeline.json', {
        'schema': 1, 'current': 1, 'cuts': [{
            'id': 1, 'title': 'Review fixture', 'duration': 120, 'fps': 30,
            'chapters': [{'id': 'ch1', 'start': 0}], 'beats': [],
            'sentences': [{'id': 's1', 'number': 1, 'chapter': 'ch1',
                           'text': 'A box holds a file.', 'start': 0, 'end': 60,
                           'words': [], 'parts': [{'id': 'box', 'name': 'File box',
                                                  'box': [500, 300, 400, 200]}]},
                          {'id': 's2', 'number': 2, 'chapter': 'ch1',
                           'text': 'A second sentence.', 'start': 60, 'end': 120,
                           'words': [], 'parts': [{'id': 'box', 'name': 'File box',
                                                  'box': [500, 300, 400, 200]}]}]}]})
    subprocess.run([
        'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
        'color=c=0x141615:s=320x180:r=30:d=120', '-c:v', 'libx264',
        '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
        str(tmp_path / 'cut-1.mp4'),
    ], check=True)
    check(tmp_path, chromium)
