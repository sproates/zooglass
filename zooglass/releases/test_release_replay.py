"""Synthetic retained evidence for the offline reader. No historical credentials or archives."""
import base64
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import replay_release as reader


class Archive:
    def __init__(self, root):
        self.root = root
        self.pins = {}

    def file(self, name, data=b'fixture'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return reader.digest(data)

    def record(self, name, **fields):
        self.pins[name] = self.file(name + '.json', json.dumps(fields).encode())
        return self.pins[name]

    def central(self):
        bundle = self.file('package/embedded/bundle.zip')
        package = self.file('package/manifest.json')
        request = self.file('request.json')
        self.record('publication-journal/admission', bundleSha256=bundle, packageSha256=package,
                    requestSha256=request)
        prefix = 'publication-journal/central/'
        self.record(prefix + 'stage.result', bundleSha256=bundle, deploymentId='d')
        staged = self.record('staged-consumer-report', phase='staged', status='passed',
                             bundleSha256=bundle, deploymentId='d')
        self.record(prefix + 'promote.intent', bundleSha256=bundle, deploymentId='d', stagedReportSha256=staged)
        self.record(prefix + 'promote.result', deploymentId='d', publicationRequested=True)
        published = self.record('public-consumer-report', phase='published', status='passed',
                                bundleSha256=bundle, deploymentId=None)
        return package, request, published

    def npm(self, manifest, raw):
        prefix = 'publication-journal/npm-'
        integrity = 'sha512-' + base64.b64encode(hashlib.sha512(raw).digest()).decode()
        plan = dict(archive=dict(bytes=len(raw), sha256=reader.digest(raw)), integrity=integrity,
                    assetsManifestSha256=manifest)
        self.record(prefix + 'plan', **plan)
        for op, latest in [('publish', '0.1.5'), ('latest', '0.1.6')]:
            intent = self.record(prefix + op + '.intent', plan=plan, operation='npm-' + op, approvalSha256='ok')
            self.record(prefix + op + '.result', integrity=integrity, intentSha256=intent,
                        tags=dict(candidate='0.1.6', latest=latest))
        key = prefix + 'publish.'
        intent = self.pins[key + 'intent']
        failure = self.record(key + 'unconfirmed', intentSha256=intent)
        decision = self.record(key + 'auth-recovery', intentSha256=intent, failureSha256=failure,
                               evidenceSha256=self.file(key + 'auth-evidence.txt'), processEnded=True,
                               authentication='expired-without-approval', decision='authorise-one-new-challenge')
        self.record(key + 'attempt-2.intent', attempt=2, intentSha256=intent, decisionSha256=decision,
                    approvalSha256='ok')
        return integrity

    def site(self, activation, stage, latest):
        common = dict(stage=stage, activationSha256=activation, latestComplete=latest)
        files = {'one': 'digest'}
        manifest = self.record(stage + '/site/site-deployment', **common, files=files)
        self.record(stage + '/archive-receipt', **common, archiveSha256=self.file(stage + '/site.zip'),
                    siteManifestSha256=manifest)
        return self.record(stage + '/public-report', **common, files=files, status='passed',
                           siteManifestSha256=manifest)

    def prepare(self):
        package, request, central = self.central()
        raw = b'example archive'
        name = 'zooglass-browser-0.1.6.tgz'
        files = {name: dict(sha256=self.file('assets/' + name, raw))}
        manifest = self.record('assets/manifest', files=files, version='0.1.6', sourceCommit='commit',
                               packageSha256=package)
        integrity = self.npm(manifest, raw)
        self.record('github-publication', draft=False, releaseId=1, assets=files)
        self.record('publication-journal/github/draft-verified', draft=True, releaseId=1, assets=files)
        service = self.record('public-service-evidence/report', status='passed')
        browser = self.record('public-browser-evidence/report', status='passed', npm=dict(integrity=integrity),
                              publicServiceReportSha256=service)
        activation = self.record('activation', version='0.1.6', previous=dict(websiteLatest='0.1.5'),
                                 packageSha256=package, admissionRequestSha256=request, assetsManifestSha256=manifest,
                                 publication=dict(releaseId=1, serviceReportSha256=service, centralReportSha256=central))
        numbered = self.site(activation, 'numbered', '0.1.5')
        latest = self.site(activation, 'latest', '0.1.6')
        hosting = self.record('hosting/results/hosting-qualification', status='passed')
        approval = self.record('latest-approval', activationSha256=activation, numberedPublicReportSha256=numbered,
                               hostingQualificationSha256=hosting)
        target = dict(tag='v0.1.6', id=1)
        self.record('publication-journal/github-latest.intent', approvalSha256=approval, target=target,
                    latestPublicReportSha256=latest, latestSiteManifestSha256=self.pins['latest/site/site-deployment'])
        self.record('publication-journal/github-latest.result', githubLatest=target)
        self.record('publication-journal/closeout', version='0.1.6', activationSha256=activation,
                    githubLatest=target, latestPublicReportSha256=latest, browserReportSha256=browser,
                    packageSha256=package, status='complete', releaseReady=True, websiteLatest='0.1.6', npmLatest='0.1.6')

    def replay(self):
        pin = reader.digest(json.dumps(self.pins, sort_keys=True).encode())
        with patch.object(reader, 'RECORDS_PIN', pin):
            return reader.replay(self.root)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.archive = Archive(Path(directory.name))
        self.archive.prepare()

    def test_complete_record_set(self):
        result = self.archive.replay()
        self.assertEqual(result['historicalNpmAttempts'], 2)
        self.assertEqual(result['approvedTrace'].count('reserve npm-candidate'), 1)
        self.assertEqual(result['deniedTrace'], ['deny', 'blocked before reservation'])

    def test_recovery_for_another_request(self):
        self.archive.record('publication-journal/npm-publish.unconfirmed', intentSha256='unrelated')
        with self.assertRaisesRegex(ValueError, 'npm recovery'):
            self.archive.replay()

    def test_changed_archive(self):
        self.archive.file('latest/site.zip', b'other')
        with self.assertRaisesRegex(ValueError, 'site.zip'):
            self.archive.replay()

    def test_swapped_promotion(self):
        self.archive.record('publication-journal/central/promote.intent', stagedReportSha256='other')
        with self.assertRaisesRegex(ValueError, 'Central intent'):
            self.archive.replay()


if __name__ == '__main__':
    unittest.main()
