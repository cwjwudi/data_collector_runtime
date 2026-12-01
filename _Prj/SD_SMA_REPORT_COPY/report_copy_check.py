"""Real local filesystem/API regression; a fixed disk is not USB acceptance."""
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from fastapi.testclient import TestClient


def main():
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        os.environ['SD_SMA_DATA_ROOT'] = str(root)
        os.environ['SD_SMA_REPORT_COPY_CONFIG_DIR'] = str(root / 'config')
        from app import main as report
        source = root / 'reports'
        (source / '批次/子目录').mkdir(parents=True)
        (source / '批次/报表.PDF').write_bytes(b'test-report\n' * 200000)
        (source / '批次/子目录/nested.pdf').write_bytes(b'nested-report')
        (source / '批次/ignored.txt').write_text('excluded', encoding='utf-8')
        destination = root / 'copied'
        folder = destination.relative_to(Path(root.anchor)).as_posix()
        report.save_config(dict(report_source_dir=str(source), allowed_target_roots=[root.anchor],
                                destination_folder=folder, allowed_extensions=['PDF'], copy_subdirectories=True))
        req = report.CopyRequest(drive=root.anchor, files=['批次/报表.PDF'], folders=['批次'])
        assert len(report.collect_selected_reports(req)) == 2
        report.save_config(dict(copy_subdirectories=False))
        assert [name for name, _ in report.collect_selected_reports(req)] == ['批次/报表.PDF']
        report.save_config(dict(copy_subdirectories=True))
        client = TestClient(report.app)
        for overwrite, copied, skipped in ((False, 2, 0), (False, 0, 2), (True, 2, 0)):
            response = client.post('/api/copy', json=dict(drive=root.anchor, folders=['批次'], overwrite=overwrite))
            assert response.status_code == 200, response.text
            job = response.json()['job']
            for _ in range(200):
                job = client.get('/api/jobs/' + job['id']).json()['job']
                if job['status'] != 'running':
                    break
                time.sleep(.01)
            assert job['status'] == 'done', job
            assert len(job['result']['copied']) == copied and len(job['result']['skipped']) == skipped, job
            for name in ('批次/报表.PDF', '批次/子目录/nested.pdf'):
                assert hashlib.sha256((source / name).read_bytes()).digest() == hashlib.sha256((destination / name).read_bytes()).digest()
        for value in ('../escape.pdf', str(source / '批次/报表.PDF')):
            try:
                report.resolve_report_file(value)
            except ValueError:
                pass
            else:
                raise AssertionError('Outside source path accepted')
        blocked = root / 'blocked.pdf'
        blocked.mkdir()
        try:
            report.copy_file_chunked(source / '批次/报表.PDF', blocked, job['id'], 0, 2400000)
        except OSError:
            pass
        else:
            raise AssertionError('Copy to a directory succeeded')
        assert blocked.is_dir() and not list(root.glob('blocked.pdf.*.tmp'))
        assert report.load_config()['destination_folder'] == folder
    print('report_copy_check: real copy SHA-256, Unicode paths, recursion on/off, overlap, extension filter, skip/overwrite, failed publish cleanup and API jobs passed; USB not exercised')


if __name__ == '__main__':
    main()
