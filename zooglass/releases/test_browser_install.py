"""Install a pinned rehearsal archive from a disposable loopback registry."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
from threading import Thread
from unittest.mock import patch

import browser_candidate
import public_browser


def rehearse(directory, pin):
    candidate = browser_candidate.verify(directory, pin)
    version = candidate['version']
    name = browser_candidate.filenames(version)[0]
    archive = public_browser.pinned(directory / 'downloads' / name, candidate['files'][name]['sha256'])
    requests = []
    metadata_path = '/@zooglass%2fbrowser'
    archive_path = f'/@zooglass/browser/-/browser-{version}.tgz'

    class Registry(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            if self.headers.get('Authorization'):
                return self.send_error(403)
            if self.path == metadata_path:
                data = metadata
            elif self.path == archive_path:
                data = archive
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(('127.0.0.1', 0), Registry) as server:
        origin = f'http://127.0.0.1:{server.server_port}'
        record = {'name': '@zooglass/browser', 'version': version,
                  'dist': {'tarball': origin + archive_path,
                           'integrity': public_browser.package_record(version, archive)['integrity']}}
        metadata = json.dumps({'name': record['name'], 'versions': {version: record},
                               'dist-tags': {'candidate': version}}).encode()
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with patch.object(public_browser, 'REGISTRY', origin + '/'):
                public_browser.install(version, archive)
        finally:
            server.shutdown()
            worker.join()
    if metadata_path not in requests or archive_path not in requests:
        raise ValueError('Expected an independent registry lookup and download')


if __name__ == '__main__':
    rehearse(Path(sys.argv[1]), sys.argv[2])
